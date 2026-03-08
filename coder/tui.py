from __future__ import annotations
import os
import sys
import time
import select
import termios
import tty
from pathlib import Path

from .config import load_cfg, get_state

try:
    from rich.console import Group
    from rich.layout import Layout
    from rich.live import Live
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich import box
except Exception as e:
    raise SystemExit(f"Rich TUI unavailable: {e}")


def _tail(path: Path, n: int = 20) -> list[str]:
    if not path.exists():
        return [f"(missing) {path}"]
    return path.read_text(encoding='utf-8', errors='ignore').splitlines()[-n:]


def _agent_table(cfg: dict) -> Table:
    t = Table(box=box.SIMPLE_HEAVY)
    t.add_column("Agent", style="bold")
    t.add_column("Cmd")
    t.add_column("Avail")
    t.add_column("OAuth")
    for n in ["claude", "codex", "minimax"]:
        a = cfg.get("agents", {}).get(n, {})
        avail = "✅" if a.get("available") else "❌"
        oauth = "✅" if a.get("oauthReady") else "⚠"
        t.add_row(n, str(a.get("cmd", "")), avail, oauth)
    return t


def build_layout(tail: int = 20):
    cfg = load_cfg()
    st = get_state()
    pr = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()

    layout = Layout()
    layout.split_column(
        Layout(name="top", size=7),
        Layout(name="middle", ratio=2),
        Layout(name="bottom", size=3),
    )
    layout["middle"].split_row(Layout(name="left"), Layout(name="right"))

    header = Text("Code-Coder TUI", style="bold cyan")
    header.append("  (q quit, r refresh, 1 coder log, 2 verifier log)", style="dim")
    meta = Table(box=box.MINIMAL)
    meta.add_column("Key", style="bold")
    meta.add_column("Value")
    meta.add_row("Project", str(pr))
    meta.add_row("State", str(st.get("status", "idle")))
    meta.add_row("Roles", str(st.get("roles", cfg.get("roles", {}))))

    layout["top"].update(Panel(Group(header, meta), border_style="cyan"))
    layout["left"].update(Panel(_agent_table(cfg), title="Agents", border_style="green"))

    coder_log = "\n".join(_tail(pr / '.coder' / 'coder_live.log', tail))
    verifier_log = "\n".join(_tail(pr / '.coder' / 'verifier_live.log', tail))
    proto_log = "\n".join(_tail(pr / 'Projekt-Plan.md', tail))

    right = Layout()
    right.split_column(
        Layout(Panel(coder_log or "(no coder log)", title="Coder log", border_style="yellow"), ratio=1),
        Layout(Panel(verifier_log or "(no verifier log)", title="Verifier log", border_style="magenta"), ratio=1),
    )
    layout["right"].update(right)
    layout["bottom"].update(Panel(proto_log or "(no protocol)", title="Projekt-Plan.md (tail)", border_style="blue"))

    return layout


def run_tui(tail: int = 20, refresh: float = 1.0):
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setcbreak(fd)
    mode = 0  # 0 both, 1 coder only, 2 verifier only
    try:
        with Live(build_layout(tail), refresh_per_second=max(1, int(1/refresh) if refresh > 0 else 2), screen=True) as live:
            while True:
                live.update(build_layout(tail))
                r, _, _ = select.select([sys.stdin], [], [], refresh)
                if r:
                    ch = os.read(fd, 1).decode(errors='ignore')
                    if ch == 'q':
                        break
                    if ch == '1':
                        mode = 1
                    elif ch == '2':
                        mode = 2
                    elif ch == 'r':
                        pass
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
