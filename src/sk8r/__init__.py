"""sk8r: a portable toolchain for running projects and carrying context between sessions."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    __version__: str


def __getattr__(name: str) -> str:
    """Load package metadata only for callers that need the version."""
    if name != "__version__":
        raise AttributeError(name)

    from importlib.metadata import PackageNotFoundError, version

    try:
        value = version("sk8r")
    except PackageNotFoundError:  # running from a source tree without installation
        value = "0+unknown"
    globals()[name] = value
    return value
