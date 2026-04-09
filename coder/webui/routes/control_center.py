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

from coder.control_center import credentials as credentials_mod
from coder.control_center.bridge import sync_cc_to_config
from coder.control_center.credentials import (
    SECRETS_FILE,
    get_credential_store,
)
from coder.control_center.models import DEFAULT_PROVIDERS
from coder.control_center.registry import (
    CC_AGENTS,
    CC_BASE,
    CC_CONFIG,
    CC_PROVIDERS,
    CC_SUBSCRIPTIONS,
    AgentRegistry,
    ProviderRegistry,
    SubscriptionRegistry,
    set_control_center_initialized,
)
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


def _purge_cc_runtime_refs(
    *,
    provider_ids: set[str] | None = None,
    subscription_ids: set[str] | None = None,
    agent_names: set[str] | None = None,
    full_reset: bool = False,
) -> dict[str, Any]:
    from coder.config import load_cfg, save_cfg

    provider_ids = provider_ids or set()
    subscription_ids = subscription_ids or set()
    agent_names = agent_names or set()

    cfg = load_cfg()
    agents = dict(cfg.get("agents") or {})
    roles = dict(cfg.get("roles") or {})
    fallbacks = dict(cfg.get("fallbacks") or {})

    removed_agent_names: set[str] = set()
    if full_reset:
        for name, entry in list(agents.items()):
            if entry.get("_cc_managed") or entry.get("ccProviderId") or entry.get("ccSubscriptionId") or entry.get("ccCredentialRef"):
                removed_agent_names.add(name)
                agents.pop(name, None)
    else:
        for name, entry in list(agents.items()):
            if name in agent_names:
                removed_agent_names.add(name)
                agents.pop(name, None)
                continue
            if provider_ids and str(entry.get("ccProviderId") or "") in provider_ids:
                removed_agent_names.add(name)
                agents.pop(name, None)
                continue
            if subscription_ids and str(entry.get("ccSubscriptionId") or "") in subscription_ids:
                removed_agent_names.add(name)
                agents.pop(name, None)

    if full_reset:
        roles = {}
        fallbacks = {}
    else:
        roles = {key: value for key, value in roles.items() if value not in removed_agent_names}
        fallbacks = {key: value for key, value in fallbacks.items() if value not in removed_agent_names}

    cfg["agents"] = agents
    cfg["roles"] = roles
    cfg["fallbacks"] = fallbacks
    if full_reset:
        cfg.pop("_cc_synced", None)
    save_cfg(cfg)
    return cfg


def _delete_subscription_cascade(subscription_id: str) -> tuple[bool, str | None]:
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    store = get_credential_store()

    subscription = subscription_registry.get(subscription_id)
    if not subscription:
        return False, "Subscription not found"

    agent_names = set()
    for agent in agent_registry.list_by_subscription(subscription_id):
        agent_names.add(agent.name)
        agent_registry.remove(agent.id)

    credential_ref = str(subscription.credential_ref or "").strip()
    if credential_ref:
        store.delete_secret(credential_ref)
    else:
        credential = store.get_by_subscription(subscription_id)
        if credential:
            store.delete_secret(credential.id)

    subscription_registry.remove(subscription_id)
    _purge_cc_runtime_refs(subscription_ids={subscription_id}, agent_names=agent_names)
    return True, None


def _delete_provider_cascade(provider_id: str) -> tuple[bool, str | None]:
    provider_registry = ProviderRegistry()
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    store = get_credential_store()

    provider = provider_registry.get(provider_id)
    if not provider:
        return False, "Provider not found"

    subscription_ids = {subscription.id for subscription in subscription_registry.list_by_provider(provider_id)}
    agent_names = set()
    for subscription_id in subscription_ids:
        for agent in agent_registry.list_by_subscription(subscription_id):
            agent_names.add(agent.name)
            agent_registry.remove(agent.id)

    for credential in store.get_by_provider(provider_id):
        store.delete_secret(credential.id)

    for subscription_id in subscription_ids:
        subscription_registry.remove(subscription_id)

    provider_registry.remove(provider_id)
    _purge_cc_runtime_refs(provider_ids={provider_id}, subscription_ids=subscription_ids, agent_names=agent_names)
    return True, None


def _reset_control_center_state() -> dict[str, Any]:
    for session_id in list(_oauth_sessions.keys()):
        _terminate_oauth_session(session_id)

    _purge_cc_runtime_refs(full_reset=True)

    for path in (CC_PROVIDERS, CC_SUBSCRIPTIONS, CC_AGENTS, CC_CONFIG, SECRETS_FILE):
        try:
            path.unlink(missing_ok=True)
        except Exception:
            pass

    credentials_mod._credential_store = None
    try:
        CC_BASE.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    set_control_center_initialized(False)
    return get_setup_status()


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


@bp.route("/agents/<agent_id>", methods=["DELETE"])
def delete_control_center_agent(agent_id: str) -> Any:
    agent_registry = AgentRegistry()
    agent = agent_registry.get(agent_id)
    if not agent:
        return jsonify({"success": False, "error": "Agent not found"}), 404
    agent_registry.remove(agent_id)
    _purge_cc_runtime_refs(agent_names={agent.name})
    return jsonify({"success": True, "message": f"Removed agent '{agent.name}'"})


@bp.route("/subscriptions/<subscription_id>", methods=["DELETE"])
def delete_control_center_subscription(subscription_id: str) -> Any:
    ok, error = _delete_subscription_cascade(subscription_id)
    if not ok:
        return jsonify({"success": False, "error": error}), 404
    return jsonify({"success": True, "message": "Removed subscription and dependent agents"})


@bp.route("/providers/<provider_id>", methods=["DELETE"])
def delete_control_center_provider(provider_id: str) -> Any:
    ok, error = _delete_provider_cascade(provider_id)
    if not ok:
        return jsonify({"success": False, "error": error}), 404
    return jsonify({"success": True, "message": "Removed provider and dependent subscriptions/agents"})


@bp.route("/reset", methods=["POST"])
def reset_control_center() -> Any:
    if not request.is_json or not bool((request.get_json() or {}).get("confirm")):
        return jsonify({"success": False, "error": "Reset requires explicit confirmation"}), 400
    status = _reset_control_center_state()
    return jsonify({
        "success": True,
        "message": "Control Center has been reset",
        "data": status,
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
    terminated = _terminate_oauth_session(session_id)
    return jsonify({
        "success": True,
        "message": "OAuth session terminated" if terminated else "OAuth session already gone",
        "data": {
            "terminated": bool(terminated),
            "session_id": session_id,
        },
    })
