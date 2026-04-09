"""Dashboard and System API routes for Code-Coder WebUI.

Provides endpoints for dashboard overview, system metrics, system info,
configuration, and log streaming.
"""

from __future__ import annotations

import json
import platform
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator

from flask import Blueprint, jsonify, request, Response

from ...config import load_cfg, get_state, LOG, CFG, BASE as CODER_HOME
from ...release import APP_VERSION
from ...provider_matrix import ordered_agent_names, AGENT_CATALOG
from ...orchestrator_defs import configured_agents, CODER_HOME as ORCH_CODER_HOME
from ...metrics import collect_metrics
from ..services.project_registry import get_registry
from ..server import sse_stream, cached

bp = Blueprint("dashboard", __name__, url_prefix="/api")

_SECRET_KEYWORDS = ("key", "token", "secret", "password")


def _mask_sensitive_values(value: Any, key_name: str | None = None) -> Any:
    """Recursively mask config fields that look like secrets."""
    if isinstance(value, dict):
        masked: dict[str, Any] = {}
        for key, item in value.items():
            if any(secret in key.lower() for secret in _SECRET_KEYWORDS):
                masked[key] = "***"
            else:
                masked[key] = _mask_sensitive_values(item, key)
        return masked
    if isinstance(value, list):
        return [_mask_sensitive_values(item, key_name) for item in value]
    if key_name and any(secret in key_name.lower() for secret in _SECRET_KEYWORDS):
        return "***"
    return value


def _get_disk_usage(path: Path) -> dict[str, Any] | None:
    """Get disk usage for a path."""
    try:
        usage = shutil.disk_usage(path)
        return {
            "total": usage.total,
            "used": usage.used,
            "free": usage.free,
            "percent_used": round(usage.used / usage.total * 100, 2) if usage.total > 0 else 0,
        }
    except (OSError, ValueError):
        return None


def _get_memory_info() -> dict[str, Any] | None:
    """Get memory information if available."""
    try:
        # Try to read from /proc/meminfo on Linux
        meminfo_path = Path("/proc/meminfo")
        if meminfo_path.exists():
            with open(meminfo_path, "r") as f:
                lines = f.readlines()
            
            mem_total = 0
            mem_available = 0
            
            for line in lines:
                if line.startswith("MemTotal:"):
                    mem_total = int(line.split()[1]) * 1024  # Convert KB to bytes
                elif line.startswith("MemAvailable:"):
                    mem_available = int(line.split()[1]) * 1024
            
            if mem_total > 0:
                mem_used = mem_total - mem_available
                return {
                    "total": mem_total,
                    "used": mem_used,
                    "free": mem_available,
                    "percent_used": round(mem_used / mem_total * 100, 2),
                }
    except (OSError, ValueError, IndexError):
        pass
    return None


def _get_active_project_info() -> dict[str, Any] | None:
    """Get information about the currently active project."""
    registry = get_registry()
    active_project = registry.get_active_project()
    
    if not active_project:
        return None
    
    project_path = Path(active_project["path"])
    
    # Count files in project
    file_count = 0
    try:
        for item in project_path.rglob("*"):
            if item.is_file():
                file_count += 1
                if file_count > 10000:  # Limit counting
                    break
    except (OSError, PermissionError):
        pass
    
    return {
        "id": active_project["id"],
        "name": active_project["name"],
        "path": active_project["path"],
        "file_count": file_count,
        "disk_usage": _get_disk_usage(project_path),
    }


def _get_agent_status() -> dict[str, Any]:
    """Get agent status from configuration and state."""
    cfg = load_cfg()
    state = get_state()
    agents = cfg.get("agents", {})
    roles = cfg.get("roles", {})
    
    # Build list of configured agents with their role assignments
    agent_list = []
    for name in ordered_agent_names(list(agents.keys())):
        agent_cfg = agents.get(name, {})
        assigned_roles = []
        for role, agent_name in roles.items():
            if agent_name == name:
                assigned_roles.append(role)
        
        agent_list.append({
            "name": name,
            "model": agent_cfg.get("model", "-"),
            "roles": assigned_roles,
            "is_configured": True,
            "is_online": True,  # Simplified - could check actual process status
        })
    
    # Add available agents from catalog that aren't configured
    for name, info in AGENT_CATALOG.items():
        if name not in agents:
            # Handle named tuple access
            if hasattr(info, 'default_model'):
                model = info.default_model
            elif isinstance(info, dict):
                model = info.get("default_model", "-")
            else:
                model = "-"
            
            agent_list.append({
                "name": name,
                "model": model,
                "roles": [],
                "is_configured": False,
                "is_online": False,
            })
    
    # Determine overall status
    runtime_status = state.get("status", "idle")
    has_agents = len(agent_list) > 0
    
    return {
        "overall_status": runtime_status if has_agents else "offline",
        "agents": agent_list,
        "total_configured": len([a for a in agent_list if a["is_configured"]]),
        "total_online": len([a for a in agent_list if a["is_online"]]),
    }


def _get_recent_activity(limit: int = 10) -> list[dict[str, Any]]:
    """Get recent activity from various sources."""
    activities = []
    
    # Get recent projects
    registry = get_registry()
    projects = registry.list_projects()
    for proj in projects[:limit]:
        try:
            last_accessed = proj.get("lastAccessed", "")
            if last_accessed:
                dt = datetime.fromisoformat(last_accessed.replace("Z", "+00:00"))
                activities.append({
                    "type": "project_access",
                    "title": f"Project accessed: {proj['name']}",
                    "timestamp": dt.isoformat(),
                    "project_id": proj["id"],
                })
        except (ValueError, TypeError):
            pass
    
    # Get recent log entries
    if LOG.exists():
        try:
            with open(LOG, "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()
            
            # Parse last few JSON log entries
            for line in reversed(lines[-50:]):
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    timestamp = entry.get("timestamp", "")
                    level = entry.get("level", "INFO")
                    message = entry.get("message", "")
                    
                    if timestamp and message:
                        activities.append({
                            "type": "log",
                            "title": message[:100],
                            "timestamp": timestamp,
                            "level": level,
                        })
                        if len(activities) >= limit * 2:
                            break
                except json.JSONDecodeError:
                    # Plain text log line
                    if line.startswith("["):
                        activities.append({
                            "type": "log",
                            "title": line[:100],
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "level": "INFO",
                        })
                        if len(activities) >= limit * 2:
                            break
        except (IOError, OSError):
            pass
    
    # Sort by timestamp descending and limit
    def _get_timestamp(item: dict) -> float:
        try:
            ts = item.get("timestamp", "")
            if ts:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                return dt.timestamp()
        except (ValueError, TypeError):
            pass
        return 0
    
    activities.sort(key=_get_timestamp, reverse=True)
    return activities[:limit]


@bp.route("/dashboard", methods=["GET"])
@cached(timeout=30)
def get_dashboard() -> Any:
    """Get dashboard overview data.
    
    Returns:
        JSON response with dashboard data including active project,
        agent status, recent activity, and system stats.
    """
    try:
        active_project = _get_active_project_info()
        agent_status = _get_agent_status()
        recent_activity = _get_recent_activity(limit=10)
        
        # System stats
        system_stats = {
            "disk_usage": _get_disk_usage(Path.home()),
            "memory": _get_memory_info(),
            "coder_home": {
                "path": str(CODER_HOME),
                "disk_usage": _get_disk_usage(CODER_HOME) if CODER_HOME.exists() else None,
            },
        }
        
        # Project counts
        registry = get_registry()
        all_projects = registry.list_projects()
        
        data = {
            "active_project": active_project,
            "agent_status": agent_status,
            "recent_activity": recent_activity,
            "system_stats": system_stats,
            "summary": {
                "total_projects": len(all_projects),
                "total_agents": agent_status["total_configured"],
                "online_agents": agent_status["total_online"],
                "pending_tasks": 0,  # Placeholder - could be derived from state
            },
        }
        
        return jsonify({
            "success": True,
            "data": data,
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/dashboard/metrics", methods=["GET"])
@cached(timeout=30)
def get_metrics() -> Any:
    """Get system metrics for charts/graphs.
    
    Query Parameters:
        project_root: Optional project root to get project-specific metrics
        
    Returns:
        JSON response with metrics data.
    """
    try:
        project_root = None
        pr_param = request.args.get("project_root")
        if pr_param:
            project_root = Path(pr_param)
        
        metrics = collect_metrics(project_root)
        
        return jsonify({
            "success": True,
            "data": metrics,
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/system/info", methods=["GET"])
@cached(timeout=60)
def get_system_info() -> Any:
    """Get system information.
    
    Returns:
        JSON response with version, Python version, installed agents, etc.
    """
    try:
        cfg = load_cfg()
        agents = cfg.get("agents", {})
        
        # Get installed agents with details
        installed_agents = []
        for name in ordered_agent_names(list(agents.keys())):
            agent_cfg = agents[name]
            installed_agents.append({
                "name": name,
                "model": agent_cfg.get("model", "-"),
                "cmd": agent_cfg.get("cmd", "-"),
                "execution_mode": agent_cfg.get("executionMode", "-"),
            })
        
        # Get available agents from catalog
        available_agents = []
        for name, info in AGENT_CATALOG.items():
            # Handle named tuple access
            if hasattr(info, 'default_model'):
                default_model = info.default_model
                display_name = getattr(info, 'name', name)
            elif isinstance(info, dict):
                default_model = info.get("default_model", "-")
                display_name = info.get("display_name", name)
            else:
                default_model = "-"
                display_name = name
            
            available_agents.append({
                "name": name,
                "display_name": display_name,
                "default_model": default_model,
                "is_installed": name in agents,
            })
        
        data = {
            "version": APP_VERSION,
            "python_version": sys.version,
            "python_executable": sys.executable,
            "platform": {
                "system": platform.system(),
                "release": platform.release(),
                "machine": platform.machine(),
                "processor": platform.processor(),
            },
            "installed_agents": installed_agents,
            "available_agents": available_agents,
            "coder_home": str(CODER_HOME),
            "config_file": str(CFG),
            "log_file": str(LOG),
            "server_time": datetime.now(timezone.utc).isoformat(),
        }
        
        return jsonify({
            "success": True,
            "data": data,
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/system/config", methods=["GET"])
def get_system_config() -> Any:
    """Get current coder configuration.
    
    Returns:
        JSON response with the current configuration.
    """
    try:
        cfg = load_cfg()
        
        safe_cfg = _mask_sensitive_values(cfg)
        
        return jsonify({
            "success": True,
            "data": safe_cfg,
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


def _log_stream_generator(lines: int = 100, follow: bool = False) -> Generator[str, None, None]:
    """Generate log stream for SSE.
    
    Args:
        lines: Number of lines to read from end of file
        follow: Whether to continue streaming new lines
        
    Yields:
        JSON encoded log events
    """
    if not LOG.exists():
        yield json.dumps({"type": "empty", "message": "No log file yet"})
        return
    
    try:
        # Read initial lines
        with open(LOG, "r", encoding="utf-8", errors="ignore") as f:
            all_lines = f.readlines()
        
        # Send last N lines
        for line in all_lines[-lines:]:
            line = line.strip()
            if line:
                try:
                    # Try to parse as JSON
                    entry = json.loads(line)
                    yield json.dumps({"type": "log", "data": entry})
                except json.JSONDecodeError:
                    # Plain text line
                    yield json.dumps({
                        "type": "log",
                        "data": {
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "level": "INFO",
                            "message": line,
                        }
                    })
        
        if follow:
            # Continue following the file
            with open(LOG, "r", encoding="utf-8", errors="ignore") as f:
                # Seek to end
                f.seek(0, 2)
                
                while True:
                    try:
                        line = f.readline()
                        if line:
                            line = line.strip()
                            if line:
                                try:
                                    entry = json.loads(line)
                                    yield json.dumps({"type": "log", "data": entry})
                                except json.JSONDecodeError:
                                    yield json.dumps({
                                        "type": "log",
                                        "data": {
                                            "timestamp": datetime.now(timezone.utc).isoformat(),
                                            "level": "INFO",
                                            "message": line,
                                        }
                                    })
                        else:
                            # No new data, sleep briefly
                            time.sleep(0.5)
                    except (IOError, OSError, BrokenPipeError):
                        # Client disconnected or pipe broken
                        break
                        
    except (IOError, OSError) as e:
        yield json.dumps({"type": "error", "message": f"Error reading log: {str(e)}"})


@bp.route("/system/logs", methods=["GET"])
def get_system_logs() -> Any:
    """Get system logs (SSE stream).
    
    Query Parameters:
        lines: Number of lines to return (default: 100)
        follow: Whether to stream new log entries (default: false)
        
    Returns:
        SSE stream of log events
    """
    try:
        lines = request.args.get("lines", 100, type=int)
        follow = request.args.get("follow", "false").lower() == "true"
        
        # Limit lines to prevent memory issues
        lines = min(max(lines, 1), 10000)
        
        return sse_stream(_log_stream_generator(lines=lines, follow=follow))
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/system/logs/json", methods=["GET"])
def get_system_logs_json() -> Any:
    """Get system logs as JSON (non-streaming).
    
    Query Parameters:
        lines: Number of lines to return (default: 100)
        
    Returns:
        JSON response with log entries
    """
    try:
        lines = request.args.get("lines", 100, type=int)
        lines = min(max(lines, 1), 10000)
        
        if not LOG.exists():
            return jsonify({
                "success": True,
                "data": {
                    "entries": [],
                    "total": 0,
                    "log_file": str(LOG),
                    "missing": True,
                },
            })
        
        log_entries = []
        with open(LOG, "r", encoding="utf-8", errors="ignore") as f:
            all_lines = f.readlines()
        
        for line in all_lines[-lines:]:
            line = line.strip()
            if line:
                try:
                    entry = json.loads(line)
                    log_entries.append(entry)
                except json.JSONDecodeError:
                    log_entries.append({
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "level": "INFO",
                        "message": line,
                    })
        
        return jsonify({
            "success": True,
            "data": {
                "entries": log_entries,
                "total": len(log_entries),
                "log_file": str(LOG),
            },
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/notifications", methods=["GET"])
def notifications_stream() -> Any:
    """SSE stream for system notifications (heartbeat only for now).
    
    Returns:
        Server-Sent Events stream with heartbeats.
    """
    def generate() -> Generator[str, None, None]:
        while True:
            yield json.dumps({"type": "heartbeat", "timestamp": datetime.now(timezone.utc).isoformat()})
            time.sleep(30)

    return sse_stream(generate())
