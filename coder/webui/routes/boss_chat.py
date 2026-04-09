"""Boss Chat API routes for Code-Coder WebUI.

This module provides endpoints for chatting with the Boss agent,
including message history and streaming responses via SSE.
"""

from __future__ import annotations

import json
import queue
import threading
import time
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
#   - Limitation: 
#     * In-memory only, lost on server restart
#     * Sessions may grow unbounded without cleanup (see _max_sessions)
#
# _sessions_lock: threading.Lock
#   - Purpose: Protects access to _chat_sessions and _sessions_last_access
#   - Thread-Safety: Yes, standard threading lock
#
# _sessions_last_access: dict[str, float]
#   - Purpose: Tracks last access time per session for TTL cleanup
#   - Thread-Safety: Protected by _sessions_lock
#   - Memory: Cleaned together with _chat_sessions
#
# _max_sessions: int = 100
#   - Purpose: Maximum number of sessions to prevent memory leaks (constant)
#   - Behavior: When exceeded, oldest accessed sessions are removed
#
# _session_ttl: int = 3600
#   - Purpose: Session time-to-live in seconds (1 hour, constant)
#   - Behavior: Sessions inactive longer than TTL are cleaned up
#
# Cleanup Strategy:
#   - Automatic cleanup runs on every _get_chat_session() call
#   - Removes sessions inactive > _session_ttl seconds
#   - If still > _max_sessions, removes oldest by access time
#
# WARNING: For production multi-user deployments, consider using:
#   - Redis with TTL for session storage
#   - Database for persistent chat history
#   - External session store (memcached/redis)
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


# In-memory chat sessions cache with TTL
_chat_sessions: dict[str, ChatSession] = {}
_sessions_lock = threading.Lock()
_sessions_last_access: dict[str, float] = {}
_max_sessions = 100  # Maximum number of sessions to prevent memory leaks
_session_ttl = 3600  # Session TTL in seconds (1 hour)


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


def _get_boss_response(project_id: str, message: str, session: ChatSession) -> Generator[str, None, None]:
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
    from coder.adapters import run_agent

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
    response_text = run_agent(boss, prompt, project_root, timeout=180).strip()
    if not response_text:
        raise RuntimeError("Boss agent returned an empty response")

    for line in response_text.splitlines(keepends=True):
        yield line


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
        }), 400
    
    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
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
    project_id = request.args.get("project")
    
    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: project",
        }), 400
    
    # Get request body
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    message = data.get("message", "").strip()
    
    if not message:
        return jsonify({
            "success": False,
            "error": "Message cannot be empty",
        }), 400
    
    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    # Get session
    session = _get_chat_session(project_id)
    
    # Add user message
    user_msg = session.add_message("user", message)
    _save_chat_message(project_id, "user", message)
    
    # Generate response (placeholder)
    response_chunks = []
    for chunk in _get_boss_response(project_id, message, session):
        response_chunks.append(chunk)
    
    response_text = "".join(response_chunks)
    
    # Add assistant message
    assistant_msg = session.add_message("assistant", response_text)
    _save_chat_message(project_id, "assistant", response_text)
    
    return jsonify({
        "success": True,
        "data": {
            "message": {
                "id": assistant_msg.id,
                "timestamp": assistant_msg.timestamp,
                "role": "assistant",
                "content": response_text,
            },
            "projectId": project_id,
        },
    })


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
    project_id = request.args.get("project")
    message = request.args.get("message", "").strip()
    
    if not project_id:
        def error_stream() -> Generator[str, None, None]:
            yield "data: {\"type\": \"error\", \"message\": \"Missing project parameter\"}\n\n"
            yield "data: [DONE]\n\n"
        
        return Response(
            error_stream(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    
    if not message:
        def error_stream() -> Generator[str, None, None]:
            yield "data: {\"type\": \"error\", \"message\": \"Message cannot be empty\"}\n\n"
            yield "data: [DONE]\n\n"
        
        return Response(
            error_stream(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    
    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        def error_stream() -> Generator[str, None, None]:
            yield f"data: {{\"type\": \"error\", \"message\": \"Project not found: {project_id}\"}}\n\n"
            yield "data: [DONE]\n\n"
        
        return Response(
            error_stream(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    
    # Get session
    session = _get_chat_session(project_id)
    
    def event_stream() -> Generator[str, None, None]:
        """Generate SSE events for chat response."""
        client_disconnected = False
        # Add user message
        user_msg = session.add_message("user", message)
        _save_chat_message(project_id, "user", message)
        
        # Yield user message confirmation
        yield f"data: {json.dumps({'type': 'user_message', 'message': {'id': user_msg.id, 'role': 'user', 'content': message}})}\n\n"

        response_queue: queue.Queue[tuple[str, str | None]] = queue.Queue()
        session._is_generating = True

        def worker() -> None:
            try:
                chunks = list(_get_boss_response(project_id, message, session))
                response_queue.put(("complete", "".join(chunks)))
            except Exception as exc:
                response_queue.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()
        yield f"data: {json.dumps({'type': 'started'})}\n\n"

        try:
            while True:
                try:
                    event_type, payload = response_queue.get(timeout=1.0)
                except queue.Empty:
                    yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"
                    continue

                if event_type == "error":
                    yield f"data: {json.dumps({'type': 'error', 'message': payload or 'Unknown error'})}\n\n"
                    break

                full_response = payload or ""
                for chunk in full_response.splitlines(keepends=True):
                    yield f"data: {json.dumps({'type': 'chunk', 'content': chunk})}\n\n"

                assistant_msg = session.add_message("assistant", full_response)
                _save_chat_message(project_id, "assistant", full_response)
                yield f"data: {json.dumps({'type': 'complete', 'message': {'id': assistant_msg.id, 'role': 'assistant', 'content': full_response}})}\n\n"
                break
        except GeneratorExit:
            client_disconnected = True
            raise
        finally:
            session._is_generating = False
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
        }), 400
    
    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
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
        }), 400
    
    # Verify project exists
    registry = get_registry()
    project = registry.get_project(project_id)
    if not project:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    # Get session status
    session = _get_chat_session(project_id)
    persisted_messages = _sync_session_history(project_id, session)
    
    return jsonify({
        "success": True,
        "data": {
            "projectId": project_id,
            "messageCount": len(persisted_messages),
            "isGenerating": session._is_generating,
        },
    })


@bp.route("/history", methods=["GET"])
def get_history() -> Any:
    """Get chat history for a project.
    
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
            }), 400
        
        # Verify project exists
        registry = get_registry()
        project = registry.get_project(project_id)
        if not project:
            return jsonify({
                "success": False,
                "error": f"Project not found: {project_id}",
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
    try:
        project_id = request.args.get("project")
        
        if not project_id:
            return jsonify({
                "success": False,
                "error": "Missing required parameter: project",
            }), 400
        
        # Get request body
        if not request.is_json:
            return jsonify({
                "success": False,
                "error": "Content-Type must be application/json",
            }), 400
        
        data = request.get_json()
        message = data.get("message", "").strip()
        
        if not message:
            return jsonify({
                "success": False,
                "error": "Message cannot be empty",
            }), 400
        
        # Verify project exists
        registry = get_registry()
        project = registry.get_project(project_id)
        if not project:
            return jsonify({
                "success": False,
                "error": f"Project not found: {project_id}",
            }), 404
        
        # Get session
        session = _get_chat_session(project_id)
        
        # Add user message
        user_msg = session.add_message("user", message)
        _save_chat_message(project_id, "user", message)
        
        # Generate response
        response_chunks = []
        for chunk in _get_boss_response(project_id, message, session):
            response_chunks.append(chunk)
        
        response_text = "".join(response_chunks)
        
        # Add assistant message
        assistant_msg = session.add_message("assistant", response_text)
        _save_chat_message(project_id, "assistant", response_text)
        
        return jsonify({
            "success": True,
            "data": {
                "message": {
                    "id": assistant_msg.id,
                    "timestamp": assistant_msg.timestamp,
                    "role": "assistant",
                    "content": response_text,
                },
                "projectId": project_id,
            },
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500
