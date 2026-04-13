"""Audit logging middleware for tracking all API actions."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

from flask import Blueprint, g, jsonify, request

from .. import config

# Audit log file
DATA_DIR = getattr(config, "DATA_DIR", Path.home() / ".coder" / "webui")
AUDIT_LOG_FILE = DATA_DIR / "audit.log"
AUDIT_BUFFER: list[dict] = []
BUFFER_SIZE = 100
_buffer_lock = Lock()

bp = Blueprint("middleware", __name__, url_prefix="/api")
logger = logging.getLogger(__name__)


def _should_audit_log(endpoint: str | None, method: str, path: str) -> bool:
    """Determine if this request should be audited."""
    if not endpoint:
        return False
    # Log all state-changing operations
    if method in ["POST", "PUT", "DELETE", "PATCH"]:
        return True
    # Log sensitive reads
    sensitive_reads = ["/api/projects", "/api/agents", "/api/workspace"]
    return any(path.startswith(p) for p in sensitive_reads)


def _get_client_ip() -> str:
    """Get client IP address."""
    if request.headers.get("X-Forwarded-For"):
        return request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
    return request.remote_addr or "unknown"


def _mask_sensitive_data(data: dict | Any) -> dict | Any:
    """Remove sensitive fields from logged data."""
    if not isinstance(data, dict):
        return data
    masked = {}
    sensitive_keys = ["password", "token", "secret", "key", "api_key", "auth"]
    for k, v in data.items():
        if any(s in k.lower() for s in sensitive_keys):
            masked[k] = "***"
        elif isinstance(v, dict):
            masked[k] = _mask_sensitive_data(v)
        else:
            masked[k] = v
    return masked


def log_audit_event(action: str, details: dict | None = None, user: str | None = None) -> None:
    """Log an audit event.
    
    Args:
        action: Action performed (e.g., "project.create", "agent.run")
        details: Additional details (will be masked for sensitive data)
        user: User identifier (if available)
    """
    global AUDIT_BUFFER
    
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "action": action,
        "user": user or _get_client_ip(),
        "ip": _get_client_ip(),
        "details": _mask_sensitive_data(details or {})
    }
    
    with _buffer_lock:
        AUDIT_BUFFER.append(entry)
        
        # Flush to disk if buffer full
        if len(AUDIT_BUFFER) >= BUFFER_SIZE:
            _flush_audit_buffer()


def _flush_audit_buffer() -> None:
    """Write buffered audit entries to disk."""
    
    with _buffer_lock:
        if not AUDIT_BUFFER:
            return
        
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            with open(AUDIT_LOG_FILE, "a") as f:
                for entry in AUDIT_BUFFER:
                    f.write(json.dumps(entry) + "\n")
            AUDIT_BUFFER.clear()
        except Exception as e:
            print(f"[Audit] Failed to write log: {e}")


def register_audit_middleware(app) -> None:
    """Register audit logging middleware with Flask app."""
    
    @app.before_request
    def audit_before_request() -> None:
        g.audit_start_time = time.time()
        g.audit_action = f"{request.method.lower()}.{request.endpoint}"
    
    @app.after_request
    def audit_after_request(response):
        if not _should_audit_log(request.endpoint, request.method, request.path):
            return response
        
        duration_ms = int((time.time() - getattr(g, "audit_start_time", time.time())) * 1000)
        
        # Try to get request data
        details: dict[str, Any] = {"status_code": response.status_code, "duration_ms": duration_ms}
        try:
            if request.is_json:
                details["request"] = _mask_sensitive_data(request.get_json())
        except Exception as exc:
            logger.debug("Audit request body read failed: %s", exc)
        
        log_audit_event(
            action=getattr(g, "audit_action", "unknown"),
            details=details
        )
        
        return response
    
    @app.teardown_appcontext
    def audit_teardown(exception) -> None:
        _flush_audit_buffer()


@bp.route("/audit-logs", methods=["GET"])
def get_audit_logs() -> Any:
    """Get audit logs with pagination.
    
    Query params:
    - page: Page number (default 1)
    - per_page: Entries per page (default 50, max 1000)
    - action: Filter by action (optional)
    - user: Filter by user (optional)
    - from: Start timestamp ISO (optional)
    - to: End timestamp ISO (optional)
    
    Returns:
        JSON response with paginated audit logs
    """
    try:
        # Parse query parameters
        page = request.args.get("page", 1, type=int)
        per_page = request.args.get("per_page", 50, type=int)
        action_filter = request.args.get("action")
        user_filter = request.args.get("user")
        from_time = request.args.get("from")
        to_time = request.args.get("to")
        
        # Validate pagination
        if page < 1:
            page = 1
        if per_page < 1:
            per_page = 50
        if per_page > 1000:
            per_page = 1000
        
        # Flush any pending buffer first
        _flush_audit_buffer()
        
        # Read audit log file
        entries = []
        if AUDIT_LOG_FILE.exists():
            try:
                with open(AUDIT_LOG_FILE, "r") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entry = json.loads(line)
                            
                            # Apply filters
                            if action_filter:
                                entry_action = entry.get("action", "")
                                if action_filter not in entry_action:
                                    continue
                            
                            if user_filter:
                                entry_user = entry.get("user", "")
                                if user_filter not in entry_user:
                                    continue
                            
                            if from_time:
                                entry_time = entry.get("timestamp", "")
                                if entry_time < from_time:
                                    continue
                            
                            if to_time:
                                entry_time = entry.get("timestamp", "")
                                if entry_time > to_time:
                                    continue
                            
                            entries.append(entry)
                        except json.JSONDecodeError:
                            continue
            except (IOError, OSError) as e:
                return jsonify({
                    "success": False,
                    "error": f"Failed to read audit log: {str(e)}"
                }), 500
        
        # Reverse to get newest first (audit log is append-only)
        entries.reverse()
        
        # Calculate pagination
        total = len(entries)
        start_idx = (page - 1) * per_page
        end_idx = start_idx + per_page
        paginated_entries = entries[start_idx:end_idx]
        
        total_pages = (total + per_page - 1) // per_page if total > 0 else 1
        
        return jsonify({
            "success": True,
            "data": {
                "entries": paginated_entries,
                "pagination": {
                    "page": page,
                    "per_page": per_page,
                    "total": total,
                    "total_pages": total_pages
                }
            }
        })
    
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route("/audit-logs/export", methods=["GET"])
def export_audit_logs() -> Any:
    """Export all audit logs as JSON.
    
    Query params:
    - format: Export format (json or csv, default json)
    
    Returns:
        JSON or CSV response with all audit logs
    """
    try:
        export_format = request.args.get("format", "json").lower()
        
        # Flush any pending buffer first
        _flush_audit_buffer()
        
        # Read all entries
        entries = []
        if AUDIT_LOG_FILE.exists():
            try:
                with open(AUDIT_LOG_FILE, "r") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entry = json.loads(line)
                            entries.append(entry)
                        except json.JSONDecodeError:
                            continue
            except (IOError, OSError) as e:
                return jsonify({
                    "success": False,
                    "error": f"Failed to read audit log: {str(e)}"
                }), 500
        
        if export_format == "csv":
            import csv
            import io
            
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(["timestamp", "action", "user", "ip", "details"])
            
            for entry in entries:
                writer.writerow([
                    entry.get("timestamp", ""),
                    entry.get("action", ""),
                    entry.get("user", ""),
                    entry.get("ip", ""),
                    json.dumps(entry.get("details", {}))
                ])
            
            return (
                output.getvalue(),
                200,
                {
                    "Content-Type": "text/csv",
                    "Content-Disposition": 'attachment; filename="audit_logs.csv"'
                }
            )
        
        return jsonify({
            "success": True,
            "data": {
                "entries": entries,
                "total": len(entries),
                "export_format": export_format
            }
        })
    
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500


@bp.route("/audit-logs/stats", methods=["GET"])
def get_audit_stats() -> Any:
    """Get audit log statistics.
    
    Returns:
        JSON response with audit log statistics
    """
    try:
        # Flush any pending buffer first
        _flush_audit_buffer()
        
        stats = {
            "total_entries": 0,
            "actions": {},
            "users": {},
            "date_range": {"oldest": None, "newest": None}
        }
        
        if AUDIT_LOG_FILE.exists():
            try:
                with open(AUDIT_LOG_FILE, "r") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            entry = json.loads(line)
                            stats["total_entries"] += 1
                            
                            # Count actions
                            action = entry.get("action", "unknown")
                            stats["actions"][action] = stats["actions"].get(action, 0) + 1
                            
                            # Count users
                            user = entry.get("user", "unknown")
                            stats["users"][user] = stats["users"].get(user, 0) + 1
                            
                            # Track date range
                            timestamp = entry.get("timestamp", "")
                            if timestamp:
                                if stats["date_range"]["oldest"] is None or timestamp < stats["date_range"]["oldest"]:
                                    stats["date_range"]["oldest"] = timestamp
                                if stats["date_range"]["newest"] is None or timestamp > stats["date_range"]["newest"]:
                                    stats["date_range"]["newest"] = timestamp
                            
                        except json.JSONDecodeError:
                            continue
            except (IOError, OSError):
                pass
        
        return jsonify({
            "success": True,
            "data": stats
        })
    
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 500
