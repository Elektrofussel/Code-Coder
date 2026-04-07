"""Flask server for Code-Coder WebUI."""

import logging
import sys
import time
from functools import wraps
from pathlib import Path
from typing import Any, Generator

from flask import Flask, Response, abort, jsonify, request, send_from_directory
from flask_cors import CORS

# Simple in-memory rate limiting
_rate_limit_store = {}


def rate_limit(max_requests=100, window=60):
    """Rate limiting decorator."""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            key = request.remote_addr
            now = time.time()
            
            # Clean old entries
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

# Import version from package
from . import __version__
from . import config

# PID file for webui process management
WEBUI_PID_FILE = Path.home() / '.coder' / 'webui.pid'


def create_app() -> Flask:
    """Create and configure the Flask application."""
    app = Flask(
        __name__,
        static_folder=str(config.STATIC_DIR),
        static_url_path="",
    )
    app.secret_key = config.SECRET_KEY

    # Enable CORS
    CORS(app, origins=config.CORS_ORIGINS)

    # Configure logging
    logging.basicConfig(
        level=getattr(logging, config.LOG_LEVEL.upper(), logging.INFO),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )
    app.logger.setLevel(getattr(logging, config.LOG_LEVEL.upper(), logging.INFO))

    # API Key authentication middleware
    @app.before_request
    def check_api_key() -> Any:
        """Check API key for all /api/* routes."""
        if not request.path.startswith('/api/'):
            return None  # Skip non-API routes
        
        if not config.API_KEY:
            return None  # Skip if no key configured (open mode)
        
        # Health check is always public
        if request.path == '/api/health':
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
        except Exception:
            checks["filesystem"] = "error"
        
        # Check projects
        try:
            from .services.project_registry import get_registry
            registry = get_registry()
            checks["projects"] = f"{len(registry.list_projects())} projects"
        except Exception as e:
            checks["projects"] = f"error: {str(e)}"
        
        all_ok = all(v == "ok" or not v.startswith("error") for v in checks.values())
        
        return jsonify({
            "success": True,
            "status": "ok" if all_ok else "degraded",
            "version": __version__,
            "timestamp": time.time(),
            "checks": checks
        })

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
            return jsonify({"error": "Not found"}), 404
        index_file = config.STATIC_DIR / "index.html"
        if index_file.exists():
            return send_from_directory(config.STATIC_DIR, "index.html")
        return jsonify({"error": "Not found"}), 404

    # Error handlers
    @app.errorhandler(404)
    def not_found(error: Any) -> Any:
        """Handle 404 errors."""
        if request.path.startswith("/api/"):
            return jsonify({
                "error": "Not found",
                "path": request.path,
            }), 404
        # For non-API routes, try to serve index.html (SPA)
        index_file = config.STATIC_DIR / "index.html"
        if index_file.exists():
            return send_from_directory(config.STATIC_DIR, "index.html")
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(500)
    def internal_error(error: Any) -> Any:
        """Handle 500 errors."""
        app.logger.error(f"Internal error: {error}")
        if request.path.startswith("/api/"):
            return jsonify({
                "success": False,
                "error": "Internal server error",
            }), 500
        return jsonify({"error": "Internal server error"}), 500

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
        return jsonify({"error": "Bad request"}), 400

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
        return jsonify({"error": "Method not allowed"}), 405

    # Add API version header to all API responses
    @app.after_request
    def add_version_header(response):
        """Add API version header to all responses."""
        if request.path.startswith('/api/'):
            response.headers['X-API-Version'] = '1.0'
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

    for route_file in config.ROUTES_DIR.glob("*.py"):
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

    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


def main(host: str = None, port: int = None) -> None:
    """Main entry point for the server."""
    import os
    import signal
    
    app = create_app()
    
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
