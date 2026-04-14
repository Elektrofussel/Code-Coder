"""Flask server for Code-Coder WebUI."""

import logging
import socket
import sys
import threading
import time
import traceback
from datetime import timedelta
from functools import wraps
from pathlib import Path
from typing import Any, Generator

from flask import Flask, Response, abort, current_app, jsonify, request, send_from_directory
from flask_cors import CORS

# Import config early for decorators that depend on it
from . import config

# ============================================================================
# GLOBAL STATE VARIABLES - READ CAREFULLY
# ============================================================================
#
# The following variables hold shared state across all requests.
# They are NOT suitable for multi-user deployments without additional
# synchronization mechanisms.
#
# _rate_limit_store: dict[str, list[float]]
#   - Purpose: Tracks request timestamps per IP for rate limiting
#   - Thread-Safety: Partial - GIL protects dict operations, but not atomic
#   - Memory: Auto-cleans old entries every 5 minutes via _cleanup_rate_limit_store()
#   - Limitation: In-memory only, lost on server restart; per-process only
#
# _rate_limit_last_cleanup: float
#   - Purpose: Timestamp of last cleanup operation
#   - Thread-Safety: No explicit locking (best-effort to reduce cleanup frequency)
#   - Memory: Single float value, negligible
#
# _rate_limit_cleanup_interval: int = 300
#   - Purpose: Seconds between cleanup operations (constant)
#
# _upload_rate_limit_store: dict[str, list[float]]
#   - Purpose: Tracks upload timestamps per IP (separate from general rate limiting)
#   - Thread-Safety: Same as _rate_limit_store
#   - Memory: Auto-cleans old entries every 5 minutes
#   - Limitation: In-memory only, lost on server restart
#
# _upload_rate_limit_last_cleanup: float
#   - Purpose: Timestamp of last upload rate limit cleanup
#   - Thread-Safety: Same as _rate_limit_last_cleanup
#
# _cache: dict[str, Any]
#   - Purpose: Caches API responses for performance
#   - Thread-Safety: Basic dict operations (GIL protected)
#   - Memory: TTL-based cleanup via _cache_ttl; manual clear via clear_cache()
#   - Limitation: In-memory only, not shared across processes
#
# _cache_ttl: dict[str, float]
#   - Purpose: Expiration timestamps for cached entries
#   - Thread-Safety: Paired with _cache, no explicit locking
#   - Memory: Cleaned when cache entry is accessed and expired
#
# WARNING: For production multi-user deployments, consider using:
#   - Redis for distributed rate limiting
#   - Database for persistent storage
#   - External cache (memcached/redis) for caching
#   - Dedicated rate limiting service (e.g., nginx limit_req)
# ============================================================================

_rate_limit_store = {}
_rate_limit_last_cleanup = 0
_rate_limit_cleanup_interval = 300  # Cleanup every 5 minutes

# Upload-specific rate limiting (separate store)
_upload_rate_limit_store = {}
_upload_rate_limit_last_cleanup = 0

# Simple in-memory cache
_cache = {}
_cache_ttl = {}
_server_lock = threading.RLock()


class APIVersionPrefixMiddleware:
    """Rewrite /api/v1/* requests to /api/* before Flask routing."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path == "/api/v1":
            environ["HTTP_X_ORIGINAL_PATH_INFO"] = path
            environ["PATH_INFO"] = "/api"
        elif path.startswith("/api/v1/"):
            environ["HTTP_X_ORIGINAL_PATH_INFO"] = path
            environ["PATH_INFO"] = "/api" + path[len("/api/v1"):]
        return self.app(environ, start_response)


def _is_public_api_path(path: str) -> bool:
    """Return True for API routes that must stay publicly accessible."""
    public_suffixes = {"/health", "/version", "/changelog"}
    return any(
        path == f"/api{suffix}" or path == f"/api/v1{suffix}"
        for suffix in public_suffixes
    )


def cached(timeout=60):
    """Decorator to cache function results.
    
    Args:
        timeout: Cache duration in seconds (default: 60)
        
    Returns:
        Decorator function that caches results based on function name,
        endpoint path, and query parameters.
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not config.ENABLE_IN_MEMORY_CACHE:
                return f(*args, **kwargs)

            # Build cache key from endpoint path and query parameters
            cache_key = f"{request.path}:{str(request.args.to_dict())}"
            now = time.time()
            
            with _server_lock:
                # Check if cached result is still valid
                if cache_key in _cache and _cache_ttl.get(cache_key, 0) > now:
                    return _cache[cache_key]
            
            # Execute outside the lock to avoid serializing uncached requests
            result = f(*args, **kwargs)
            
            with _server_lock:
                _cache[cache_key] = result
                _cache_ttl[cache_key] = now + timeout
                return result
        return decorated_function
    return decorator


def clear_cache():
    """Clear all cached results."""
    _cache.clear()
    _cache_ttl.clear()


def _cleanup_rate_limit_store(now: float, window: float) -> None:
    """Clean up old entries from all IPs to prevent memory leaks."""
    global _rate_limit_last_cleanup
    with _server_lock:
        if now - _rate_limit_last_cleanup < _rate_limit_cleanup_interval:
            return
        
        _rate_limit_last_cleanup = now
        expired_keys = []
        for key, timestamps in _rate_limit_store.items():
            valid_timestamps = [t for t in timestamps if now - t < window]
            if valid_timestamps:
                _rate_limit_store[key] = valid_timestamps
            else:
                expired_keys.append(key)
        
        # Remove empty entries
        for key in expired_keys:
            del _rate_limit_store[key]


def _cleanup_upload_rate_limit_store(now: float, window: float) -> None:
    """Clean up old entries from upload rate limit store to prevent memory leaks."""
    global _upload_rate_limit_last_cleanup
    with _server_lock:
        if now - _upload_rate_limit_last_cleanup < _rate_limit_cleanup_interval:
            return
        
        _upload_rate_limit_last_cleanup = now
        expired_keys = []
        for key, timestamps in _upload_rate_limit_store.items():
            valid_timestamps = [t for t in timestamps if now - t < window]
            if valid_timestamps:
                _upload_rate_limit_store[key] = valid_timestamps
            else:
                expired_keys.append(key)
        
        # Remove empty entries
        for key in expired_keys:
            del _upload_rate_limit_store[key]


def rate_limit(max_requests=100, window=60):
    """Rate limiting decorator with memory leak protection."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not config.ENABLE_IN_MEMORY_RATE_LIMIT:
                return f(*args, **kwargs)

            key = request.remote_addr
            now = time.time()
            
            with _server_lock:
                # Global cleanup of old entries (prevents memory leak)
                _cleanup_rate_limit_store(now, window)
                
                # Clean old entries for current IP
                if key in _rate_limit_store:
                    _rate_limit_store[key] = [t for t in _rate_limit_store[key] if now - t < window]
                else:
                    _rate_limit_store[key] = []
                
                # Check limit
                if len(_rate_limit_store[key]) >= max_requests:
                    return jsonify({
                        "success": False,
                        "error": "Rate limit exceeded. Try again later."
                    }), 429
                
                _rate_limit_store[key].append(now)
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def upload_rate_limit(max_uploads=10, window=60):
    """Rate limiting specifically for file uploads.
    
    Args:
        max_uploads: Maximum number of uploads allowed per window (default: 10)
        window: Time window in seconds (default: 60)
    
    Returns:
        429 Too Many Requests if limit exceeded
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not config.ENABLE_IN_MEMORY_RATE_LIMIT:
                return f(*args, **kwargs)

            key = request.remote_addr
            now = time.time()
            
            with _server_lock:
                # Global cleanup of old entries (prevents memory leak)
                _cleanup_upload_rate_limit_store(now, window)
                
                # Clean old entries for current IP
                if key in _upload_rate_limit_store:
                    _upload_rate_limit_store[key] = [t for t in _upload_rate_limit_store[key] if now - t < window]
                else:
                    _upload_rate_limit_store[key] = []
                
                # Check limit
                if len(_upload_rate_limit_store[key]) >= max_uploads:
                    return jsonify({
                        "success": False,
                        "error": "Upload rate limit exceeded. Maximum 10 uploads per minute allowed."
                    }), 429
                
                _upload_rate_limit_store[key].append(now)
            return f(*args, **kwargs)
        return decorated_function
    return decorator

# Import version from package
from . import __version__

# PID file for webui process management (from config)
WEBUI_PID_FILE = config.PID_FILE
API_VERSION = "1.0.0"


def create_app() -> Flask:
    """Create and configure the Flask application."""
    app = Flask(
        __name__,
        static_folder=str(config.STATIC_DIR),
        static_url_path="",
    )
    app.secret_key = config.SECRET_KEY
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_SIZE
    app.wsgi_app = APIVersionPrefixMiddleware(app.wsgi_app)

    # Initialize database if enabled
    if config.USE_DATABASE:
        from .database import init_database, migrate_from_json
        try:
            init_database()
        except Exception as e:
            app.logger.warning(f"Database initialization failed: {e}. Running without database.")
        else:
            try:
                migrate_from_json()  # One-time migration from JSON
            except Exception as e:
                app.logger.warning(f"Database migration failed: {e}. Continuing with initialized database.")

    # Request timeout configuration (session lifetime acts as request timeout reference)
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(seconds=config.REQUEST_TIMEOUT)

    # Enable CORS
    CORS(app, origins=config.CORS_ORIGINS)

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL.upper(), logging.INFO),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    app.logger.setLevel(getattr(logging, config.LOG_LEVEL.upper(), logging.INFO))
    webui_workers = int(getattr(config, "WEBUI_WORKERS", 1))
    enable_in_memory_cache = bool(getattr(config, "ENABLE_IN_MEMORY_CACHE", True))
    enable_in_memory_rate_limit = bool(getattr(config, "ENABLE_IN_MEMORY_RATE_LIMIT", True))

    if webui_workers > 1 and enable_in_memory_cache:
        app.logger.warning(
            "In-memory response cache is enabled with %s workers. Cache entries are "
            "only process-local and may be inconsistent across workers.",
            webui_workers,
        )
    elif webui_workers > 1:
        app.logger.info(
            "In-memory response cache disabled because %s workers are configured.",
            webui_workers,
        )
    if webui_workers > 1 and enable_in_memory_rate_limit:
        app.logger.warning(
            "In-memory rate limiting is enabled with %s workers. Limits remain "
            "process-local and may be inconsistent across workers.",
            webui_workers,
        )
    elif webui_workers > 1:
        app.logger.info(
            "In-memory rate limiting disabled because %s workers are configured.",
            webui_workers,
        )

    # API Key authentication middleware
    @app.before_request
    def check_api_key() -> Any:
        """Check API key for all /api/* routes."""
        if not request.path.startswith('/api/'):
            return None  # Skip non-API routes
        
        if not config.API_KEY:
            return None  # Skip if no key configured (open mode)
        
        # Public endpoints (no API key required)
        if _is_public_api_path(request.path):
            return None
        
        provided_key = request.headers.get('X-API-Key') or request.args.get('api_key')
        
        if not provided_key:
            return jsonify({
                "success": False,
                "error": "API key required. Provide via X-API-Key header or api_key query parameter."
            }), 401
        
        if provided_key != config.API_KEY:
            app.logger.warning(f"Invalid API key from {request.remote_addr} for {request.path}")
            return jsonify({
                "success": False,
                "error": "Invalid API key"
            }), 403
        
        return None

    # Request logging middleware
    if config.ACCESS_LOG:
        @app.before_request
        def log_request() -> None:
            app.logger.info(f"{request.method} {request.path} - {request.remote_addr}")

        @app.after_request
        def log_response(response: Any) -> Any:
            app.logger.info(f"{request.method} {request.path} - {response.status_code}")
            return response

    # Health check endpoint
    @app.route("/api/health")
    def health_check() -> Any:
        """Health check endpoint with detailed status."""
        checks = {
            "filesystem": "ok",
            "projects": "ok",
            "agents": "ok"
        }
        
        # Check filesystem
        try:
            config.STATIC_DIR.exists()
        except Exception as e:
            current_app.logger.warning("Health check filesystem error: %s", e)
            checks["filesystem"] = "error"
        
        # Check projects
        try:
            from .services.project_registry import get_registry
            registry = get_registry()
            checks["projects"] = f"{len(registry.list_projects())} projects"
        except Exception as e:
            current_app.logger.warning("Health check projects error: %s", e)
            checks["projects"] = f"error: {str(e)}"
        
        all_ok = all(v == "ok" or not v.startswith("error") for v in checks.values())
        
        return jsonify({
            "success": True,
            "status": "ok" if all_ok else "degraded",
            "version": __version__,
            "timestamp": time.time(),
            "checks": checks
        })

    # API version endpoint
    @app.route("/api/version")
    def get_api_version() -> Any:
        """Get current API version and deprecation info.
        
        Returns:
        {
            "api_version": "1.0.0",
            "app_version": "2.7.0-alpha",
            "deprecated": false,
            "sunset_date": null,
            "latest_api_version": "1.0.0",
            "latest_app_version": "2.7.0-alpha",
            "changelog_url": "/api/changelog"
        }
        """
        return jsonify({
            "success": True,
            "data": {
                "api_version": API_VERSION,
                "app_version": __version__,
                "deprecated": False,
                "sunset_date": None,
                "latest_api_version": API_VERSION,
                "latest_app_version": __version__,
                "endpoints": {
                    "v1": "/api/v1",
                    "current": "/api"
                },
                "changelog_url": "/api/changelog"
            }
        })

    # API changelog endpoint
    @app.route("/api/changelog")
    def get_api_changelog() -> Any:
        """Get API changelog."""
        return jsonify({
            "success": True,
            "data": [
                {
                    "api_version": API_VERSION,
                    "app_version": __version__,
                    "date": "2026-04-07",
                    "changes": [
                        "Initial API release",
                        "Projects, agents, git, workspace endpoints",
                        "API versioning support with /api/v1/ prefix",
                        "Separate API and application version reporting"
                    ],
                    "breaking": False
                }
            ]
        })

    # Register audit logging middleware
    from .routes.middleware import register_audit_middleware
    register_audit_middleware(app)

    # Register blueprints from routes directory FIRST (before catch-all)
    _register_blueprints(app)

    # Explicit static file routes (Flask's default static handler can be flaky with catch-all)
    @app.route("/static/<path:filepath>")
    def serve_static_files(filepath: str) -> Any:
        """Serve static files (JS, CSS, images)."""
        # Security: Prevent directory traversal
        # Note: We don't check for filepath.startswith('/') because URLs are 
        # normalized before reaching Flask (e.g., by WSGI server or reverse proxy)
        if '..' in filepath:
            app.logger.warning(f"Directory traversal attempt blocked: {filepath} from {request.remote_addr}")
            abort(403)
        
        try:
            static_dir = Path(config.STATIC_DIR).resolve()
            requested_file = (static_dir / filepath).resolve()
            
            # Critical: Verify resolved path is still within static directory
            try:
                requested_file.relative_to(static_dir)
            except ValueError:
                app.logger.warning(f"Path escape attempt blocked: {filepath} -> {requested_file}")
                abort(403)
            
            # Check if file exists and is a file
            if not requested_file.exists():
                app.logger.debug(f"Static file not found: {filepath}")
                abort(404)
            
            if not requested_file.is_file():
                abort(404)
                
            return send_from_directory(config.STATIC_DIR, filepath)
            
        except (OSError, ValueError) as e:
            app.logger.error(f"Error serving static file {filepath}: {e}")
            abort(404)
    
    # Serve index.html at root
    @app.route("/")
    def serve_index() -> Any:
        """Serve index.html for root path."""
        index_file = config.STATIC_DIR / "index.html"
        if index_file.exists():
            return send_from_directory(config.STATIC_DIR, "index.html")
        return jsonify({
            "status": "ok",
            "message": "Code-Coder WebUI Server",
            "version": __version__,
        })
    
    # Catch-all for SPA routes (everything else serves index.html)
    @app.route("/<path:path>")
    def serve_spa(path: str) -> Any:
        """Serve index.html for all non-API routes (SPA routing)."""
        # Don't catch API or static routes
        if path.startswith("api/") or path.startswith("static/"):
            return jsonify({"success": False, "error": "Not found"}), 404
        index_file = config.STATIC_DIR / "index.html"
        if index_file.exists():
            return send_from_directory(config.STATIC_DIR, "index.html")
        return jsonify({"success": False, "error": "Not found"}), 404

    # Error handlers
    @app.errorhandler(404)
    def not_found(error: Any) -> Any:
        """Handle 404 errors."""
        if request.path.startswith("/api/"):
            return jsonify({
                "success": False,
                "error": "Not found",
                "path": request.path,
            }), 404
        # For non-API routes, try to serve index.html (SPA)
        index_file = config.STATIC_DIR / "index.html"
        if index_file.exists():
            return send_from_directory(config.STATIC_DIR, "index.html")
        return jsonify({"success": False, "error": "Not found"}), 404

    @app.errorhandler(500)
    def internal_error(error: Any) -> Any:
        """Handle 500 errors."""
        app.logger.error(f"Internal error: {error}")
        if request.path.startswith("/api/"):
            return jsonify({
                "success": False,
                "error": "Internal server error",
            }), 500
        return jsonify({"success": False, "error": "Internal server error"}), 500

    @app.errorhandler(400)
    def bad_request(error: Any) -> Any:
        """Handle 400 errors."""
        if request.path.startswith("/api/"):
            # Check if it's a JSON parsing error
            error_msg = str(error.description) if hasattr(error, 'description') else str(error)
            if "not understand" in error_msg.lower() or "json" in error_msg.lower():
                return jsonify({
                    "success": False,
                    "error": "Invalid JSON payload",
                    "message": error_msg
                }), 400
            return jsonify({
                "success": False,
                "error": "Bad request",
                "message": error_msg
            }), 400
        return jsonify({"success": False, "error": "Bad request"}), 400

    @app.errorhandler(405)
    def method_not_allowed(error: Any) -> Any:
        """Handle 405 errors."""
        if request.path.startswith("/api/"):
            return jsonify({
                "success": False,
                "error": "Method not allowed",
                "method": request.method,
                "path": request.path
            }), 405
        return jsonify({"success": False, "error": "Method not allowed"}), 405

    # Add API version header to all API responses
    @app.after_request
    def add_version_header(response):
        """Add API version header to all responses."""
        original_path = request.environ.get("HTTP_X_ORIGINAL_PATH_INFO", request.path)
        if original_path.startswith('/api/'):
            response.headers['X-API-Version'] = '1.0'
            if original_path.startswith("/api/v1"):
                response.headers["X-API-Version-Path"] = "v1"
        return response

    # Add cache headers for static files
    @app.after_request
    def add_cache_headers(response):
        """Add cache headers for static files."""
        if request.path.startswith('/static/'):
            response.headers['Cache-Control'] = 'public, max-age=3600'
        return response

    return app


def _register_blueprints(app: Flask) -> None:
    """Dynamically register blueprints from the routes directory."""
    if not config.ROUTES_DIR.exists():
        return

    for route_file in sorted(config.ROUTES_DIR.glob("*.py")):
        if route_file.name.startswith("_"):
            continue
        try:
            module_name = f"coder.webui.routes.{route_file.stem}"
            module = __import__(module_name, fromlist=["bp"])
            if hasattr(module, "bp"):
                app.register_blueprint(module.bp)
                app.logger.info(f"Registered blueprint: {route_file.stem}")
        except Exception as e:
            app.logger.warning(f"Failed to register blueprint {route_file.stem}: {e}")
            app.logger.debug(traceback.format_exc())


def sse_stream(generator: Generator[str, None, None]) -> Response:
    """
    Helper function to create an SSE (Server-Sent Events) response.
    
    Args:
        generator: A generator that yields event data strings
        
    Returns:
        Flask Response with text/event-stream mimetype
        
    Example:
        def my_events():
            yield json.dumps({"type": "message", "data": "Hello"})
            yield json.dumps({"type": "done"})
        
        @app.route('/api/events')
        def events():
            return sse_stream(my_events())
    """
    def event_stream() -> Generator[str, None, None]:
        for data in generator:
            yield f"data: {data}\n\n"
        # Final done event
        yield "data: [DONE]\n\n"

    # Add CORS headers for SSE (required for cross-origin requests)
    cors_headers = {}
    if request.headers.get('Origin'):
        cors_headers['Access-Control-Allow-Origin'] = request.headers['Origin']
        cors_headers['Access-Control-Allow-Credentials'] = 'true'
    
    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            **cors_headers,
        },
    )


def main(host: str = None, port: int = None) -> None:
    """Main entry point for the server.
    
    WARNING: This uses Flask's development server which is NOT suitable
    for production. For production use, run with Gunicorn:
    
        gunicorn -k gthread --threads 8 -w 1 -b 0.0.0.0:8080 --timeout 900 "coder.webui.server:create_app()"
    
    Or use the provided systemd service with a production WSGI server.
    """
    import os
    import signal
    
    app = create_app()
    logger = logging.getLogger(__name__)
    
    # Write PID file
    WEBUI_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    WEBUI_PID_FILE.write_text(str(os.getpid()))
    
    # Clean up PID file on exit
    def cleanup(signum=None, frame=None):
        WEBUI_PID_FILE.unlink(missing_ok=True)
        if signum:
            sys.exit(0)
    
    signal.signal(signal.SIGTERM, cleanup)
    signal.signal(signal.SIGINT, cleanup)
    
    # Production warning
    if config.DEBUG:
        logger.warning("=" * 70)
        logger.warning("DEVELOPMENT MODE - NOT FOR PRODUCTION")
        logger.warning("=" * 70)
        logger.warning("Using Flask development server.")
        logger.warning("For production, use Gunicorn or another WSGI server.")
        logger.warning("")
        logger.warning("Example:")
        logger.warning('  gunicorn -k gthread --threads 8 -w 1 -b 0.0.0.0:8080 --timeout 900 \\\\')
        logger.warning('      "coder.webui.server:create_app()"')
        logger.warning("=" * 70)
    
    # Set global socket timeout as a basic safeguard
    socket.setdefaulttimeout(config.REQUEST_TIMEOUT)
    
    try:
        app.run(
            host=host or config.DEFAULT_HOST,
            port=port or config.DEFAULT_PORT,
            debug=config.DEBUG,
            use_reloader=False,  # Disable reloader to prevent double PID write
        )
    finally:
        cleanup()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Code-Coder WebUI Server")
    parser.add_argument("--host", default=None, help="Bind host")
    parser.add_argument("--port", type=int, default=None, help="Bind port")
    args = parser.parse_args()
    main(host=args.host, port=args.port)
