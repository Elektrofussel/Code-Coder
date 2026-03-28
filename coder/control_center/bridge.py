"""Bridge between Control Center and main coder config.

Syncs CC provider/agent/credential data into ~/.coder/config.json
so the existing orchestrator can consume it seamlessly.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

from .registry import (
    AgentRegistry,
    ProviderRegistry,
    SubscriptionRegistry,
    is_control_center_initialized,
)
from .models import AccessType
from .setup import (
    CLAUDE_RUNTIME_ALLOWED_TOOLS,
    CLAUDE_RUNTIME_SETTING_SOURCES,
    SystemMode,
    get_system_mode,
    is_agent_execution_allowed,
    _load_claude_runtime_settings,
)
from ..provider_matrix import AGENT_CATALOG, agent_default_cmd, agent_default_model

OPENAI_API_BASE_URL = "https://api.openai.com/v1"
OPENAI_API_DEFAULT_MODEL = "gpt-4o"

# Provider IDs that intentionally differ from the main config agent names.
_PROVIDER_AGENT_ALIASES = {
    "anthropic": "claude",
    "openai": "codex",
}

# Mapping: CC AgentRole -> main config role key
_ROLE_MAP = {
    "boss": "boss",
    "coder": "coder",
    "verifier": "verifier",
    "fallback": "fallback",
}


def _agent_sort_key(cc_agent) -> tuple[int, float]:
    updated_at = getattr(cc_agent, "updated_at", None) or getattr(cc_agent, "created_at", None)
    updated_ts = updated_at.timestamp() if updated_at else 0.0
    return (int(getattr(cc_agent, "priority", 100) or 100), -updated_ts)


def _prefer_agent(candidate, current) -> bool:
    if current is None:
        return True
    return _agent_sort_key(candidate) < _agent_sort_key(current)

def cc_provider_to_agent_name(provider_id: str) -> str:
    """Map a CC provider ID to the main config agent name."""
    candidate = _PROVIDER_AGENT_ALIASES.get(provider_id, provider_id)
    return candidate if candidate in AGENT_CATALOG else provider_id


def _command_available(cmd: str) -> bool:
    if not cmd:
        return False
    if shutil.which(cmd):
        return True
    candidate = Path(cmd).expanduser()
    return candidate.exists() and os.access(candidate, os.X_OK)


def _apply_claude_runtime(agent_entry: dict, settings: dict) -> None:
    dangerous = bool(settings.get("dangerousAutonomy"))
    runner_user = str(settings.get("runnerUser") or "").strip()
    if runner_user:
        agent_entry["claudeRunnerUser"] = runner_user
    else:
        agent_entry.pop("claudeRunnerUser", None)
    agent_entry["claudeDangerousAutonomy"] = dangerous

    if dangerous:
        agent_entry["permissionMode"] = str(settings.get("permissionMode") or "bypassPermissions")
        agent_entry["yoloFlags"] = str(settings.get("yoloFlags") or "--dangerously-skip-permissions")
        agent_entry["allowDangerouslySkipPermissions"] = True
        agent_entry["allowedTools"] = str(settings.get("allowedTools") or CLAUDE_RUNTIME_ALLOWED_TOOLS)
        agent_entry["settingSources"] = str(settings.get("settingSources") or CLAUDE_RUNTIME_SETTING_SOURCES)
        return

    agent_entry.pop("permissionMode", None)
    agent_entry.pop("yoloFlags", None)
    agent_entry.pop("allowDangerouslySkipPermissions", None)
    agent_entry.pop("allowedTools", None)
    agent_entry.pop("settingSources", None)


def sync_cc_to_config() -> dict:
    """Sync Control Center state into main coder config.

    Reads CC registries and produces the agents/roles/fallbacks
    structure that the main orchestrator expects in config.json.

    Returns the updated config dict (also saved to disk).
    """
    from ..config import load_cfg, save_cfg

    cfg = load_cfg()

    if not is_control_center_initialized():
        return cfg

    pr = ProviderRegistry()
    pr.load_defaults()  # Ensure supported_roles stay in sync with code changes
    sr = SubscriptionRegistry()
    ar = AgentRegistry()

    cc_agents = ar.list_all()
    cc_providers = {p.id: p for p in pr.list_all()}
    cc_subscriptions = {s.id: s for s in sr.list_all()}

    if not cc_agents:
        return cfg

    existing_agents = cfg.get("agents", {})
    agents = {
        name: entry
        for name, entry in existing_agents.items()
        if not entry.get("_cc_managed")
    }
    # Start with existing roles/fallbacks to preserve manually-set values
    # Only override keys that CC explicitly assigns
    roles: dict[str, str] = dict(cfg.get("roles", {}))
    fallbacks: dict[str, str] = dict(cfg.get("fallbacks", {}))

    active_cc_agents = [cc_agent for cc_agent in cc_agents if cc_agent.enabled]
    claude_runtime = _load_claude_runtime_settings()
    canonical_agents: dict[str, object] = {}
    for cc_agent in active_cc_agents:
        candidate_name = cc_provider_to_agent_name(cc_agent.preferred_provider_id)
        current = canonical_agents.get(candidate_name)
        if _prefer_agent(cc_agent, current):
            canonical_agents[candidate_name] = cc_agent

    for agent_name, cc_agent in canonical_agents.items():
        provider_id = cc_agent.preferred_provider_id
        catalog_entry = AGENT_CATALOG.get(agent_name)
        subscription = cc_subscriptions.get(cc_agent.subscription_id)
        credential_ref = ""
        access_type = None
        if subscription:
            credential_ref = str(subscription.credential_ref or "").strip()
            access_type = subscription.access_type

        # Build agent entry in main config format
        if catalog_entry:
            cmd = agent_default_cmd(agent_name)
            model = cc_agent.model or agent_default_model(agent_name)
        else:
            cmd = "claude"
            model = cc_agent.model or ""

        # Determine auth method from CC provider
        provider = cc_providers.get(provider_id)
        auth_types = []
        if provider:
            auth_types = [a.value for a in provider.auth_types]

        uses_openai_api = provider_id == "openai" and access_type == AccessType.API_KEY

        if uses_openai_api:
            auth_method = {"kind": "openai_compatible_provider"}
        elif catalog_entry:
            auth_method = {"kind": catalog_entry.auth_kind}
        elif "oauth" in auth_types or "device_auth" in auth_types:
            auth_method = {"kind": "oauth_or_device_code"}
        elif "api_key" in auth_types:
            auth_method = {"kind": "claude_provider_baseurl" if agent_name == "minimax" else "openai_compatible_provider"}
        else:
            auth_method = {}

        agent_entry = agents.get(agent_name, {})
        if uses_openai_api:
            cmd = "python3"
            if not model:
                model = OPENAI_API_DEFAULT_MODEL
            agent_entry["executionMode"] = "api_json_agent"
        else:
            agent_entry.pop("executionMode", None)
        agent_entry["cmd"] = cmd
        agent_entry["model"] = model
        agent_entry["authMethod"] = auth_method
        agent_entry.pop("baseUrl", None)
        agent_entry.pop("providerKeySource", None)
        provider_base_url = ""
        provider_env_key = ""
        provider_profile = ""
        if catalog_entry:
            provider_base_url = catalog_entry.provider_base_url or ""
            provider_env_key = catalog_entry.provider_env_key or ""
            provider_profile = catalog_entry.provider_profile or ""
        if uses_openai_api:
            provider_base_url = OPENAI_API_BASE_URL
            provider_env_key = "OPENAI_API_KEY"
            provider_profile = ""
        if provider and provider.api_base_url:
            provider_base_url = provider.api_base_url
        if provider_base_url:
            agent_entry["providerBaseUrl"] = provider_base_url
        else:
            agent_entry.pop("providerBaseUrl", None)
        if provider_env_key:
            agent_entry["providerEnvKey"] = provider_env_key
        else:
            agent_entry.pop("providerEnvKey", None)
        if provider_profile:
            agent_entry["profile"] = provider_profile
        else:
            agent_entry.pop("profile", None)
        if provider_id:
            agent_entry["ccProviderId"] = provider_id
        else:
            agent_entry.pop("ccProviderId", None)
        if cc_agent.subscription_id:
            agent_entry["ccSubscriptionId"] = cc_agent.subscription_id
        else:
            agent_entry.pop("ccSubscriptionId", None)
        if credential_ref:
            agent_entry["ccCredentialRef"] = credential_ref
        else:
            agent_entry.pop("ccCredentialRef", None)
        agent_entry["oauthReady"] = bool(credential_ref)
        agent_entry["available"] = _command_available(cmd)
        if agent_name == "claude":
            _apply_claude_runtime(agent_entry, claude_runtime)
        agent_entry["_cc_managed"] = True
        agents[agent_name] = agent_entry

    # Roles and fallbacks are USER-CONTROLLED (set via wizard or CC admin menu).
    # The bridge only syncs agent metadata (cmd, model, available, oauthReady),
    # never overwrites the user's explicit role assignments.

    # Ensure all AGENT_CATALOG agents that are installed on the system
    # appear in the config, even if they have no CC agent entry.
    # This allows kimi, gemini, etc. to be assigned roles without
    # requiring explicit CC agent registration.
    for catalog_name, catalog_entry in AGENT_CATALOG.items():
        if catalog_name in agents:
            continue
        cmd = agent_default_cmd(catalog_name)
        if not _command_available(cmd):
            continue
        # Agent CLI is installed but not in CC — add a minimal entry
        agent_entry = existing_agents.get(catalog_name, {})
        agent_entry["cmd"] = cmd
        agent_entry["model"] = agent_default_model(catalog_name)
        agent_entry.setdefault("available", True)
        if catalog_entry.auth_kind == "oauth_or_device_code":
            # For OAuth agents, check if they have cached credentials
            agent_entry.setdefault("oauthReady", True)
        else:
            agent_entry.setdefault("oauthReady", True)
        agents[catalog_name] = agent_entry

    cfg["agents"] = agents

    # Sync parallel-coder settings from CC
    try:
        from .setup import _load_parallel_settings
        cc_parallel = _load_parallel_settings()
        if cc_parallel:
            existing_parallel = cfg.get("parallel", {})
            # CC settings override: enabled, maxWorkers, verifierBacklogThreshold
            if "enabled" in cc_parallel:
                existing_parallel["enabled"] = cc_parallel["enabled"]
            if "maxWorkers" in cc_parallel:
                existing_parallel["maxWorkers"] = cc_parallel["maxWorkers"]
            if "verifierBacklogThreshold" in cc_parallel:
                existing_parallel["verifierBacklogThreshold"] = cc_parallel["verifierBacklogThreshold"]
            # Build worker pool from CC coder agents if parallel is enabled
            if cc_parallel.get("enabled"):
                coder_agents = [
                    a for a in active_cc_agents
                    if a.enabled and a.role.value == "coder"
                ]
                if coder_agents:
                    workers = []
                    seen_workers: set[str] = set()
                    for ca in coder_agents:
                        agent_name = cc_provider_to_agent_name(ca.preferred_provider_id)
                        if agent_name in seen_workers:
                            continue
                        seen_workers.add(agent_name)
                        workers.append({"agent": agent_name, "count": 1})
                    existing_parallel["workers"] = workers
            cfg["parallel"] = existing_parallel
    except Exception as exc:
        logger.debug("CC parallel config sync failed: %s", exc)

    cfg["_cc_synced"] = True

    save_cfg(cfg)
    return cfg


def ensure_cc_or_fail() -> None:
    """Check that CC is initialized and in READY mode, or raise SystemExit.

    Called before coder code/run to enforce the CC-first architecture.
    """
    if not is_control_center_initialized():
        raise SystemExit(
            "AI Control Center nicht eingerichtet.\n"
            "Bitte zuerst: coder admin  (oder: coder setup --wizard)\n"
            "Das Control Center muss eingerichtet sein, bevor coder code/run gestartet werden kann."
        )

    mode = get_system_mode()
    if mode == SystemMode.BLOCKED:
        raise SystemExit(
            "AI Control Center ist blockiert (fehlende Provider/Subscriptions/Agents).\n"
            "Bitte einrichten: coder admin"
        )

    if mode == SystemMode.DEGRADED:
        import sys
        print(
            "WARNUNG: AI Control Center im DEGRADED-Modus "
            "(Credentials fehlen oder ungueltig).\n"
            "Ausfuehrung wird versucht, kann aber fehlschlagen.\n"
            "Zur Behebung: coder admin --setup",
            file=sys.stderr,
        )

    # Sync CC data to main config
    sync_cc_to_config()
