from __future__ import annotations
import os
import sys
import select
import termios
import tty
import subprocess
from pathlib import Path
from datetime import datetime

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


def _run_bg(cmd: list[str], cwd: Path | None = None) -> str:
    try:
        p = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return f"started pid={p.pid}: {' '.join(cmd)}"
    except Exception as e:
        return f"failed: {e}"


def _agent_table(cfg: dict) -> Table:
    t = Table(box=box.SIMPLE_HEAVY, expand=True)
    t.add_column("Agent", style="bold")
    t.add_column("Cmd")
    t.add_column("Avail")
    t.add_column("OAuth")
    t.add_column("Role")
    roles = cfg.get("roles", {})
    role_map = {roles.get("boss"): "boss", roles.get("coder"): "coder", roles.get("verifier"): "verifier"}
    for n in ["claude", "codex", "minimax"]:
        a = cfg.get("agents", {}).get(n, {})
        avail = "✅" if a.get("available") else "❌"
        oauth = "✅" if a.get("oauthReady") else "⚠"
        t.add_row(n, str(a.get("cmd", "")), avail, oauth, role_map.get(n, "-"))
    return t


def _health_line(cfg: dict) -> Text:
    agents = cfg.get('agents', {})
    total = 3
    avail = sum(1 for n in ['claude', 'codex', 'minimax'] if agents.get(n, {}).get('available'))
    oauth = sum(1 for n in ['claude', 'codex', 'minimax'] if agents.get(n, {}).get('oauthReady'))
    txt = Text('● ', style='cyan')
    txt.append('Code-Coder ', style='bold cyan')
    txt.append('CLI ', style='dim')
    txt.append(f'{avail}/{total}', style='green' if avail == total else 'yellow')
    txt.append('  OAuth ', style='dim')
    txt.append(f'{oauth}/{total}', style='green' if oauth == total else 'yellow')
    txt.append('  ', style='dim')
    txt.append(datetime.now().strftime('%H:%M:%S'), style='dim')
    return txt


def _boss_box(project_root: Path) -> Panel:
    tmux_running = os.system('tmux has-session -t coder-boss >/dev/null 2>&1') == 0
    txt = Text()
    txt.append('Session: ', style='bold')
    txt.append('RUNNING\n' if tmux_running else 'STOPPED\n', style='green' if tmux_running else 'red')
    txt.append('attach: [a]  start: [b]  stop: [x]\n', style='dim')
    txt.append(f'project: {project_root}\n', style='dim')
    return Panel(txt, title='Boss', border_style='cyan')


def _log_panel(title: str, lines: list[str], color: str) -> Panel:
    return Panel('\n'.join(lines) if lines else '(empty)', title=title, border_style=color)


def _help_panel() -> Panel:
    txt = Text()
    txt.append('Quick Keys\n', style='bold cyan')
    txt.append('q quit  r refresh  h help\n')
    txt.append('1 coder 2 verifier 3 protocol 0 all\n')
    txt.append('a attach  b boss  x stop boss\n')
    txt.append(': command palette (e.g. doctor, status, attach, boss, stop, focus coder)\n', style='dim')
    return Panel(txt, title='Help', border_style='bright_blue')


def _footer(status_msg: str) -> Panel:
    line = Text()
    line.append('[1]coder [2]verifier [3]protocol [0]all', style='bold')
    line.append('   [a]attach [b]boss [x]stop ', style='dim')
    line.append(' [d]doctor [s]status ', style='dim')
    line.append(' [h]help [:]palette [r]refresh [q]quit', style='bold')
    msg = Text(f"\n{status_msg}", style='dim')
    return Panel(Group(line, msg), border_style='bright_black')


def build_layout(tail: int = 20, focus: int = 0, status_msg: str = "ready", show_help: bool = False):
    cfg = load_cfg()
    st = get_state()
    pr = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()

    layout = Layout()
    layout.split_column(
        Layout(name='top', size=8),
        Layout(name='middle', ratio=2),
        Layout(name='bottom', size=4),
    )
    layout['middle'].split_row(Layout(name='left', size=52), Layout(name='right'))

    header = Text(' CODER TERMINAL UI ', style='bold black on cyan')
    meta = Table(box=box.MINIMAL)
    meta.add_column('Key', style='bold')
    meta.add_column('Value')
    meta.add_row('Project', str(pr))
    meta.add_row('State', str(st.get('status', 'idle')))
    meta.add_row('Roles', str(st.get('roles', cfg.get('roles', {}))))

    top_group = Group(header, _health_line(cfg), meta)
    layout['top'].update(Panel(top_group, border_style='cyan', box=box.ROUNDED))

    left_group = Group(_boss_box(pr), _agent_table(cfg))
    if show_help:
        left_group = Group(_boss_box(pr), _help_panel(), _agent_table(cfg))
    layout['left'].update(Panel(left_group, title='Control Plane', border_style='green', box=box.ROUNDED))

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

    layout['bottom'].update(_footer(status_msg))
    return layout


def _palette_readline(prompt: str = ':') -> str:
    # temporary restore cooked mode for proper input()
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    termios.tcsetattr(fd, termios.TCSADRAIN, old)
    try:
        return input(prompt).strip()
    finally:
        tty.setcbreak(fd)


def _exec_palette(cmd: str, project_root: Path) -> str:
    c = cmd.strip().lower()
    if not c:
        return 'palette cancelled'
    if c in ('help', '?'):
        return 'commands: doctor, status, attach, boss, stop, focus coder|verifier|protocol|all'
    if c == 'doctor':
        return _run_bg(['python3', '-m', 'coder.orchestrator', 'doctor'], cwd=Path('/opt/code-coder') if Path('/opt/code-coder').exists() else project_root)
    if c == 'status':
        return _run_bg(['python3', '-m', 'coder.orchestrator', 'status'], cwd=Path('/opt/code-coder') if Path('/opt/code-coder').exists() else project_root)
    if c == 'attach':
        return _run_bg(['tmux', 'attach', '-t', 'coder-boss'])
    if c == 'boss':
        return _run_bg(['python3', '-m', 'coder.orchestrator', 'boss'], cwd=Path('/opt/code-coder') if Path('/opt/code-coder').exists() else project_root)
    if c == 'stop':
        rc = subprocess.call(['tmux', 'kill-session', '-t', 'coder-boss'])
        return f'boss stop rc={rc}'
    if c.startswith('focus '):
        return f'focus:{c.split(" ",1)[1]}'
    return f'unknown command: {c}'


def run_tui(tail: int = 20, refresh: float = 1.0):
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setcbreak(fd)
    focus = 0
    status_msg = 'ready'
    show_help = False

    cfg = load_cfg()
    pr = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()

    try:
        with Live(build_layout(tail, focus, status_msg, show_help), refresh_per_second=max(2, int(1 / max(refresh, 0.2))), screen=True) as live:
            while True:
                live.update(build_layout(tail, focus, status_msg, show_help))
                r, _, _ = select.select([sys.stdin], [], [], refresh)
                if not r:
                    continue
                ch = os.read(fd, 1).decode(errors='ignore')
                if ch == 'q':
                    break
                elif ch == '1':
                    focus = 1; status_msg = 'focus coder'
                elif ch == '2':
                    focus = 2; status_msg = 'focus verifier'
                elif ch == '3':
                    focus = 3; status_msg = 'focus protocol'
                elif ch == '0':
                    focus = 0; status_msg = 'focus all'
                elif ch == 'r':
                    status_msg = 'refreshed'
                elif ch == 'h':
                    show_help = not show_help
                    status_msg = 'help ' + ('shown' if show_help else 'hidden')
                elif ch == 'a':
                    status_msg = _run_bg(['tmux', 'attach', '-t', 'coder-boss'])
                elif ch == 'b':
                    boss_cmd = ['python3', '-m', 'coder.orchestrator', 'boss']
                    status_msg = _run_bg(boss_cmd, cwd=Path('/opt/code-coder') if Path('/opt/code-coder').exists() else pr)
                elif ch == 'x':
                    rc = subprocess.call(['tmux', 'kill-session', '-t', 'coder-boss'])
                    status_msg = f'boss stop rc={rc}'
                elif ch == 'd':
                    status_msg = _run_bg(['python3', '-m', 'coder.orchestrator', 'doctor'], cwd=Path('/opt/code-coder') if Path('/opt/code-coder').exists() else pr)
                elif ch == 's':
                    status_msg = _run_bg(['python3', '-m', 'coder.orchestrator', 'status'], cwd=Path('/opt/code-coder') if Path('/opt/code-coder').exists() else pr)
                elif ch == ':':
                    cmd = _palette_readline(':')
                    out = _exec_palette(cmd, pr)
                    if out.startswith('focus:'):
                        m = out.split(':', 1)[1].strip()
                        if m == 'coder': focus = 1
                        elif m == 'verifier': focus = 2
                        elif m == 'protocol': focus = 3
                        elif m == 'all': focus = 0
                        status_msg = f'focus {m}'
                    else:
                        status_msg = out
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
