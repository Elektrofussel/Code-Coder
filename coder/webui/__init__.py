"""Code-Coder WebUI package."""

from ..release import APP_VERSION

__version__ = APP_VERSION

from .server import create_app

__all__ = ["create_app", "__version__"]
