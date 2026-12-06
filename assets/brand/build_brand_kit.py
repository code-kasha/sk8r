import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

src, out = Path(sys.argv[1]), Path(sys.argv[2])
social_src = Path(sys.argv[3]) if len(sys.argv) > 3 else src.parent / "source-social-preview.png"
out.mkdir(parents=True, exist_ok=True)
logo = Image.open(src).convert("RGBA")
logo = logo.crop(logo.getchannel("A").getbbox())


def recolor(im: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    """Recolor opaque pixels while preserving alpha."""
    a = im.getchannel("A")
    solid = Image.new("RGBA", im.size, (*rgb, 255))
    solid.putalpha(a)
    return solid


def rounded_badge(
    size: int,
    radius: int,
    bg: tuple[int, int, int, int],
    border: tuple[int, int, int, int] | None = None,
    border_width: int = 0,
) -> Image.Image:
    """Render an anti-aliased rounded-square badge using 4x supersampling."""
    scale = 4
    s = size * scale
    canvas = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (0, 0, s - 1, s - 1),
        radius=radius * scale,
        fill=bg,
        outline=border,
        width=border_width * scale if border else 0,
    )
    return canvas.resize((size, size), Image.LANCZOS)


dark_ink = (13, 17, 23)
light_ink = (240, 246, 252)
accent_ink = (255, 122, 89)
badge_bg = (13, 17, 23, 255)
badge_border = (48, 54, 61, 255)

# Split mark and wordmark by connected shapes: the mark is the shape touching the left edge.
a = logo.getchannel("A")
w, h = logo.size
k = 4
small = a.resize((w // k, h // k))
sw, sh = small.size
px = small.load()
if px is None:
    raise RuntimeError("Could not read alpha pixels from source image.")
start = next((x, y) for x in range(sw) for y in range(sh) if int(px[x, y]) > 60)
seen = {start}
stack = [start]
while stack:
    x, y = stack.pop()
    for nx, ny in (
        (x + 1, y),
        (x - 1, y),
        (x, y + 1),
        (x, y - 1),
        (x + 1, y + 1),
        (x - 1, y - 1),
        (x + 1, y - 1),
        (x - 1, y + 1),
    ):
        if 0 <= nx < sw and 0 <= ny < sh and (nx, ny) not in seen and int(px[nx, ny]) > 60:
            seen.add((nx, ny))
            stack.append((nx, ny))

mask = Image.new("L", (sw, sh), 0)
mp = mask.load()
if mp is None:
    raise RuntimeError("Could not allocate mask pixels.")
for x, y in seen:
    mp[x, y] = 255
mask = mask.resize((w, h)).point(lambda v: 255 if v > 0 else 0)
mask = mask.filter(ImageFilter.MaxFilter(9))

ma = ImageChops.multiply(a, mask)
wa = ImageChops.multiply(a, ImageChops.invert(mask))

mark_layer = logo.copy()
mark_layer.putalpha(ma)
word_layer = logo.copy()
word_layer.putalpha(wa)

mark_bb = ma.point(lambda v: 255 if v > 128 else 0).getbbox()
word_bb = wa.point(lambda v: 255 if v > 128 else 0).getbbox()
if mark_bb is None or word_bb is None:
    raise RuntimeError("Failed to split mark and wordmark from source image.")

mark = mark_layer.crop(mark_bb)
word = word_layer.crop(word_bb)

# Horizontal lockups: coral mark + dark/light wordmark at exact original alignment.
for name, word_rgb in (("logo.png", dark_ink), ("logo-light.png", light_ink)):
    lockup = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    lockup.alpha_composite(recolor(mark_layer, accent_ink))
    lockup.alpha_composite(recolor(word_layer, word_rgb))
    lockup.save(out / name)

recolor(mark, accent_ink).save(out / "mark.png")


def square_badge(
    parts: list[tuple[Image.Image, tuple[int, int, int]]],
    size: int,
    pad: int,
    gap_ratio: float,
    radius: int,
) -> Image.Image:
    """Compose recolored parts on a rounded-square dark badge."""
    canvas = rounded_badge(size, radius, badge_bg, badge_border, border_width=max(1, size // 128))
    inner = size - 2 * pad
    recolored = [recolor(im, rgb) for im, rgb in parts]
    scale = min(
        inner / max(p.size[0] for p in recolored),
        inner / (sum(p.size[1] for p in recolored) * (1 + gap_ratio)),
    )
    resized = [p.resize((int(p.size[0] * scale), int(p.size[1] * scale)), Image.LANCZOS) for p in recolored]
    total_h = sum(p.size[1] for p in resized) + int(gap_ratio * inner) * (len(resized) - 1)
    y = (size - total_h) // 2
    for p in resized:
        canvas.alpha_composite(p, ((size - p.size[0]) // 2, y))
        y += p.size[1] + int(gap_ratio * inner)
    return canvas


square_badge([(mark, accent_ink), (word, light_ink)], 512, 54, 0.08, 96).save(out / "icon-512.png")

# Thicken the mark slightly before downscaling so the 32px favicon stays crisp.
thick_mark = mark.copy()
thick_mark.putalpha(mark.getchannel("A").filter(ImageFilter.MaxFilter(9)))
fav_256 = square_badge([(thick_mark, accent_ink)], 256, 28, 0.0, 52)
fav_256.save(out / "favicon-256.png")
fav_256.resize((32, 32), Image.LANCZOS).save(out / "favicon-32.png")

# Social preview 1280x640 from the approved 2:1 Split Terminal Card source.
social = Image.open(social_src).convert("RGB").resize((1280, 640), Image.LANCZOS)
social.save(out / "social-preview.png")

for p in sorted(out.iterdir()):
    if p.suffix == ".png":
        print(p.name, Image.open(p).size)
