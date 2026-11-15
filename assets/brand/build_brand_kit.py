import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
logo = Image.open(src).convert("RGBA")
logo = logo.crop(logo.getchannel("A").getbbox())


def recolor(im, rgb):
    """Recolor opaque pixels while preserving alpha."""
    a = im.getchannel("A")
    solid = Image.new("RGBA", im.size, (*rgb, 255))
    solid.putalpha(a)
    return solid


dark_ink, light_ink = (13, 17, 23), (240, 246, 252)
recolor(logo, dark_ink).save(out / "logo.png")  # for light backgrounds
recolor(logo, light_ink).save(out / "logo-light.png")  # for dark backgrounds
# split mark and wordmark by connected shapes: the mark is the shape touching the left edge
a = logo.getchannel("A")
w, h = logo.size
k = 4
small = a.resize((w // k, h // k))
sw, sh = small.size
px = small.load()
start = next((x, y) for x in range(sw) for y in range(sh) if px[x, y] > 60)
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
        if 0 <= nx < sw and 0 <= ny < sh and (nx, ny) not in seen and px[nx, ny] > 60:
            seen.add((nx, ny))
            stack.append((nx, ny))
mask = Image.new("L", (sw, sh), 0)
mp = mask.load()
for x, y in seen:
    mp[x, y] = 255
mask = mask.resize((w, h)).point(lambda v: 255 if v > 0 else 0)
from PIL import ImageChops, ImageFilter

mask = mask.filter(ImageFilter.MaxFilter(9))
mark = logo.copy()
mark.putalpha(ImageChops.multiply(a, mask))
mark = mark.crop(mark.getchannel("A").getbbox())
wa = ImageChops.multiply(a, ImageChops.invert(mask))
word = logo.copy()
word.putalpha(wa)
bb = wa.point(lambda v: 255 if v > 128 else 0).getbbox()
word = word.crop(bb)
ma = ImageChops.multiply(a, mask)
mark = logo.copy()
mark.putalpha(ma)
mark = mark.crop(ma.point(lambda v: 255 if v > 128 else 0).getbbox())
recolor(mark, dark_ink).save(out / "mark.png")


def square(ims, size, pad, bg, ink, gap_ratio=0.12):
    """Compose the marks on a padded square canvas."""
    canvas = Image.new("RGBA", (size, size), bg)
    inner = size - 2 * pad
    parts = [recolor(i, ink) for i in ims]
    scale = min(inner / max(p.size[0] for p in parts), inner / (sum(p.size[1] for p in parts) * (1 + gap_ratio)))
    parts = [p.resize((int(p.size[0] * scale), int(p.size[1] * scale)), Image.LANCZOS) for p in parts]
    total = sum(p.size[1] for p in parts) + int(gap_ratio * inner) * (len(parts) - 1)
    y = (size - total) // 2
    for p in parts:
        canvas.alpha_composite(p, ((size - p.size[0]) // 2, y))
        y += p.size[1] + int(gap_ratio * inner)
    return canvas


square([mark, word], 512, 48, (13, 17, 23, 255), light_ink, 0.08).save(out / "icon-512.png")
square([mark], 256, 24, (0, 0, 0, 0), dark_ink, 0).save(out / "favicon-256.png")
square([mark], 256, 24, (0, 0, 0, 0), dark_ink, 0).resize((32, 32), Image.LANCZOS).save(out / "favicon-32.png")
# social preview 1280x640
W, H = 1280, 640
sp = Image.new("RGBA", (W, H), (13, 17, 23, 255))
lw = 880
lh = int(logo.size[1] * lw / logo.size[0])
sp.alpha_composite(recolor(logo, light_ink).resize((lw, lh), Image.LANCZOS), ((W - lw) // 2, 150))
d = ImageDraw.Draw(sp)
f1 = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 64)
f2 = ImageFont.truetype(r"C:\Windows\Fonts\segoeui.ttf", 34)
for text, f, y, col in (
    ("Keep your momentum.", f1, 150 + lh + 60, light_ink),
    ("Set a project up, install it, verify it starts \u2014 one approval.", f2, 150 + lh + 150, (139, 148, 158)),
):
    tw = d.textlength(text, font=f)
    d.text(((W - tw) / 2, y), text, font=f, fill=col)
sp.convert("RGB").save(out / "social-preview.png")
for p in sorted(out.iterdir()):
    print(p.name, Image.open(p).size)
