"""Database management routes for Code-Coder WebUI."""

from pathlib import Path

from flask import Blueprint, jsonify

from .. import config
from ..database import migrate_from_json, get_database_status

bp = Blueprint("database", __name__, url_prefix="/api/database")
USE_DATABASE = getattr(config, "USE_DATABASE", True)
DATABASE_URL = getattr(config, "DATABASE_URL", f"sqlite:///{Path.home() / '.coder' / 'webui' / 'coder.db'}")


@bp.route("/status", methods=["GET"])
def get_db_status():
    """Get database status and migration info."""
    if not USE_DATABASE:
        return jsonify({
            "success": False,
            "error": "Database is disabled",
            "data": {
                "enabled": False,
                "type": "none"
            }
        }), 503
    
    status = get_database_status()
    
    return jsonify({
        "success": True,
        "data": {
            "enabled": True,
            "type": status.get("type", "unknown"),
            "connected": status.get("connected", False),
            "migrated": status.get("migrated", False),
            "counts": status.get("counts", {}),
            "tables": ["projects", "chat_sessions", "chat_messages", "audit_logs", "settings"]
        }
    })


@bp.route("/migrate", methods=["POST"])
def trigger_migration():
    """Manually trigger JSON to DB migration."""
    if not USE_DATABASE:
        return jsonify({
            "success": False,
            "error": "Database is disabled"
        }), 503
    
    try:
        migrate_from_json()
        status = get_database_status()
        return jsonify({
            "success": True,
            "message": "Migration completed",
            "data": {
                "migrated": status.get("migrated", False),
                "counts": status.get("counts", {})
            }
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route("/config", methods=["GET"])
def get_db_config():
    """Get database configuration (safe values only)."""
    # Mask sensitive parts of the URL
    from urllib.parse import urlparse, urlunparse
    parsed = urlparse(DATABASE_URL)
    if parsed.password is not None:
        display_url = urlunparse(parsed._replace(netloc=f"{parsed.username}:***@{parsed.hostname}" + (f":{parsed.port}" if parsed.port else "")))
    else:
        display_url = DATABASE_URL
    
    return jsonify({
        "success": True,
        "data": {
            "enabled": USE_DATABASE,
            "type": "sqlite" if "sqlite" in DATABASE_URL else "postgresql",
            "url": display_url
        }
    })
