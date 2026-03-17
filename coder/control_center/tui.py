"""AI Control Center - Terminal User Interface."""
from __future__ import annotations

import sys
from typing import Any

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False


class ControlCenterTUI:
    """Terminal UI for AI Control Center administration."""

    def __init__(self):
        if RICH_AVAILABLE:
            self.console = Console()
        else:
            self.console = None

    def print(self, message: str, style: str | None = None) -> None:
        """Print a message."""
        if self.console:
            self.console.print(message, style=style)
        else:
            print(message)

    def print_header(self, title: str) -> None:
        """Print a header."""
        if self.console:
            self.console.print(f"\n[bold cyan]{title}[/bold cyan]\n")
        else:
            print(f"\n=== {title} ===\n")

    def print_providers(self, providers: list) -> None:
        """Print providers table."""
        if not providers:
            self.print("No providers configured.")
            return

        if RICH_AVAILABLE:
            table = Table(title="AI Providers")
            table.add_column("ID", style="cyan")
            table.add_column("Name", style="green")
            table.add_column("Models", style="yellow")
            table.add_column("Integration", style="magenta")
            table.add_column("Status", style="white")

            for p in providers:
                table.add_row(
                    p.id,
                    p.display_name,
                    ", ".join(p.model_families[:2]) + ("..." if len(p.model_families) > 2 else ""),
                    p.integration_class.value,
                    "[green]Enabled[/green]" if p.enabled else "[red]Disabled[/red]",
                )

            self.console.print(table)
        else:
            print("Providers:")
            for p in providers:
                print(f"  - {p.id}: {p.display_name}")

    def print_subscriptions(self, subscriptions: list) -> None:
        """Print subscriptions table."""
        if not subscriptions:
            self.print("No subscriptions configured.")
            return

        if RICH_AVAILABLE:
            table = Table(title="Subscriptions")
            table.add_column("Name", style="cyan")
            table.add_column("Provider", style="green")
            table.add_column("State", style="yellow")
            table.add_column("Health", style="magenta")
            table.add_column("Usage", style="white")

            from .models import SubscriptionState
            for s in subscriptions:
                state_color = {
                    SubscriptionState.ACTIVE: "green",
                    SubscriptionState.WARNING: "yellow",
                    SubscriptionState.QUOTA_EXHAUSTED: "red",
                }.get(s.state, "white")

                table.add_row(
                    s.name,
                    s.provider_id,
                    f"[{state_color}]{s.state.value}[/{state_color}]",
                    s.health_status,
                    f"{s.current_usage.get('used', 0)} / {s.current_usage.get('limit', 'N/A')}",
                )

            self.console.print(table)
        else:
            print("Subscriptions:")
            for s in subscriptions:
                print(f"  - {s.name}: {s.state.value} ({s.provider_id})")

    def print_agents(self, agents: list) -> None:
        """Print agents table."""
        if not agents:
            self.print("No agents configured.")
            return

        if RICH_AVAILABLE:
            table = Table(title="Agents")
            table.add_column("Name", style="cyan")
            table.add_column("Role", style="green")
            table.add_column("Provider", style="yellow")
            table.add_column("Model", style="magenta")
            table.add_column("State", style="white")
            table.add_column("Priority", style="white")

            from .models import AgentState
            for a in agents:
                state_color = {
                    AgentState.ACTIVE: "green",
                    AgentState.FALLBACK_ONLY: "yellow",
                    AgentState.DISABLED: "red",
                }.get(a.state, "white")

                table.add_row(
                    a.name,
                    a.role.value,
                    a.preferred_provider_id,
                    a.model,
                    f"[{state_color}]{a.state.value}[/{state_color}]",
                    str(a.priority),
                )

            self.console.print(table)
        else:
            print("Agents:")
            for a in agents:
                print(f"  - {a.name}: {a.role.value} ({a.state.value})")

    def print_quota_status(self, quotas: list) -> None:
        """Print quota status."""
        if not quotas:
            self.print("No quota data available.")
            return

        if RICH_AVAILABLE:
            table = Table(title="Quota Status")
            table.add_column("Subscription", style="cyan")
            table.add_column("Used", style="green")
            table.add_column("Remaining", style="yellow")
            table.add_column("Status", style="magenta")
            table.add_column("Next Reset", style="white")

            from .quota import QuotaStatus, format_reset_time_berlin, get_next_reset_time
            for q in quotas:
                status_color = {
                    QuotaStatus.OK: "green",
                    QuotaStatus.WARNING: "yellow",
                    QuotaStatus.CRITICAL: "red",
                }.get(q.status, "white")

                table.add_row(
                    q.subscription_id[:20],
                    f"{q.current_usage:.1f}",
                    f"{q.remaining:.1f}",
                    f"[{status_color}]{q.status.value}[/{status_color}]",
                    format_reset_time_berlin(get_next_reset_time(q)),
                )

            self.console.print(table)
        else:
            print("Quota Status:")
            for q in quotas:
                print(f"  - {q.subscription_id}: {q.remaining}/{q.max_quota} ({q.status.value})")

    def print_audit_log(self, events: list, limit: int = 20) -> None:
        """Print audit log."""
        if not events:
            self.print("No audit events.")
            return

        events = events[-limit:]

        if RICH_AVAILABLE:
            table = Table(title=f"Audit Log (last {limit})")
            table.add_column("Time", style="cyan", no_wrap=True)
            table.add_column("Event", style="green")
            table.add_column("Entity", style="yellow")
            table.add_column("Message", style="white")

            for e in events:
                table.add_row(
                    e.timestamp.strftime("%H:%M:%S"),
                    e.event_type.value,
                    f"{e.entity_type}:{e.entity_name}",
                    e.message[:50],
                )

            self.console.print(table)
        else:
            print(f"Audit Log (last {limit}):")
            for e in events:
                print(f"  [{e.timestamp.strftime('%H:%M:%S')}] {e.event_type.value}: {e.message}")

    def print_dashboard(self, status: dict, providers: list, subscriptions: list, agents: list, quotas: list) -> None:
        """Print control center dashboard."""
        if RICH_AVAILABLE:
            # Header
            self.console.print("\n[bold cyan]╔════════════════════════════════════════════════════════╗[/bold cyan]")
            self.console.print("[bold cyan]║         AI Control Center - Dashboard               ║[/bold cyan]")
            self.console.print("[bold cyan]╚════════════════════════════════════════════════════════╝[/bold cyan]\n")

            # Status
            status_text = "[green]✓ Initialized[/green]" if status.get("initialized") else "[red]✗ Not Initialized[/red]"
            self.console.print(f"Status: {status_text}")
            self.console.print(f"Providers: {len(providers)} | Subscriptions: {len(subscriptions)} | Agents: {len(agents)}\n")

            # Quick status tables
            if agents:
                self.print_agents(agents)

            if quotas:
                self.print_quota_status(quotas)
        else:
            print("=== AI Control Center Dashboard ===")
            print(f"Initialized: {status.get('initialized')}")
            print(f"Providers: {len(providers)}")
            print(f"Subscriptions: {len(subscriptions)}")
            print(f"Agents: {len(agents)}")

    def show_help(self) -> None:
        """Show help message."""
        help_text = """
[cyan]AI Control Center Commands:[/cyan]

  providers      List all providers
  subscriptions  List all subscriptions
  agents         List all agents
  quota          Show quota status
  audit          Show audit log
  dashboard      Show full dashboard

  add provider   Add a new provider
  add agent      Add a new agent

  exit           Exit the Control Center
"""
        if self.console:
            self.console.print(Panel(help_text, title="Help"))
        else:
            print(help_text)


def run_control_center_tui() -> None:
    """Run the Control Center TUI."""
    from .registry import (
        AgentRegistry,
        ProviderRegistry,
        SubscriptionRegistry,
    )
    from .quota import get_quota_monitor

    tui = ControlCenterTUI()
    provider_registry = ProviderRegistry()
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    quota_monitor = get_quota_monitor()

    tui.print_header("AI Control Center")

    # Load default providers if none exist
    if not provider_registry.list_all():
        provider_registry.load_defaults()

    # Show dashboard
    status = {"initialized": True}  # Simplified
    providers = provider_registry.list_all()
    subscriptions = subscription_registry.list_all()
    agents = agent_registry.list_all()
    quotas = quota_monitor.get_all_quotas()

    tui.print_dashboard(status, providers, subscriptions, agents, quotas)


def main() -> None:
    """Main entry point for Control Center TUI."""
    import argparse

    parser = argparse.ArgumentParser(description="AI Control Center")
    parser.add_argument("--dashboard", action="store_true", help="Show dashboard")
    parser.add_argument("--providers", action="store_true", help="List providers")
    parser.add_argument("--subscriptions", action="store_true", help="List subscriptions")
    parser.add_argument("--agents", action="store_true", help="List agents")
    parser.add_argument("--quota", action="store_true", help="Show quota status")
    parser.add_argument("--audit", action="store_true", help="Show audit log")
    args = parser.parse_args()

    tui = ControlCenterTUI()

    if args.dashboard or not any([args.providers, args.subscriptions, args.agents, args.quota, args.audit]):
        run_control_center_tui()
    else:
        from .registry import (
            AgentRegistry,
            ProviderRegistry,
            SubscriptionRegistry,
        )
        from .quota import get_quota_monitor
        from .policy import AuditLogger

        provider_registry = ProviderRegistry()
        subscription_registry = SubscriptionRegistry()
        agent_registry = AgentRegistry()
        quota_monitor = get_quota_monitor()
        audit_logger = AuditLogger()

        if args.providers:
            tui.print_providers(provider_registry.list_all())
        if args.subscriptions:
            tui.print_subscriptions(subscription_registry.list_all())
        if args.agents:
            tui.print_agents(agent_registry.list_all())
        if args.quota:
            tui.print_quota_status(quota_monitor.get_all_quotas())
        if args.audit:
            tui.print_audit_log(audit_logger.list_events())


if __name__ == "__main__":
    main()
