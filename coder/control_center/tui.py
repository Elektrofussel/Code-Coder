"""AI Control Center - Interactive Terminal User Interface."""
from __future__ import annotations

import sys
import time
from datetime import datetime
from typing import Any

try:
    from rich.console import Console
    from rich.layout import Layout
    from rich.live import Live
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich.align import Align
    from rich.columns import Columns
    from rich import box
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False


PAGES = [
    ("1", "Dashboard"),
    ("2", "Provider"),
    ("3", "Subscriptions"),
    ("4", "Agents"),
    ("5", "Quota"),
    ("6", "Policies"),
    ("7", "Audit Log"),
]

HELP_TEXT = """[bold cyan]AI Control Center 2.5 - Tastenkürzel[/bold cyan]

[yellow]Navigation:[/yellow]
  [cyan]1-7[/cyan]   Seite wechseln
  [cyan]Tab/p[/cyan] Nächste Seite
  [cyan]r[/cyan]     Aktualisieren

[yellow]Aktionen:[/yellow]
  [cyan]s[/cyan]     Setup-Wizard starten
  [cyan]d[/cyan]     coder doctor ausfuehren
  [cyan]a[/cyan]     Agents-Verwaltung (Rollen/Modelle) → sync to config
  [cyan]t[/cyan]     Zur coder TUI wechseln
  [cyan]h/?[/cyan]   Hilfe ein-/ausblenden
  [cyan]q[/cyan]     Beenden
"""

COMPACT_HELP_TEXT = """[bold cyan]AI Control Center 2.5[/bold cyan]

[yellow]Kurzbefehle:[/yellow]
  [cyan]1-7[/cyan] Seite  [cyan]p/Tab[/cyan] weiter  [cyan]r[/cyan] refresh
  [cyan]s[/cyan] setup  [cyan]d[/cyan] doctor  [cyan]a[/cyan] agents  [cyan]t[/cyan] coder-tui  [cyan]h[/cyan] hilfe  [cyan]q[/cyan] quit
"""


class ControlCenterTUI:
    """Terminal UI for AI Control Center administration."""

    def __init__(self):
        if RICH_AVAILABLE:
            self.console = Console()
        else:
            self.console = None

    def print(self, message: str, style: str | None = None) -> None:
        if self.console:
            self.console.print(message, style=style)
        else:
            print(message)

    def print_header(self, title: str) -> None:
        if self.console:
            self.console.print(f"\n[bold cyan]{title}[/bold cyan]\n")
        else:
            print(f"\n=== {title} ===\n")

    def print_providers(self, providers: list) -> None:
        if not providers:
            self.print("Keine Provider konfiguriert.")
            return
        if RICH_AVAILABLE:
            table = Table(title="AI Provider", box=box.ROUNDED)
            table.add_column("ID", style="cyan")
            table.add_column("Name", style="green")
            table.add_column("Modelle", style="yellow")
            table.add_column("Integration", style="magenta")
            table.add_column("Status", style="white")
            for p in providers:
                table.add_row(
                    p.id,
                    p.display_name,
                    ", ".join(p.model_families[:2]) + ("..." if len(p.model_families) > 2 else ""),
                    p.integration_class.value,
                    "[green]Aktiv[/green]" if p.enabled else "[red]Deaktiviert[/red]",
                )
            self.console.print(table)
        else:
            for p in providers:
                print(f"  - {p.id}: {p.display_name}")

    def print_subscriptions(self, subscriptions: list) -> None:
        if not subscriptions:
            self.print("Keine Subscriptions konfiguriert.")
            return
        if RICH_AVAILABLE:
            table = Table(title="Subscriptions", box=box.ROUNDED)
            table.add_column("Name", style="cyan")
            table.add_column("Provider", style="green")
            table.add_column("Zustand", style="yellow")
            table.add_column("Health", style="magenta")
            table.add_column("Nutzung", style="white")
            from .models import SubscriptionState
            for s in subscriptions:
                state_color = {
                    SubscriptionState.ACTIVE: "green",
                    SubscriptionState.WARNING: "yellow",
                    SubscriptionState.QUOTA_EXHAUSTED: "red",
                    SubscriptionState.AUTH_FAILED: "red",
                    SubscriptionState.READY: "cyan",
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
            for s in subscriptions:
                print(f"  - {s.name}: {s.state.value} ({s.provider_id})")

    def print_agents(self, agents: list) -> None:
        if not agents:
            self.print("Keine Agenten konfiguriert.")
            return
        if RICH_AVAILABLE:
            table = Table(title="Agenten", box=box.ROUNDED)
            table.add_column("Name", style="cyan")
            table.add_column("Rolle", style="green")
            table.add_column("Provider", style="yellow")
            table.add_column("Modell", style="magenta")
            table.add_column("Zustand", style="white")
            table.add_column("Priorität", style="white")
            from .models import AgentState
            for a in agents:
                state_color = {
                    AgentState.ACTIVE: "green",
                    AgentState.READY: "cyan",
                    AgentState.FALLBACK_ONLY: "yellow",
                    AgentState.DISABLED: "red",
                    AgentState.SUSPENDED: "red",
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
            for a in agents:
                print(f"  - {a.name}: {a.role.value} ({a.state.value})")

    def print_quota_status(self, quotas: list) -> None:
        if not quotas:
            self.print("Keine Quota-Daten verfügbar.")
            return
        if RICH_AVAILABLE:
            table = Table(title="Quota-Status", box=box.ROUNDED)
            table.add_column("Subscription", style="cyan")
            table.add_column("Verbraucht", style="green")
            table.add_column("Verbleibend", style="yellow")
            table.add_column("Status", style="magenta")
            table.add_column("Nächster Reset", style="white")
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
            for q in quotas:
                print(f"  - {q.subscription_id}: {q.remaining}/{q.max_quota} ({q.status.value})")

    def print_audit_log(self, events: list, limit: int = 20) -> None:
        if not events:
            self.print("Keine Audit-Ereignisse.")
            return
        events = events[-limit:]
        if RICH_AVAILABLE:
            table = Table(title=f"Audit Log (letzte {limit})", box=box.ROUNDED)
            table.add_column("Zeit", style="cyan", no_wrap=True)
            table.add_column("Ereignis", style="green")
            table.add_column("Entität", style="yellow")
            table.add_column("Meldung", style="white")
            for e in events:
                table.add_row(
                    e.timestamp.strftime("%H:%M:%S"),
                    e.event_type.value,
                    f"{e.entity_type}:{e.entity_name}",
                    e.message[:60],
                )
            self.console.print(table)
        else:
            for e in events:
                print(f"  [{e.timestamp.strftime('%H:%M:%S')}] {e.event_type.value}: {e.message}")

    def print_dashboard(self, status: dict, providers: list, subscriptions: list, agents: list, quotas: list) -> None:
        if RICH_AVAILABLE:
            self.console.print("\n[bold cyan]╔════════════════════════════════════════════════╗[/bold cyan]")
            self.console.print("[bold cyan]║      AI Control Center 2.0 - Dashboard        ║[/bold cyan]")
            self.console.print("[bold cyan]╚════════════════════════════════════════════════╝[/bold cyan]\n")
            status_text = "[green]✓ Initialisiert[/green]" if status.get("initialized") else "[red]✗ Nicht initialisiert[/red]"
            self.console.print(f"Status: {status_text}")
            self.console.print(f"Provider: {len(providers)} | Subscriptions: {len(subscriptions)} | Agenten: {len(agents)}\n")
            if agents:
                self.print_agents(agents)
            if quotas:
                self.print_quota_status(quotas)
        else:
            print("=== AI Control Center 2.0 Dashboard ===")
            print(f"Initialisiert: {status.get('initialized')}")
            print(f"Provider: {len(providers)}")
            print(f"Subscriptions: {len(subscriptions)}")
            print(f"Agenten: {len(agents)}")

    def show_help(self) -> None:
        if self.console:
            self.console.print(Panel(HELP_TEXT, title="Hilfe"))
        else:
            print(HELP_TEXT)


def _load_data() -> dict:
    """Load all data from registries."""
    from .registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry
    from .quota import get_quota_monitor
    from .policy import AuditLogger, PolicyEngine
    from .setup import get_setup_status

    provider_registry = ProviderRegistry()
    subscription_registry = SubscriptionRegistry()
    agent_registry = AgentRegistry()
    quota_monitor = get_quota_monitor()
    audit_logger = AuditLogger()
    policy_engine = PolicyEngine()

    return {
        "status": get_setup_status(),
        "providers": provider_registry.list_all(),
        "subscriptions": subscription_registry.list_all(),
        "agents": agent_registry.list_all(),
        "quotas": quota_monitor.get_all_quotas(),
        "policies": policy_engine.list_policies(),
        "events": audit_logger.list_events(limit=50),
    }


def _truncate(value: Any, limit: int = 48) -> str:
    text = str(value or "-").replace("\n", " ").strip()
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)] + "..."


def _size_mode(width: int, height: int) -> str:
    if width < 100 or height < 28:
        return "compact"
    if width < 140 or height < 36:
        return "medium"
    return "wide"


def _mode_for_console(console: Console) -> str:
    size = console.size
    return _size_mode(size.width, size.height)


def _help_text(mode: str) -> str:
    return COMPACT_HELP_TEXT if mode == "compact" else HELP_TEXT


def _markup_block(lines: list[str]) -> str:
    return "\n".join(lines)


def _list_panel(title: str, rows: list[str], border_style: str = "cyan") -> Panel:
    if not rows:
        rows = ["[dim]Keine Daten verfügbar.[/dim]"]
    return Panel(Text.from_markup(_markup_block(rows)), title=title, border_style=border_style)


def _make_header(current_page: int, show_help: bool, mode: str = "wide") -> Panel:
    """Create the header panel."""
    if mode == "compact":
        _, page_name = PAGES[current_page]
        body = Text.from_markup(
            f"[bold cyan]AI Control Center 2.0[/bold cyan]\n"
            f"[bold white on blue] {current_page + 1}:{page_name} [/bold white on blue]  "
            "[dim]1-7 wechseln | p weiter | h hilfe[/dim]"
        )
        return Panel(body, style="cyan")

    tabs = []
    for i, (key, name) in enumerate(PAGES):
        label = f"{key}:{name}" if mode == "wide" else f"{key}:{_truncate(name, 8)}"
        if i == current_page:
            tabs.append(f"[bold white on blue] {label} [/bold white on blue]")
        else:
            tabs.append(f"[dim] {label} [/dim]")
    tabs_text = "  ".join(tabs)
    return Panel(
        Align.center(Text.from_markup(f"[bold cyan]AI Control Center 2.0[/bold cyan]\n{tabs_text}")),
        style="cyan",
    )


def _make_footer(current_page: int, mode: str = "wide") -> Panel:
    if mode == "compact":
        keys = "[cyan]1-7[/cyan] Seite  [cyan]p[/cyan] weiter  [cyan]r[/cyan] refresh  [cyan]s[/cyan] Setup  [cyan]d[/cyan] Doctor  [cyan]a[/cyan] Agents  [cyan]q[/cyan] Quit"
    elif mode == "medium":
        keys = "[cyan]1-7[/cyan]:Seite  [cyan]Tab[/cyan]:Weiter  [cyan]r[/cyan]:Refresh  [cyan]s[/cyan]:Setup  [cyan]d[/cyan]:Doctor  [cyan]a[/cyan]:Agents  [cyan]h[/cyan]:Hilfe  [cyan]q[/cyan]:Quit"
    else:
        keys = "[cyan]1-7[/cyan]:Seite  [cyan]Tab[/cyan]:Weiter  [cyan]r[/cyan]:Aktualisieren  [cyan]s[/cyan]:Setup  [cyan]d[/cyan]:Doctor  [cyan]a[/cyan]:Agents  [cyan]h[/cyan]:Hilfe  [cyan]q[/cyan]:Beenden"
    return Panel(Text.from_markup(keys), style="dim")


def _make_quota_bar(remaining_pct: float, width: int = 20) -> str:
    """Generate a visual quota bar. Returns markup string."""
    filled = int(remaining_pct * width)
    empty = width - filled
    if remaining_pct > 0.5:
        color = "green"
    elif remaining_pct > 0.2:
        color = "yellow"
    else:
        color = "red"
    bar = f"[{color}]{'█' * filled}[/{color}][dim]{'░' * empty}[/dim]"
    return bar


def _format_countdown(reset_dt: "datetime | None") -> str:
    """Format time remaining until reset as HH:MM:SS."""
    if reset_dt is None:
        return "N/A"
    from datetime import timezone as _tz
    now = datetime.now(_tz.utc)
    if reset_dt.tzinfo is None:
        reset_dt = reset_dt.replace(tzinfo=_tz.utc)
    diff = reset_dt - now
    if diff.total_seconds() <= 0:
        return "[dim]bald[/dim]"
    h, rem = divmod(int(diff.total_seconds()), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def _make_dashboard_panel(data: dict, mode: str = "wide") -> Panel:
    """Create the dashboard overview panel."""
    status = data["status"]
    providers = data["providers"]
    subscriptions = data["subscriptions"]
    agents = data["agents"]
    quotas = data["quotas"]

    # System mode display
    system_mode = status.get("system_mode", "BLOCKED")
    MODE_MARKUP = {
        "READY":    "[bold green]● READY[/bold green]",
        "DEGRADED": "[bold yellow]● DEGRADED[/bold yellow]",
        "BLOCKED":  "[bold red]● BLOCKED[/bold red]",
    }
    mode_text = MODE_MARKUP.get(system_mode, f"[white]{system_mode}[/white]")

    init_text = "[green]✓ Initialisiert[/green]" if status.get("initialized") else "[red]✗ Nicht initialisiert[/red]"

    # Count states
    active_agents = sum(1 for a in agents if a.state.value == "active")
    ready_agents = sum(1 for a in agents if a.state.value == "ready")
    from .models import SubscriptionState
    active_subs = sum(1 for s in subscriptions if s.state == SubscriptionState.ACTIVE)
    warning_subs = sum(1 for s in subscriptions if s.state == SubscriptionState.WARNING)
    exhausted_subs = sum(1 for s in subscriptions if s.state == SubscriptionState.QUOTA_EXHAUSTED)

    content = Text()
    if mode == "compact":
        content.append_text(Text.from_markup(f"Modus: {mode_text}\n"))
        content.append("System: ", style="dim")
        content.append_text(Text.from_markup(init_text))
        content.append("\n")
        content.append(f"Provider {len(providers)} | Subs {len(subscriptions)} | Agenten {len(agents)}\n")
        content.append(f"Aktiv {active_subs} Subs | Bereit {ready_agents} Agenten | Quota {len(quotas)}\n")
    else:
        content.append_text(Text.from_markup(f"Modus:        {mode_text}\n"))
        content.append("System:       ", style="dim")
        content.append_text(Text.from_markup(init_text))
        content.append("\n")
        content.append(f"Provider:     {len(providers)}\n", style="white")
        content.append(f"Subscriptions: {len(subscriptions)} gesamt", style="white")
        if active_subs or warning_subs or exhausted_subs:
            content.append(f"  ({active_subs} aktiv", style="green")
            if warning_subs:
                content.append(f", {warning_subs} Warnung", style="yellow")
            if exhausted_subs:
                content.append(f", {exhausted_subs} erschöpft", style="red")
            content.append(")")
        content.append(f"\nAgenten:      {len(agents)} gesamt", style="white")
        if active_agents or ready_agents:
            content.append(f"  ({active_agents} aktiv", style="green")
            if ready_agents:
                content.append(f", {ready_agents} bereit", style="cyan")
            content.append(")")
        content.append(f"\nQuota-Eintr.: {len(quotas)}\n", style="white")
    try:
        from .credentials import get_credential_store
        store = get_credential_store()
        creds = store.list_all()
        cred_set = sum(1 for c in creds if c.is_set())
        content.append(f"Credentials:  {cred_set}/{len(creds)} gesetzt\n", style="white")
    except Exception:
        pass

    # Parallel-Coder status
    try:
        from .setup import _load_parallel_settings
        p_cfg = _load_parallel_settings()
        if p_cfg.get("enabled"):
            max_w = p_cfg.get("maxWorkersLimit", p_cfg.get("maxWorkers", 1))
            backlog = p_cfg.get("verifierBacklogThreshold", 2)
            p_mode = "dyn" if p_cfg.get("bossDynamicScaling") else "stat"
            fb = " +FB" if p_cfg.get("allowFallbackAsWorker") else ""
            if mode == "compact":
                content.append(f"Parallel: [green]Aktiv[/green] ({p_mode} {max_w}W{fb} / BL {backlog})\n")
            else:
                mode_label = "dynamisch" if p_cfg.get("bossDynamicScaling") else "statisch"
                fb_label = f", Fallback-Worker: {p_cfg.get('fallbackWorkerPolicy', 'aus')}" if p_cfg.get("allowFallbackAsWorker") else ""
                content.append(f"Parallel:     [green]Aktiv[/green] ({mode_label}, max {max_w} Worker, Backlog: {backlog}{fb_label})\n")
        else:
            content.append("Parallel: [dim]Aus[/dim]\n" if mode == "compact" else "Parallel:     [dim]Deaktiviert[/dim]\n")
    except Exception:
        pass

    # Degraded-mode warning
    if system_mode == "DEGRADED":
        content.append(
            "\n[yellow]DEGRADED: Keine validierten Credentials. "
            "Agent-Ausführung eingeschränkt.[/yellow]\n"
        )
    elif system_mode == "BLOCKED":
        content.append(
            "\n[red]BLOCKED: Control Center nicht initialisiert. "
            "Bitte 's' drücken für Setup-Wizard.[/red]\n"
        )

    content.append(f"\nAktualisiert: {datetime.now().strftime('%H:%M:%S')}", style="dim")

    border = {"READY": "green", "DEGRADED": "yellow", "BLOCKED": "red"}.get(system_mode, "cyan")
    return Panel(content, title="[bold]Dashboard[/bold]", border_style=border)


def _make_providers_panel(providers: list, mode: str = "wide") -> Panel:
    """Create providers table panel with health and operational status."""
    if not providers:
        return Panel("[dim]Keine Provider konfiguriert.[/dim]", title="[bold]Provider[/bold]", border_style="cyan")
    from .models import HealthStatus, IntegrationClass
    if mode == "compact":
        rows: list[str] = []
        for p in providers:
            health = getattr(p, "health_status", HealthStatus.UNKNOWN).value
            op_status = "BLOCKED" if not p.enabled or health == HealthStatus.FAILED.value else "READY"
            if p.integration_class == IntegrationClass.MANAGED_ONLY and p.enabled:
                op_status = "MANAGED"
            elif health in (HealthStatus.DEGRADED.value, HealthStatus.WARNING.value):
                op_status = "DEGRADED"
            rows.extend(
                [
                    f"[bold cyan]{p.id}[/bold cyan] | {_truncate(p.display_name, 28)}",
                    f"  modelle: {_truncate(', '.join(p.model_families), 56)}",
                    f"  health: {health} | betrieb: {op_status.lower()}",
                    "",
                ]
            )
        return _list_panel(f"[bold]Provider[/bold] ({len(providers)})", rows[:-1], border_style="cyan")
    table = Table(box=box.SIMPLE, show_header=True, header_style="bold cyan")
    table.add_column("ID", style="cyan", min_width=10)
    table.add_column("Name", style="white", min_width=18)
    table.add_column("Modelle", style="yellow")
    if mode == "wide":
        table.add_column("Integration", style="magenta")
    table.add_column("Health")
    table.add_column("Betrieb")
    HEALTH_MARKUP = {
        HealthStatus.HEALTHY: "[green]healthy[/green]",
        HealthStatus.WARNING: "[yellow]warning[/yellow]",
        HealthStatus.DEGRADED: "[yellow]degraded[/yellow]",
        HealthStatus.FAILED: "[red]failed[/red]",
        HealthStatus.UNKNOWN: "[dim]unknown[/dim]",
    }
    for p in providers:
        ic = p.integration_class.value.replace("_", " ")
        health = getattr(p, "health_status", HealthStatus.UNKNOWN)
        health_markup = HEALTH_MARKUP.get(health, "[dim]unknown[/dim]")
        # Operational status: READY / DEGRADED / BLOCKED
        if not p.enabled:
            op_status = "[red]BLOCKED[/red]"
        elif health == HealthStatus.FAILED:
            op_status = "[red]BLOCKED[/red]"
        elif p.integration_class == IntegrationClass.MANAGED_ONLY:
            op_status = "[yellow]MANAGED[/yellow]"
        elif health in (HealthStatus.DEGRADED, HealthStatus.WARNING):
            op_status = "[yellow]DEGRADED[/yellow]"
        else:
            op_status = "[green]READY[/green]"
        table.add_row(
            p.id,
            p.display_name,
            ", ".join(p.model_families[:2]) + ("..." if len(p.model_families) > 2 else ""),
            *( [ic] if mode == "wide" else [] ),
            Text.from_markup(health_markup),
            Text.from_markup(op_status),
        )
    return Panel(table, title=f"[bold]Provider[/bold] ({len(providers)})", border_style="cyan")


def _make_subscriptions_panel(subscriptions: list, mode: str = "wide") -> Panel:
    """Create subscriptions table panel."""
    if not subscriptions:
        return Panel("[dim]Keine Subscriptions konfiguriert.[/dim]", title="[bold]Subscriptions[/bold]", border_style="cyan")
    from .models import SubscriptionState
    if mode == "compact":
        rows: list[str] = []
        cred_store = None
        try:
            from .credentials import get_credential_store
            cred_store = get_credential_store()
        except Exception:
            pass
        for s in subscriptions:
            last_sync = s.last_sync.strftime("%H:%M:%S") if s.last_sync else "Nie"
            cred_text = "n/a"
            if cred_store is not None:
                cred = cred_store.get_by_subscription(s.id)
                cred_text = "gesetzt" if cred and cred.is_set() else "fehlt"
            rows.extend(
                [
                    f"[bold cyan]{s.name}[/bold cyan] ({s.provider_id}) | {s.state.value}",
                    f"  health: {_truncate(getattr(s.health_status, 'value', s.health_status), 20)} | cred: {cred_text} | sync: {last_sync}",
                    "",
                ]
            )
        return _list_panel(f"[bold]Subscriptions[/bold] ({len(subscriptions)})", rows[:-1], border_style="cyan")
    table = Table(box=box.SIMPLE, show_header=True, header_style="bold cyan")
    table.add_column("Name", style="cyan")
    table.add_column("Provider", style="white")
    table.add_column("Zustand")
    table.add_column("Health", style="white")
    table.add_column("Credential", style="white")
    if mode == "wide":
        table.add_column("Letzte Sync", style="dim")
    STATE_COLORS = {
        SubscriptionState.ACTIVE: "green",
        SubscriptionState.WARNING: "yellow",
        SubscriptionState.QUOTA_EXHAUSTED: "red",
        SubscriptionState.AUTH_FAILED: "red",
        SubscriptionState.READY: "cyan",
        SubscriptionState.CONFIGURED: "blue",
        SubscriptionState.DISABLED: "red",
        SubscriptionState.EXPIRED: "red",
        SubscriptionState.RATE_LIMITED: "yellow",
        SubscriptionState.DEGRADED: "yellow",
    }
    # Try to load credential store
    cred_store = None
    try:
        from .credentials import get_credential_store
        cred_store = get_credential_store()
    except Exception:
        pass

    for s in subscriptions:
        color = STATE_COLORS.get(s.state, "white")
        last_sync = s.last_sync.strftime("%H:%M:%S") if s.last_sync else "Nie"
        health_val = s.health_status.value if hasattr(s.health_status, "value") else str(s.health_status)

        # Credential status
        cred_text = "[dim]N/A[/dim]"
        if cred_store is not None:
            try:
                from .credentials import CredentialStatus
                cred = cred_store.get_by_subscription(s.id)
                if cred is None:
                    cred_text = "[red]fehlt[/red]"
                elif cred.is_set():
                    if cred.status == CredentialStatus.UNTESTED:
                        cred_text = "[yellow]ungeprüft[/yellow]"
                    else:
                        cred_text = "[green]gesetzt[/green]"
                else:
                    cred_text = "[red]fehlt[/red]"
            except Exception:
                pass

        table.add_row(
            s.name,
            s.provider_id,
            f"[{color}]{s.state.value}[/{color}]",
            health_val,
            cred_text,
            *( [last_sync] if mode == "wide" else [] ),
        )
    return Panel(table, title=f"[bold]Subscriptions[/bold] ({len(subscriptions)})", border_style="cyan")


def _make_agents_panel(agents: list, mode: str = "wide") -> Panel:
    """Create agents table panel with trust-level and health display."""
    if not agents:
        return Panel("[dim]Keine Agenten konfiguriert.[/dim]", title="[bold]Agenten[/bold]", border_style="cyan")
    from .models import AgentState, HealthStatus
    from .quota import get_quota_monitor, TrustLevel
    monitor = get_quota_monitor()
    if mode == "compact":
        rows: list[str] = []
        for a in agents:
            health = getattr(a, "health_status", HealthStatus.UNKNOWN)
            quota = monitor.get_quota(a.subscription_id) if a.subscription_id else None
            trust = quota.trust_level.value if quota else TrustLevel.UNKNOWN.value
            rows.extend(
                [
                    f"[bold cyan]{a.name}[/bold cyan] [{a.role.value}] | {_truncate(a.preferred_provider_id or '-', 16)} / {_truncate(a.model or '-', 20)}",
                    f"  state: {a.state.value} | health: {health.value} | trust: {trust} | prio: {a.priority}",
                    "",
                ]
            )
        return _list_panel(f"[bold]Agenten[/bold] ({len(agents)})", rows[:-1], border_style="cyan")
    table = Table(box=box.SIMPLE, show_header=True, header_style="bold cyan")
    table.add_column("Name", style="cyan")
    table.add_column("Rolle", style="white")
    table.add_column("Provider", style="white")
    table.add_column("Modell", style="yellow")
    table.add_column("Zustand")
    table.add_column("Health")
    if mode == "wide":
        table.add_column("Trust", style="dim")
    table.add_column("Prio", style="dim")
    STATE_COLORS = {
        AgentState.ACTIVE: "green",
        AgentState.READY: "cyan",
        AgentState.DRAFT: "blue",
        AgentState.FALLBACK_ONLY: "yellow",
        AgentState.DEGRADED: "yellow",
        AgentState.SUSPENDED: "red",
        AgentState.DISABLED: "red",
        AgentState.REMOVED: "red",
    }
    HEALTH_MARKUP = {
        HealthStatus.HEALTHY: "[green]●[/green]",
        HealthStatus.WARNING: "[yellow]●[/yellow]",
        HealthStatus.DEGRADED: "[yellow]●[/yellow]",
        HealthStatus.FAILED: "[red]●[/red]",
        HealthStatus.UNKNOWN: "[dim]●[/dim]",
    }
    TRUST_MARKUP = {
        TrustLevel.OFFICIAL: "[green]official[/green]",
        TrustLevel.API: "[cyan]api[/cyan]",
        TrustLevel.DERIVED: "[yellow]derived[/yellow]",
        TrustLevel.ESTIMATED: "[red]estimated[/red]",
        TrustLevel.UNKNOWN: "[dim]unknown[/dim]",
    }
    for a in agents:
        color = STATE_COLORS.get(a.state, "white")
        health = getattr(a, "health_status", HealthStatus.UNKNOWN)
        health_markup = HEALTH_MARKUP.get(health, "[dim]●[/dim]")
        # Look up trust from quota
        quota = monitor.get_quota(a.subscription_id) if a.subscription_id else None
        trust = quota.trust_level if quota else TrustLevel.UNKNOWN
        trust_markup = TRUST_MARKUP.get(trust, "[dim]unknown[/dim]")
        table.add_row(
            a.name,
            a.role.value,
            a.preferred_provider_id or "-",
            a.model or "-",
            Text.from_markup(f"[{color}]{a.state.value}[/{color}]"),
            Text.from_markup(health_markup),
            *( [Text.from_markup(trust_markup)] if mode == "wide" else [] ),
            str(a.priority),
        )
    return Panel(table, title=f"[bold]Agenten[/bold] ({len(agents)})", border_style="cyan")


def _make_quota_panel(quotas: list, mode: str = "wide") -> Panel:
    """Create quota status panel with visual bars, countdown, trend, and error counts."""
    if not quotas:
        return Panel("[dim]Keine Quota-Daten verfügbar.[/dim]", title="[bold]Quota Monitor[/bold]", border_style="cyan")
    from .quota import QuotaStatus, get_next_reset_time, get_quota_monitor
    monitor = get_quota_monitor()
    if mode == "compact":
        rows: list[str] = []
        for q in quotas:
            next_reset = get_next_reset_time(q)
            countdown = _format_countdown(next_reset)
            trend = monitor.get_trend(q.subscription_id) or "-"
            rows.extend(
                [
                    f"[bold cyan]{_truncate(q.subscription_id, 28)}[/bold cyan] | {_make_quota_bar(q.remaining_percentage(), 10)}",
                    f"  rest: {q.remaining:.1f} | trend: {trend} | status: {q.status.value} | reset: {countdown}",
                    "",
                ]
            )
        return _list_panel("[bold]Quota Monitor[/bold]", rows[:-1], border_style="cyan")
    table = Table(box=box.SIMPLE, show_header=True, header_style="bold cyan")
    table.add_column("Subscription", style="cyan")
    table.add_column("Auslastung", min_width=14 if mode == "medium" else 22)
    table.add_column("Verbleibend", style="white")
    table.add_column("Trend", no_wrap=True)
    table.add_column("Status")
    table.add_column("Reset in")
    if mode == "wide":
        table.add_column("Letzte Sync", style="dim")
        table.add_column("Fehler", style="dim")
        table.add_column("Vertrauen", style="dim")
    STATUS_COLORS = {
        QuotaStatus.OK: "green",
        QuotaStatus.WARNING: "yellow",
        QuotaStatus.CRITICAL: "red",
        QuotaStatus.UNKNOWN: "white",
    }
    TREND_MARKUP = {
        "↑": "[green]↑[/green]",
        "↓": "[red]↓[/red]",
        "→": "[dim]→[/dim]",
        "":  "[dim]-[/dim]",
    }
    for q in quotas:
        color = STATUS_COLORS.get(q.status, "white")
        next_reset = get_next_reset_time(q)
        countdown = _format_countdown(next_reset)
        trust = getattr(q, "trust_level", None)
        trust_str = trust.value if trust is not None else "-"
        trend = monitor.get_trend(q.subscription_id)
        err_count = monitor.get_error_count(q.subscription_id)
        last_sync = monitor.get_last_sync(q.subscription_id)
        last_sync_str = last_sync.strftime("%H:%M:%S") if last_sync else "Nie"

        # Visual quota bar
        rem_pct = q.remaining_percentage()
        bar_markup = _make_quota_bar(rem_pct)

        table.add_row(
            q.subscription_id[:20],
            Text.from_markup(bar_markup),
            f"{q.remaining:.1f}",
            Text.from_markup(TREND_MARKUP.get(trend, "[dim]-[/dim]")),
            Text.from_markup(f"[{color}]{q.status.value}[/{color}]"),
            Text.from_markup(countdown),
            *( [last_sync_str, Text.from_markup(f"[red]{err_count}[/red]" if err_count > 0 else "[dim]0[/dim]"), trust_str] if mode == "wide" else [] ),
        )
    return Panel(table, title="[bold]Quota Monitor[/bold]", border_style="cyan")


def _make_policies_panel(policies: list, mode: str = "wide") -> Panel:
    """Create policies table panel."""
    if not policies:
        return Panel("[dim]Keine Policies konfiguriert.[/dim]", title="[bold]Policies[/bold]", border_style="cyan")
    if mode == "compact":
        rows: list[str] = []
        for p in policies:
            rows.extend(
                [
                    f"[bold cyan]{_truncate(p.name, 34)}[/bold cyan]",
                    f"  {p.trigger.value} -> {p.action.value} | {'aktiv' if p.enabled else 'aus'} | prio {p.priority}",
                    "",
                ]
            )
        return _list_panel(f"[bold]Policies[/bold] ({len(policies)})", rows[:-1], border_style="cyan")
    table = Table(box=box.SIMPLE, show_header=True, header_style="bold cyan")
    table.add_column("Name", style="cyan")
    table.add_column("Trigger", style="yellow")
    table.add_column("Aktion", style="magenta")
    table.add_column("Status")
    if mode == "wide":
        table.add_column("Priorität", style="dim")
    for p in policies:
        table.add_row(
            p.name,
            p.trigger.value,
            p.action.value,
            "[green]Aktiv[/green]" if p.enabled else "[red]Deaktiviert[/red]",
            *( [str(p.priority)] if mode == "wide" else [] ),
        )
    return Panel(table, title=f"[bold]Policies[/bold] ({len(policies)})", border_style="cyan")


def _make_audit_panel(events: list, mode: str = "wide") -> Panel:
    """Create audit log panel."""
    if not events:
        return Panel("[dim]Keine Audit-Ereignisse.[/dim]", title="[bold]Audit Log[/bold]", border_style="cyan")
    from .policy import EventSeverity
    events = list(reversed(events[-50:]))
    if mode == "compact":
        rows: list[str] = []
        for e in events[:12]:
            entity = f"{e.entity_type}:{e.entity_name}" if e.entity_name else e.entity_type
            rows.extend(
                [
                    f"[dim]{e.timestamp.strftime('%H:%M:%S')}[/dim] [bold cyan]{e.event_type.value}[/bold cyan] ({e.severity.value})",
                    f"  {_truncate(entity, 28)} | {_truncate(e.message, 56)}",
                    "",
                ]
            )
        return _list_panel(f"[bold]Audit Log[/bold] (letzte {min(len(events), 12)})", rows[:-1], border_style="cyan")
    table = Table(box=box.SIMPLE, show_header=True, header_style="bold cyan")
    table.add_column("Zeit", style="dim", no_wrap=True)
    table.add_column("Schwere")
    if mode == "wide":
        table.add_column("Quelle", style="dim")
    table.add_column("Ereignis", style="green")
    table.add_column("Entität", style="yellow")
    table.add_column("Meldung", style="white")
    SEV_MARKUP = {
        EventSeverity.INFO: "[dim]info[/dim]",
        EventSeverity.WARNING: "[yellow]warn[/yellow]",
        EventSeverity.ERROR: "[red]error[/red]",
        EventSeverity.CRITICAL: "[bold red]CRIT[/bold red]",
    }
    for e in events[:30]:
        sev_markup = SEV_MARKUP.get(e.severity, "[dim]info[/dim]")
        table.add_row(
            e.timestamp.strftime("%Y-%m-%d %H:%M:%S"),
            Text.from_markup(sev_markup),
            *( [e.source or "-"] if mode == "wide" else [] ),
            e.event_type.value,
            f"{e.entity_type}:{e.entity_name}" if e.entity_name else e.entity_type,
            e.message[:60],
        )
    limit = 30 if mode == "wide" else 20
    return Panel(table, title=f"[bold]Audit Log[/bold] (letzte {min(len(events), limit)})", border_style="cyan")


def _make_layout(current_page: int, data: dict, show_help: bool) -> Layout:
    """Build the full layout for a given page."""
    layout = Layout()
    layout.split_column(
        Layout(name="header", size=5),
        Layout(name="body"),
        Layout(name="footer", size=3),
    )

    layout["header"].update(_make_header(current_page, show_help))
    layout["footer"].update(_make_footer(current_page))

    if show_help:
        layout["body"].update(Panel(HELP_TEXT, title="[bold]Hilfe[/bold]", border_style="yellow"))
        return layout

    if current_page == 0:
        layout["body"].update(_make_dashboard_panel(data))
    elif current_page == 1:
        layout["body"].update(_make_providers_panel(data["providers"]))
    elif current_page == 2:
        layout["body"].update(_make_subscriptions_panel(data["subscriptions"]))
    elif current_page == 3:
        layout["body"].update(_make_agents_panel(data["agents"]))
    elif current_page == 4:
        layout["body"].update(_make_quota_panel(data["quotas"]))
    elif current_page == 5:
        layout["body"].update(_make_policies_panel(data["policies"]))
    elif current_page == 6:
        layout["body"].update(_make_audit_panel(data["events"]))

    return layout


def _make_body_panel(current_page: int, data: dict, show_help: bool, mode: str = "wide") -> Panel:
    """Build the main body panel for the current page without full-screen layout."""
    if show_help:
        return Panel(_help_text(mode), title="[bold]Hilfe[/bold]", border_style="yellow")
    if current_page == 0:
        return _make_dashboard_panel(data, mode=mode)
    if current_page == 1:
        return _make_providers_panel(data["providers"], mode=mode)
    if current_page == 2:
        return _make_subscriptions_panel(data["subscriptions"], mode=mode)
    if current_page == 3:
        return _make_agents_panel(data["agents"], mode=mode)
    if current_page == 4:
        return _make_quota_panel(data["quotas"], mode=mode)
    if current_page == 5:
        return _make_policies_panel(data["policies"], mode=mode)
    return _make_audit_panel(data["events"], mode=mode)


def _run_agents_menu() -> None:
    """Full agents management menu (list / wizard / set-role / set-model / json)."""
    import subprocess
    from pathlib import Path

    def _repo_root() -> Path:
        return Path(__file__).resolve().parent.parent.parent

    print('\n== Agents Menu ==\n')
    print('1. Agents auflisten (--list)')
    print('2. Rollen und Modelle interaktiv aendern (--wizard)')
    print('3. Einzelne Rolle setzen (--set-role ROLLE=AGENT)')
    print('4. Einzelnes Modell setzen (--set-model AGENT=MODEL)')
    print('5. Config als JSON exportieren (--json)')
    print()
    try:
        choice = input('Auswahl [1-5, Enter=abbrechen]: ').strip()
    except (EOFError, KeyboardInterrupt):
        return

    cwd = str(_repo_root())
    base = ['python3', '-m', 'coder.orchestrator', 'agents']

    if not choice:
        return
    elif choice == '1':
        result = subprocess.run(base + ['--list'], cwd=cwd, capture_output=False)
    elif choice == '2':
        subprocess.call(base + ['--wizard'], cwd=cwd)
    elif choice == '3':
        try:
            hint = input('Rolle=Agent (z.B. coder=zai, verifier=minimax): ').strip()
        except (EOFError, KeyboardInterrupt):
            return
        if hint:
            subprocess.run(base + ['--set-role', hint], cwd=cwd, capture_output=False)
    elif choice == '4':
        try:
            hint = input('Agent=Model (z.B. minimax=MiniMax-M2.5): ').strip()
        except (EOFError, KeyboardInterrupt):
            return
        if hint:
            subprocess.run(base + ['--set-model', hint], cwd=cwd, capture_output=False)
    elif choice == '5':
        subprocess.run(base + ['--json'], cwd=cwd, capture_output=False)
    else:
        print('Ungueltige Auswahl.')

    # Sync CC registry → config so CC remains authoritative source for roles
    try:
        from .bridge import sync_cc_to_config
        sync_cc_to_config()
    except Exception:
        pass

    try:
        input('\nEnter druecken fuer Rueckkehr zum Control Center...')
    except (EOFError, KeyboardInterrupt):
        pass


def _render_current_page(console: Console, current_page: int, data: dict, show_help: bool) -> None:
    """Render the current page with explicit clear+print instead of Live updates."""
    mode = _mode_for_console(console)
    console.clear(home=True)
    console.print(_make_header(current_page, show_help, mode=mode))
    console.print(_make_body_panel(current_page, data, show_help, mode=mode))
    console.print(_make_footer(current_page, mode=mode))


def _run_doctor_from_admin_tui(console: Console) -> None:
    """Run coder doctor and wait for the user before returning to the TUI."""
    from ..orchestrator import doctor

    console.clear(home=True)
    console.print("[bold cyan]Starte coder doctor...[/bold cyan]\n")
    doctor()
    console.print("\n[dim]Enter druecken, um zur Admin-TUI zurueckzukehren.[/dim]")
    try:
        input()
    except EOFError:
        pass


def run_control_center_tui() -> None:
    """Run the interactive Control Center TUI."""
    if not RICH_AVAILABLE:
        # Fallback: static output
        tui = ControlCenterTUI()
        data = _load_data()
        tui.print_dashboard(data["status"], data["providers"], data["subscriptions"], data["agents"], data["quotas"])
        return

    console = Console()

    # Check if terminal supports interactive mode
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        data = _load_data()
        tui = ControlCenterTUI()
        tui.print_dashboard(data["status"], data["providers"], data["subscriptions"], data["agents"], data["quotas"])
        return

    try:
        import tty
        import termios
        import select
    except ImportError:
        data = _load_data()
        tui = ControlCenterTUI()
        tui.print_dashboard(data["status"], data["providers"], data["subscriptions"], data["agents"], data["quotas"])
        return

    current_page = 0
    show_help = False
    data = _load_data()
    last_refresh = time.time()
    key = ""
    action = ""
    needs_render = True
    REFRESH_INTERVAL = 30  # auto-refresh every 30s

    def get_key(fd: int) -> str:
        """Read a single key press."""
        ready = select.select([fd], [], [], 0.5)[0]
        if not ready:
            return ""
        ch = sys.stdin.read(1)
        return ch

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)

    try:
        tty.setraw(fd)
        while True:
            now = time.time()
            if now - last_refresh > REFRESH_INTERVAL:
                data = _load_data()
                last_refresh = now
                needs_render = True

            if needs_render:
                _render_current_page(console, current_page, data, show_help)
                needs_render = False

            key = get_key(fd)
            if not key:
                continue

            if key == "q" or key == "\x03":  # q or Ctrl+C
                break
            elif key in "1234567":
                current_page = int(key) - 1
                show_help = False
                needs_render = True
            elif key in ("\t", "p"):  # Tab or p
                current_page = (current_page + 1) % len(PAGES)
                show_help = False
                needs_render = True
            elif key in ("h", "?"):
                show_help = not show_help
                needs_render = True
            elif key == "r":
                data = _load_data()
                last_refresh = time.time()
                needs_render = True
            elif key == "s":
                # Exit TUI and run setup
                action = "setup"
                break
            elif key == "d":
                action = "doctor"
                break
            elif key == "a":
                action = "agents"
                break
            elif key == "t":
                action = "main_tui"
                break

    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)

    if action == "setup":
        from .setup import run_interactive_setup_wizard
        run_interactive_setup_wizard()
    elif action == "doctor":
        _run_doctor_from_admin_tui(console)
        run_control_center_tui()
    elif action == "agents":
        _run_agents_menu()
        run_control_center_tui()
    elif action == "main_tui":
        import subprocess
        subprocess.call(['python3', '-m', 'coder.orchestrator', 'tui'])


def main() -> None:
    """Main entry point for Control Center TUI."""
    import argparse

    parser = argparse.ArgumentParser(description="AI Control Center 2.0")
    parser.add_argument("--dashboard", action="store_true", help="Dashboard anzeigen")
    parser.add_argument("--providers", action="store_true", help="Provider auflisten")
    parser.add_argument("--subscriptions", action="store_true", help="Subscriptions auflisten")
    parser.add_argument("--agents", action="store_true", help="Agenten auflisten")
    parser.add_argument("--quota", action="store_true", help="Quota-Status anzeigen")
    parser.add_argument("--audit", action="store_true", help="Audit-Log anzeigen")
    args = parser.parse_args()

    tui = ControlCenterTUI()

    if args.dashboard or not any([args.providers, args.subscriptions, args.agents, args.quota, args.audit]):
        run_control_center_tui()
    else:
        from .registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry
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
