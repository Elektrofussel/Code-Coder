from __future__ import annotations
import os
import sys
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


def _health_line(cfg: dict) -> Text:
    agents = cfg.get('agents', {})
    total = 3
    avail = sum(1 for n in ['claude', 'codex', 'minimax'] if agents.get(n, {}).get('available'))
    oauth = sum(1 for n in ['claude', 'codex', 'minimax'] if agents.get(n, {}).get('oauthReady'))
    txt = Text('Health ', style='bold cyan')
    txt.append(f'CLI {avail}/{total} ', style='green' if avail == total else 'yellow')
    txt.append('| ', style='dim')
    txt.append(f'OAuth {oauth}/{total}', style='green' if oauth == total else 'yellow')
    return txt


def _boss_box(project_root: Path) -> Panel:
    tmux_running = os.system('tmux has-session -t coder-boss >/dev/null 2>&1') == 0
    txt = Text()
    txt.append('Boss Session: ', style='bold')
    txt.append('RUNNING\n' if tmux_running else 'STOPPED\n', style='green' if tmux_running else 'red')
    txt.append('Reconnect: coder attach\n', style='dim')
    txt.append(f'Project: {project_root}\n', style='dim')
    return Panel(txt, title='Boss', border_style='cyan')


def _log_panel(title: str, lines: list[str], color: str) -> Panel:
    return Panel('\n'.join(lines) if lines else '(empty)', title=title, border_style=color)


def build_layout(tail: int = 20, focus: int = 0):
    cfg = load_cfg()
    st = get_state()
    pr = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()

    layout = Layout()
    layout.split_column(
        Layout(name='top', size=7),
        Layout(name='middle', ratio=2),
        Layout(name='bottom', size=4),
    )
    layout['middle'].split_row(Layout(name='left', size=48), Layout(name='right'))

    header = Text('Code-Coder TUI', style='bold cyan')
    header.append('  (q quit, r refresh, 1 coder, 2 verifier, 3 protocol, 0 all)', style='dim')
    meta = Table(box=box.MINIMAL)
    meta.add_column('Key', style='bold')
    meta.add_column('Value')
    meta.add_row('Project', str(pr))
    meta.add_row('State', str(st.get('status', 'idle')))
    meta.add_row('Roles', str(st.get('roles', cfg.get('roles', {}))))

    top_group = Group(header, _health_line(cfg), meta)
    layout['top'].update(Panel(top_group, border_style='cyan'))

    left_group = Group(_boss_box(pr), _agent_table(cfg))
    layout['left'].update(Panel(left_group, title='Control', border_style='green'))

    coder_lines = _tail(pr / '.coder' / 'coder_live.log', tail)
    verifier_lines = _tail(pr / '.coder' / 'verifier_live.log', tail)
    proto_lines = _tail(pr / 'Projekt-Plan.md', tail)

    right = Layout()
    if focus == 1:
        right.split_column(Layout(_log_panel('Coder log (focus)', coder_lines, 'yellow')))
    elif focus == 2:
        right.split_column(Layout(_log_panel('Verifier log (focus)', verifier_lines, 'magenta')))
    elif focus == 3:
        right.split_column(Layout(_log_panel('Projekt-Plan (focus)', proto_lines, 'blue')))
    else:
        right.split_column(
            Layout(_log_panel('Coder log', coder_lines, 'yellow'), ratio=1),
            Layout(_log_panel('Verifier log', verifier_lines, 'magenta'), ratio=1),
        )
    layout['right'].update(right)

    layout['bottom'].update(_log_panel('Projekt-Plan.md (tail)', proto_lines, 'blue'))
    return layout


def run_tui(tail: int = 20, refresh: float = 1.0):
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setcbreak(fd)
    focus = 0
    try:
        with Live(build_layout(tail, focus), refresh_per_second=max(2, int(1 / max(refresh, 0.2))), screen=True) as live:
            while True:
                live.update(build_layout(tail, focus))
                r, _, _ = select.select([sys.stdin], [], [], refresh)
                if r:
                    ch = os.read(fd, 1).decode(errors='ignore')
                    if ch == 'q':
                        break
                    if ch == '1':
                        focus = 1
                    elif ch == '2':
                        focus = 2
                    elif ch == '3':
                        focus = 3
                    elif ch == '0':
                        focus = 0
                    elif ch == 'r':
                        pass
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
