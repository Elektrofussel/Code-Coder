"""AI Control Center - Central management for AI providers, subscriptions, and agents.

This module provides:
- Provider Registry: Management of AI providers (Anthropic, OpenAI, MiniMax, etc.)
- Subscription Registry: User subscriptions and credentials
- Agent Registry: Agent configurations and assignments
- State machines for lifecycle management
- Policy Engine: Rules and routing logic
- Quota Monitor: Usage tracking and polling
"""
from __future__ import annotations

from .credentials import (
    Credential,
    CredentialStatus,
    CredentialStore,
    CredentialType,
    encrypt_secret,
    decrypt_secret,
    get_credential_store,
    validate_credential_for_provider,
)
from .models import (
    AccessType,
    Agent,
    AgentRole,
    AgentState,
    DEFAULT_PROVIDERS,
    FallbackPriority,
    HealthStatus,
    IntegrationClass,
    Provider,
    Subscription,
    SubscriptionState,
    get_default_provider,
)
from .policy import (
    AuditEvent,
    AuditLogger,
    EventSeverity,
    EventType,
    Policy,
    PolicyAction,
    PolicyEngine,
    PolicyRuleType,
    PolicyTrigger,
    get_default_policies,
)
from .quota import (
    QuotaInfo,
    QuotaMonitor,
    QuotaStatus,
    PollingMode,
    TrustLevel,
    format_reset_time_berlin,
    get_next_reset_time,
    get_quota_monitor,
)
from .registry import (
    AgentRegistry,
    ProviderRegistry,
    SubscriptionRegistry,
    check_has_minimum_entities,
    get_control_center_config,
    is_control_center_initialized,
    set_control_center_initialized,
)
from .setup import (
    SystemMode,
    check_and_run_setup,
    get_mode_restrictions,
    get_setup_status,
    get_system_mode,
    is_agent_execution_allowed,
    run_interactive_setup_wizard,
    run_setup_wizard,
)
from .providers import (
    BaseProviderAdapter,
    ProviderQuotaData,
    ADAPTER_REGISTRY,
    get_adapter,
    sync_quota_for_subscription,
)
from .routing import (
    RoutingDecision,
    RoutingEngine,
    get_routing_engine,
)
from .bridge import (
    ensure_cc_or_fail,
    sync_cc_to_config,
    cc_provider_to_agent_name,
)
from .quota import (
    convert_to_local_time,
    convert_to_utc,
)

__all__ = [
    # Credentials
    "Credential",
    "CredentialStatus",
    "CredentialStore",
    "CredentialType",
    "encrypt_secret",
    "decrypt_secret",
    "get_credential_store",
    "validate_credential_for_provider",
    # Models
    "Provider",
    "Subscription",
    "Agent",
    "SubscriptionState",
    "AgentState",
    "IntegrationClass",
    "AgentRole",
    "AccessType",
    "FallbackPriority",
    "HealthStatus",
    "DEFAULT_PROVIDERS",
    "get_default_provider",
    # Registry
    "ProviderRegistry",
    "SubscriptionRegistry",
    "AgentRegistry",
    "check_has_minimum_entities",
    # Policy
    "Policy",
    "PolicyAction",
    "PolicyTrigger",
    "PolicyEngine",
    "PolicyRuleType",
    "EventType",
    "EventSeverity",
    "AuditEvent",
    "AuditLogger",
    "get_default_policies",
    # Quota
    "QuotaInfo",
    "QuotaMonitor",
    "QuotaStatus",
    "PollingMode",
    "TrustLevel",
    "get_quota_monitor",
    "get_next_reset_time",
    "format_reset_time_berlin",
    # Setup
    "is_control_center_initialized",
    "set_control_center_initialized",
    "get_control_center_config",
    "SystemMode",
    "get_system_mode",
    "get_mode_restrictions",
    "is_agent_execution_allowed",
    "run_setup_wizard",
    "run_interactive_setup_wizard",
    "check_and_run_setup",
    "get_setup_status",
    # Providers / adapters
    "BaseProviderAdapter",
    "ProviderQuotaData",
    "ADAPTER_REGISTRY",
    "get_adapter",
    "sync_quota_for_subscription",
    # Routing
    "RoutingDecision",
    "RoutingEngine",
    "get_routing_engine",
    # Bridge
    "ensure_cc_or_fail",
    "sync_cc_to_config",
    "cc_provider_to_agent_name",
    # Timezone helpers
    "convert_to_local_time",
    "convert_to_utc",
]
