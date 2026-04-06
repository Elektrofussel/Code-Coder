"""Code-Coder WebUI package."""

__version__ = "2.6.0"

from .server import create_app

__all__ = ["create_app", "__version__"]
