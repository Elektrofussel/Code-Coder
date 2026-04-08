"""Orchestrator API routes for Code-Coder WebUI.

This module provides endpoints for controlling the orchestrator execution,
monitoring status, and streaming logs via Server-Sent Events (SSE).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Generator

from flask import Blueprint, jsonify, request, Response

from ..services.project_registry import get_registry

bp = Blueprint("orchestrator", __name__, url_prefix="/api/orchestrator")

# ============================================================================
# GLOBAL STATE VARIABLES - READ CAREFULLY
# ============================================================================
#
# The following variables hold shared state across all requests.
# They are NOT suitable for multi-user deployments without additional
# synchronization mechanisms.
#
# _run_state: OrchestratorRunState (Singleton Pattern)
#   - Purpose: Tracks the current state of orchestrator execution including
#     status, project association, process handle, logs, and error messages.
#     Acts as a singleton to ensure only one orchestrator run at a time.
#   - Thread-Safety: FULL - Uses threading.Lock internally for all operations
#   - Memory: Fixed size (deque with maxlen=1000 for logs), no cleanup needed
#   - Singleton Pattern: Never reassigned to avoid race conditions; 
#     use reset_state() to clear instead of creating new instance
#   - Limitations:
#     * Only ONE orchestrator can run at a time (global singleton)
#     * State is lost on server restart
#     * Not suitable for multi-server deployments
#     * Log buffer is circular (oldest logs discarded after 1000 entries)
#
# WARNING: For production multi-user deployments, consider using:
#   - Database (PostgreSQL/MySQL) for state persistence
#   - Message queue (Redis/RabbitMQ) for log streaming
#   - Separate worker processes with job queue (Celery/RQ)
#   - Kubernetes Jobs for orchestrator execution
# ============================================================================


class OrchestratorStatus(str, Enum):
    """Orchestrator execution statuses."""
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    ERROR = "error"


@dataclass
class OrchestratorRunState:
    """Thread-safe state for orchestrator execution."""
    status: OrchestratorStatus = OrchestratorStatus.IDLE
    project_id: str | None = None
    project_path: str | None = None
    process: subprocess.Popen | None = None
    start_time: float | None = None
    end_time: float | None = None
    error_message: str | None = None
    log_buffer: deque[str] = field(default_factory=lambda: deque(maxlen=1000))
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _log_subscribers: list[callable] = field(default_factory=list)
    _stop_event: threading.Event = field(default_factory=threading.Event)

    def get_status(self) -> dict[str, Any]:
        """Get current status as dictionary."""
        with self._lock:
            duration = None
            if self.start_time:
                end = self.end_time or time.time()
                duration = round(end - self.start_time, 2)
            
            return {
                "status": self.status.value,
                "projectId": self.project_id,
                "projectPath": self.project_path,
                "startTime": self.start_time,
                "endTime": self.end_time,
                "duration": duration,
                "errorMessage": self.error_message,
                "isRunning": self.process is not None and self.process.poll() is None,
            }

    def add_log(self, line: str) -> None:
        """Add a log line and notify subscribers."""
        with self._lock:
            self.log_buffer.append(line)
            for subscriber in self._log_subscribers:
                try:
                    subscriber(line)
                except Exception:
                    pass

    def subscribe_logs(self, callback: callable) -> None:
        """Subscribe to log updates."""
        with self._lock:
            self._log_subscribers.append(callback)

    def unsubscribe_logs(self, callback: callable) -> None:
        """Unsubscribe from log updates."""
        with self._lock:
            if callback in self._log_subscribers:
                self._log_subscribers.remove(callback)

    def clear_subscribers(self) -> None:
        """Clear all log subscribers."""
        with self._lock:
            self._log_subscribers.clear()

    def should_stop(self) -> bool:
        """Check if stop was requested."""
        return self._stop_event.is_set()

    def request_stop(self) -> None:
        """Request stop of the orchestrator."""
        self._stop_event.set()

    def reset_stop(self) -> None:
        """Reset stop event."""
        self._stop_event.clear()
    
    def reset_state(self) -> None:
        """Reset all state fields to default values (thread-safe).
        
        This is used instead of creating a new instance to avoid race conditions.
        """
        with self._lock:
            self.status = OrchestratorStatus.IDLE
            self.project_id = None
            self.project_path = None
            self.process = None
            self.start_time = None
            self.end_time = None
            self.error_message = None
            self.log_buffer.clear()
            self._log_subscribers.clear()
            self._stop_event.clear()
    
    def set_running(self, project_id: str, project_path: str, start_time: float) -> None:
        """Set state to running (thread-safe)."""
        with self._lock:
            self.status = OrchestratorStatus.RUNNING
            self.project_id = project_id
            self.project_path = project_path
            self.start_time = start_time
            self.end_time = None
            self.error_message = None
            self.log_buffer.clear()
    
    def set_process(self, process: subprocess.Popen) -> None:
        """Set the process (thread-safe)."""
        with self._lock:
            self.process = process


# Global state instance - never reassigned to avoid race conditions
_run_state = OrchestratorRunState()


def _find_coder_script() -> str | None:
    """Find the coder.py or coder.sh script path."""
    # Try to find coder in PATH
    for cmd in ["coder", "coder.sh"]:
        try:
            result = subprocess.run(
                ["which", cmd],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except Exception:
            pass
    
    # Try common locations
    home = Path.home()
    possible_paths = [
        home / "Code-Coder" / "coder.sh",
        home / "Code-Coder" / "coder.py",
        home / ".local" / "bin" / "coder",
        "/usr/local/bin/coder",
        "/usr/bin/coder",
    ]
    
    for path in possible_paths:
        if path.exists():
            return str(path)
    
    return None


def _run_coder_process(project_path: str, args: list[str] | None = None) -> subprocess.Popen:
    """Start the coder process for a project."""
    coder_script = _find_coder_script()
    
    if not coder_script:
        raise RuntimeError("Could not find coder script. Make sure coder is installed.")
    
    cmd = [sys.executable, "-m", "coder"] if coder_script.endswith(".py") else [coder_script]
    
    if args:
        cmd.extend(args)
    
    # Set up environment
    env = os.environ.copy()
    env["CODER_PROJECT_PATH"] = project_path
    
    # Start process with pipes for stdout/stderr
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        cwd=project_path,
        env=env,
        text=True,
        bufsize=1,
        universal_newlines=True,
    )
    
    return process


def _read_process_output(process: subprocess.Popen) -> Generator[str, None, None]:
    """Read output from process and yield lines."""
    if process.stdout is None:
        return
    
    try:
        for line in iter(process.stdout.readline, ''):
            if not line:
                break
            yield line.rstrip('\n\r')
            
            # Check for stop request
            if _run_state.should_stop():
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                break
    except (IOError, OSError) as e:
        # Broken pipe or other IO errors (client disconnected)
        yield f"[ERROR] Failed to read process output: {e}"
    finally:
        process.stdout.close()


def _monitor_process(process: subprocess.Popen, project_id: str) -> None:
    """Monitor process in background thread."""
    try:
        for line in _read_process_output(process):
            _run_state.add_log(line)
        
        # Process finished
        return_code = process.poll()
        
        with _run_state._lock:
            _run_state.end_time = time.time()
            if return_code != 0 and not _run_state.should_stop():
                _run_state.status = OrchestratorStatus.ERROR
                _run_state.error_message = f"Process exited with code {return_code}"
            elif _run_state.should_stop():
                _run_state.status = OrchestratorStatus.IDLE
            else:
                _run_state.status = OrchestratorStatus.IDLE
                
    except Exception as e:
        with _run_state._lock:
            _run_state.status = OrchestratorStatus.ERROR
            _run_state.error_message = str(e)
            _run_state.end_time = time.time()


@bp.route("/status", methods=["GET"])
def get_status() -> Any:
    """Get current orchestrator status.
    
    Query Parameters:
        project: (optional) Filter by project ID
        
    Returns:
        JSON response with current status.
    """
    project_id = request.args.get("project")
    
    # If project specified, verify it matches current run
    if project_id and _run_state.project_id != project_id:
        return jsonify({
            "success": True,
            "data": {
                "status": OrchestratorStatus.IDLE.value,
                "projectId": project_id,
                "isRunning": False,
            },
        })
    
    return jsonify({
        "success": True,
        "data": _run_state.get_status(),
    })


@bp.route("/start", methods=["POST"])
def start_orchestrator() -> Any:
    """Start the orchestrator for a project.
    
    Query Parameters:
        project: Project ID to run
        
    Request Body (optional):
        - args: Additional arguments for coder command
        - mode: Run mode (default: "auto")
        
    Returns:
        JSON response confirming orchestrator start.
    """
    try:
        project_id = request.args.get("project")
        if not project_id:
            return jsonify({
                "success": False,
                "error": "Missing required parameter: project",
            }), 400
        
        # Verify project exists
        registry = get_registry()
        project = registry.get_project(project_id)
        if not project:
            return jsonify({
                "success": False,
                "error": f"Project not found: {project_id}",
            }), 404
        
        # Check if already running
        with _run_state._lock:
            if _run_state.process is not None and _run_state.process.poll() is None:
                return jsonify({
                    "success": False,
                    "error": "Orchestrator is already running",
                    "data": _run_state.get_status(),
                }), 409
        
        # Get optional parameters
        data = request.get_json(silent=True) or {}
        args = data.get("args", [])
        
        # Reset state (thread-safe)
        _run_state.reset_state()
        _run_state.set_running(
            project_id=project_id,
            project_path=project["path"],
            start_time=time.time(),
        )
        
        # Start the process
        process = _run_coder_process(project["path"], args)
        _run_state.set_process(process)
        
        # Start monitoring thread
        monitor_thread = threading.Thread(
            target=_monitor_process,
            args=(process, project_id),
            daemon=True,
        )
        monitor_thread.start()
        
        return jsonify({
            "success": True,
            "message": f"Orchestrator started for project {project_id}",
            "data": _run_state.get_status(),
        }), 201
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/run", methods=["POST"])
def start_run() -> Any:
    """Start orchestrator run for a project.
    
    Query Parameters:
        project: Project ID to run
        
    Request Body (optional):
        - args: Additional arguments for coder command
        - mode: Run mode (default: "auto")
        
    Returns:
        JSON response confirming run start.
    """
    project_id = request.args.get("project")
    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: project",
        }), 400
    
    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    # Check if already running
    with _run_state._lock:
        if _run_state.process is not None and _run_state.process.poll() is None:
            return jsonify({
                "success": False,
                "error": "Orchestrator is already running",
                "data": _run_state.get_status(),
            }), 409
    
    # Get optional parameters
    data = request.get_json(silent=True) or {}
    args = data.get("args", [])
    
    # Reset state (thread-safe)
    _run_state.reset_state()
    _run_state.set_running(
        project_id=project_id,
        project_path=project["path"],
        start_time=time.time(),
    )
    
    try:
        # Start the process
        process = _run_coder_process(project["path"], args)
        _run_state.set_process(process)
        
        # Start monitoring thread
        monitor_thread = threading.Thread(
            target=_monitor_process,
            args=(process, project_id),
            daemon=True,
        )
        monitor_thread.start()
        
        return jsonify({
            "success": True,
            "message": f"Orchestrator started for project {project_id}",
            "data": _run_state.get_status(),
        }), 201
        
    except Exception as e:
        _run_state.status = OrchestratorStatus.ERROR
        _run_state.error_message = str(e)
        _run_state.end_time = time.time()
        
        return jsonify({
            "success": False,
            "error": f"Failed to start orchestrator: {e}",
        }), 500


@bp.route("/pause", methods=["POST"])
def pause_run() -> Any:
    """Pause the current orchestrator run.
    
    Query Parameters:
        project: (optional) Project ID to verify
        
    Returns:
        JSON response confirming pause request.
    """
    project_id = request.args.get("project")
    
    with _run_state._lock:
        if project_id and _run_state.project_id != project_id:
            return jsonify({
                "success": False,
                "error": "Project mismatch",
            }), 400
        
        if _run_state.status != OrchestratorStatus.RUNNING:
            return jsonify({
                "success": False,
                "error": "Orchestrator is not running",
                "data": _run_state.get_status(),
            }), 409
        
        _run_state.status = OrchestratorStatus.PAUSED
        
        # Write pause request file for the orchestrator to detect
        if _run_state.project_path:
            pause_file = Path(_run_state.project_path) / ".coder" / "pause_request.json"
            try:
                pause_file.parent.mkdir(parents=True, exist_ok=True)
                pause_file.write_text(json.dumps({
                    "timestamp": time.time(),
                    "requested": True,
                }))
            except Exception as e:
                return jsonify({
                    "success": False,
                    "error": f"Failed to create pause request: {e}",
                }), 500
    
    return jsonify({
        "success": True,
        "message": "Pause requested",
        "data": _run_state.get_status(),
    })


@bp.route("/resume", methods=["POST"])
def resume_run() -> Any:
    """Resume a paused orchestrator run.
    
    Query Parameters:
        project: (optional) Project ID to verify
        
    Returns:
        JSON response confirming resume.
    """
    project_id = request.args.get("project")
    
    with _run_state._lock:
        if project_id and _run_state.project_id != project_id:
            return jsonify({
                "success": False,
                "error": "Project mismatch",
            }), 400
        
        if _run_state.status != OrchestratorStatus.PAUSED:
            return jsonify({
                "success": False,
                "error": "Orchestrator is not paused",
                "data": _run_state.get_status(),
            }), 409
        
        _run_state.status = OrchestratorStatus.RUNNING
        
        # Remove pause request file
        if _run_state.project_path:
            pause_file = Path(_run_state.project_path) / ".coder" / "pause_request.json"
            try:
                if pause_file.exists():
                    pause_file.unlink()
            except Exception:
                pass
    
    return jsonify({
        "success": True,
        "message": "Orchestrator resumed",
        "data": _run_state.get_status(),
    })


@bp.route("/stop", methods=["POST"])
def stop_run() -> Any:
    """Stop the current orchestrator run.
    
    Query Parameters:
        project: (optional) Project ID to verify
        force: (optional) Force kill the process
        
    Returns:
        JSON response confirming stop.
    """
    project_id = request.args.get("project")
    force = request.args.get("force", "false").lower() == "true"
    
    with _run_state._lock:
        if project_id and _run_state.project_id != project_id:
            return jsonify({
                "success": False,
                "error": "Project mismatch",
            }), 400
        
        if _run_state.process is None or _run_state.process.poll() is not None:
            return jsonify({
                "success": False,
                "error": "Orchestrator is not running",
                "data": _run_state.get_status(),
            }), 409
        
        _run_state.request_stop()
        
        # Try graceful termination first
        try:
            if force:
                _run_state.process.kill()
            else:
                _run_state.process.terminate()
        except Exception as e:
            return jsonify({
                "success": False,
                "error": f"Failed to stop process: {e}",
            }), 500
    
    return jsonify({
        "success": True,
        "message": "Stop requested",
        "data": _run_state.get_status(),
    })


@bp.route("/logs", methods=["GET"])
def get_logs() -> Any:
    """Get orchestrator logs (non-streaming).
    
    Query Parameters:
        project: (optional) Filter by project ID
        lines: (optional) Number of recent lines to return (default: 100)
        
    Returns:
        JSON response with log lines.
    """
    project_id = request.args.get("project")
    lines = request.args.get("lines", 100, type=int)
    
    with _run_state._lock:
        if project_id and _run_state.project_id != project_id:
            return jsonify({
                "success": True,
                "data": {"logs": [], "projectId": project_id},
            })
        
        # Get last N lines from buffer
        log_list = list(_run_state.log_buffer)[-lines:] if _run_state.log_buffer else []
    
    return jsonify({
        "success": True,
        "data": {
            "logs": log_list,
            "projectId": _run_state.project_id,
            "status": _run_state.status.value,
        },
    })


@bp.route("/logs/stream", methods=["GET"])
def stream_logs() -> Response:
    """Stream orchestrator logs via Server-Sent Events.
    
    Query Parameters:
        project: (optional) Filter by project ID
        
    Returns:
        SSE stream of log lines.
    """
    project_id = request.args.get("project")
    
    # Verify project if specified
    if project_id and _run_state.project_id != project_id:
        def empty_stream() -> Generator[str, None, None]:
            yield "data: {\"type\": \"error\", \"message\": \"No active run for this project\"}\n\n"
            yield "data: [DONE]\n\n"
        
        return Response(
            empty_stream(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    
    def event_stream() -> Generator[str, None, None]:
        """Generate SSE events from log buffer and new logs."""
        messages = []
        
        def on_log(line: str) -> None:
            messages.append(line)
        
        # Subscribe to logs
        _run_state.subscribe_logs(on_log)
        
        try:
            # Send current buffer first
            with _run_state._lock:
                current_logs = list(_run_state.log_buffer)
            
            for log_line in current_logs:
                yield f"data: {json.dumps({'type': 'log', 'message': log_line})}\n\n"
            
            # Stream new logs
            while True:
                # Check for new messages
                while messages:
                    msg = messages.pop(0)
                    yield f"data: {json.dumps({'type': 'log', 'message': msg})}\n\n"
                
                # Check if process finished
                with _run_state._lock:
                    if _run_state.status in (OrchestratorStatus.IDLE, OrchestratorStatus.ERROR):
                        if _run_state.process is None or _run_state.process.poll() is not None:
                            break
                
                time.sleep(0.1)
            
            # Send final status
            yield f"data: {json.dumps({'type': 'status', 'data': _run_state.get_status()})}\n\n"
            yield "data: [DONE]\n\n"
            
        finally:
            _run_state.unsubscribe_logs(on_log)
    
    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@bp.route("/history", methods=["GET"])
def get_history() -> Any:
    """Get run history for a project.
    
    Query Parameters:
        project: Project ID
        limit: (optional) Maximum number of runs (default: 10)
        
    Returns:
        JSON response with run history.
    """
    project_id = request.args.get("project")
    limit = request.args.get("limit", 10, type=int)
    
    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: project",
        }), 400
    
    # Get project
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    # Look for run history in runs directory
    runs_dir = Path(project["path"]) / ".coder" / "runs"
    runs = []
    
    if runs_dir.exists():
        for run_file in sorted(runs_dir.glob("*.json"), reverse=True)[:limit]:
            try:
                run_data = json.loads(run_file.read_text())
                runs.append(run_data)
            except (json.JSONDecodeError, OSError):
                continue
    
    return jsonify({
        "success": True,
        "data": {"runs": runs, "projectId": project_id},
    })
