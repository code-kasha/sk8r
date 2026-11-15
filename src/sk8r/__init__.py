"""sk8r: a portable toolchain for running projects and carrying context between sessions."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("sk8r")
except PackageNotFoundError:  # running from a source tree without installation
    __version__ = "0+unknown"
