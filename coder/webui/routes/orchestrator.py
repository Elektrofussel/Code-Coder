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
from ...config import load_cfg, get_state
from ...orchestrator_process import _pid_alive, reconcile_runtime_state, stop_active_run
from ...orchestrator_recovery import supervisor_snapshot
from ...orchestrator_state import clear_pause_request, load_current_run, request_pause_run
from ...orchestrator_status import (
    OrchestratorState,
    normalize_state,
    determine_state_from_runtime,
    get_state_metadata,
    CONTROLLABLE_STATES,
    ACTIVE_STATES,
    RESUMABLE_STATES,
)

bp = Blueprint("orchestrator", __name__, url_prefix="/api/orchestrator")

# Legacy status compatibility - use OrchestratorState enum for new code
ACTIVE_RUNTIME_STATUSES = ACTIVE_STATES | {"warmup", "dispatch", "slow", "degraded"}
CONTROLLABLE_RUNTIME_STATUSES = CONTROLLABLE_STATES | {"paused", "warmup", "dispatch", "slow", "degraded"}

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


# Use canonical OrchestratorState from orchestrator_status module
# Maintained for backward compatibility - new code should use OrchestratorState directly
class OrchestratorStatus(str, Enum):
    """Orchestrator execution statuses (legacy - use OrchestratorState)."""
    IDLE = OrchestratorState.IDLE.value
    RUNNING = OrchestratorState.RUNNING.value
    PAUSED = OrchestratorState.PAUSED.value
    ERROR = OrchestratorState.FAILED.value
    STARTING = OrchestratorState.STARTING.value
    STOPPING = OrchestratorState.STOPPING.value
    RESUMABLE = OrchestratorState.RESUMABLE.value
    RECOVERING = OrchestratorState.RECOVERING.value
    COMPLETED = OrchestratorState.COMPLETED.value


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
_supervisor_status_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_supervisor_status_cache_lock = threading.Lock()
_SUPERVISOR_STATUS_TTL_SECONDS = 2.0


def _get_project(project_id: str | None = None) -> dict[str, Any] | None:
    """Return the requested or active project."""
    registry = get_registry()
    if project_id:
        return registry.get_project(project_id)
    return registry.get_active_project()


def _invalidate_supervisor_status_cache(project_id: str | None = None) -> None:
    """Invalidate cached supervisor payloads after state-changing operations."""
    with _supervisor_status_cache_lock:
        if project_id is None:
            _supervisor_status_cache.clear()
            return
        _supervisor_status_cache.pop(project_id, None)


def _live_memory_status(project_id: str | None) -> dict[str, Any] | None:
    """Return authoritative in-process state for active WebUI-started runs."""
    if not project_id:
        return None
    with _run_state._lock:
        process = _run_state.process
        if _run_state.project_id != project_id or process is None or process.poll() is not None:
            return None
    payload = _run_state.get_status()
    payload["source"] = "memory"
    return payload


def _status_from_supervisor(
    project_id: str | None = None,
    *,
    allow_repair: bool = False,
    persist: bool = False,
) -> dict[str, Any] | None:
    """Build a status payload from persisted runtime files when available."""
    project = _get_project(project_id)
    if not project:
        return None

    project_root = Path(project["path"])
    if not project_root.exists():
        return {
            "status": OrchestratorState.IDLE.value,
            "projectId": project["id"],
            "projectPath": project["path"],
            "isRunning": False,
            "source": "project-missing",
        }

    memory_status = _live_memory_status(project["id"])
    if memory_status is not None:
        return {
            **memory_status,
            "projectId": project["id"],
            "projectPath": project["path"],
        }

    cache_key = project["id"]
    now = time.time()
    if not allow_repair and not persist:
        with _supervisor_status_cache_lock:
            cached = _supervisor_status_cache.get(cache_key)
            if cached and (now - cached[0]) < _SUPERVISOR_STATUS_TTL_SECONDS:
                return dict(cached[1])

    cfg = load_cfg()
    if allow_repair:
        reconcile_runtime_state(cfg=cfg, repair=True)
    snapshot = supervisor_snapshot(project_root, cfg=cfg, persist=persist)
    run = snapshot.get("run") or {}
    state = snapshot.get("state") or {}
    
    # Use canonical state determination
    has_active_process = bool(state.get("runPid") and _pid_alive(int(state.get("runPid") or 0)))
    canonical_state = determine_state_from_runtime(run, snapshot, has_active_process)
    status = canonical_state.value
    
    # Get state metadata for UI
    state_meta = get_state_metadata(canonical_state)

    payload = {
        "status": status,
        "projectId": project["id"],
        "projectPath": project["path"],
        "startTime": run.get("startedAt"),
        "endTime": run.get("finishedAt"),
        "duration": None,
        "errorMessage": state.get("staleReason") or run.get("lastError") or "",
        "isRunning": canonical_state in ACTIVE_STATES,
        "isControllable": canonical_state in CONTROLLABLE_STATES,
        "isResumable": canonical_state in RESUMABLE_STATES,
        "runId": run.get("runId") or state.get("runId") or "",
        "runPid": state.get("runPid") or run.get("pid") or 0,
        "source": "supervisor",
        "supervisor": snapshot,
        "stateMetadata": state_meta,
        "canonicalState": status,
    }
    if not allow_repair and not persist:
        with _supervisor_status_cache_lock:
            _supervisor_status_cache[cache_key] = (now, dict(payload))
    return payload


def _tail_runtime_logs(project_path: str, lines: int) -> list[str]:
    """Read recent runtime logs from persisted live log files."""
    root = Path(project_path)
    if not root.exists():
        return []

    log_specs = (
        ("boss", root / ".coder" / "boss_live.log"),
        ("coder", root / ".coder" / "coder_live.log"),
        ("verifier", root / ".coder" / "verifier_live.log"),
    )
    collected: list[str] = []
    per_file = max(1, lines // len(log_specs)) if lines > 0 else 1

    for actor, path in log_specs:
        if not path.exists():
            continue
        try:
            raw_lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()[-per_file:]
        except OSError:
            continue
        for line in raw_lines:
            text = line.strip()
            if text:
                collected.append(f"[{actor}] {text}")

    return collected[-lines:]


def _resolve_project_file(project_path: str) -> str | None:
    """Best-effort resolution of the project file for CLI `coder run`."""
    project_root = Path(project_path).resolve()
    cfg = load_cfg()
    candidates: list[Path] = []

    last_project_file = str(cfg.get("lastProjectFile") or "").strip()
    if last_project_file:
        last_path = Path(last_project_file).expanduser()
        if not last_path.is_absolute():
            last_path = (project_root / last_path).resolve()
        try:
            if last_path.exists() and project_root in {last_path.parent.resolve(), last_path.resolve().parent.parent if last_path.parent.name == ".coder" else last_path.parent.resolve()}:
                candidates.append(last_path.resolve())
        except OSError:
            pass

    for name in ("Projekt.md", "project.md", "Project.md"):
        candidate = project_root / name
        if candidate.exists():
            candidates.append(candidate.resolve())

    try:
        markdown_files = sorted(project_root.glob("*.md"))
    except OSError:
        markdown_files = []
    candidates.extend(path.resolve() for path in markdown_files)

    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        return key
    return None


def _build_run_args(project_path: str, data: dict[str, Any]) -> list[str]:
    """Build a safe default `coder run` invocation for WebUI starts."""
    custom_args = data.get("args")
    if isinstance(custom_args, list) and custom_args:
        return [str(arg) for arg in custom_args if str(arg).strip()]

    args = ["run", "--no-live"]
    project_file = str(data.get("projectFile") or "").strip() or _resolve_project_file(project_path)
    if project_file:
        args.extend(["--project", project_file])

    max_loops = data.get("maxLoops", data.get("max_loops", 3))
    try:
        loops_value = max(1, int(max_loops))
    except (TypeError, ValueError):
        loops_value = 3
    args.extend(["--max-loops", str(loops_value)])

    if bool(data.get("noAgents")):
        args.append("--no-agents")
    if bool(data.get("warmupRefresh")):
        args.append("--warmup-refresh")
    elif bool(data.get("warmup")):
        args.append("--warmup")
    if bool(data.get("parallel")):
        args.append("--parallel")

    max_parallel = data.get("maxParallel", data.get("max_parallel", 0))
    try:
        max_parallel_value = max(0, int(max_parallel))
    except (TypeError, ValueError):
        max_parallel_value = 0
    if max_parallel_value:
        args.extend(["--max-parallel", str(max_parallel_value)])

    workers = str(data.get("workers") or "").strip()
    if workers:
        args.extend(["--workers", workers])

    worker_timeout = data.get("workerTimeout", data.get("worker_timeout", 0))
    try:
        worker_timeout_value = max(0, int(worker_timeout))
    except (TypeError, ValueError):
        worker_timeout_value = 0
    if worker_timeout_value:
        args.extend(["--worker-timeout", str(worker_timeout_value)])

    if bool(data.get("dryRun")):
        args.append("--dry-run")
    return args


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
    """Start the repo-local orchestrator process for a project."""
    cmd = [sys.executable, "-m", "coder.orchestrator"]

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


def _start_monitor_thread(process: subprocess.Popen, project_id: str) -> threading.Thread:
    """Start the background monitor thread for a spawned orchestrator process."""
    monitor_thread = threading.Thread(
        target=_monitor_process,
        args=(process, project_id),
        daemon=True,
    )
    monitor_thread.start()
    return monitor_thread


def _capture_startup_failure(process: subprocess.Popen, wait_seconds: float = 0.4) -> tuple[bool, dict[str, Any] | None]:
    """Wait briefly for immediate bootstrap failures and surface them as API errors."""
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if process.poll() is not None:
            if process.returncode == 0:
                return False, None
            with _run_state._lock:
                logs = list(_run_state.log_buffer)[-10:]
            payload = _run_state.get_status()
            error = logs[-1] if logs else (payload.get("errorMessage") or f"Process exited with code {process.returncode}")
            return True, {
                "success": False,
                "error": error,
                "data": {
                    **payload,
                    "logs": logs,
                },
            }
        time.sleep(0.05)
    return False, None


@bp.route("/status", methods=["GET"])
def get_status() -> Any:
    """Get current orchestrator status.
    
    Query Parameters:
        project: (optional) Filter by project ID
        
    Returns:
        JSON response with current status including canonical state metadata.
    """
    project_id = request.args.get("project")

    runtime_status = _status_from_supervisor(project_id)
    if runtime_status is not None:
        # Ensure stateMetadata is present
        if "stateMetadata" not in runtime_status:
            canonical = normalize_state(runtime_status.get("status"))
            runtime_status["stateMetadata"] = get_state_metadata(canonical)
            runtime_status["canonicalState"] = canonical.value
        return jsonify({
            "success": True,
            "data": runtime_status,
        })

    # Memory-only status - enrich with canonical state
    memory_status = _run_state.get_status()
    canonical = normalize_state(memory_status.get("status"))
    memory_status["stateMetadata"] = get_state_metadata(canonical)
    memory_status["canonicalState"] = canonical.value
    memory_status["isRunning"] = canonical in ACTIVE_STATES
    memory_status["isControllable"] = canonical in CONTROLLABLE_STATES

    return jsonify({
        "success": True,
        "data": memory_status,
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
        
        runtime_status = _status_from_supervisor(project_id, allow_repair=True, persist=True)
        if runtime_status and runtime_status.get("status") in CONTROLLABLE_RUNTIME_STATUSES:
            return jsonify({
                "success": False,
                "error": "Orchestrator is already active for this project",
                "data": runtime_status,
            }), 409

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
        args = _build_run_args(project["path"], data)
        
        # Reset state (thread-safe)
        _run_state.reset_state()
        _run_state.set_running(
            project_id=project_id,
            project_path=project["path"],
            start_time=time.time(),
        )
        _invalidate_supervisor_status_cache(project_id)
        supervisor_snapshot(Path(project["path"]), cfg=load_cfg(), persist=True)
        
        # Start the process
        process = _run_coder_process(project["path"], args)
        _run_state.set_process(process)
        
        # Start monitoring thread
        _start_monitor_thread(process, project_id)
        failed, failure = _capture_startup_failure(process)
        if failed and failure is not None:
            return jsonify(failure), 500
        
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
    
    runtime_status = _status_from_supervisor(project_id, allow_repair=True, persist=True)
    if runtime_status and runtime_status.get("status") in CONTROLLABLE_RUNTIME_STATUSES:
        return jsonify({
            "success": False,
            "error": "Orchestrator is already active for this project",
            "data": runtime_status,
        }), 409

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
    args = _build_run_args(project["path"], data)
    
    # Reset state (thread-safe)
    _run_state.reset_state()
    _run_state.set_running(
        project_id=project_id,
        project_path=project["path"],
        start_time=time.time(),
    )
    _invalidate_supervisor_status_cache(project_id)
    supervisor_snapshot(Path(project["path"]), cfg=load_cfg(), persist=True)
    
    try:
        # Start the process
        process = _run_coder_process(project["path"], args)
        _run_state.set_process(process)
        
        # Start monitoring thread
        _start_monitor_thread(process, project_id)
        failed, failure = _capture_startup_failure(process)
        if failed and failure is not None:
            return jsonify(failure), 500
        
        return jsonify({
            "success": True,
            "message": f"Orchestrator started for project {project_id}",
            "data": _run_state.get_status(),
        }), 201
        
    except Exception as e:
        with _run_state._lock:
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
    project = _get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404

    status = _status_from_supervisor(project["id"], allow_repair=True, persist=True)
    if not status or status["status"] not in ACTIVE_RUNTIME_STATUSES:
        return jsonify({
            "success": False,
            "error": "Orchestrator is not running",
            "data": status or _run_state.get_status(),
        }), 409

    payload = request_pause_run(Path(project["path"]), reason="pause requested via webui", requested_by="webui")
    _invalidate_supervisor_status_cache(project["id"])
    if _run_state.project_id == project["id"]:
        with _run_state._lock:
            _run_state.status = OrchestratorStatus.PAUSED

    return jsonify({
        "success": True,
        "message": "Pause requested",
        "data": {
            "status": "pause-requested",
            "projectId": project["id"],
            "pause": payload,
        },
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
    project = _get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404

    status = _status_from_supervisor(project["id"], allow_repair=True, persist=True)
    current_status = normalize_state(str((status or {}).get("status") or ""))
    if not status or current_status not in RESUMABLE_STATES:
        return jsonify({
            "success": False,
            "error": "Orchestrator is not resumable",
            "data": status or _run_state.get_status(),
        }), 409

    clear_pause_request(Path(project["path"]))
    current = load_current_run(Path(project["path"]))
    _invalidate_supervisor_status_cache(project["id"])
    run_pid = int(current.get("pid") or 0)
    if run_pid and _pid_alive(run_pid):
        return jsonify({
            "success": True,
            "message": "Pause cleared; run will continue from the live process",
            "data": _status_from_supervisor(project["id"], allow_repair=True, persist=True) or _run_state.get_status(),
        })

    args = ["resume", "--no-live"] if current_status == OrchestratorState.PAUSED else ["recover", "--no-live"]
    if current.get("maxLoops"):
        args.extend(["--max-loops", str(current["maxLoops"])])

    _run_state.reset_state()
    _run_state.set_running(
        project_id=project["id"],
        project_path=project["path"],
        start_time=time.time(),
    )
    _invalidate_supervisor_status_cache(project["id"])
    try:
        process = _run_coder_process(project["path"], args)
        _run_state.set_process(process)
        _start_monitor_thread(process, project["id"])
        failed, failure = _capture_startup_failure(process)
        if failed and failure is not None:
            return jsonify(failure), 500
    except Exception as e:
        with _run_state._lock:
            _run_state.status = OrchestratorStatus.ERROR
            _run_state.error_message = str(e)
            _run_state.end_time = time.time()
            _run_state.process = None
        return jsonify({
            "success": False,
            "error": f"Failed to resume orchestrator: {e}",
        }), 500

    return jsonify({
        "success": True,
        "message": "Orchestrator resume started" if current_status == OrchestratorState.PAUSED else "Orchestrator recovery started",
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
    project = _get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404

    status = _status_from_supervisor(project["id"], allow_repair=True, persist=True)
    active = status and status["status"] in CONTROLLABLE_RUNTIME_STATUSES
    if not active and (_run_state.process is None or _run_state.process.poll() is not None):
        return jsonify({
            "success": False,
            "error": "Orchestrator is not running",
            "data": status or _run_state.get_status(),
        }), 409

    if _run_state.project_id == project["id"] and _run_state.process is not None and _run_state.process.poll() is None:
        with _run_state._lock:
            _run_state.request_stop()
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
    else:
        stop_active_run(project_root=Path(project["path"]), stop_boss=True)
    _invalidate_supervisor_status_cache(project["id"])

    data = _status_from_supervisor(project["id"], allow_repair=True, persist=True) or _run_state.get_status()
    previous_status = str(data.get("status") or "")
    data = {
        **data,
        "status": "stopping",
        "isRunning": False,
        "stopRequested": True,
        "previousStatus": previous_status,
    }

    return jsonify({
        "success": True,
        "message": "Stop requested",
        "data": data,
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
    project = _get_project(project_id)

    if project and (_run_state.project_id != project["id"] or not _run_state.log_buffer):
        runtime_logs = _tail_runtime_logs(project["path"], lines)
        runtime_status = _status_from_supervisor(project["id"]) or {}
        return jsonify({
            "success": True,
            "data": {
                "logs": runtime_logs,
                "projectId": project["id"],
                "status": runtime_status.get("status", OrchestratorStatus.IDLE.value),
                "source": "runtime",
            },
        })

    with _run_state._lock:
        if project_id and _run_state.project_id != project_id:
            return jsonify({
                "success": True,
                "data": {"logs": [], "projectId": project_id},
            })
        log_list = list(_run_state.log_buffer)[-lines:] if _run_state.log_buffer else []

    return jsonify({
        "success": True,
        "data": {
            "logs": log_list,
            "projectId": _run_state.project_id,
            "status": _run_state.status.value,
            "source": "memory",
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

    project = _get_project(project_id) if project_id else None
    runtime_status = _status_from_supervisor(project_id) if project_id else None
    runtime_active = bool(runtime_status and runtime_status.get("status") in CONTROLLABLE_RUNTIME_STATUSES)

    # Verify project if specified and no persisted runtime is available
    if project_id and _run_state.project_id != project_id and not runtime_active:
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

    if project and runtime_active and (_run_state.project_id != project["id"] or _run_state.process is None or _run_state.process.poll() is not None):
        def runtime_stream() -> Generator[str, None, None]:
            sent = 0
            idle_cycles = 0
            try:
                while True:
                    logs = _tail_runtime_logs(project["path"], 500)
                    if sent > len(logs):
                        sent = 0
                    for line in logs[sent:]:
                        yield f"data: {json.dumps({'type': 'log', 'message': line})}\n\n"
                    sent = len(logs)

                    current = _status_from_supervisor(project["id"]) or {}
                    yield f"data: {json.dumps({'type': 'status', 'data': current})}\n\n"

                    current_status = str(current.get("status") or OrchestratorStatus.IDLE.value)
                    if current_status not in CONTROLLABLE_RUNTIME_STATUSES:
                        idle_cycles += 1
                    else:
                        idle_cycles = 0

                    if idle_cycles >= 2:
                        yield "data: [DONE]\n\n"
                        break
                    time.sleep(1)
            except GeneratorExit:
                return

        return Response(
            runtime_stream(),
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
