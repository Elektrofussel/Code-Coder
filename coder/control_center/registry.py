"""AI Control Center - Registry management for providers, subscriptions, and agents."""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from .models import (
    Agent,
    AgentState,
    DEFAULT_PROVIDERS,
    Provider,
    Subscription,
    SubscriptionState,
    get_default_provider,
)


# Control Center data directory
CC_BASE = Path.home() / ".coder" / "control_center"
CC_PROVIDERS = CC_BASE / "providers.json"
CC_SUBSCRIPTIONS = CC_BASE / "subscriptions.json"
CC_AGENTS = CC_BASE / "agents.json"
CC_CONFIG = CC_BASE / "config.json"
_cc_cache_lock = threading.Lock()
_cc_payload_cache: dict[str, tuple[int | None, dict[str, Any]]] = {}


def _cc_cache_key(path: Path) -> str:
    return str(path)


def _cc_path_mtime_ns(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def _read_cached_cc_payload(path: Path, default_key: str) -> dict[str, Any]:
    key = _cc_cache_key(path)
    mtime = _cc_path_mtime_ns(path)
    with _cc_cache_lock:
        cached = _cc_payload_cache.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {default_key: []} if default_key else {}
    with _cc_cache_lock:
        _cc_payload_cache[key] = (_cc_path_mtime_ns(path), data)
    return data


def _write_cached_cc_payload(path: Path, data: dict[str, Any]) -> None:
    ensure_cc_dir()
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )
    with _cc_cache_lock:
        _cc_payload_cache[_cc_cache_key(path)] = (_cc_path_mtime_ns(path), data)


def ensure_cc_dir() -> None:
    """Ensure Control Center directory exists."""
    CC_BASE.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------------------
# Provider Registry
# ---------------------------------------------------------------------------

class ProviderRegistry:
    """Registry for AI providers."""

    def __init__(self):
        self._providers: dict[str, Provider] = {}
        self._load()

    def _load(self) -> None:
        """Load providers from disk."""
        ensure_cc_dir()
        if CC_PROVIDERS.exists():
            try:
                data = _read_cached_cc_payload(CC_PROVIDERS, "providers")
                for pdata in data.get("providers", []):
                    p = Provider.from_dict(pdata)
                    self._providers[p.id] = p
            except Exception as exc:
                logger.warning("Failed to load providers from %s: %s", CC_PROVIDERS, exc)

    def _save(self) -> None:
        """Save providers to disk."""
        data = {
            "providers": [p.to_dict() for p in self._providers.values()],
        }
        _write_cached_cc_payload(CC_PROVIDERS, data)

    def add(self, provider: Provider) -> Provider:
        """Add or update a provider."""
        self._providers[provider.id] = provider
        self._save()
        return provider

    def get(self, provider_id: str) -> Provider | None:
        """Get a provider by ID."""
        return self._providers.get(provider_id)

    def update(self, provider: Provider) -> Provider:
        """Update an existing provider (alias for add)."""
        return self.add(provider)

    def list_all(self) -> list[Provider]:
        """List all providers."""
        return list(self._providers.values())

    def list_enabled(self) -> list[Provider]:
        """List enabled providers."""
        return [p for p in self._providers.values() if p.enabled]

    def remove(self, provider_id: str) -> bool:
        """Remove a provider."""
        if provider_id in self._providers:
            del self._providers[provider_id]
            self._save()
            return True
        return False

    def load_defaults(self) -> None:
        """Load default providers, updating supported_roles from defaults."""
        for p in DEFAULT_PROVIDERS:
            if p.id not in self._providers:
                self._providers[p.id] = p
            else:
                # Always update supported_roles from defaults so code changes
                # (e.g. adding boss/verifier to gemini) propagate to existing installs.
                self._providers[p.id].supported_roles = p.supported_roles
        self._save()

    def get_or_create_default(self, provider_id: str) -> Provider:
        """Get existing or create from defaults."""
        if provider_id in self._providers:
            return self._providers[provider_id]
        default = get_default_provider(provider_id)
        if default:
            self.add(default)
            return default
        raise ValueError(f"Unknown provider: {provider_id}")


# ---------------------------------------------------------------------------
# Subscription Registry
# ---------------------------------------------------------------------------

class SubscriptionRegistry:
    """Registry for user subscriptions."""

    def __init__(self):
        self._subscriptions: dict[str, Subscription] = {}
        self._load()

    def _load(self) -> None:
        """Load subscriptions from disk."""
        ensure_cc_dir()
        if CC_SUBSCRIPTIONS.exists():
            try:
                data = _read_cached_cc_payload(CC_SUBSCRIPTIONS, "subscriptions")
                for sdata in data.get("subscriptions", []):
                    s = Subscription.from_dict(sdata)
                    self._subscriptions[s.id] = s
            except Exception as exc:
                logger.warning("Failed to load subscriptions from %s: %s", CC_SUBSCRIPTIONS, exc)

    def _save(self) -> None:
        """Save subscriptions to disk."""
        data = {
            "subscriptions": [s.to_dict() for s in self._subscriptions.values()],
        }
        _write_cached_cc_payload(CC_SUBSCRIPTIONS, data)

    def add(self, subscription: Subscription) -> Subscription:
        """Add or update a subscription."""
        self._subscriptions[subscription.id] = subscription
        self._save()
        return subscription

    def update(self, subscription: Subscription) -> Subscription:
        """Update an existing subscription."""
        self._subscriptions[subscription.id] = subscription
        self._save()
        return subscription

    def get(self, subscription_id: str) -> Subscription | None:
        """Get a subscription by ID."""
        return self._subscriptions.get(subscription_id)

    def get_by_name(self, name: str) -> Subscription | None:
        """Get the first subscription by name."""
        for s in self._subscriptions.values():
            if s.name == name:
                return s
        return None

    def get_by_name_and_provider(self, name: str, provider_id: str) -> Subscription | None:
        """Get a subscription by name scoped to a provider."""
        for s in self._subscriptions.values():
            if s.name == name and s.provider_id == provider_id:
                return s
        return None

    def list_all(self) -> list[Subscription]:
        """List all subscriptions."""
        return list(self._subscriptions.values())

    def list_enabled(self) -> list[Subscription]:
        """List enabled subscriptions."""
        return [s for s in self._subscriptions.values() if s.enabled]

    def list_by_provider(self, provider_id: str) -> list[Subscription]:
        """List subscriptions for a provider."""
        return [s for s in self._subscriptions.values() if s.provider_id == provider_id]

    def list_by_state(self, state: SubscriptionState) -> list[Subscription]:
        """List subscriptions in a specific state."""
        return [s for s in self._subscriptions.values() if s.state == state]

    def remove(self, subscription_id: str) -> bool:
        """Remove a subscription."""
        if subscription_id in self._subscriptions:
            del self._subscriptions[subscription_id]
            self._save()
            return True
        return False


# ---------------------------------------------------------------------------
# Agent Registry
# ---------------------------------------------------------------------------

class AgentRegistry:
    """Registry for agents."""

    def __init__(self):
        self._agents: dict[str, Agent] = {}
        self._load()

    def _load(self) -> None:
        """Load agents from disk."""
        ensure_cc_dir()
        if CC_AGENTS.exists():
            try:
                data = _read_cached_cc_payload(CC_AGENTS, "agents")
                for adata in data.get("agents", []):
                    a = Agent.from_dict(adata)
                    self._agents[a.id] = a
            except Exception as exc:
                logger.warning("Failed to load agents from %s: %s", CC_AGENTS, exc)

    def _save(self) -> None:
        """Save agents to disk."""
        data = {
            "agents": [a.to_dict() for a in self._agents.values()],
        }
        _write_cached_cc_payload(CC_AGENTS, data)

    def add(self, agent: Agent) -> Agent:
        """Add or update an agent."""
        self._agents[agent.id] = agent
        self._save()
        return agent

    def get(self, agent_id: str) -> Agent | None:
        """Get an agent by ID."""
        return self._agents.get(agent_id)

    def get_by_name(self, name: str) -> Agent | None:
        """Get an agent by name."""
        for a in self._agents.values():
            if a.name == name:
                return a
        return None

    def list_all(self) -> list[Agent]:
        """List all agents."""
        return list(self._agents.values())

    def list_enabled(self) -> list[Agent]:
        """List enabled agents."""
        return [a for a in self._agents.values() if a.enabled]

    def list_by_role(self, role: str) -> list[Agent]:
        """List agents by role."""
        return [a for a in self._agents.values() if a.role.value == role]

    def list_by_state(self, state: AgentState) -> list[Agent]:
        """List agents in a specific state."""
        return [a for a in self._agents.values() if a.state == state]

    def list_by_subscription(self, subscription_id: str) -> list[Agent]:
        """List agents using a subscription."""
        return [a for a in self._agents.values() if a.subscription_id == subscription_id]

    def remove(self, agent_id: str) -> bool:
        """Remove an agent."""
        if agent_id in self._agents:
            del self._agents[agent_id]
            self._save()
            return True
        return False

    def get_primary_for_role(self, role: str) -> Agent | None:
        """Get the primary (highest priority) agent for a role."""
        agents = [a for a in self._agents.values() if a.role.value == role and a.enabled]
        if not agents:
            return None
        return min(agents, key=lambda a: a.priority)


# ---------------------------------------------------------------------------
# Control Center initialization check
# ---------------------------------------------------------------------------

def is_control_center_initialized() -> bool:
    """Check if Control Center has been initialized."""
    ensure_cc_dir()
    if not CC_CONFIG.exists():
        return False
    try:
        data = _read_cached_cc_payload(CC_CONFIG, "")
        return data.get("initialized", False)
    except Exception as exc:
        logger.warning("Failed to read CC config %s: %s", CC_CONFIG, exc)
        return False


def get_control_center_config() -> dict[str, Any]:
    """Get Control Center configuration."""
    ensure_cc_dir()
    if CC_CONFIG.exists():
        try:
            return _read_cached_cc_payload(CC_CONFIG, "")
        except Exception as exc:
            logger.warning("Failed to parse CC config %s: %s", CC_CONFIG, exc)
    return {}


def set_control_center_initialized(initialized: bool = True) -> None:
    """Mark Control Center as initialized."""
    ensure_cc_dir()
    config = get_control_center_config()
    config["initialized"] = initialized
    from datetime import datetime
    config["initialized_at"] = datetime.now().isoformat() if initialized else None
    _write_cached_cc_payload(CC_CONFIG, config)


def check_has_minimum_entities() -> bool:
    """Check that CC has at least 1 provider, 1 subscription, and 1 agent."""
    pr = ProviderRegistry()
    sr = SubscriptionRegistry()
    ar = AgentRegistry()
    return bool(pr.list_all() and sr.list_all() and ar.list_all())
