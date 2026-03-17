"""AI Control Center - Setup Wizard."""
from __future__ import annotations

import json
from pathlib import Path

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


def run_setup_wizard(
    interactive: bool = True,
    provider_id: str = "anthropic",
    subscription_name: str = "default",
    agent_name: str = "main",
    agent_role: str = "coder",
    model: str = "claude-opus-4-6",
) -> dict:
    """Run the Control Center setup wizard.

    Args:
        interactive: Whether to run in interactive mode
        provider_id: Provider ID to use (default: anthropic)
        subscription_name: Name for the subscription
        agent_name: Name for the agent
        agent_role: Role for the agent (boss, coder, verifier, fallback)
        model: Model to use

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

    audit_logger.log(
        event_type=EventType.PROVIDER_ADDED,
        entity_type="provider",
        entity_id=provider.id,
        entity_name=provider.display_name,
        message=f"Provider {provider.display_name} added via setup wizard",
    )

    # Create subscription
    subscription = Subscription(
        name=subscription_name,
        provider_id=provider.id,
        access_type=AccessType.OAUTH if provider.auth_types else AccessType.API_KEY,
        state=SubscriptionState.CONFIGURED,
        enabled=True,
    )
    subscription = subscription_registry.add(subscription)
    result["subscription"] = subscription.to_dict()

    audit_logger.log(
        event_type=EventType.SUBSCRIPTION_ADDED,
        entity_type="subscription",
        entity_id=subscription.id,
        entity_name=subscription.name,
        new_state=subscription.state.value,
        message=f"Subscription {subscription.name} created",
    )

    # Create agent
    agent_role_enum = AgentRole(agent_role)
    agent = Agent(
        name=agent_name,
        role=agent_role_enum,
        purpose=f"Primary {agent_role} agent",
        preferred_provider_id=provider.id,
        subscription_id=subscription.id,
        model=model,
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

    result["success"] = True
    return result


def check_and_run_setup() -> bool:
    """Check if Control Center needs setup and run wizard if needed.

    Returns:
        True if Control Center is now initialized
    """
    if is_control_center_initialized():
        return True

    # Run non-interactive setup with defaults
    try:
        run_setup_wizard(interactive=False)
        return is_control_center_initialized()
    except Exception as e:
        print(f"Setup failed: {e}")
        return False


def get_setup_status() -> dict:
    """Get the current setup status of the Control Center."""
    if not is_control_center_initialized():
        return {
            "initialized": False,
            "providers": 0,
            "subscriptions": 0,
            "agents": 0,
        }

    provider_registry = ProviderRegistry()
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()

    return {
        "initialized": True,
        "providers": len(provider_registry.list_all()),
        "subscriptions": len(subscription_registry.list_all()),
        "agents": len(agent_registry.list_all()),
    }
