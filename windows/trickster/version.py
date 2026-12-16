"""Build metadata. CI generates trickster._build for packaged releases."""

try:
    from ._build import BUILD_NUMBER
except ImportError:
    BUILD_NUMBER = 0

VERSION = "3.0"
