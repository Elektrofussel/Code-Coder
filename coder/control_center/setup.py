"""AI Control Center - Setup Wizard."""
from __future__ import annotations

import json
from enum import Enum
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


class SystemMode(Enum):
    """System operational mode."""
    READY = "READY"       # All credentials set and validated
    DEGRADED = "DEGRADED"  # Initialized but credentials missing/untested
    BLOCKED = "BLOCKED"   # Not initialized or critical error


def get_system_mode() -> SystemMode:
    """Determine the current system operational mode.

    READY:    CC initialized + at least one VALID credential (tested)
    DEGRADED: CC initialized but credentials missing, untested, or invalid.
              In DEGRADED mode only configuration is allowed – no agent execution.
    BLOCKED:  CC not initialized or missing required entities.
    """
    if not is_control_center_initialized():
        return SystemMode.BLOCKED

    # Check for minimum entities
    pr = ProviderRegistry()
    sr = SubscriptionRegistry()
    ar = AgentRegistry()
    if not (pr.list_all() and sr.list_all() and ar.list_all()):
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
            # All credentials exist but none are VALID
            return SystemMode.DEGRADED
        else:
            # No credentials at all
            return SystemMode.DEGRADED
    except Exception:
        return SystemMode.DEGRADED


def is_agent_execution_allowed() -> bool:
    """Check if agent execution is allowed based on SystemMode.

    Only READY mode allows agent execution. DEGRADED allows configuration only.
    """
    return get_system_mode() == SystemMode.READY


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
            "agent_execution": False,
            "configuration": True,
            "description": (
                "System initialized but credentials missing or invalid. "
                "Only configuration allowed. Add/validate credentials to enable agent execution."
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
    model: str = "claude-opus-4-6",
    api_key: str | None = None,
    strict: bool = True,
) -> dict:
    """Run the Control Center setup wizard.

    Args:
        interactive: Whether to run in interactive mode
        provider_id: Provider ID to use (default: anthropic)
        subscription_name: Name for the subscription
        agent_name: Name for the agent
        agent_role: Role for the agent (boss, coder, verifier, fallback)
        model: Model to use
        api_key: Optional API key to set for the provider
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

    # Create agent (only if none with this name exists yet)
    agent_role_enum = AgentRole(agent_role)
    existing_agent = agent_registry.get_by_name(agent_name)
    if existing_agent:
        agent = existing_agent
    else:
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

    # Strict mode enforcement
    if strict:
        if not api_key:
            set_control_center_initialized(False)
            result["success"] = False
            result["system_mode"] = SystemMode.BLOCKED.value
            result["errors"].append(
                "Strict mode: Setup blocked - no credentials provided. "
                "Run with api_key or set strict=False for DEGRADED mode."
            )
            return result

        # If credential was provided but validation failed, block in strict mode
        from .credentials import CredentialStatus
        if credential and credential.status == CredentialStatus.INVALID:
            set_control_center_initialized(False)
            result["success"] = False
            result["system_mode"] = SystemMode.BLOCKED.value
            result["errors"].append(
                f"Strict mode: Credential validation failed - {credential.validation_error}. "
                "Fix the API key or set strict=False for DEGRADED mode."
            )
            return result

    result["success"] = True
    result["system_mode"] = get_system_mode().value
    return result


def run_interactive_setup_wizard() -> dict:
    """Run an interactive setup wizard using Rich prompts.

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
        "Du wählst Provider, Subscription-Name und Agenten-Konfiguration.",
        title="[bold]AI Control Center Setup[/bold]",
        border_style="cyan",
    ))

    # Show provider choices
    console.print("\n[bold yellow]Verfügbare Provider:[/bold yellow]")
    from .models import DEFAULT_PROVIDERS
    for i, p in enumerate(DEFAULT_PROVIDERS, 1):
        console.print(f"  [cyan]{i}[/cyan]. {p.display_name} ({p.id})")

    # Ask for provider selection
    provider_choice = Prompt.ask(
        "\nProvider auswählen (Nummer oder ID)",
        default="1",
    )

    # Resolve provider ID
    selected_provider_id = "anthropic"
    try:
        idx = int(provider_choice) - 1
        if 0 <= idx < len(DEFAULT_PROVIDERS):
            selected_provider_id = DEFAULT_PROVIDERS[idx].id
        else:
            selected_provider_id = provider_choice
    except ValueError:
        selected_provider_id = provider_choice

    # Validate provider ID
    valid_ids = [p.id for p in DEFAULT_PROVIDERS]
    if selected_provider_id not in valid_ids:
        console.print(f"[yellow]Unbekannter Provider '{selected_provider_id}', verwende 'anthropic'.[/yellow]")
        selected_provider_id = "anthropic"

    # Ask for subscription name
    subscription_name = Prompt.ask("Subscription-Name", default="default")

    # Step 3: Credential
    console.print("\n[bold yellow]Zugangsdaten:[/bold yellow]")
    console.print(f"Bitte API-Key oder Token für den Provider [cyan]{selected_provider_id}[/cyan] eingeben.")
    console.print("[dim](Eingabe wird maskiert gespeichert. Leer lassen = überspringen)[/dim]")

    import getpass
    try:
        api_key = getpass.getpass("API-Key / Token (Enter = überspringen): ")
    except Exception:
        api_key = Prompt.ask("API-Key / Token (leer = überspringen)", default="", password=True)

    # Ask for agent configuration
    console.print("\n[bold yellow]Agenten-Konfiguration:[/bold yellow]")
    agent_name = Prompt.ask("Agenten-Name", default="main")

    console.print("Verfügbare Rollen: boss, coder, verifier, fallback")
    agent_role = Prompt.ask("Agenten-Rolle", default="coder")

    # Default model by provider
    default_models = {
        "anthropic": "claude-opus-4-6",
        "openai": "gpt-4o",
        "minimax": "MiniMax-M2",
        "zai": "glm-4.5",
        "kimi": "moonshot-v1-128k",
        "gemini": "gemini-2.0-flash",
        "grok": "grok-3",
    }
    default_model = default_models.get(selected_provider_id, "claude-opus-4-6")
    model = Prompt.ask("Modell", default=default_model)

    # Show summary
    console.print("\n[bold cyan]Zusammenfassung:[/bold cyan]")
    console.print(f"  Provider:     [green]{selected_provider_id}[/green]")
    console.print(f"  Subscription: [green]{subscription_name}[/green]")
    console.print(f"  Agent:        [green]{agent_name}[/green] (Rolle: {agent_role}, Modell: {model})")
    cred_display = "[green]*** (gesetzt)[/green]" if api_key else "[dim](nicht gesetzt)[/dim]"
    console.print(f"  Credential:   {cred_display}")

    if not api_key:
        console.print(
            "\n[yellow]Warnung: Kein Credential gesetzt.[/yellow] "
            "Das Control Center wird initialisiert, aber ohne API-Key "
            "können keine Provider-Requests ausgeführt werden.\n"
            "Credential später setzen mit: [cyan]coder admin --set-credential <provider>[/cyan]"
        )

    confirmed = Confirm.ask("\nSetup durchführen?", default=True)
    if not confirmed:
        console.print("[yellow]Setup abgebrochen.[/yellow]")
        return {"success": False, "errors": ["Abgebrochen durch Benutzer"]}

    console.print("\n[dim]Initialisiere Control Center...[/dim]")

    # Strict mode (default: enabled)
    strict = Confirm.ask("Strengen Modus verwenden? (Blockiert Setup ohne gueltige Credentials)", default=True)

    result = run_setup_wizard(
        interactive=False,
        provider_id=selected_provider_id,
        subscription_name=subscription_name,
        agent_name=agent_name,
        agent_role=agent_role,
        model=model,
        api_key=api_key if api_key else None,
        strict=strict,
    )

    if result["success"]:
        console.print("[green]✓ Control Center erfolgreich eingerichtet![/green]")
        if api_key:
            console.print("[green]✓ Credential gespeichert.[/green]")
    else:
        console.print(f"[red]Setup fehlgeschlagen: {result.get('errors', [])}[/red]")

    return result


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
    except Exception as e:
        print(f"Setup failed: {e}")
        try:
            run_setup_wizard(interactive=False, strict=False)
            return is_control_center_initialized()
        except Exception:
            return False


def get_setup_status() -> dict:
    """Get the current setup status of the Control Center."""
    if not is_control_center_initialized():
        mode = SystemMode.BLOCKED
        return {
            "initialized": False,
            "providers": 0,
            "subscriptions": 0,
            "agents": 0,
            "system_mode": mode.value,
            "restrictions": get_mode_restrictions(mode),
        }

    provider_registry = ProviderRegistry()
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    mode = get_system_mode()

    return {
        "initialized": True,
        "providers": len(provider_registry.list_all()),
        "subscriptions": len(subscription_registry.list_all()),
        "agents": len(agent_registry.list_all()),
        "system_mode": mode.value,
        "restrictions": get_mode_restrictions(mode),
    }
