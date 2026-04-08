"""Control Center API routes for Code-Coder WebUI."""

from __future__ import annotations

import os
import pty
import select
import shlex
import signal
import subprocess
import threading
import time
import uuid
from typing import Any

from flask import Blueprint, jsonify, request

from coder.control_center.bridge import sync_cc_to_config
from coder.control_center.models import DEFAULT_PROVIDERS
from coder.control_center.registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry
from coder.control_center.setup import (
    _default_claude_runner_user,
    _oauth_login_commands,
    _resolve_cli_path,
    get_setup_status,
    probe_oauth_login,
    run_setup_wizard,
)

bp = Blueprint("control_center", __name__, url_prefix="/api/control-center")

_oauth_sessions: dict[str, dict[str, Any]] = {}
_oauth_sessions_lock = threading.Lock()
_OAUTH_SESSION_TTL_SECONDS = 1800
_OAUTH_MAX_INPUT_BYTES = 1024


def _serialize_catalog_providers() -> list[dict[str, Any]]:
    providers: list[dict[str, Any]] = []
    for provider in DEFAULT_PROVIDERS:
        providers.append({
            "id": provider.id,
            "name": provider.name,
            "display_name": provider.display_name,
            "auth_types": [auth.value for auth in provider.auth_types],
            "supported_roles": [role.value for role in provider.supported_roles],
            "api_base_url": provider.api_base_url,
        })
    return providers


def _cleanup_oauth_sessions() -> None:
    cutoff = time.time() - _OAUTH_SESSION_TTL_SECONDS
    expired_sessions: list[dict[str, Any]] = []
    with _oauth_sessions_lock:
        for session_id, session in list(_oauth_sessions.items()):
            if session.get("created_at", 0) >= cutoff:
                continue
            expired_sessions.append(dict(session))
            _oauth_sessions.pop(session_id, None)
    for session in expired_sessions:
        _terminate_oauth_process(session)


def _terminate_oauth_process(session: dict[str, Any]) -> None:
    process = session.get("process")
    if process and process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=5)
        except Exception:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except Exception:
                pass
    try:
        os.close(session["master_fd"])
    except (KeyError, OSError, TypeError):
        pass


def _build_oauth_session(provider_id: str) -> tuple[dict[str, Any] | None, str | None]:
    commands = _oauth_login_commands(provider_id)
    if not commands:
        return None, f"OAuth login not supported for provider: {provider_id}"

    cli_path = _resolve_cli_path(commands["cli"])
    if not cli_path:
        return None, f"CLI not found: {commands['cli']}"

    runner_user = _default_claude_runner_user() if provider_id in ("kimi", "gemini") else None
    login_args = list(commands["login_args"])
    if runner_user:
        command = ["sudo", "-u", runner_user, cli_path, *login_args]
        command_display = f"sudo -u {runner_user} {shlex.join([cli_path, *login_args])}"
    else:
        command = [cli_path, *login_args]
        command_display = shlex.join(command)

    return {
        "provider_id": provider_id,
        "hint": commands["hint"],
        "command": command,
        "command_display": command_display,
        "runner_user": runner_user,
    }, None


def _oauth_reader(session_id: str) -> None:
    while True:
        with _oauth_sessions_lock:
            session = _oauth_sessions.get(session_id)
            if not session:
                return
            master_fd = session["master_fd"]
            process = session["process"]
        try:
            ready, _, _ = select.select([master_fd], [], [], 0.5)
        except (OSError, ValueError):
            ready = []
        if ready:
            _drain_oauth_output(session_id, master_fd)
        return_code = process.poll()
        if return_code is not None:
            with _oauth_sessions_lock:
                live = _oauth_sessions.get(session_id)
                if not live:
                    return
                live["running"] = False
                live["returncode"] = return_code
                live["updated_at"] = time.time()
            deadline = time.time() + 1.0
            while time.time() < deadline:
                if not _drain_oauth_output(session_id, master_fd):
                    break
                time.sleep(0.05)
            return


def _drain_oauth_output(session_id: str, master_fd: int) -> bool:
    drained_any = False
    while True:
        try:
            ready, _, _ = select.select([master_fd], [], [], 0)
        except (OSError, ValueError):
            return drained_any
        if not ready:
            return drained_any
        try:
            chunk = os.read(master_fd, 4096)
        except BlockingIOError:
            return drained_any
        except OSError:
            return drained_any
        if not chunk:
            return drained_any
        drained_any = True
        text = chunk.decode("utf-8", errors="replace")
        with _oauth_sessions_lock:
            live = _oauth_sessions.get(session_id)
            if not live:
                return drained_any
            live["output"] = (live.get("output", "") + text)[-50000:]
            live["updated_at"] = time.time()


def _start_oauth_session(provider_id: str) -> tuple[dict[str, Any] | None, str | None]:
    _cleanup_oauth_sessions()
    session_id = str(uuid.uuid4())
    session = {
        "id": session_id,
        "provider_id": provider_id,
        "hint": "Starting OAuth login...",
        "command_display": "",
        "runner_user": None,
        "process": None,
        "master_fd": None,
        "created_at": time.time(),
        "updated_at": time.time(),
        "running": True,
        "returncode": None,
        "verified": False,
        "output": "",
        "_pending": True,
    }
    with _oauth_sessions_lock:
        for existing in _oauth_sessions.values():
            if existing.get("provider_id") == provider_id and existing.get("running"):
                return existing, None
        _oauth_sessions[session_id] = session
    session_plan, error = _build_oauth_session(provider_id)
    if error:
        with _oauth_sessions_lock:
            _oauth_sessions.pop(session_id, None)
        return None, error

    master_fd, slave_fd = pty.openpty()
    try:
        process = subprocess.Popen(
            session_plan["command"],
            stdin=slave_fd,
            stdout=slave_fd,
            stderr=slave_fd,
            close_fds=True,
            start_new_session=True,
        )
    except Exception as exc:
        os.close(master_fd)
        os.close(slave_fd)
        with _oauth_sessions_lock:
            _oauth_sessions.pop(session_id, None)
        return None, str(exc)
    os.close(slave_fd)
    os.set_blocking(master_fd, False)

    with _oauth_sessions_lock:
        live = _oauth_sessions.get(session_id)
        if not live:
            _terminate_oauth_process({"process": process, "master_fd": master_fd})
            return None, "OAuth session startup aborted"
        live.update({
            "hint": session_plan["hint"],
            "command_display": session_plan["command_display"],
            "runner_user": session_plan["runner_user"],
            "process": process,
            "master_fd": master_fd,
            "updated_at": time.time(),
            "_pending": False,
        })
        session = dict(live)

    reader = threading.Thread(target=_oauth_reader, args=(session_id,), daemon=True)
    reader.start()
    with _oauth_sessions_lock:
        live = _oauth_sessions.get(session_id)
        if live:
            live["reader"] = reader
            session = dict(live)
    return session, None


def _serialize_oauth_session(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": session["id"],
        "provider_id": session["provider_id"],
        "hint": session.get("hint", ""),
        "command_display": session.get("command_display", ""),
        "runner_user": session.get("runner_user"),
        "running": bool(session.get("running")),
        "returncode": session.get("returncode"),
        "verified": bool(session.get("verified")),
        "output": session.get("output", ""),
        "created_at": session.get("created_at"),
        "updated_at": session.get("updated_at"),
    }


def _get_oauth_session(session_id: str) -> dict[str, Any] | None:
    _cleanup_oauth_sessions()
    with _oauth_sessions_lock:
        session = _oauth_sessions.get(session_id)
        return dict(session) if session else None


def _send_oauth_session_input(session_id: str, text: str) -> tuple[bool, str | None]:
    with _oauth_sessions_lock:
        session = _oauth_sessions.get(session_id)
        if not session:
            return False, "OAuth session not found"
        if not session.get("running"):
            return False, "OAuth session is no longer running"
        master_fd = session["master_fd"]
    try:
        os.write(master_fd, text.encode("utf-8"))
        with _oauth_sessions_lock:
            live = _oauth_sessions.get(session_id)
            if live:
                live["updated_at"] = time.time()
        return True, None
    except (BlockingIOError, OSError) as exc:
        return False, str(exc)


def _verify_oauth_session(session_id: str) -> tuple[dict[str, Any] | None, str | None]:
    session = _get_oauth_session(session_id)
    if not session:
        return None, "OAuth session not found"
    ok, detail = probe_oauth_login(session["provider_id"])
    with _oauth_sessions_lock:
        live = _oauth_sessions.get(session_id)
        if not live:
            return None, "OAuth session not found"
        live["verified"] = bool(ok)
        live["verification_detail"] = detail
        live["updated_at"] = time.time()
        return dict(live), None


def _terminate_oauth_session(session_id: str) -> bool:
    with _oauth_sessions_lock:
        session = _oauth_sessions.pop(session_id, None)
    if not session:
        return False
    _terminate_oauth_process(session)
    return True


@bp.route("/status", methods=["GET"])
def control_center_status() -> Any:
    """Return Control Center status and current entities for the WebUI."""
    status = get_setup_status()
    providers_detail: list[dict[str, Any]] = []
    subscriptions_detail: list[dict[str, Any]] = []
    agents_detail: list[dict[str, Any]] = []
    if status.get("initialized"):
        provider_registry = ProviderRegistry()
        subscription_registry = SubscriptionRegistry()
        agent_registry = AgentRegistry()
        all_subscriptions = subscription_registry.list_all()
        subscribed_provider_ids = {s.provider_id for s in all_subscriptions}
        providers_detail = [
            p.to_dict() for p in provider_registry.list_all()
            if p.id in subscribed_provider_ids
        ]
        subscriptions_detail = [s.to_dict() for s in all_subscriptions]
        agents_detail = [agent.to_dict() for agent in agent_registry.list_all()]

    return jsonify({
        "success": True,
        "data": {
            **status,
            "providers_detail": providers_detail,
            "subscriptions_detail": subscriptions_detail,
            "agents_detail": agents_detail,
            "catalog": {
                "providers": _serialize_catalog_providers(),
                "roles": ["boss", "coder", "verifier", "fallback"],
            },
        },
    })


@bp.route("/catalog", methods=["GET"])
def control_center_catalog() -> Any:
    """Return static provider/role catalog data used by the setup UI."""
    return jsonify({
        "success": True,
        "data": {
            "providers": _serialize_catalog_providers(),
            "roles": ["boss", "coder", "verifier", "fallback"],
        },
    })


@bp.route("/setup", methods=["POST"])
def setup_control_center() -> Any:
    """Create or update a minimal Control Center setup via WebUI."""
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400

    data = request.get_json() or {}
    provider_id = str(data.get("provider_id") or "").strip()
    agent_name = str(data.get("agent_name") or "").strip()
    agent_role = str(data.get("agent_role") or "").strip()
    subscription_name = str(data.get("subscription_name") or "default").strip() or "default"
    model = str(data.get("model") or "")
    api_key = str(data.get("api_key") or "")
    oauth_session_id = str(data.get("oauth_session_id") or "").strip()
    oauth_verified = False
    strict = bool(data.get("strict", False))

    if not provider_id:
        return jsonify({"success": False, "error": "Missing required field: provider_id"}), 400
    if not agent_name:
        return jsonify({"success": False, "error": "Missing required field: agent_name"}), 400
    if not agent_role:
        return jsonify({"success": False, "error": "Missing required field: agent_role"}), 400

    if oauth_session_id:
        session = _get_oauth_session(oauth_session_id)
        if not session:
            return jsonify({"success": False, "error": "OAuth session not found"}), 400
        if session.get("provider_id") != provider_id:
            return jsonify({"success": False, "error": "OAuth session provider mismatch"}), 400
        oauth_verified = bool(session.get("verified"))
        if not oauth_verified:
            return jsonify({"success": False, "error": "OAuth session not verified yet"}), 400

    result = run_setup_wizard(
        interactive=False,
        provider_id=provider_id,
        subscription_name=subscription_name,
        agent_name=agent_name,
        agent_role=agent_role,
        model=model or None,
        api_key=api_key or None,
        oauth_verified=oauth_verified,
        strict=strict,
    )
    if result.get("success") and oauth_session_id:
        _terminate_oauth_session(oauth_session_id)
    status_code = 200 if result.get("success") else 400
    return jsonify({
        "success": bool(result.get("success")),
        "data": result,
        "message": "Control Center configured" if result.get("success") else "Control Center setup failed",
    }), status_code


@bp.route("/sync", methods=["POST"])
def sync_control_center() -> Any:
    """Force a Control Center to main config sync."""
    config = sync_cc_to_config()
    return jsonify({
        "success": True,
        "data": {
            "roles": config.get("roles", {}),
            "agents": sorted((config.get("agents") or {}).keys()),
        },
    })


@bp.route("/oauth/start", methods=["POST"])
def start_oauth_login() -> Any:
    if not request.is_json:
        return jsonify({"success": False, "error": "Content-Type must be application/json"}), 400
    provider_id = str((request.get_json() or {}).get("provider_id") or "").strip()
    if not provider_id:
        return jsonify({"success": False, "error": "Missing required field: provider_id"}), 400

    session, error = _start_oauth_session(provider_id)
    if error:
        return jsonify({"success": False, "error": error}), 400
    return jsonify({"success": True, "data": _serialize_oauth_session(session)})


@bp.route("/oauth/<session_id>", methods=["GET"])
def oauth_session_status(session_id: str) -> Any:
    session = _get_oauth_session(session_id)
    if not session:
        return jsonify({"success": False, "error": "OAuth session not found"}), 404
    return jsonify({"success": True, "data": _serialize_oauth_session(session)})


@bp.route("/oauth/<session_id>/input", methods=["POST"])
def oauth_session_input(session_id: str) -> Any:
    if not request.is_json:
        return jsonify({"success": False, "error": "Content-Type must be application/json"}), 400
    text = str((request.get_json() or {}).get("text") or "")
    if not text:
        return jsonify({"success": False, "error": "Missing required field: text"}), 400
    if len(text.encode("utf-8")) > _OAUTH_MAX_INPUT_BYTES:
        return jsonify({"success": False, "error": "Input too long"}), 400
    ok, error = _send_oauth_session_input(session_id, text)
    if not ok:
        status = 404 if error == "OAuth session not found" else 400
        return jsonify({"success": False, "error": error}), status
    session = _get_oauth_session(session_id)
    return jsonify({"success": True, "data": _serialize_oauth_session(session)})


@bp.route("/oauth/<session_id>/verify", methods=["POST"])
def oauth_session_verify(session_id: str) -> Any:
    session, error = _verify_oauth_session(session_id)
    if error:
        return jsonify({"success": False, "error": error}), 404
    return jsonify({
        "success": True,
        "data": {
            **_serialize_oauth_session(session),
            "verification_detail": session.get("verification_detail", ""),
        },
    })


@bp.route("/oauth/<session_id>", methods=["DELETE"])
def oauth_session_cancel(session_id: str) -> Any:
    if not _terminate_oauth_session(session_id):
        return jsonify({"success": False, "error": "OAuth session not found"}), 404
    return jsonify({"success": True, "message": "OAuth session terminated"})
