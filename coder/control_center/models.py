"""AI Control Center - Core Models for Provider, Subscription, and Agent."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


# ---------------------------------------------------------------------------
# Enums for states and types
# ---------------------------------------------------------------------------

class SubscriptionState(Enum):
    """Subscription lifecycle states."""
    UNCONFIGURED = "unconfigured"
    CONFIGURED = "configured"
    VALIDATING = "validating"
    READY = "ready"
    ACTIVE = "active"
    WARNING = "warning"
    DEGRADED = "degraded"
    RATE_LIMITED = "rate_limited"
    QUOTA_EXHAUSTED = "quota_exhausted"
    AWAITING_RESET = "awaiting_reset"
    AUTH_FAILED = "auth_failed"
    DISABLED = "disabled"
    EXPIRED = "expired"


class AgentState(Enum):
    """Agent lifecycle states."""
    DRAFT = "draft"
    READY = "ready"
    ACTIVE = "active"
    FALLBACK_ONLY = "fallback_only"
    SUSPENDED = "suspended"
    DEGRADED = "degraded"
    DISABLED = "disabled"
    REMOVED = "removed"


class IntegrationClass(Enum):
    """Integration level for providers."""
    FULLY_INTEGRATED = "fully_integrated"
    PARTIALLY_INTEGRATED = "partially_integrated"
    MANAGED_ONLY = "managed_only"


class AgentRole(Enum):
    """Roles an agent can play."""
    BOSS = "boss"
    CODER = "coder"
    VERIFIER = "verifier"
    FALLBACK = "fallback"


class AccessType(Enum):
    """Type of access for subscriptions."""
    OAUTH = "oauth"
    API_KEY = "api_key"
    DEVICE_AUTH = "device_auth"


class HealthStatus(Enum):
    """Health status for providers, subscriptions, and agents."""
    HEALTHY = "healthy"
    WARNING = "warning"
    DEGRADED = "degraded"
    FAILED = "failed"
    UNKNOWN = "unknown"


class FallbackPriority(Enum):
    """Priority level for fallback agents."""
    PRIMARY = "primary"
    SECONDARY = "secondary"
    EMERGENCY = "emergency"


# ---------------------------------------------------------------------------
# Provider Model
# ---------------------------------------------------------------------------

@dataclass
class Provider:
    """AI Provider descriptor."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    display_name: str = ""

    # Capabilities
    model_families: list[str] = field(default_factory=list)
    supported_roles: list[AgentRole] = field(default_factory=list)

    # Auth
    auth_types: list[AccessType] = field(default_factory=list)
    auth_url: str = ""
    api_base_url: str = ""

    # Limits
    rate_limits: dict[str, Any] = field(default_factory=dict)
    quota_structure: dict[str, Any] = field(default_factory=dict)

    # Integration
    integration_class: IntegrationClass = IntegrationClass.MANAGED_ONLY

    # Polling (0 = use global default)
    polling_interval_seconds: int = 0

    # Health
    health_status: HealthStatus = HealthStatus.UNKNOWN

    # Metadata
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    enabled: bool = True

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "display_name": self.display_name,
            "model_families": self.model_families,
            "supported_roles": [r.value for r in self.supported_roles],
            "auth_types": [a.value for a in self.auth_types],
            "auth_url": self.auth_url,
            "api_base_url": self.api_base_url,
            "rate_limits": self.rate_limits,
            "quota_structure": self.quota_structure,
            "integration_class": self.integration_class.value,
            "polling_interval_seconds": self.polling_interval_seconds,
            "health_status": self.health_status.value,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Provider:
        """Create from dictionary."""
        try:
            health_status = HealthStatus(data.get("health_status", "unknown"))
        except (ValueError, KeyError):
            health_status = HealthStatus.UNKNOWN
        return cls(
            id=data.get("id", str(uuid.uuid4())),
            name=data.get("name", ""),
            display_name=data.get("display_name", ""),
            model_families=data.get("model_families", []),
            supported_roles=[AgentRole(r) for r in data.get("supported_roles", [])],
            auth_types=[AccessType(a) for a in data.get("auth_types", [])],
            auth_url=data.get("auth_url", ""),
            api_base_url=data.get("api_base_url", ""),
            rate_limits=data.get("rate_limits", {}),
            quota_structure=data.get("quota_structure", {}),
            integration_class=IntegrationClass(data.get("integration_class", "managed_only")),
            polling_interval_seconds=data.get("polling_interval_seconds", 0),
            health_status=health_status,
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else datetime.now(),
            updated_at=datetime.fromisoformat(data["updated_at"]) if data.get("updated_at") else datetime.now(),
            enabled=data.get("enabled", True),
        )


# ---------------------------------------------------------------------------
# Subscription Model
# ---------------------------------------------------------------------------

@dataclass
class Subscription:
    """User subscription to an AI provider."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    provider_id: str = ""

    # Access
    access_type: AccessType = AccessType.OAUTH
    credential_ref: str = ""

    # Status
    state: SubscriptionState = SubscriptionState.UNCONFIGURED
    health_status: HealthStatus = HealthStatus.UNKNOWN
    last_sync: datetime | None = None
    last_error: str = ""
    credential_status: str = "untested"

    # Credential validation (synced from CredentialStore)
    last_validated: datetime | None = None
    validation_status: str = "untested"  # untested, valid, invalid, expired, unknown
    validation_error: str = ""

    # Quota info
    quota_info: dict[str, Any] = field(default_factory=dict)
    reset_times: dict[str, datetime] = field(default_factory=dict)

    # Usage
    current_usage: dict[str, Any] = field(default_factory=dict)

    # Metadata
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    enabled: bool = True

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "provider_id": self.provider_id,
            "access_type": self.access_type.value,
            "state": self.state.value,
            "health_status": self.health_status.value,
            "last_sync": self.last_sync.isoformat() if self.last_sync else None,
            "last_error": self.last_error,
            "credential_ref": self.credential_ref,
            "credential_status": self.credential_status,
            "last_validated": self.last_validated.isoformat() if self.last_validated else None,
            "validation_status": self.validation_status,
            "validation_error": self.validation_error,
            "quota_info": self.quota_info,
            "reset_times": {k: v.isoformat() for k, v in self.reset_times.items()},
            "current_usage": self.current_usage,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Subscription:
        """Create from dictionary."""
        reset_times = {}
        for k, v in (data.get("reset_times") or {}).items():
            if isinstance(v, str):
                reset_times[k] = datetime.fromisoformat(v)
            else:
                reset_times[k] = v

        try:
            health_status = HealthStatus(data.get("health_status", "unknown"))
        except (ValueError, KeyError):
            health_status = HealthStatus.UNKNOWN

        return cls(
            id=data.get("id", str(uuid.uuid4())),
            name=data.get("name", ""),
            provider_id=data.get("provider_id", ""),
            access_type=AccessType(data.get("access_type", "oauth")),
            credential_ref=data.get("credential_ref", data.get("credentials_ref", "")),
            state=SubscriptionState(data.get("state", "unconfigured")),
            health_status=health_status,
            last_sync=datetime.fromisoformat(data["last_sync"]) if data.get("last_sync") else None,
            last_error=data.get("last_error", ""),
            credential_status=data.get("credential_status", "untested"),
            last_validated=datetime.fromisoformat(data["last_validated"]) if data.get("last_validated") else None,
            validation_status=data.get("validation_status", "untested"),
            validation_error=data.get("validation_error", ""),
            quota_info=data.get("quota_info", {}),
            reset_times=reset_times,
            current_usage=data.get("current_usage", {}),
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else datetime.now(),
            updated_at=datetime.fromisoformat(data["updated_at"]) if data.get("updated_at") else datetime.now(),
            enabled=data.get("enabled", True),
        )

    @property
    def credentials_ref(self) -> str:
        """Backward-compatible alias for older persisted field names."""
        return self.credential_ref

    @credentials_ref.setter
    def credentials_ref(self, value: str) -> None:
        self.credential_ref = value


# ---------------------------------------------------------------------------
# Agent Model
# ---------------------------------------------------------------------------

@dataclass
class Agent:
    """Agent configuration in the system."""
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    role: AgentRole = AgentRole.CODER
    purpose: str = ""

    # Provider binding
    preferred_provider_id: str = ""
    subscription_id: str = ""

    # Model
    model: str = ""
    alternative_models: list[str] = field(default_factory=list)

    # Priority & fallback
    priority: int = 100
    fallback_chain: list[str] = field(default_factory=list)
    fallback_priority: FallbackPriority = FallbackPriority.PRIMARY

    # Behavior
    policy_rules: list[str] = field(default_factory=list)
    budget_behavior: str = "use_primary"  # use_primary, prefer_fallback, pause_on_warning
    error_strategy: str = "retry_then_fallback"  # retry, fallback, pause

    # Status
    state: AgentState = AgentState.DRAFT
    health_status: HealthStatus = HealthStatus.UNKNOWN

    # Metadata
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    enabled: bool = True

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role.value,
            "purpose": self.purpose,
            "preferred_provider_id": self.preferred_provider_id,
            "subscription_id": self.subscription_id,
            "model": self.model,
            "alternative_models": self.alternative_models,
            "priority": self.priority,
            "fallback_chain": self.fallback_chain,
            "fallback_priority": self.fallback_priority.value,
            "policy_rules": self.policy_rules,
            "budget_behavior": self.budget_behavior,
            "error_strategy": self.error_strategy,
            "state": self.state.value,
            "health_status": self.health_status.value,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, data: dict) -> Agent:
        """Create from dictionary."""
        try:
            fallback_priority = FallbackPriority(data.get("fallback_priority", "primary"))
        except (ValueError, KeyError):
            fallback_priority = FallbackPriority.PRIMARY
        try:
            health_status = HealthStatus(data.get("health_status", "unknown"))
        except (ValueError, KeyError):
            health_status = HealthStatus.UNKNOWN
        return cls(
            id=data.get("id", str(uuid.uuid4())),
            name=data.get("name", ""),
            role=AgentRole(data.get("role", "coder")),
            purpose=data.get("purpose", ""),
            preferred_provider_id=data.get("preferred_provider_id", ""),
            subscription_id=data.get("subscription_id", ""),
            model=data.get("model", ""),
            alternative_models=data.get("alternative_models", []),
            priority=data.get("priority", 100),
            fallback_chain=data.get("fallback_chain", []),
            fallback_priority=fallback_priority,
            policy_rules=data.get("policy_rules", []),
            budget_behavior=data.get("budget_behavior", "use_primary"),
            error_strategy=data.get("error_strategy", "retry_then_fallback"),
            state=AgentState(data.get("state", "draft")),
            health_status=health_status,
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else datetime.now(),
            updated_at=datetime.fromisoformat(data["updated_at"]) if data.get("updated_at") else datetime.now(),
            enabled=data.get("enabled", True),
        )


# ---------------------------------------------------------------------------
# Default Providers
# ---------------------------------------------------------------------------

DEFAULT_PROVIDERS: list[Provider] = [
    Provider(
        id="anthropic",
        name="anthropic",
        display_name="Anthropic / Claude",
        model_families=["claude-opus", "claude-sonnet", "claude-haiku"],
        supported_roles=[AgentRole.BOSS, AgentRole.CODER, AgentRole.VERIFIER, AgentRole.FALLBACK],
        auth_types=[AccessType.OAUTH, AccessType.DEVICE_AUTH],
        auth_url="https://auth.anthropic.com",
        integration_class=IntegrationClass.FULLY_INTEGRATED,
    ),
    Provider(
        id="openai",
        name="openai",
        display_name="OpenAI / ChatGPT",
        model_families=["gpt-4", "gpt-4o", "gpt-4-turbo", "gpt-3.5-turbo"],
        supported_roles=[AgentRole.BOSS, AgentRole.CODER, AgentRole.VERIFIER, AgentRole.FALLBACK],
        auth_types=[AccessType.OAUTH, AccessType.API_KEY],
        auth_url="https://platform.openai.com",
        integration_class=IntegrationClass.PARTIALLY_INTEGRATED,
    ),
    Provider(
        id="minimax",
        name="minimax",
        display_name="MiniMax",
        model_families=["MiniMax-M2.7", "MiniMax-M2.5", "MiniMax-M2.1", "MiniMax-M2"],
        supported_roles=[AgentRole.VERIFIER, AgentRole.CODER],
        auth_types=[AccessType.API_KEY],
        api_base_url="https://api.minimax.io/anthropic",
        integration_class=IntegrationClass.FULLY_INTEGRATED,
    ),
    Provider(
        id="zai",
        name="zai",
        display_name="z.ai / GLM",
        model_families=["glm-4.7", "glm-5", "glm-4.6", "glm-4.5", "glm-4.5-air"],
        supported_roles=[AgentRole.CODER, AgentRole.FALLBACK],
        auth_types=[AccessType.API_KEY],
        api_base_url="https://api.z.ai/api/coding/paas/v4",
        integration_class=IntegrationClass.FULLY_INTEGRATED,
    ),
    Provider(
        id="kimi",
        name="kimi",
        display_name="Kimi Code CLI",
        model_families=["kimi-k2-5", "kimi-latest"],
        supported_roles=[AgentRole.BOSS, AgentRole.CODER, AgentRole.VERIFIER, AgentRole.FALLBACK],
        auth_types=[AccessType.OAUTH],
        auth_url="https://kimi.com/code",
        integration_class=IntegrationClass.FULLY_INTEGRATED,
    ),
    Provider(
        id="gemini",
        name="gemini",
        display_name="Google Gemini CLI",
        model_families=["gemini-2.5-pro", "gemini-2.5-flash"],
        supported_roles=[AgentRole.BOSS, AgentRole.CODER, AgentRole.VERIFIER, AgentRole.FALLBACK],
        auth_types=[AccessType.OAUTH],
        auth_url="https://gemini.google.com",
        integration_class=IntegrationClass.FULLY_INTEGRATED,
    ),
    Provider(
        id="grok",
        name="grok",
        display_name="xAI Grok",
        model_families=["grok-2", "grok-beta"],
        supported_roles=[AgentRole.CODER, AgentRole.FALLBACK],
        auth_types=[AccessType.API_KEY],
        integration_class=IntegrationClass.MANAGED_ONLY,
    ),
]


def get_default_provider(provider_id: str) -> Provider | None:
    """Get a default provider by ID."""
    for provider in DEFAULT_PROVIDERS:
        if provider.id == provider_id:
            return provider
    return None
