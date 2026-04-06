"""Flask server for Code-Coder WebUI."""

import logging
import sys
import time
from pathlib import Path
from typing import Any, Generator

from flask import Flask, Response, jsonify, request, send_from_directory
from flask_cors import CORS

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
        """Health check endpoint."""
        return jsonify({
            "status": "ok",
            "version": __version__,
            "timestamp": time.time(),
        })

    # Register blueprints from routes directory FIRST (before catch-all)
    _register_blueprints(app)

    # Explicit static file routes (Flask's default static handler can be flaky with catch-all)
    @app.route("/static/<path:filepath>")
    def serve_static_files(filepath: str) -> Any:
        """Serve static files (JS, CSS, images)."""
        return send_from_directory(config.STATIC_DIR, filepath)
    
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
        return jsonify({
            "error": "Internal server error",
        }), 500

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
    main()
