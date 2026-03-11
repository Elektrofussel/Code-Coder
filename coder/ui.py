from __future__ import annotations
from pathlib import Path
from datetime import datetime
from .adapters import DEFAULT_CLAUDE_MODEL
from .provider_matrix import ordered_agent_names

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich import box
    HAS_RICH = True
except Exception:
    HAS_RICH = False
    Console = None


def console() -> "Console":
    if HAS_RICH:
        return Console()
    raise RuntimeError("rich not available")


def print_header(title: str, subtitle: str = "") -> None:
    if not HAS_RICH:
        print(f"== {title} == {subtitle}")
        return
    c = console()
    txt = Text()
    txt.append(title, style="bold cyan")
    if subtitle:
        txt.append("\n" + subtitle, style="dim")
    c.print(Panel(txt, border_style="cyan", box=box.ROUNDED))


def status_chip(ok: bool | None) -> str:
    if ok is True:
        return "[green]✅ OK[/green]"
    if ok is False:
        return "[red]❌ FAIL[/red]"
    return "[yellow]⚠ UNKNOWN[/yellow]"


def print_agent_table(agents: dict) -> None:
    if not HAS_RICH:
        for k, v in agents.items():
            print(f"- {k}: avail={v.get('available')} oauthReady={v.get('oauthReady')}")
        return
    c = console()
    t = Table(title="Agent Status", box=box.SIMPLE_HEAVY)
    t.add_column("Agent", style="bold")
    t.add_column("Command")
    t.add_column("Model")
    t.add_column("Available")
    t.add_column("OAuth Ready")
    t.add_column("YOLO Flags")
    for name in ordered_agent_names(list(agents.keys())):
        a = agents.get(name, {})
        permission_mode = str(a.get("permissionMode", ""))
        flag_text = str(a.get("yoloFlags", ""))
        if permission_mode:
            flag_text = f"{permission_mode} | {flag_text}".strip(" |")
        t.add_row(
            name,
            str(a.get("cmd", "")),
            str(a.get("model", DEFAULT_CLAUDE_MODEL if name == "claude" else "")),
            status_chip(bool(a.get("available"))),
            status_chip(a.get("oauthReady") if "oauthReady" in a else None),
            flag_text,
        )
    c.print(t)


def print_kv(title: str, items: list[tuple[str, str]]) -> None:
    if not HAS_RICH:
        print(title)
        for k, v in items:
            print(f"  {k}: {v}")
        return
    c = console()
    t = Table(title=title, box=box.MINIMAL)
    t.add_column("Key", style="bold")
    t.add_column("Value")
    for k, v in items:
        t.add_row(k, v)
    c.print(t)


def tail_lines(path: Path, n: int = 60) -> list[str]:
    if not path.exists():
        return [f"(missing) {path}"]
    lines = path.read_text(encoding='utf-8', errors='ignore').splitlines()
    return lines[-n:]


def now_label() -> str:
    return datetime.now().strftime('%Y-%m-%d %H:%M:%S')
