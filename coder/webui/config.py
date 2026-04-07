"""Configuration for the Code-Coder WebUI server."""

import os
from pathlib import Path

# Server configuration
DEFAULT_HOST = os.getenv("CODER_WEBUI_HOST", "0.0.0.0")
DEFAULT_PORT = int(os.getenv("CODER_WEBUI_PORT", "8080"))
DEBUG = os.getenv("CODER_WEBUI_DEBUG", "false").lower() in ("true", "1", "yes")

# Paths
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
ROUTES_DIR = BASE_DIR / "routes"

# Security
SECRET_KEY = os.getenv("CODER_WEBUI_SECRET_KEY", "dev-secret-key-change-in-production")

# CORS
CORS_ORIGINS = os.getenv("CODER_WEBUI_CORS_ORIGINS", "*").split(",")

# Logging
LOG_LEVEL = os.getenv("CODER_WEBUI_LOG_LEVEL", "INFO")
ACCESS_LOG = os.getenv("CODER_WEBUI_ACCESS_LOG", "true").lower() in ("true", "1", "yes")

# SSE Configuration
SSE_KEEPALIVE_INTERVAL = int(os.getenv("CODER_WEBUI_SSE_KEEPALIVE", "30"))

# API Authentication
API_KEY = os.environ.get("CODER_API_KEY", "")
# If empty, API is open (development mode)
# If set, all API endpoints require the key
