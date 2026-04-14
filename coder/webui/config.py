"""Configuration for the Code-Coder WebUI server."""

import os
import secrets
from pathlib import Path

# Server configuration
DEFAULT_HOST = os.getenv("CODER_WEBUI_HOST", "0.0.0.0")
DEFAULT_PORT = int(os.getenv("CODER_WEBUI_PORT", "8080"))
DEBUG = os.getenv("CODER_WEBUI_DEBUG", "false").lower() in ("true", "1", "yes")

# Paths
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
ROUTES_DIR = BASE_DIR / "routes"

# Configurable data directory (default: ~/.coder/webui)
DATA_DIR = Path(os.getenv("CODER_WEBUI_DATA_DIR", Path.home() / ".coder" / "webui"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

# PID file location (default: ~/.coder/webui.pid)
PID_FILE = Path(os.getenv("CODER_WEBUI_PID_FILE", Path.home() / ".coder" / "webui.pid"))

# Project storage paths
PROJECTS_FILE = DATA_DIR / "projects.json"
CHAT_HISTORY_DIR = DATA_DIR / "chat_history"

# Security - generate random key if not set (prevents hardcoded default)
_env_secret = os.getenv("CODER_WEBUI_SECRET_KEY")
if _env_secret:
    SECRET_KEY = _env_secret
else:
    # Generate a random secret key and store it in a file for persistence
    _secret_file = DATA_DIR / "webui_secret.key"
    if _secret_file.exists():
        SECRET_KEY = _secret_file.read_text().strip()
    else:
        SECRET_KEY = secrets.token_hex(32)
        _secret_file.parent.mkdir(parents=True, exist_ok=True)
        _secret_file.write_text(SECRET_KEY)

# CORS
_cors_raw = os.getenv("CODER_WEBUI_CORS_ORIGINS", "")
CORS_ORIGINS = [o.strip() for o in _cors_raw.split(",") if o.strip()]

# Logging
LOG_LEVEL = os.getenv("CODER_WEBUI_LOG_LEVEL", "INFO")
ACCESS_LOG = os.getenv("CODER_WEBUI_ACCESS_LOG", "true").lower() in ("true", "1", "yes")

# SSE Configuration
SSE_KEEPALIVE_INTERVAL = int(os.getenv("CODER_WEBUI_SSE_KEEPALIVE", "30"))

# Request timeout in seconds (default: 30)
# Note: Flask's development server does not support request timeouts.
# For production, use Gunicorn with --timeout option.
REQUEST_TIMEOUT = int(os.getenv("CODER_REQUEST_TIMEOUT", "30"))

# Worker/process configuration. This is primarily used to detect whether
# in-memory caches are safe to use consistently.
WEBUI_WORKERS = int(os.getenv("CODER_WEBUI_WORKERS", "1"))

# API Authentication
API_KEY = os.environ.get("CODER_API_KEY", "")
# If empty, API is open (development mode)
# If set, all API endpoints require the key

# File Upload Configuration
MAX_UPLOAD_SIZE = int(os.getenv("CODER_MAX_UPLOAD_SIZE", "104857600"))  # 100MB in bytes

# Database configuration
DATABASE_URL = os.getenv("CODER_DATABASE_URL", f"sqlite:///{DATA_DIR / 'coder.db'}")
USE_DATABASE = os.getenv("CODER_USE_DATABASE", "true").lower() in ("true", "1", "yes")

# In-memory response caching is only process-local. It is disabled automatically
# when multiple workers are configured unless explicitly forced on.
_cache_default = "false" if WEBUI_WORKERS > 1 else "true"
ENABLE_IN_MEMORY_CACHE = (
    os.getenv("CODER_WEBUI_ENABLE_IN_MEMORY_CACHE", _cache_default).lower() in ("true", "1", "yes")
)

# In-memory rate limiting is also process-local. Disable it automatically when
# multiple workers are configured unless explicitly forced on.
_rate_limit_default = "false" if WEBUI_WORKERS > 1 else "true"
ENABLE_IN_MEMORY_RATE_LIMIT = (
    os.getenv("CODER_WEBUI_ENABLE_IN_MEMORY_RATE_LIMIT", _rate_limit_default).lower() in ("true", "1", "yes")
)
