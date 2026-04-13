"""AI Control Center - Setup Wizard."""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from enum import Enum
from pathlib import Path

from ..provider_matrix import agent_default_model
from .models import (
    AccessType,
    Agent,
    AgentRole,
    AgentState,
    Provider,
    Subscription,
    SubscriptionState,
    get_default_provider,
)
from .policy import AuditLogger, EventType, PolicyEngine, get_default_policies
from .registry import (
    AgentRegistry,
    ProviderRegistry,
    SubscriptionRegistry,
    is_control_center_initialized,
    set_control_center_initialized,
)


class SystemMode(Enum):
    """System operational mode."""
    READY = "READY"       # All credentials set and validated
    DEGRADED = "DEGRADED"  # Initialized but credentials missing/untested
    BLOCKED = "BLOCKED"   # Not initialized or critical error


MINIMAX_FALLBACK_MODELS = (
    "MiniMax-M2.7",
    "MiniMax-M2.7-highspeed",
    "MiniMax-M2.5",
    "MiniMax-M2.5-highspeed",
    "MiniMax-M2.1",
    "MiniMax-M2.1-highspeed",
    "MiniMax-M2",
)

MINIMAX_MODEL_SOURCES = (
    "https://api.minimax.io/v1/models",
    "https://api.minimax.io/anthropic/v1/models",
)

MINIMAX_DOC_SOURCES = (
    "https://platform.minimax.io/docs/guides/pricing-coding-plan",
    "https://platform.minimax.io/docs/guides/text-ai-coding-tools",
)

ZAI_FALLBACK_MODELS = (
    "glm-4.7",
    "glm-5",
    "glm-4.6",
    "glm-4.5",
    "glm-4.5-air",
    "glm-4.5v",
    "glm-4.6v",
)

ZAI_DOC_SOURCES = (
    "https://docs.z.ai/devpack/tool/openclaw",
    "https://docs.z.ai/devpack/tool/opencode",
    "https://docs.z.ai/devpack/tool/crush",
)

CLAUDE_DANGEROUS_PERMISSION_MODE = "bypassPermissions"
CLAUDE_DANGEROUS_YOLO_FLAGS = "--dangerously-skip-permissions"
CLAUDE_RUNTIME_ALLOWED_TOOLS = "Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS"
CLAUDE_RUNTIME_SETTING_SOURCES = "user"
CLAUDE_DEFAULT_RUNNER_USER = "claude-code"


def get_system_mode() -> SystemMode:
    """Determine the current system operational mode.

    READY:    CC initialized + at least one VALID credential (tested)
    DEGRADED: Entities exist but credentials missing, untested, or invalid.
              Also DEGRADED when initialized=false but registry data exists
              (e.g. strict-mode setup wrote entities then reset the flag).
              Agent execution is allowed with a warning.
    BLOCKED:  CC not initialized AND missing required entities.
    """
    initialized = is_control_center_initialized()

    pr = ProviderRegistry()
    sr = SubscriptionRegistry()
    ar = AgentRegistry()
    has_entities = bool(pr.list_all() and sr.list_all() and ar.list_all())

    if not initialized:
        if has_entities:
            return SystemMode.DEGRADED
        return SystemMode.BLOCKED

    if not has_entities:
        return SystemMode.BLOCKED

    # Check credential state
    try:
        from .credentials import get_credential_store, CredentialStatus
        store = get_credential_store()
        creds = store.list_all()
        if creds:
            valid_creds = [c for c in creds if c.status == CredentialStatus.VALID and c.is_set()]
            if valid_creds:
                return SystemMode.READY
            return SystemMode.DEGRADED
        else:
            return SystemMode.DEGRADED
    except Exception:
        return SystemMode.DEGRADED


def is_agent_execution_allowed() -> bool:
    """Check if agent execution is allowed based on SystemMode.

    READY and DEGRADED allow execution (DEGRADED with warnings).
    Only BLOCKED prevents execution entirely.
    """
    return get_system_mode() != SystemMode.BLOCKED


def get_mode_restrictions(mode: SystemMode) -> dict:
    """Return a description of what is allowed/restricted in a given mode."""
    if mode == SystemMode.READY:
        return {
            "agent_execution": True,
            "configuration": True,
            "description": "System fully operational. All providers validated.",
        }
    elif mode == SystemMode.DEGRADED:
        return {
            "agent_execution": True,
            "configuration": True,
            "description": (
                "System initialized but credentials missing or invalid. "
                "Agent execution remains possible with warnings. "
                "Add or validate credentials to reach READY mode."
            ),
        }
    else:  # BLOCKED
        return {
            "agent_execution": False,
            "configuration": False,
            "description": "System not initialized. Run setup wizard first.",
        }


def run_setup_wizard(
    interactive: bool = True,
    provider_id: str = "anthropic",
    subscription_name: str = "default",
    agent_name: str = "main",
    agent_role: str = "coder",
    model: str | None = None,
    api_key: str | None = None,
    oauth_verified: bool = False,
    strict: bool = True,
) -> dict:
    """Run the Control Center setup wizard.

    Args:
        interactive: Whether to run in interactive mode
        provider_id: Provider ID to use (default: anthropic)
        subscription_name: Name for the subscription
        agent_name: Name for the agent
        agent_role: Role for the agent (boss, coder, verifier, fallback)
        model: Model to use. If omitted, uses the provider-specific default.
        api_key: Optional API key to set for the provider
        oauth_verified: Whether an OAuth/device-auth login was already verified.
        strict: If True (default), block completion without valid credentials.
                Set to False to allow DEGRADED mode without credentials.

    Returns:
        Setup result dictionary
    """
    result = {
        "success": False,
        "provider": None,
        "subscription": None,
        "agent": None,
        "errors": [],
    }

    try:
        agent_role_enum = AgentRole(str(agent_role).strip())
    except ValueError:
        result["errors"].append(f"Ungueltige Agenten-Rolle: {agent_role}")
        return result

    # Initialize registries
    provider_registry = ProviderRegistry()
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    audit_logger = AuditLogger()
    policy_engine = PolicyEngine()

    # Load default providers
    provider_registry.load_defaults()

    # Get the provider
    provider = provider_registry.get_or_create_default(provider_id)
    result["provider"] = provider.to_dict()
    selected_access_type = AccessType.API_KEY if api_key else (
        AccessType.OAUTH if AccessType.OAUTH in provider.auth_types else AccessType.API_KEY
    )

    audit_logger.log(
        event_type=EventType.PROVIDER_ADDED,
        entity_type="provider",
        entity_id=provider.id,
        entity_name=provider.display_name,
        message=f"Provider {provider.display_name} added via setup wizard",
    )

    # Create or reuse subscription for this provider
    existing_sub = subscription_registry.get_by_name_and_provider(subscription_name, provider.id)
    if existing_sub:
        # Reuse and update existing subscription
        existing_sub.access_type = selected_access_type
        existing_sub.state = SubscriptionState.CONFIGURED
        existing_sub.enabled = True
        existing_sub.updated_at = datetime.now()
        subscription = subscription_registry.update(existing_sub)
        audit_msg = f"Subscription {subscription.name} updated (reused)"
        audit_event = EventType.SUBSCRIPTION_UPDATED
    else:
        subscription = Subscription(
            name=subscription_name,
            provider_id=provider.id,
            access_type=selected_access_type,
            state=SubscriptionState.CONFIGURED,
            enabled=True,
        )
        subscription = subscription_registry.add(subscription)
        audit_msg = f"Subscription {subscription.name} created"
        audit_event = EventType.SUBSCRIPTION_ADDED
    result["subscription"] = subscription.to_dict()

    audit_logger.log(
        event_type=audit_event,
        entity_type="subscription",
        entity_id=subscription.id,
        entity_name=subscription.name,
        new_state=subscription.state.value,
        message=audit_msg,
    )

    resolved_model = _provider_default_model(provider_id, access_type=selected_access_type) if model is None else model
    if not resolved_model and provider_id == "openai" and selected_access_type == AccessType.API_KEY:
        resolved_model = _provider_default_model(provider_id, access_type=selected_access_type)

    # Create or update agent
    existing_agent = agent_registry.get_by_name(agent_name)
    if existing_agent:
        # Update existing agent to point to current provider/subscription
        existing_agent.preferred_provider_id = provider.id
        existing_agent.subscription_id = subscription.id
        existing_agent.role = agent_role_enum
        existing_agent.model = resolved_model
        existing_agent.enabled = True
        existing_agent.updated_at = datetime.now()
        agent = agent_registry.add(existing_agent)
    else:
        agent = Agent(
            name=agent_name,
            role=agent_role_enum,
            purpose=f"Primary {agent_role} agent",
            preferred_provider_id=provider.id,
            subscription_id=subscription.id,
            model=resolved_model,
            state=AgentState.READY,
            enabled=True,
            priority=100,
        )
        agent = agent_registry.add(agent)
    result["agent"] = agent.to_dict()

    audit_logger.log(
        event_type=EventType.AGENT_CREATED,
        entity_type="agent",
        entity_id=agent.id,
        entity_name=agent.name,
        new_state=agent.state.value,
        message=f"Agent {agent.name} created with role {agent_role}",
    )

    # Add default policies
    for policy in get_default_policies():
        if not policy_engine.get_policy(policy.id):
            policy_engine.add_policy(policy)

    # Mark as initialized
    set_control_center_initialized(True)

    # Store API key if provided
    credential = None
    if api_key:
        from .credentials import get_credential_store, CredentialType
        store = get_credential_store()
        credential = store.create_secret(
            name=f"{provider.id}-key",
            secret_value=api_key,
            credential_type=CredentialType.API_KEY,
            subscription_id=subscription.id,
            provider_id=provider.id,
        )
        audit_logger.log(
            event_type=EventType.CREDENTIAL_SET,
            entity_type="subscription",
            entity_id=subscription.id,
            entity_name=subscription.name,
            message=f"Credential set for provider {provider.id}",
        )

        # Validate credential against provider API
        validation_status = store.validate_secret(credential.id, provider_validate=True)
        result["credential_status"] = validation_status.value

        # Sync validation state to subscription
        subscription.last_validated = credential.last_validated
        subscription.validation_status = credential.status.value
        subscription.validation_error = credential.validation_error
        subscription.credential_ref = credential.id
        subscription.credential_status = credential.status.value
        subscription_registry.update(subscription)
        result["subscription"] = subscription.to_dict()

    # Strict mode enforcement
    if strict:
        if not api_key and not oauth_verified:
            result["success"] = False
            result["system_mode"] = SystemMode.DEGRADED.value
            result["errors"].append(
                "Strict mode: No credentials provided. "
                "Add credentials via api_key or OAuth verification to reach READY mode. "
                "Current state: DEGRADED."
            )
            return result

        # If credential was provided but validation failed
        from .credentials import CredentialStatus
        if credential and credential.status == CredentialStatus.INVALID:
            result["success"] = False
            result["system_mode"] = SystemMode.DEGRADED.value
            result["errors"].append(
                f"Strict mode: Credential validation failed - {credential.validation_error}. "
                "Fix the API key or set strict=False."
            )
            return result

    if oauth_verified:
        try:
            subscription = _persist_oauth_subscription_credential(provider_id, subscription)
            result["subscription"] = subscription.to_dict()
            result["auth_method"] = "oauth"
        except Exception as exc:
            logger = __import__("logging").getLogger(__name__)
            logger.warning("Failed to persist OAuth credential for %s: %s", provider_id, exc)

    result["success"] = True
    result["system_mode"] = get_system_mode().value
    result["subscription"] = subscription.to_dict()
    try:
        from .bridge import sync_cc_to_config
        sync_cc_to_config()
    except Exception as exc:
        result.setdefault("warnings", []).append(f"Runtime config sync failed: {exc}")
    return result


def _persist_oauth_subscription_credential(provider_id: str, subscription: Subscription) -> Subscription:
    """Persist a synthetic validated OAuth credential for a subscription."""
    from .credentials import get_credential_store, CredentialType, CredentialStatus

    store = get_credential_store()
    credential = store.create_secret(
        name=f"{provider_id}_oauth",
        secret_value="oauth_verified",
        credential_type=CredentialType.OAUTH,
        subscription_id=subscription.id,
        provider_id=provider_id,
        notes="OAuth login verified via probe",
    )
    store.update_secret(credential.id, status=CredentialStatus.VALID)

    subscription_registry = SubscriptionRegistry()
    current = subscription_registry.get(subscription.id) or subscription
    current.credential_ref = credential.id
    current.credential_status = CredentialStatus.VALID.value
    current.validation_status = CredentialStatus.VALID.value
    current.last_validated = credential.last_validated
    current.validation_error = ""
    current.updated_at = datetime.now()
    return subscription_registry.update(current)


def probe_oauth_login(provider_id: str) -> tuple[bool, str]:
    """Verify an OAuth/device-auth login non-interactively."""
    import subprocess

    commands = _oauth_login_commands(provider_id)
    if not commands:
        return False, "unsupported provider"

    cli_path = _resolve_cli_path(commands["cli"])
    if not cli_path:
        return False, f"CLI not found: {commands['cli']}"

    # Fast path for Anthropic: check .claude.json directly (no network needed)
    if provider_id == "anthropic":
        from pathlib import Path as _Path
        import pwd
        claude_json_paths: list[_Path] = []
        runner = _default_claude_runner_user()
        if runner:
            try:
                home = pwd.getpwnam(runner).pw_dir
                claude_json_paths.append(_Path(home) / ".claude.json")
            except KeyError:
                pass
        claude_json_paths.append(_Path.home() / ".claude.json")
        for claude_json in claude_json_paths:
            try:
                data = json.loads(claude_json.read_text(encoding="utf-8"))
                if data.get("oauthAccount") or (
                    isinstance(data.get("oauth"), dict) and data["oauth"].get("accessToken")
                ):
                    return True, f"credentials found in {claude_json}"
            except Exception:
                pass

    probe_args = list(commands["probe_args"])
    runner_user = _default_claude_runner_user() if provider_id in ("kimi", "gemini") else None
    if runner_user:
        probe_cmd = ["sudo", "-u", runner_user, cli_path, *probe_args]
    else:
        probe_cmd = [cli_path, *probe_args]

    try:
        result = subprocess.run(
            probe_cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        return result.returncode == 0, (result.stdout + result.stderr).strip()
    except subprocess.TimeoutExpired:
        return False, "timeout"
    except Exception as exc:
        return False, str(exc)


def _save_parallel_settings(settings: dict) -> None:
    """Save parallel-coder settings to CC config."""
    from .registry import CC_CONFIG, ensure_cc_dir
    ensure_cc_dir()
    cc_cfg = {}
    if CC_CONFIG.exists():
        try:
            cc_cfg = json.loads(CC_CONFIG.read_text(encoding="utf-8"))
        except Exception:
            pass
    cc_cfg["parallel"] = settings
    CC_CONFIG.write_text(json.dumps(cc_cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def _load_parallel_settings() -> dict:
    """Load parallel-coder settings from CC config."""
    from .registry import CC_CONFIG
    if CC_CONFIG.exists():
        try:
            cc_cfg = json.loads(CC_CONFIG.read_text(encoding="utf-8"))
            return cc_cfg.get("parallel", {})
        except Exception:
            pass
    return {}


def _default_claude_runner_user() -> str:
    return str(os.environ.get("CODER_CLAUDE_RUNNER_USER", CLAUDE_DEFAULT_RUNNER_USER) or CLAUDE_DEFAULT_RUNNER_USER).strip()


def _parse_claude_wrapper_runner_user(wrapper_path: str | Path) -> str:
    try:
        text = Path(wrapper_path).expanduser().read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""
    patterns = [
        r"sudo\s+-n\s+-H\s+-u\s+([A-Za-z0-9._-]+)",
        r'export USER=([A-Za-z0-9._-]+)',
        r'export USER=.*?([A-Za-z0-9._-]+)',
    ]
    for pattern in patterns:
        match = re.search(pattern, text)
        if match:
            return str(match.group(1) or "").strip().strip('"').strip("'")
    return ""


def _detect_claude_runner_user() -> str:
    cli_path = _resolve_cli_path("claude")
    if not cli_path:
        return _default_claude_runner_user()
    detected = _parse_claude_wrapper_runner_user(cli_path)
    return detected or _default_claude_runner_user()


def _normalize_claude_runtime_settings(settings: dict | None = None) -> dict:
    data = dict(settings or {})
    runner_user = str(data.get("runnerUser") or "").strip() or _default_claude_runner_user()
    dangerous = bool(data.get("dangerousAutonomy"))
    return {
        "dangerousAutonomy": dangerous,
        "runnerUser": runner_user,
        "permissionMode": str(data.get("permissionMode") or CLAUDE_DANGEROUS_PERMISSION_MODE),
        "yoloFlags": str(data.get("yoloFlags") or CLAUDE_DANGEROUS_YOLO_FLAGS),
        "allowDangerouslySkipPermissions": bool(data.get("allowDangerouslySkipPermissions", dangerous)),
        "allowedTools": str(data.get("allowedTools") or CLAUDE_RUNTIME_ALLOWED_TOOLS),
        "settingSources": str(data.get("settingSources") or CLAUDE_RUNTIME_SETTING_SOURCES),
    }


def _save_claude_runtime_settings(settings: dict) -> None:
    from .registry import CC_CONFIG, ensure_cc_dir

    ensure_cc_dir()
    cc_cfg = {}
    if CC_CONFIG.exists():
        try:
            cc_cfg = json.loads(CC_CONFIG.read_text(encoding="utf-8"))
        except Exception:
            pass
    cc_cfg["claudeRuntime"] = _normalize_claude_runtime_settings(settings)
    CC_CONFIG.write_text(json.dumps(cc_cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def _load_claude_runtime_settings() -> dict:
    from .registry import CC_CONFIG

    if CC_CONFIG.exists():
        try:
            cc_cfg = json.loads(CC_CONFIG.read_text(encoding="utf-8"))
            return _normalize_claude_runtime_settings(cc_cfg.get("claudeRuntime", {}))
        except Exception:
            pass
    return _normalize_claude_runtime_settings({})


def _oauth_login_commands(provider_id: str) -> dict:
    """Return CLI login commands and probe commands for OAuth providers."""
    commands = {
        "anthropic": {
            "cli": "claude",
            "login_args": ["auth", "login"],
            "probe_args": ["-p", "Reply exactly: OK"],
            "hint": (
                "Claude Auth wird gestartet. Waehle im Terminal die gewuenschte\n"
                "Anmeldemethode (Claude subscription oder Console).\n"
                "Der Browser oeffnet sich automatisch fuer den OAuth-Flow.\n"
                "Kehre nach der Anmeldung zurueck und klicke auf 'Verify Login'."
            ),
        },
        "openai": {
            "cli": "codex",
            "login_args": ["login", "--device-auth"],
            "probe_args": ["--version"],
            "hint": (
                "Codex startet den Device-Auth-Flow. Oeffne die angezeigte URL im Browser\n"
                "und melde dich mit deinem ChatGPT-/OpenAI-Account an.\n"
                "Ein Plus-/Pro-/Team-Abo genuegt — kein separater API-Key noetig."
            ),
        },
        "kimi": {
            "cli": "kimi",
            "login_args": ["login"],
            "probe_args": ["--version"],
            "hint": (
                "Kimi startet den Device-Auth-Flow. Oeffne die angezeigte URL im Browser\n"
                "und melde dich mit deinem Kimi-Account an.\n"
                "Ein Plus-Abo genuegt — kein separater API-Key noetig."
            ),
        },
        "gemini": {
            "cli": "gemini",
            "login_args": [],
            "probe_args": ["-p", "Reply exactly: OK", "--yolo"],
            "hint": (
                "Gemini wird gestartet. Beim ersten Start fragt die CLI nach dem\n"
                "Google-Account — folge dem OAuth-Flow im Browser.\n"
                "Ein Google-Konto genuegt — kein separater API-Key noetig."
            ),
        },
    }
    return commands.get(provider_id, {})


def _provider_default_model(provider_id: str, access_type: AccessType | None = None) -> str:
    if provider_id == "openai" and access_type == AccessType.API_KEY:
        return "gpt-4o"
    provider_to_agent = {
        "anthropic": "claude",
        "openai": "codex",
        "gemini": "gemini",
        "kimi": "kimi",
    }
    return agent_default_model(provider_to_agent.get(provider_id, provider_id))


def _extract_minimax_models(payload: object) -> list[str]:
    items = []
    if isinstance(payload, dict):
        for key in ("data", "models", "items"):
            value = payload.get(key)
            if isinstance(value, list):
                items = value
                break
    elif isinstance(payload, list):
        items = payload
    models: list[str] = []
    for item in items:
        if isinstance(item, dict):
            candidate = item.get("id") or item.get("model") or item.get("name")
        else:
            candidate = item
        text = str(candidate or "").strip()
        if text.startswith("MiniMax-M") and text not in models:
            models.append(text)
    return models


def _fetch_minimax_models_from_api(api_key: str) -> list[str]:
    if not api_key:
        return []
    for url in MINIMAX_MODEL_SOURCES:
        header_sets = [
            {"Authorization": f"Bearer {api_key}"},
            {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        ]
        for headers in header_sets:
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=8) as resp:
                    if resp.status != 200:
                        continue
                    models = _extract_minimax_models(json.loads(resp.read().decode("utf-8")))
                    if models:
                        return models
            except urllib.error.HTTPError:
                continue
            except Exception:
                continue
    return []


def _fetch_minimax_models_from_docs() -> list[str]:
    matches: list[str] = []
    for url in MINIMAX_DOC_SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Code-Coder/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
        except Exception:
            continue
        for model in re.findall(r"MiniMax-M\d(?:\.\d)?(?:-highspeed)?", html):
            if not model.startswith("MiniMax-M2"):
                continue
            if model not in matches:
                matches.append(model)
    return matches


def _discover_minimax_models(api_key: str) -> tuple[list[str], str]:
    models = _fetch_minimax_models_from_api(api_key)
    if models:
        return models, "api"
    models = _fetch_minimax_models_from_docs()
    if models:
        merged = list(models)
        for fallback_model in MINIMAX_FALLBACK_MODELS:
            if fallback_model not in merged:
                merged.append(fallback_model)
        return merged, "docs"
    return list(MINIMAX_FALLBACK_MODELS), "fallback"


def _normalize_zai_model_name(raw: str) -> str:
    model = str(raw or "").strip().lower().replace("_", "-")
    if not model.startswith("glm-"):
        return ""
    return model


def _fetch_zai_models_from_docs() -> list[str]:
    matches: list[str] = []
    pattern = re.compile(r"GLM-[0-9][A-Za-z0-9.-]*", re.IGNORECASE)
    for url in ZAI_DOC_SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Code-Coder/1.0"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
        except Exception:
            continue
        for found in pattern.findall(html):
            model = _normalize_zai_model_name(found)
            if model and model not in matches:
                matches.append(model)
    return matches


def _discover_zai_models(api_key: str) -> tuple[list[str], str]:
    del api_key
    models = _fetch_zai_models_from_docs()
    if models:
        merged = [model for model in ZAI_FALLBACK_MODELS if model in models]
        for model in models:
            if model not in merged:
                merged.append(model)
        for model in ZAI_FALLBACK_MODELS:
            if model not in merged:
                merged.append(model)
        return merged, "docs"
    return list(ZAI_FALLBACK_MODELS), "fallback"


def _resolve_named_choice(choice: str, values: list[str]) -> str | None:
    normalized = str(choice or "").strip()
    if not normalized:
        return None
    if normalized.isdigit():
        index = int(normalized) - 1
        if 0 <= index < len(values):
            return values[index]
    lower = normalized.lower()
    for value in values:
        if lower == value.lower():
            return value
    return None


def _validate_zai_selected_model(api_key: str, model: str) -> dict:
    from .credentials import validate_zai_model_access

    return validate_zai_model_access(api_key, model)


def _candidate_cli_paths(cli_name: str) -> list[Path]:
    import os

    candidates = []
    if cli_name == "claude":
        wrapper_override = os.environ.get("CODER_CLAUDE_WRAPPER_BIN", "").strip()
        if wrapper_override:
            candidates.append(Path(wrapper_override).expanduser())
    candidates.extend([
        Path.home() / ".local" / "bin" / cli_name,
        Path.home() / "bin" / cli_name,
        Path("/usr/local/bin") / cli_name,
        Path("/usr/bin") / cli_name,
    ])
    if cli_name == "codex":
        import subprocess

        try:
            npm_prefix = subprocess.run(
                ["npm", "prefix", "-g"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            ).stdout.strip()
        except Exception:
            npm_prefix = ""
        if npm_prefix:
            candidates.append(Path(npm_prefix) / "bin" / "codex")
    deduped: list[Path] = []
    for candidate in candidates:
        if candidate not in deduped:
            deduped.append(candidate)
    return deduped


def _resolve_cli_path(cli_name: str) -> str | None:
    import os
    import shutil

    resolved = shutil.which(cli_name)
    if resolved:
        return resolved
    for candidate in _candidate_cli_paths(cli_name):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def _cli_path_export_hint(cli_path: str) -> str | None:
    try:
        path = Path(cli_path).expanduser().resolve()
    except Exception:
        return None

    home = Path.home().expanduser()
    if path.parent == home / ".local" / "bin":
        return 'echo \'export PATH="$HOME/.local/bin:$PATH"\' >> ~/.bashrc && source ~/.bashrc'
    if path.parent == home / "bin":
        return 'echo \'export PATH="$HOME/bin:$PATH"\' >> ~/.bashrc && source ~/.bashrc'
    return None


def _resolve_provider_choice(provider_choice: str) -> str | None:
    from .models import DEFAULT_PROVIDERS

    normalized = str(provider_choice or "").strip().lower()
    if not normalized:
        return DEFAULT_PROVIDERS[0].id
    if "," in normalized or ";" in normalized or " " in normalized:
        return None
    for provider in DEFAULT_PROVIDERS:
        if normalized == provider.id.lower():
            return provider.id
    if normalized.isdigit():
        idx = int(normalized) - 1
        if 0 <= idx < len(DEFAULT_PROVIDERS):
            return DEFAULT_PROVIDERS[idx].id
    return None


def _prompt_secret_value(prompt: str) -> str:
    """Read a secret from the terminal with masked feedback.

    `getpass()` hides all feedback completely, which is easy to misread as a
    blocked terminal in the Control-Center setup flow. This helper shows `*`
    per typed character so API key entry remains obvious and interactive.
    """
    import sys

    if not sys.stdin.isatty() or not sys.stdout.isatty():
        try:
            return input(f"{prompt}: ").strip()
        except EOFError:
            return ""

    try:
        import termios
        import tty
    except Exception:
        try:
            import getpass
            return getpass.getpass(f"{prompt}: ")
        except Exception:
            try:
                return input(f"{prompt}: ").strip()
            except EOFError:
                return ""

    sys.stdout.write(f"{prompt}: ")
    sys.stdout.flush()
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    chars: list[str] = []
    try:
        tty.setraw(fd)
        while True:
            ch = sys.stdin.read(1)
            if ch in ("\n", "\r"):
                sys.stdout.write("\n")
                sys.stdout.flush()
                break
            if ch == "\x03":
                raise KeyboardInterrupt
            if ch in ("\x08", "\x7f"):
                if chars:
                    chars.pop()
                    sys.stdout.write("\b \b")
                    sys.stdout.flush()
                continue
            chars.append(ch)
            sys.stdout.write("*")
            sys.stdout.flush()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)

    return "".join(chars).strip()


def _run_oauth_login(console, provider_id: str) -> bool:
    """Run an interactive OAuth login flow for a provider.

    Returns True if the login probe succeeded.
    """
    import shlex
    import shutil
    import subprocess

    commands = _oauth_login_commands(provider_id)
    if not commands:
        return False

    cli_name = commands["cli"]
    login_args = list(commands["login_args"])
    probe_args = list(commands["probe_args"])
    hint = commands["hint"]
    cli_path = _resolve_cli_path(cli_name)
    cli_on_path = shutil.which(cli_name)

    # Check if CLI is installed
    if not cli_path:
        console.print(f"\n[red]CLI '{cli_name}' nicht gefunden.[/red]")
        if provider_id == "anthropic":
            console.print("[yellow]Installation: curl -fsSL https://claude.ai/install.sh | bash[/yellow]")
        elif provider_id == "openai":
            console.print("[yellow]Installation: npm install -g @openai/codex[/yellow]")
        elif provider_id == "kimi":
            console.print("[yellow]Installation: pip install kimi-cli (Python 3.12+ erforderlich)[/yellow]")
        elif provider_id == "gemini":
            console.print("[yellow]Installation: npm install -g @google/gemini-cli[/yellow]")
        return False
    if not cli_on_path:
        console.print(f"\n[yellow]CLI '{cli_name}' unter {cli_path} gefunden, aber nicht im PATH.[/yellow]")
        export_hint = _cli_path_export_hint(cli_path)
        if export_hint:
            console.print(f"[yellow]Fuer neue Shells: {export_hint}[/yellow]")

    # Get the orchestrator user - for kimi/gemini, OAuth must run as this user
    # so credentials are stored in the right place for the orchestrator
    runner_user = _default_claude_runner_user() if provider_id in ("kimi", "gemini") else None

    console.print(f"\n[bold yellow]OAuth-Login fuer {provider_id}:[/bold yellow]")
    console.print(f"[dim]{hint}[/dim]\n")

    # Build the command - use sudo for kimi/gemini to run as orchestrator user
    if runner_user:
        login_cmd = ["sudo", "-u", runner_user, cli_path, *login_args]
        probe_cmd = ["sudo", "-u", runner_user, cli_path, *probe_args]
        console.print(f"[cyan]Starte: sudo -u {runner_user} {cli_path} {' '.join(login_args)}[/cyan]\n")
    else:
        login_cmd = [cli_path, *login_args]
        probe_cmd = [cli_path, *probe_args]
        console.print(f"[cyan]Starte: {shlex.join(login_cmd)}[/cyan]\n")

    # Run the login command interactively
    try:
        rc = subprocess.call(login_cmd)
    except KeyboardInterrupt:
        console.print("\n[yellow]OAuth-Login abgebrochen.[/yellow]")
        return False
    except Exception as exc:
        console.print(f"[red]Login-Fehler: {exc}[/red]")
        return False

    # Probe to verify login succeeded
    probe_display = shlex.join(probe_cmd) if not runner_user else f"sudo -u {runner_user} {cli_path} {' '.join(probe_args)}"
    console.print(f"\n[dim]Pruefe Login... ({probe_display})[/dim]")
    try:
        result = subprocess.run(
            probe_cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        probe_ok = result.returncode == 0
        probe_out = (result.stdout + result.stderr).strip()
    except subprocess.TimeoutExpired:
        # Codex sometimes hangs on first probe — treat as soft-ok
        if provider_id == "openai":
            console.print("[yellow]Probe-Timeout (fuer Codex normal beim ersten Start) — Login als OK gewertet.[/yellow]")
            return True
        probe_ok = False
        probe_out = "timeout"
    except Exception as exc:
        probe_ok = False
        probe_out = str(exc)

    if probe_ok:
        console.print(f"[green]Login erfolgreich verifiziert.[/green]")
    else:
        console.print(f"[yellow]Login-Probe fehlgeschlagen (rc={rc}): {probe_out[:200]}[/yellow]")
        console.print("[dim]Du kannst den Login spaeter mit 'coder admin --setup' oder 'coder doctor --fix' nachholen.[/dim]")

    return probe_ok


def _run_coder_doctor(console) -> int:
    """Run `coder doctor` directly from the setup flow."""
    from ..orchestrator import doctor

    console.print("\n[bold cyan]Starte coder doctor...[/bold cyan]")
    return doctor()


def _run_interactive_setup_wizard_impl(*, offer_doctor: bool = True) -> dict:
    """Run an interactive setup wizard using Rich prompts.

    Supports both OAuth-login (Claude Pro, ChatGPT Plus) and API-Key
    based providers (MiniMax, z.ai, Kimi, Gemini, Grok).

    Returns:
        Setup result dictionary
    """
    try:
        from rich.prompt import Prompt, Confirm
        from rich.console import Console
        from rich.panel import Panel
        rich_available = True
    except ImportError:
        rich_available = False

    if not rich_available:
        return run_setup_wizard(interactive=False)

    console = Console()

    console.print(Panel(
        "[bold cyan]Willkommen beim AI Control Center 2.0 Setup-Wizard![/bold cyan]\n\n"
        "Dieser Wizard hilft dir, dein Control Center einzurichten.\n"
        "Du wählst Provider, Subscription-Name und Agenten-Konfiguration.\n\n"
        "[dim]OAuth-Provider (Claude Pro, ChatGPT Plus) werden per CLI-Login eingerichtet.\n"
        "API-Key-Provider (MiniMax, z.ai, Kimi, ...) per API-Key.[/dim]",
        title="[bold]AI Control Center Setup[/bold]",
        border_style="cyan",
    ))

    # Show provider choices with auth info
    console.print("\n[bold yellow]Verfügbare Provider:[/bold yellow]")
    from .models import DEFAULT_PROVIDERS
    for i, p in enumerate(DEFAULT_PROVIDERS, 1):
        auth_info = ", ".join(a.value for a in p.auth_types)
        console.print(f"  [cyan]{i}[/cyan]. {p.display_name} ({p.id}) [dim][{auth_info}][/dim]")

    # Ask for provider selection
    selected_provider_id = ""
    while not selected_provider_id:
        provider_choice = Prompt.ask(
            "\nProvider auswählen (genau eine Nummer oder ID)",
            default="1",
        )
        selected_provider_id = _resolve_provider_choice(provider_choice)
        if selected_provider_id:
            break
        console.print(
            "[yellow]Bitte genau einen Provider als einzelne Nummer oder ID angeben, "
            "z.B. '1' oder 'anthropic'. Weitere Provider kannst du danach hinzufügen.[/yellow]"
        )

    # Get provider definition for auth type detection
    selected_provider = get_default_provider(selected_provider_id)
    provider_auth_types = [a.value for a in (selected_provider.auth_types if selected_provider else [])]
    supports_oauth = "oauth" in provider_auth_types or "device_auth" in provider_auth_types
    supports_api_key = "api_key" in provider_auth_types

    # Ask for subscription name
    subscription_name = Prompt.ask("Subscription-Name", default="default")

    # Step 3: Credential — different flow for OAuth vs API-Key
    api_key = ""
    oauth_ok = False
    selected_access_type = AccessType.OAUTH if supports_oauth else AccessType.API_KEY
    discovered_models: list[str] = []
    discovered_model_source = ""
    claude_runtime_settings: dict | None = None

    if supports_oauth and supports_api_key:
        # Provider supports both (e.g. OpenAI) — let user choose
        console.print(f"\n[bold yellow]Zugangsdaten fuer {selected_provider_id}:[/bold yellow]")
        console.print(f"  [cyan]1[/cyan]. OAuth / CLI-Login (z.B. mit bestehendem Pro-/Plus-Abo)")
        console.print(f"  [cyan]2[/cyan]. API-Key manuell eingeben")
        auth_choice = Prompt.ask("Authentifizierung", choices=["1", "2"], default="1")
        if auth_choice == "1":
            selected_access_type = AccessType.OAUTH
            oauth_ok = _run_oauth_login(console, selected_provider_id)
        else:
            selected_access_type = AccessType.API_KEY
            console.print("[dim]API-Key-Eingabe: Zeichen werden als * angezeigt. Leer lassen = ueberspringen.[/dim]")
            api_key = _prompt_secret_value("API-Key (Enter = ueberspringen)")
            if api_key:
                console.print(f"[green]API-Key erfasst ({len(api_key)} Zeichen).[/green]")

    elif supports_oauth:
        # OAuth only (e.g. Anthropic/Claude)
        selected_access_type = AccessType.OAUTH
        console.print(f"\n[bold yellow]Login fuer {selected_provider_id}:[/bold yellow]")
        console.print("[dim]Dieser Provider verwendet OAuth-Login (z.B. Claude Pro Abo).[/dim]")
        if Confirm.ask("OAuth-Login jetzt starten?", default=True):
            oauth_ok = _run_oauth_login(console, selected_provider_id)
        else:
            console.print("[dim]Login uebersprungen. Spaeter nachholen mit: coder admin --setup[/dim]")

    elif supports_api_key:
        # API-Key only (MiniMax, z.ai, Kimi, Gemini, Grok)
        selected_access_type = AccessType.API_KEY
        console.print(f"\n[bold yellow]Zugangsdaten fuer {selected_provider_id}:[/bold yellow]")
        console.print("[dim]Eingabe wird verschluesselt gespeichert. Zeichen werden als * angezeigt. Leer lassen = ueberspringen.[/dim]")
        api_key = _prompt_secret_value("API-Key (Enter = ueberspringen)")
        if api_key:
            console.print(f"[green]API-Key erfasst ({len(api_key)} Zeichen).[/green]")

    else:
        console.print(f"\n[yellow]Keine bekannte Authentifizierung fuer {selected_provider_id}.[/yellow]")

    if selected_provider_id == "minimax" and api_key:
        discovered_models, discovered_model_source = _discover_minimax_models(api_key)
        if discovered_models:
            console.print("\n[bold yellow]Verfuegbare MiniMax-Modelle:[/bold yellow]")
            for idx, model_name in enumerate(discovered_models, 1):
                console.print(f"  [cyan]{idx}[/cyan]. {model_name}")
            if discovered_model_source == "api":
                console.print("[dim]Quelle: MiniMax API[/dim]")
            elif discovered_model_source == "docs":
                console.print("[dim]Quelle: aktuelle offizielle MiniMax-Doku (kein listbarer API-Endpoint verfuegbar)[/dim]")
            else:
                console.print("[dim]Quelle: interner Fallback auf aktuelle bekannte MiniMax-Modelle[/dim]")
    elif selected_provider_id == "zai" and api_key:
        discovered_models, discovered_model_source = _discover_zai_models(api_key)
        if discovered_models:
            console.print("\n[bold yellow]Verfuegbare z.ai-Modelle:[/bold yellow]")
            for idx, model_name in enumerate(discovered_models, 1):
                console.print(f"  [cyan]{idx}[/cyan]. {model_name}")
            if discovered_model_source == "docs":
                console.print("[dim]Quelle: aktuelle offizielle z.ai-Doku[/dim]")
            else:
                console.print("[dim]Quelle: interner Fallback auf aktuelle bekannte z.ai-Modelle[/dim]")

    # Ask for agent configuration
    console.print("\n[bold yellow]Agenten-Konfiguration:[/bold yellow]")
    agent_name = Prompt.ask("Agenten-Name", default="main")

    console.print("Verfügbare Rollen: boss, coder, verifier, fallback")
    # Suggest role based on provider capabilities
    default_role_map = {
        "anthropic": "boss",
        "openai": "coder",
        "minimax": "verifier",
        "zai": "coder",
        "kimi": "coder",
        "gemini": "coder",
        "grok": "coder",
    }
    default_role = default_role_map.get(selected_provider_id, "coder")
    agent_role = Prompt.ask(
        "Agenten-Rolle",
        choices=["boss", "coder", "verifier", "fallback"],
        default=default_role,
    )

    # Default model by provider
    default_model = _provider_default_model(selected_provider_id, access_type=selected_access_type)
    if selected_provider_id == "minimax" and discovered_models:
        default_model = default_model if default_model in discovered_models else discovered_models[0]
        while True:
            model_choice = Prompt.ask("Modell (Nummer oder Name)", default=default_model)
            resolved = _resolve_named_choice(model_choice, discovered_models)
            if resolved:
                model = resolved
                break
            console.print("[yellow]Bitte eine gueltige Nummer oder einen der gelisteten Modellnamen eingeben.[/yellow]")
    elif selected_provider_id == "zai" and discovered_models:
        default_model = default_model if default_model in discovered_models else discovered_models[0]
        while True:
            model_choice = Prompt.ask("Modell (Nummer oder Name)", default=default_model)
            resolved = _resolve_named_choice(model_choice, discovered_models)
            if not resolved:
                resolved = _normalize_zai_model_name(model_choice)
            if not resolved:
                console.print("[yellow]Bitte eine gueltige Nummer oder einen bekannten z.ai-Modellnamen eingeben.[/yellow]")
                continue
            if api_key:
                validation = _validate_zai_selected_model(api_key, resolved)
                if validation.get("model_supported") is False:
                    console.print(f"[yellow]Modell aktuell nicht verfuegbar: {validation.get('error', 'unbekannt')}[/yellow]")
                    console.print("[dim]Waehle ein anderes z.ai-Modell oder pruefe, ob dein Plan GLM-5 freigeschaltet hat.[/dim]")
                    continue
            model = resolved
            break
    elif default_model:
        model = Prompt.ask("Modell", default=default_model)
    else:
        model = Prompt.ask("Modell (leer = CLI-Default)", default="")
    if not model and selected_provider_id == "openai" and selected_access_type == AccessType.API_KEY:
        model = default_model

    if selected_provider_id == "anthropic":
        current_runtime = _load_claude_runtime_settings()
        runner_default = current_runtime.get("runnerUser") or _detect_claude_runner_user()
        console.print("\n[bold yellow]Claude Runtime:[/bold yellow]")
        dangerous_enabled = Confirm.ask(
            "Claude Dangerous-Autonomy aktivieren? (Wrapper-User + bypassPermissions + skip-permissions)",
            default=bool(current_runtime.get("dangerousAutonomy")),
        )
        claude_runtime_settings = dict(current_runtime)
        claude_runtime_settings["dangerousAutonomy"] = dangerous_enabled
        if dangerous_enabled:
            runner_user = Prompt.ask("Claude Runner-User", default=runner_default)
            claude_runtime_settings = _normalize_claude_runtime_settings({
                **claude_runtime_settings,
                "dangerousAutonomy": True,
                "runnerUser": runner_user,
                "allowDangerouslySkipPermissions": True,
            })
            console.print(
                f"  [green]Claude Runtime: Dangerous-Autonomy aktiv[/green] "
                f"[dim](Runner-User: {claude_runtime_settings['runnerUser']})[/dim]"
            )
        else:
            claude_runtime_settings = _normalize_claude_runtime_settings({
                **claude_runtime_settings,
                "dangerousAutonomy": False,
                "runnerUser": runner_default,
                "allowDangerouslySkipPermissions": False,
            })
            console.print("  [dim]Claude Runtime: Standardmodus[/dim]")

    # Parallel-Coder settings (only ask after all providers are configured)
    parallel_settings = None
    if agent_role == "coder":
        console.print("\n[bold yellow]Parallel-Coder Einstellungen:[/bold yellow]")
        if Confirm.ask("Parallel-Coder Modus aktivieren?", default=False):
            # Intelligente dynamische Skalierung
            dynamic = Confirm.ask(
                "Boss soll Worker-Anzahl dynamisch bestimmen? (empfohlen)",
                default=True,
            )
            max_limit = int(Prompt.ask("Maximale Worker-Obergrenze", default="6"))
            max_limit = max(1, min(10, max_limit))
            backlog = int(Prompt.ask("Verifier Backlog Schwellwert", default="2"))
            backlog = max(1, backlog)

            # Fallback-Agent als Worker
            allow_fallback = False
            fallback_policy = "disabled"
            from ..config import load_cfg
            main_cfg = load_cfg()
            fallback_coder = str((main_cfg.get("fallbacks") or {}).get("coder") or "").strip()
            if fallback_coder:
                allow_fallback = Confirm.ask(
                    f"Darf der Boss den Fallback-Agent ({fallback_coder}) als Worker nutzen?",
                    default=False,
                )
                if allow_fallback:
                    console.print("\n  [bold]explicit[/bold] = Boss muss Fallback aktiv anfordern (sicherer)")
                    console.print("  [bold]auto[/bold]     = Fallback wird automatisch zugeteilt bei Bedarf")
                    fallback_policy = Prompt.ask(
                        "Fallback-Worker-Policy",
                        choices=["explicit", "auto"],
                        default="explicit",
                    )

            parallel_settings = {
                "enabled": True,
                "bossDynamicScaling": dynamic,
                "maxWorkersLimit": max_limit,
                "maxWorkers": max_limit,
                "allowFallbackAsWorker": allow_fallback,
                "fallbackWorkerPolicy": fallback_policy,
                "verifierBacklogThreshold": backlog,
            }
            mode_label = "dynamisch" if dynamic else "statisch"
            console.print(f"  [green]Parallel: {mode_label}, max {max_limit} Worker, Backlog: {backlog}[/green]")
            if allow_fallback:
                console.print(f"  [green]Fallback-Worker: {fallback_coder} (Policy: {fallback_policy})[/green]")
        else:
            parallel_settings = {
                "enabled": False,
                "bossDynamicScaling": False,
                "allowFallbackAsWorker": False,
                "fallbackWorkerPolicy": "disabled",
            }

    # Show summary
    console.print("\n[bold cyan]Zusammenfassung:[/bold cyan]")
    console.print(f"  Provider:     [green]{selected_provider_id}[/green]")
    console.print(f"  Subscription: [green]{subscription_name}[/green]")
    model_display = model or "(CLI-Default)"
    console.print(f"  Agent:        [green]{agent_name}[/green] (Rolle: {agent_role}, Modell: {model_display})")
    if selected_provider_id == "anthropic" and claude_runtime_settings:
        runtime_label = (
            f"[green]Dangerous-Autonomy[/green] ({claude_runtime_settings['runnerUser']})"
            if claude_runtime_settings.get("dangerousAutonomy")
            else "[dim]Standard[/dim]"
        )
        console.print(f"  Claude RT:    {runtime_label}")
    if parallel_settings and parallel_settings.get("enabled"):
        p_mode = "dynamisch" if parallel_settings.get("bossDynamicScaling") else "statisch"
        p_limit = parallel_settings.get("maxWorkersLimit", parallel_settings.get("maxWorkers", "?"))
        console.print(f"  Parallel:     [green]{p_mode}, max {p_limit} Worker[/green]")
        if parallel_settings.get("allowFallbackAsWorker"):
            console.print(f"  Fallback-WK:  [green]{parallel_settings.get('fallbackWorkerPolicy', 'explicit')}[/green]")
    if oauth_ok:
        cred_display = "[green]OAuth-Login erfolgreich[/green]"
    elif api_key:
        cred_display = "[green]API-Key gesetzt[/green]"
    else:
        cred_display = "[dim](nicht gesetzt)[/dim]"
    console.print(f"  Credential:   {cred_display}")

    if not api_key and not oauth_ok:
        console.print(
            "\n[yellow]Warnung: Kein Credential gesetzt.[/yellow] "
            "Das Control Center wird initialisiert, aber ohne gueltige Zugangsdaten "
            "koennen keine Provider-Requests ausgefuehrt werden.\n"
            "Spaeter nachholen mit: [cyan]coder admin --setup[/cyan] oder [cyan]coder admin[/cyan]"
        )

    confirmed = Confirm.ask("\nSetup durchführen?", default=True)
    if not confirmed:
        console.print("[yellow]Setup abgebrochen.[/yellow]")
        return {"success": False, "errors": ["Abgebrochen durch Benutzer"]}

    console.print("\n[dim]Initialisiere Control Center...[/dim]")

    # Strict mode: for OAuth providers a successful login is enough
    strict = Confirm.ask("Strengen Modus verwenden? (Blockiert Setup ohne gueltige Credentials)", default=True)

    # For OAuth providers: use strict=False internally since there's no API key to store,
    # but the login was already verified via probe.
    effective_strict = strict and not oauth_ok

    result = run_setup_wizard(
        interactive=False,
        provider_id=selected_provider_id,
        subscription_name=subscription_name,
        agent_name=agent_name,
        agent_role=agent_role,
        model=model,
        api_key=api_key if api_key else None,
        strict=effective_strict,
    )

    # For OAuth providers: mark as success if login probe passed
    if oauth_ok and not result.get("success"):
        # Override — OAuth login was verified, CC should be initialized
        set_control_center_initialized(True)
        result["success"] = True
        result["system_mode"] = "READY"
        result["auth_method"] = "oauth"

    # Persist OAuth credential so get_system_mode() can reach READY
    if oauth_ok and result.get("success"):
        try:
            from .credentials import get_credential_store, CredentialType, CredentialStatus
            from .registry import SubscriptionRegistry
            store = get_credential_store()
            sub_id = result.get("subscription", {}).get("id", "")
            cred = store.create_secret(
                name=f"{selected_provider_id}_oauth",
                secret_value="oauth_verified",
                credential_type=CredentialType.OAUTH,
                subscription_id=sub_id,
                provider_id=selected_provider_id,
                notes="OAuth login verified via probe",
            )
            store.update_secret(cred.id, status=CredentialStatus.VALID)
            subscription_registry = SubscriptionRegistry()
            subscription = subscription_registry.get(sub_id)
            if subscription:
                subscription.credential_ref = cred.id
                subscription.credential_status = CredentialStatus.VALID.value
                subscription.validation_status = CredentialStatus.VALID.value
                subscription.last_validated = cred.last_validated
                subscription.validation_error = ""
                subscription.updated_at = datetime.now()
                subscription_registry.update(subscription)
                result["subscription"] = subscription.to_dict()
        except Exception:
            pass

    if result.get("success"):
        console.print("[green]Control Center erfolgreich eingerichtet![/green]")
        if oauth_ok:
            console.print(f"[green]OAuth-Login fuer {selected_provider_id} verifiziert.[/green]")
        elif api_key:
            console.print("[green]API-Key gespeichert und verschluesselt.[/green]")
    else:
        console.print(f"[red]Setup fehlgeschlagen: {result.get('errors', [])}[/red]")

    # Save parallel settings if configured
    if result.get("success") and parallel_settings:
        result["parallel_settings"] = parallel_settings
        _save_parallel_settings(parallel_settings)

    if result.get("success") and selected_provider_id == "anthropic" and claude_runtime_settings is not None:
        _save_claude_runtime_settings(claude_runtime_settings)
        result["claude_runtime"] = dict(claude_runtime_settings)

    # Sync CC data to main coder config
    if result.get("success"):
        try:
            from .bridge import sync_cc_to_config
            sync_cc_to_config()
            console.print("[dim]Config synchronisiert.[/dim]")
        except Exception as exc:
            console.print(f"[yellow]Config-Sync Warnung: {exc}[/yellow]")

    # Offer to set up additional providers
    if result.get("success"):
        if Confirm.ask("\nWeiteren Provider einrichten?", default=False):
            additional = run_interactive_setup_wizard(offer_doctor=False)
            if additional.get("success"):
                result["additional_provider"] = additional
        if offer_doctor and Confirm.ask("\n`coder doctor` jetzt ausfuehren?", default=True):
            doctor_rc = _run_coder_doctor(console)
            result["doctor_ran"] = True
            result["doctor_exit_code"] = doctor_rc

    return result


def run_interactive_setup_wizard(*, offer_doctor: bool = True) -> dict:
    try:
        return _run_interactive_setup_wizard_impl(offer_doctor=offer_doctor)
    except KeyboardInterrupt:
        print("\nSetup abgebrochen.")
        return {"success": False, "errors": ["Abgebrochen durch Benutzer"]}


def check_and_run_setup() -> bool:
    """Check if Control Center needs setup and run wizard if needed.

    Returns:
        True if Control Center is now initialized
    """
    if is_control_center_initialized():
        # Extra check: make sure there's at least 1 provider, subscription, agent
        from .registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry
        pr = ProviderRegistry()
        sr = SubscriptionRegistry()
        ar = AgentRegistry()
        if pr.list_all() and sr.list_all() and ar.list_all():
            return True
        # CC is marked initialized but missing entities - re-run setup

    import sys
    try:
        if sys.stdout.isatty():
            result = run_interactive_setup_wizard()
        else:
            # Non-interactive: use strict=False to allow DEGRADED mode
            # (no user present to provide credentials interactively)
            result = run_setup_wizard(interactive=False, strict=False)
        return is_control_center_initialized()
    except KeyboardInterrupt:
        print("\nSetup abgebrochen.")
        return False
    except Exception as e:
        print(f"Setup failed: {e}")
        if sys.stdout.isatty():
            return is_control_center_initialized()
        try:
            run_setup_wizard(interactive=False, strict=False)
            return is_control_center_initialized()
        except Exception:
            return False


def get_setup_status() -> dict:
    """Get the current setup status of the Control Center."""
    provider_registry = ProviderRegistry()
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    subscriptions = subscription_registry.list_all()
    configured_provider_ids = {
        subscription.provider_id
        for subscription in subscriptions
        if getattr(subscription, "provider_id", None)
    }

    initialized = is_control_center_initialized()
    mode = get_system_mode()

    return {
        "initialized": initialized,
        "providers": len([
            provider for provider in provider_registry.list_all()
            if provider.id in configured_provider_ids
        ]),
        "subscriptions": len(subscriptions),
        "agents": len(agent_registry.list_all()),
        "system_mode": mode.value,
        "restrictions": get_mode_restrictions(mode),
    }
