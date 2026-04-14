"""Boss Chat API routes for Code-Coder WebUI.

This module provides endpoints for chatting with the Boss agent,
including message history, streaming responses via SSE, and async job mode.
"""

from __future__ import annotations

import json
import queue
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Generator

from flask import Blueprint, jsonify, request, Response

from ..services.project_registry import get_registry
from .. import config as webui_config

bp = Blueprint("boss_chat", __name__, url_prefix="/api/boss-chat")

# ============================================================================
# GLOBAL STATE VARIABLES - READ CAREFULLY
# ============================================================================
#
# The following variables hold shared state across all requests.
# They are NOT suitable for multi-user deployments without additional
# synchronization mechanisms.
#
# _chat_sessions: dict[str, ChatSession]
#   - Purpose: In-memory cache of active chat sessions per project
#   - Thread-Safety: PARTIAL - Uses _sessions_lock for dict modifications
#   - Memory: TTL-based cleanup via _cleanup_old_sessions()
#
# _active_jobs: dict[str, BossChatJob]
#   - Purpose: Tracks async job mode operations
#   - Thread-Safety: Protected by _jobs_lock
#
# _cancelled_jobs: set[str]
#   - Purpose: Tracks job IDs that have been cancelled
#   - Thread-Safety: Protected by _jobs_lock
#
# _sessions_lock: threading.Lock
#   - Purpose: Protects access to _chat_sessions and _sessions_last_access
#
# _jobs_lock: threading.Lock
#   - Purpose: Protects access to _active_jobs and _cancelled_jobs
#
# Cleanup Strategy:
#   - Automatic cleanup runs on every _get_chat_session() call
#   - Removes sessions inactive > _session_ttl seconds
#   - If still > _max_sessions, removes oldest by access time
#
# WARNING: For production multi-user deployments, consider using:
#   - Redis with TTL for session storage
#   - Database for persistent chat history
#   - External job queue (Celery/RQ)
# ============================================================================


@dataclass
class ChatMessage:
    """A chat message."""
    timestamp: float
    role: str  # 'user' or 'assistant'
    content: str
    id: str = field(default_factory=lambda: f"{time.time():.6f}")


@dataclass
class ChatSession:
    """Chat session for a project."""
    project_id: str
    messages: list[ChatMessage] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _response_queue: queue.Queue[str] = field(default_factory=queue.Queue)
    _is_generating: bool = False
    _generation_started_at: float | None = None
    _last_generation_duration_ms: int | None = None
    _last_error: str | None = None
    _current_job_id: str | None = None  # Track current async job
    _stream_thread: threading.Thread | None = None

    def try_begin_generation(self, job_id: str | None = None) -> bool:
        """Mark this session as generating unless another request is active."""
        with self._lock:
            if self._is_generating:
                return False
            self._is_generating = True
            self._generation_started_at = time.time()
            self._last_error = None
            self._current_job_id = job_id
            return True

    def end_generation(self, error: str | None = None) -> None:
        """Clear the active generation flag and capture timing/error metadata."""
        with self._lock:
            if self._generation_started_at is not None:
                self._last_generation_duration_ms = int((time.time() - self._generation_started_at) * 1000)
            self._generation_started_at = None
            self._last_error = error
            self._is_generating = False
            self._current_job_id = None

    def cancel_generation(self) -> bool:
        """Cancel the current generation if active."""
        with self._lock:
            if not self._is_generating:
                return False
            self._is_generating = False
            self._generation_started_at = None
            self._last_error = "Cancelled by user"
            self._current_job_id = None
            return True

    def add_message(self, role: str, content: str) -> ChatMessage:
        """Add a message to the session."""
        with self._lock:
            msg = ChatMessage(
                timestamp=time.time(),
                role=role,
                content=content,
            )
            self.messages.append(msg)
            return msg

    def get_messages(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Get messages as dictionaries."""
        with self._lock:
            msgs = self.messages[-limit:] if limit else self.messages
            return [
                {
                    "id": m.id,
                    "timestamp": m.timestamp,
                    "role": m.role,
                    "content": m.content,
                }
                for m in msgs
            ]

    def queue_response_chunk(self, chunk: str) -> None:
        """Queue a response chunk for streaming."""
        self._response_queue.put(chunk)

    def get_response_chunk(self, timeout: float = 0.1) -> str | None:
        """Get a response chunk from the queue."""
        try:
            return self._response_queue.get(timeout=timeout)
        except queue.Empty:
            return None


@dataclass
class BossChatJob:
    """Async job for Boss Chat operations."""
    job_id: str
    project_id: str
    status: str = "pending"  # pending, running, completed, failed, cancelled
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    completed_at: float | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def to_dict(self) -> dict[str, Any]:
        """Convert job to dictionary."""
        with self._lock:
            return {
                "jobId": self.job_id,
                "projectId": self.project_id,
                "status": self.status,
                "result": self.result,
                "error": self.error,
                "createdAt": self.created_at,
                "startedAt": self.started_at,
                "completedAt": self.completed_at,
                "durationMs": self._get_duration_ms(),
            }

    def _get_duration_ms(self) -> int | None:
        """Calculate job duration in milliseconds."""
        if self.started_at is None:
            return None
        end_time = self.completed_at or time.time()
        return int((end_time - self.started_at) * 1000)

    def mark_running(self) -> None:
        """Mark job as running."""
        with self._lock:
            self.status = "running"
            self.started_at = time.time()

    def mark_completed(self, result: dict[str, Any]) -> None:
        """Mark job as completed with result."""
        with self._lock:
            self.status = "completed"
            self.result = result
            self.completed_at = time.time()

    def mark_failed(self, error: str) -> None:
        """Mark job as failed with error."""
        with self._lock:
            self.status = "failed"
            self.error = error
            self.completed_at = time.time()

    def mark_cancelled(self) -> None:
        """Mark job as cancelled."""
        with self._lock:
            self.status = "cancelled"
            self.completed_at = time.time()


# In-memory chat sessions cache with TTL
_chat_sessions: dict[str, ChatSession] = {}
_sessions_lock = threading.Lock()
_sessions_last_access: dict[str, float] = {}
_max_sessions = 100  # Maximum number of sessions to prevent memory leaks
_session_ttl = 3600  # Session TTL in seconds (1 hour)

# Async job tracking
_active_jobs: dict[str, BossChatJob] = {}
_cancelled_jobs: set[str] = set()
_jobs_lock = threading.RLock()
_max_job_age = 3600  # Maximum age of completed jobs before cleanup


def _cleanup_old_sessions() -> None:
    """Remove old sessions to prevent memory leaks."""
    now = time.time()
    with _sessions_lock:
        # Remove expired sessions
        expired = [
            sid for sid, last_access in _sessions_last_access.items()
            if now - last_access > _session_ttl
        ]
        for sid in expired:
            if sid in _chat_sessions:
                del _chat_sessions[sid]
            del _sessions_last_access[sid]

        # If still too many sessions, remove oldest
        if len(_chat_sessions) > _max_sessions:
            sorted_sessions = sorted(
                _sessions_last_access.items(),
                key=lambda x: x[1]
            )
            to_remove = sorted_sessions[:len(sorted_sessions) - _max_sessions]
            for sid, _ in to_remove:
                if sid in _chat_sessions:
                    del _chat_sessions[sid]
                del _sessions_last_access[sid]


def _cleanup_old_jobs() -> None:
    """Remove old completed jobs to prevent memory leaks."""
    now = time.time()
    with _jobs_lock:
        expired = [
            job_id for job_id, job in _active_jobs.items()
            if job.completed_at and (now - job.completed_at) > _max_job_age
        ]
        for job_id in expired:
            del _active_jobs[job_id]
            _cancelled_jobs.discard(job_id)


def _get_chat_session(project_id: str) -> ChatSession:
    """Get or create a chat session for a project."""
    _cleanup_old_sessions()
    with _sessions_lock:
        _sessions_last_access[project_id] = time.time()
        if project_id not in _chat_sessions:
            _chat_sessions[project_id] = ChatSession(project_id=project_id)
        return _chat_sessions[project_id]


def _load_chat_history_from_registry(project_id: str) -> list[ChatMessage]:
    """Load chat history from project registry."""
    registry = get_registry()
    messages = registry.get_chat_history(project_id)

    result = []
    for msg in messages:
        try:
            result.append(ChatMessage(
                timestamp=msg.get("timestamp", time.time()),
                role=msg.get("role", "user"),
                content=msg.get("content", ""),
            ))
        except Exception:
            continue

    return result


def _save_chat_message(project_id: str, role: str, content: str) -> None:
    """Save a chat message to the registry."""
    registry = get_registry()
    registry.save_chat_message(project_id, role, content)


def _serialize_message(message: ChatMessage) -> dict[str, Any]:
    """Serialize a chat message for API responses."""
    return {
        "id": message.id,
        "timestamp": message.timestamp,
        "role": message.role,
        "content": message.content,
    }


def _sync_session_history(project_id: str, session: ChatSession) -> list[ChatMessage]:
    """Synchronize in-memory session state from persisted history when safe."""
    history = _load_chat_history_from_registry(project_id)
    with session._lock:
        if history and not session._is_generating:
            persisted_count = len(history)
            in_memory_count = len(session.messages)
            if persisted_count >= in_memory_count:
                session.messages = history
        return list(session.messages)


def _current_boss_agent_name() -> str | None:
    """Return the currently assigned boss agent name, if configured."""
    try:
        from coder.config import load_cfg

        cfg = load_cfg()
        boss_name = (cfg.get("roles") or {}).get("boss")
        return boss_name or None
    except Exception:
        return None


def _validate_project(project_id: str | None) -> tuple[str | None, Any | None]:
    """Validate project presence and existence."""
    if not project_id:
        return None, (jsonify({
            "success": False,
            "error": "Missing required parameter: project",
            "errorCode": "MISSING_PROJECT",
        }), 400)

    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return None, (jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
            "errorCode": "PROJECT_NOT_FOUND",
        }), 404)

    return project_id, None


def _parse_json_message() -> tuple[str | None, Any | None]:
    """Read and validate a JSON chat message payload."""
    if not request.is_json:
        return None, (jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
            "errorCode": "INVALID_CONTENT_TYPE",
        }), 400)

    data = request.get_json() or {}
    message = data.get("message", "").strip()

    if not message:
        return None, (jsonify({
            "success": False,
            "error": "Message cannot be empty",
            "errorCode": "EMPTY_MESSAGE",
        }), 400)

    return message, None


def _get_boss_response(project_id: str, message: str, session: ChatSession,
                       job_id: str | None = None) -> Generator[str, None, None]:
    """Generate a Boss response using the configured real Boss agent."""
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        raise RuntimeError(f"Project not found: {project_id}")

    project_root = Path(project["path"])
    if not project_root.exists():
        raise RuntimeError(f"Project path not found: {project_root}")

    from coder.config import load_cfg
    import coder.orchestrator as orchestrator_module
    from coder.orchestrator_defs import agent_from_cfg
    from coder.orchestrator_prompts import build_boss_chat_prompt
    from coder.adapters import run_agent, run_codex_chat

    cfg = load_cfg()
    roles = cfg.get("roles", {})
    plan_path = project_root / "Projekt-Plan.md"
    plan = plan_path.read_text(encoding="utf-8", errors="ignore") if plan_path.exists() else None
    system_prompt = build_boss_chat_prompt(project_root, roles, plan)
    context = orchestrator_module._build_boss_chat_context(project_root, roles)
    boss = agent_from_cfg(cfg, "boss", project_root=project_root)

    prompt = f"""{system_prompt}

## KONTEXT

{context}

## USER-NACHRICHT

{message}

## ANTWORT

Antworte direkt, konkret und hilfreich. Wenn du mehrere Punkte hast, nutze eine kurze nummerierte Liste.
"""

    # Check for cancellation before making the call
    if job_id:
        with _jobs_lock:
            if job_id in _cancelled_jobs:
                raise RuntimeError("Job was cancelled")

    if boss.name == "codex":
        response_text = run_codex_chat(boss, prompt, project_root, timeout=180).strip()
    else:
        response_text = run_agent(boss, prompt, project_root, timeout=180).strip()

    # Check for cancellation after the call
    if job_id:
        with _jobs_lock:
            if job_id in _cancelled_jobs:
                raise RuntimeError("Job was cancelled")

    if not response_text:
        raise RuntimeError("Boss agent returned an empty response")

    for line in response_text.splitlines(keepends=True):
        yield line


def _send_message_sync(project_id: str, message: str, job_id: str | None = None) -> Any:
    """Handle a non-streaming boss chat message with single-flight protection."""
    session = _get_chat_session(project_id)
    if not session.try_begin_generation(job_id):
        return jsonify({
            "success": False,
            "error": "Boss chat is already generating a response for this project",
            "errorCode": "ALREADY_GENERATING",
            "isGenerating": True,
        }), 409

    generation_error: str | None = None
    try:
        user_msg = session.add_message("user", message)
        _save_chat_message(project_id, "user", message)

        response_text = "".join(_get_boss_response(project_id, message, session, job_id))
        assistant_msg = session.add_message("assistant", response_text)
        _save_chat_message(project_id, "assistant", response_text)
        duration_ms = None
        if session._generation_started_at is not None:
            duration_ms = int((time.time() - session._generation_started_at) * 1000)

        return jsonify({
            "success": True,
            "data": {
                "userMessage": _serialize_message(user_msg),
                "message": _serialize_message(assistant_msg),
                "durationMs": duration_ms,
                "projectId": project_id,
            },
        })
    except Exception as exc:
        generation_error = str(exc)
        # Provide user-friendly error messages
        error_message = _format_error_message(exc)
        return jsonify({
            "success": False,
            "error": error_message,
            "errorCode": _get_error_code(exc),
            "isGenerating": False,
        }), 500
    finally:
        session.end_generation(generation_error)


def _format_error_message(exc: Exception) -> str:
    """Format exception into user-friendly error message."""
    error_str = str(exc).lower()

    if "timeout" in error_str or "timed out" in error_str:
        return "The Boss agent took too long to respond. Please try again or use async mode for long operations."
    elif "cancelled" in error_str:
        return "The request was cancelled."
    elif "empty response" in error_str:
        return "The Boss agent returned an empty response. Please try again."
    elif "connection" in error_str:
        return "Connection error. Please check your network and try again."
    elif "authentication" in error_str or "auth" in error_str:
        return "Authentication error. Please check your API credentials."
    elif "rate limit" in error_str:
        return "Rate limit exceeded. Please wait a moment and try again."
    else:
        return f"An error occurred: {str(exc)}"


def _get_error_code(exc: Exception) -> str:
    """Get error code for exception."""
    error_str = str(exc).lower()

    if "timeout" in error_str or "timed out" in error_str:
        return "TIMEOUT"
    elif "cancelled" in error_str:
        return "CANCELLED"
    elif "empty response" in error_str:
        return "EMPTY_RESPONSE"
    elif "connection" in error_str:
        return "CONNECTION_ERROR"
    elif "authentication" in error_str or "auth" in error_str:
        return "AUTH_ERROR"
    elif "rate limit" in error_str:
        return "RATE_LIMIT"
    else:
        return "UNKNOWN_ERROR"


# ============================================================================
# API ENDPOINTS
# ============================================================================

@bp.route("", methods=["GET"])
def get_chat_history() -> Any:
    """Get chat history for a project.

    Query Parameters:
        project: Project ID
        limit: (optional) Maximum number of messages (default: 50)

    Returns:
        JSON response with chat messages.
    """
    project_id = request.args.get("project")
    limit = request.args.get("limit", 50, type=int)

    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: project",
            "errorCode": "MISSING_PROJECT",
        }), 400

    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
            "errorCode": "PROJECT_NOT_FOUND",
        }), 404

    # Get or create session
    session = _get_chat_session(project_id)
    _sync_session_history(project_id, session)

    return jsonify({
        "success": True,
        "data": {
            "messages": session.get_messages(limit),
            "projectId": project_id,
        },
    })


@bp.route("/message", methods=["POST"])
def send_message() -> Any:
    """Send a message to Boss and get response (non-streaming).

    Query Parameters:
        project: Project ID

    Request Body:
        - message: The message content
        - context: (optional) Additional context

    Returns:
        JSON response with the Boss's reply.
    """
    project_id, error_response = _validate_project(request.args.get("project"))
    if error_response:
        return error_response

    message, error_response = _parse_json_message()
    if error_response:
        return error_response

    return _send_message_sync(project_id, message)


@bp.route("", methods=["POST"])
def send_message_root() -> Any:
    """Send a message to Boss via root path (alias for /message).

    Query Parameters:
        project: Project ID

    Request Body:
        - message: The message content
        - context: (optional) Additional context

    Returns:
        JSON response with the Boss's reply.
    """
    # Delegate to the main send_message function
    return send_message()


@bp.route("/stream", methods=["GET"])
def stream_chat() -> Response:
    """Stream Boss chat response via Server-Sent Events.

    Query Parameters:
        project: Project ID
        message: The message to send (for GET request)

    Request Body (for POST):
        - message: The message content

    Returns:
        SSE stream of response chunks.
    """
    def error_response(message: str, error_code: str = "UNKNOWN_ERROR") -> Response:
        def error_stream() -> Generator[str, None, None]:
            yield f"data: {json.dumps({'type': 'error', 'message': message, 'errorCode': error_code})}\n\n"
            yield "data: [DONE]\n\n"
        return Response(
            error_stream(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    project_id, project_error = _validate_project(request.args.get("project"))
    if project_error:
        error_data = project_error[0].get_json()
        return error_response(error_data.get("error", "Unknown error"), error_data.get("errorCode", "UNKNOWN_ERROR"))

    message = request.args.get("message", "").strip()
    if not message:
        return error_response("Message cannot be empty", "EMPTY_MESSAGE")

    session = _get_chat_session(project_id)
    if not session.try_begin_generation():
        return error_response(
            "Boss chat is already generating a response for this project",
            "ALREADY_GENERATING"
        )

    def event_stream() -> Generator[str, None, None]:
        """Generate SSE events for chat response."""
        client_disconnected = False
        generation_error: str | None = None
        # Add user message
        user_msg = session.add_message("user", message)
        _save_chat_message(project_id, "user", message)

        yield f"data: {json.dumps({'type': 'user_message', 'message': _serialize_message(user_msg)})}\n\n"

        response_queue: queue.Queue[tuple[str, str | None]] = queue.Queue()

        def worker() -> None:
            try:
                chunks = list(_get_boss_response(project_id, message, session))
                response_queue.put(("complete", "".join(chunks)))
            except Exception as exc:
                response_queue.put(("error", str(exc)))
            finally:
                session._stream_thread = None

        t = threading.Thread(target=worker, daemon=True)
        session._stream_thread = t
        t.start()
        yield f"data: {json.dumps({'type': 'started'})}\n\n"

        try:
            while True:
                try:
                    event_type, payload = response_queue.get(timeout=1.0)
                except queue.Empty:
                    yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"
                    continue

                if event_type == "error":
                    generation_error = payload or "Unknown error"
                    error_code = _get_error_code(Exception(payload or "Unknown error"))
                    formatted_message = _format_error_message(Exception(payload or "Unknown error"))
                    yield f"data: {json.dumps({'type': 'error', 'message': formatted_message, 'errorCode': error_code})}\n\n"
                    break

                full_response = payload or ""
                for chunk in full_response.splitlines(keepends=True):
                    yield f"data: {json.dumps({'type': 'chunk', 'content': chunk})}\n\n"

                assistant_msg = session.add_message("assistant", full_response)
                _save_chat_message(project_id, "assistant", full_response)
                yield f"data: {json.dumps({'type': 'complete', 'message': _serialize_message(assistant_msg)})}\n\n"
                break
        except GeneratorExit:
            client_disconnected = True
            raise
        finally:
            session.end_generation(generation_error)
            if not client_disconnected:
                yield "data: [DONE]\n\n"

    return Response(
        event_stream(),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@bp.route("/jobs", methods=["POST"])
def create_async_job() -> Any:
    """Create an async job for Boss chat (for long-running operations).

    Query Parameters:
        project: Project ID

    Request Body:
        - message: The message content

    Returns:
        JSON response with job ID for polling.
    """
    project_id, error_response = _validate_project(request.args.get("project"))
    if error_response:
        return error_response

    message, error_response = _parse_json_message()
    if error_response:
        return error_response

    # Create job
    job_id = str(uuid.uuid4())
    job = BossChatJob(job_id=job_id, project_id=project_id)

    with _jobs_lock:
        _cleanup_old_jobs()
        _active_jobs[job_id] = job

    # Start async processing
    def process_job() -> None:
        job.mark_running()
        session = _get_chat_session(project_id)

        if not session.try_begin_generation(job_id):
            job.mark_failed("Another generation is already in progress for this project")
            return

        try:
            # Add user message
            user_msg = session.add_message("user", message)
            _save_chat_message(project_id, "user", message)

            # Generate response
            response_text = "".join(_get_boss_response(project_id, message, session, job_id))

            # Check if job was cancelled
            if job_id in _cancelled_jobs:
                job.mark_cancelled()
                _cancelled_jobs.discard(job_id)
                return

            assistant_msg = session.add_message("assistant", response_text)
            _save_chat_message(project_id, "assistant", response_text)

            duration_ms = None
            if job.started_at is not None:
                duration_ms = int((time.time() - job.started_at) * 1000)

            job.mark_completed({
                "userMessage": _serialize_message(user_msg),
                "message": _serialize_message(assistant_msg),
                "durationMs": duration_ms,
                "projectId": project_id,
            })
        except Exception as exc:
            error_message = _format_error_message(exc)
            job.mark_failed(error_message)
        finally:
            session.end_generation(job.error)

    threading.Thread(target=process_job, daemon=True).start()

    return jsonify({
        "success": True,
        "data": {
            "jobId": job_id,
            "status": "pending",
            "projectId": project_id,
        },
    })


@bp.route("/jobs/<job_id>", methods=["GET"])
def get_job_status(job_id: str) -> Any:
    """Get the status of an async job.

    Path Parameters:
        job_id: The job ID returned from POST /jobs

    Query Parameters:
        project: Project ID (for validation)

    Returns:
        JSON response with job status and result if completed.
    """
    project_id = request.args.get("project")
    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: project",
            "errorCode": "MISSING_PROJECT",
        }), 400

    with _jobs_lock:
        job = _active_jobs.get(job_id)

    if not job:
        return jsonify({
            "success": False,
            "error": f"Job not found: {job_id}",
            "errorCode": "JOB_NOT_FOUND",
        }), 404

    if job.project_id != project_id:
        return jsonify({
            "success": False,
            "error": "Job does not belong to this project",
            "errorCode": "JOB_PROJECT_MISMATCH",
        }), 403

    return jsonify({
        "success": True,
        "data": job.to_dict(),
    })


@bp.route("/jobs/<job_id>/cancel", methods=["POST"])
def cancel_job(job_id: str) -> Any:
    """Cancel an async job.

    Path Parameters:
        job_id: The job ID to cancel

    Query Parameters:
        project: Project ID (for validation)

    Returns:
        JSON response confirming cancellation.
    """
    project_id = request.args.get("project")
    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: project",
            "errorCode": "MISSING_PROJECT",
        }), 400

    with _jobs_lock:
        job = _active_jobs.get(job_id)

        if not job:
            return jsonify({
                "success": False,
                "error": f"Job not found: {job_id}",
                "errorCode": "JOB_NOT_FOUND",
            }), 404

        if job.project_id != project_id:
            return jsonify({
                "success": False,
                "error": "Job does not belong to this project",
                "errorCode": "JOB_PROJECT_MISMATCH",
            }), 403

        # Mark job as cancelled
        _cancelled_jobs.add(job_id)
        job.mark_cancelled()

    # Also try to cancel the session generation
    session = _get_chat_session(project_id)
    session.cancel_generation()

    return jsonify({
        "success": True,
        "data": {
            "jobId": job_id,
            "status": "cancelled",
            "message": "Job cancelled successfully",
        },
    })


@bp.route("/cancel", methods=["POST"])
def cancel_current_generation() -> Any:
    """Cancel the current generation for a project.

    Query Parameters:
        project: Project ID

    Returns:
        JSON response confirming cancellation.
    """
    project_id = request.args.get("project")

    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: project",
            "errorCode": "MISSING_PROJECT",
        }), 400

    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
            "errorCode": "PROJECT_NOT_FOUND",
        }), 404

    # Cancel the session generation
    session = _get_chat_session(project_id)
    was_generating = session.cancel_generation()

    return jsonify({
        "success": True,
        "data": {
            "wasGenerating": was_generating,
            "projectId": project_id,
            "message": "Generation cancelled" if was_generating else "No generation was active",
        },
    })


@bp.route("/clear", methods=["POST"])
def clear_history() -> Any:
    """Clear chat history for a project.

    Query Parameters:
        project: Project ID

    Returns:
        JSON response confirming clear.
    """
    project_id = request.args.get("project")

    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: project",
            "errorCode": "MISSING_PROJECT",
        }), 400

    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
            "errorCode": "PROJECT_NOT_FOUND",
        }), 404

    # Clear session
    with _sessions_lock:
        if project_id in _chat_sessions:
            _chat_sessions[project_id].messages = []

    # Clear persisted history
    chat_file = webui_config.CHAT_HISTORY_DIR / f"{project_id}.jsonl"
    try:
        if chat_file.exists():
            chat_file.unlink()
    except Exception as e:
        return jsonify({
            "success": False,
            "error": f"Failed to clear history: {e}",
            "errorCode": "CLEAR_FAILED",
        }), 500

    return jsonify({
        "success": True,
        "message": "Chat history cleared",
        "projectId": project_id,
    })


@bp.route("/status", methods=["GET"])
def get_chat_status() -> Any:
    """Get chat status for a project.

    Query Parameters:
        project: Project ID

    Returns:
        JSON response with chat status.
    """
    project_id = request.args.get("project")

    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: project",
            "errorCode": "MISSING_PROJECT",
        }), 400

    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
            "errorCode": "PROJECT_NOT_FOUND",
        }), 404

    # Get session status
    session = _get_chat_session(project_id)
    persisted_messages = _sync_session_history(project_id, session)

    elapsed_generation_ms = None
    if session._generation_started_at is not None:
        elapsed_generation_ms = max(0, int((time.time() - session._generation_started_at) * 1000))

    return jsonify({
        "success": True,
        "data": {
            "projectId": project_id,
            "messageCount": len(persisted_messages),
            "isGenerating": session._is_generating,
            "bossAgent": _current_boss_agent_name(),
            "generationStartedAt": session._generation_started_at,
            "elapsedGenerationMs": elapsed_generation_ms,
            "lastGenerationDurationMs": session._last_generation_duration_ms,
            "lastError": session._last_error,
            "currentJobId": session._current_job_id,
        },
    })


@bp.route("/history", methods=["GET"])
def get_history() -> Any:
    """Get chat history for a project (alias for root GET).

    Query Parameters:
        project: Project ID
        limit: (optional) Maximum number of messages (default: 50)

    Returns:
        JSON response with chat messages.
    """
    try:
        project_id = request.args.get("project")
        limit = request.args.get("limit", 50, type=int)

        if not project_id:
            return jsonify({
                "success": False,
                "error": "Missing required parameter: project",
                "errorCode": "MISSING_PROJECT",
            }), 400

        # Verify project exists
        registry = get_registry()
        project = registry.get_project(project_id)
        if not project:
            return jsonify({
                "success": False,
                "error": f"Project not found: {project_id}",
                "errorCode": "PROJECT_NOT_FOUND",
            }), 404

        # Get or create session
        session = _get_chat_session(project_id)
        _sync_session_history(project_id, session)

        return jsonify({
            "success": True,
            "data": {
                "messages": session.get_messages(limit),
                "projectId": project_id,
            },
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
            "errorCode": "INTERNAL_ERROR",
        }), 500


@bp.route("/send", methods=["POST"])
def send_message_api() -> Any:
    """Send a message to Boss (alias for /message endpoint).

    Query Parameters:
        project: Project ID

    Request Body:
        - message: The message content
        - context: (optional) Additional context

    Returns:
        JSON response with the Boss's reply.
    """
    project_id, error_response = _validate_project(request.args.get("project"))
    if error_response:
        return error_response

    message, error_response = _parse_json_message()
    if error_response:
        return error_response

    try:
        return _send_message_sync(project_id, message)
    except Exception as e:
        return jsonify({
            "success": False,
            "error": _format_error_message(e),
            "errorCode": _get_error_code(e),
        }), 500
