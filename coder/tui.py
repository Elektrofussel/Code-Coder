from __future__ import annotations
import os
import sys
import json
import select
import termios
import tty
import subprocess
import time
import shutil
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

UI_CFG = Path.home() / '.coder' / 'ui.json'


def _load_ui_cfg() -> dict:
    try:
        d = json.loads(UI_CFG.read_text(encoding='utf-8'))
        d.setdefault('tail', 20)
        d.setdefault('refresh', 1.0)
        d.setdefault('focus', 0)
        d.setdefault('theme', 'dark')
        d.setdefault('history', [])
        return d
    except Exception:
        return {"tail": 20, "refresh": 1.0, "focus": 0, "theme": "dark", "history": []}


def _save_ui_cfg(cfg: dict) -> None:
    UI_CFG.parent.mkdir(parents=True, exist_ok=True)
    cfg['history'] = cfg.get('history', [])[-20:]
    UI_CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')


def _tail(path: Path, n: int = 20) -> list[str]:
    if not path.exists():
        return [f"(missing) {path}"]
    return path.read_text(encoding='utf-8', errors='ignore').splitlines()[-n:]


def _run_bg(cmd: list[str], cwd: Path | None = None) -> tuple[str, int | None]:
    try:
        p = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return (f"started pid={p.pid}: {' '.join(cmd)}", None)
    except Exception as e:
        return (f"failed: {e}", 1)


def _agent_table(cfg: dict) -> Table:
    t = Table(box=box.SIMPLE_HEAVY, expand=True)
    t.add_column("Agent", style="bold")
    t.add_column("Cmd")
    t.add_column("Avail")
    t.add_column("OAuth")
    t.add_column("Role")
    roles = cfg.get("roles", {})
    role_map = {roles.get("boss"): "boss", roles.get("coder"): "coder", roles.get("verifier"): "verifier"}
    fallback = cfg.get("fallbacks", {}).get("coder")
    if fallback:
        role_map.setdefault(fallback, "coder-fallback")
    names = [n for n in ["claude", "codex", "minimax", "zai"] if n in cfg.get("agents", {})]
    names += [n for n in cfg.get("agents", {}) if n not in names]
    for n in names:
        a = cfg.get("agents", {}).get(n, {})
        avail = "✅" if a.get("available") else "❌"
        oauth = "✅" if a.get("oauthReady") else "⚠"
        t.add_row(n, str(a.get("cmd", "")), avail, oauth, role_map.get(n, "-"))
    return t


def _health_line(cfg: dict, last_action: str, last_rc: int | None) -> Text:
    agents = cfg.get('agents', {})
    names = list(agents.keys())
    total = len(names)
    avail = sum(1 for n in names if agents.get(n, {}).get('available'))
    oauth = sum(1 for n in names if agents.get(n, {}).get('oauthReady'))
    txt = Text('● ', style='cyan')
    txt.append('Code-Coder ', style='bold cyan')
    txt.append('CLI ', style='dim')
    txt.append(f'{avail}/{total}', style='green' if avail == total else 'yellow')
    txt.append('  OAuth ', style='dim')
    txt.append(f'{oauth}/{total}', style='green' if oauth == total else 'yellow')
    txt.append('  ', style='dim')
    txt.append(datetime.now().strftime('%H:%M:%S'), style='dim')
    if last_action:
        txt.append('  | last: ', style='dim')
        txt.append(last_action, style='bright_white')
        if last_rc is not None:
            txt.append(f' (rc={last_rc})', style='green' if last_rc == 0 else 'red')
    return txt


def _boss_box(project_root: Path) -> Panel:
    tmux_running = shutil.which('tmux') is not None and os.system('tmux has-session -t coder-boss >/dev/null 2>&1') == 0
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
    txt.append('g setup  i init  w code-run\n')
    txt.append('c config  u update  n uninstall\n')
    txt.append('a attach  b boss start  x stop boss\n')
    txt.append('d doctor  s status  t toggle theme\n')
    txt.append(': command palette  (setup, init, code 2, config, update, uninstall, doctor, status, attach, boss, stop)\n', style='dim')
    return Panel(txt, title='Help', border_style='bright_blue')


def _footer(status_msg: str, theme: str) -> Panel:
    line = Text()
    line.append('[g]setup [i]init [w]code [c]config [u]update [n]uninstall', style='bold')
    line.append('\n[a]attach [b]boss-start [x]stop [d]doctor [s]status [t]theme [:]palette [q]quit', style='dim')
    msg = Text(f"\n{status_msg} | theme={theme}", style='dim')
    return Panel(Group(line, msg), border_style='bright_black')


def _toast(msg: str, created: float, ttl: float = 2.5) -> str:
    if not msg:
        return ''
    return msg if (time.time() - created) <= ttl else ''


def _theme_styles(theme: str) -> dict:
    if theme == 'light':
        return {'top':'blue','left':'green','bottom':'grey62'}
    return {'top':'cyan','left':'green','bottom':'bright_black'}


def _viewport() -> tuple[int, int]:
    size = shutil.get_terminal_size((140, 40))
    return size.columns, size.lines


def _read_key(fd: int) -> str:
    try:
        return os.read(fd, 1).decode(errors='ignore')
    except BlockingIOError:
        return ''
    except InterruptedError:
        return ''


def _meta_table(cfg: dict, project_root: Path, state: dict) -> Table:
    roles = cfg.get('roles', {})
    fallback = cfg.get('fallbacks', {}).get('coder', '-')
    t = Table(box=box.MINIMAL, show_header=False, expand=True)
    t.add_column('Key', style='bold', no_wrap=True, width=10)
    t.add_column('Value', overflow='fold')
    t.add_row('Project', str(project_root))
    t.add_row('State', str(state.get('status', 'idle')))
    t.add_row('Boss', str(roles.get('boss', '-')))
    t.add_row('Coder', str(roles.get('coder', '-')))
    t.add_row('Verifier', str(roles.get('verifier', '-')))
    if fallback != '-':
        t.add_row('Fallback', str(fallback))
    return t


def _tmux_missing() -> tuple[str, int]:
    return ('tmux nicht gefunden', 1)


def _repo_root() -> Path:
    preferred = Path('/opt/code-coder')
    if preferred.exists():
        return preferred
    return Path(__file__).resolve().parents[1]


def _current_project_root() -> Path:
    cfg = load_cfg()
    return Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()


def _current_project_file() -> str:
    cfg = load_cfg()
    return str(cfg.get('lastProjectFile', 'Projekt.md'))


def _pause_live(live, fd: int, old) -> None:
    live.stop()
    termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _resume_live(live, fd: int) -> None:
    tty.setcbreak(fd)
    live.start()


def _wait_return(prompt: str = 'Enter druecken fuer Rueckkehr zur TUI...') -> None:
    try:
        input(f'\n{prompt}')
    except EOFError:
        pass


def _prompt_line(live, fd: int, old, prompt: str, default: str = '') -> str:
    _pause_live(live, fd, old)
    try:
        suffix = f' [{default}]' if default else ''
        value = input(f'{prompt}{suffix}: ').strip()
        return value or default
    finally:
        _resume_live(live, fd)


def _run_interactive(live, fd: int, old, cmd: list[str], cwd: Path | None = None, title: str = '', pause_after: bool = True) -> tuple[str, int]:
    _pause_live(live, fd, old)
    rc = 1
    try:
        if title:
            print(f'\n== {title} ==\n')
        rc = subprocess.call(cmd, cwd=str(cwd) if cwd else None)
        if pause_after:
            _wait_return()
        return (f'finished rc={rc}: {" ".join(cmd)}', rc)
    except Exception as e:
        print(f'failed: {e}')
        if pause_after:
            _wait_return()
        return (f'failed: {e}', 1)
    finally:
        _resume_live(live, fd)


def _actions_panel() -> Panel:
    txt = Text()
    txt.append('Project Actions\n', style='bold cyan')
    txt.append('[g] setup wizard  [i] init wizard  [w] code run\n')
    txt.append('[c] config wizard [u] update wizard [n] uninstall wizard\n')
    txt.append('[b] boss start    [a] boss attach   [x] boss stop\n')
    txt.append('[d] doctor        [s] status        [:] palette', style='dim')
    return Panel(txt, title='Actions', border_style='bright_blue')


def _parse_palette_command(cmd: str) -> tuple[str, str]:
    parts = cmd.strip().split(None, 1)
    if not parts:
        return ('cancel', '')
    head = parts[0].lower()
    tail = parts[1].strip() if len(parts) > 1 else ''
    aliases = {
        '?': 'help',
        'run': 'code',
    }
    return (aliases.get(head, head), tail)


def _start_code_run(max_loops: int) -> tuple[str, int | None]:
    loops = max(1, max_loops)
    return _run_bg(
        ['python3', '-m', 'coder.orchestrator', 'code', '--no-live', '--max-loops', str(loops)],
        cwd=_repo_root(),
    )


def build_layout(tail: int = 20, focus: int = 0, status_msg: str = "ready", show_help: bool = False,
                 last_action: str = '', last_rc: int | None = None, toast_msg: str = '', theme: str = 'dark'):
    cfg = load_cfg()
    st = get_state()
    pr = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    sty = _theme_styles(theme)
    width, height = _viewport()
    compact = width < 140 or height < 34

    layout = Layout()
    layout.split_column(
        Layout(name='top', size=10 if compact else 8),
        Layout(name='middle', ratio=2),
        Layout(name='bottom', size=4),
    )
    if compact:
        layout['middle'].split_column(Layout(name='left', size=15), Layout(name='right', ratio=2))
    else:
        layout['middle'].split_row(Layout(name='left', size=max(42, min(54, width // 3))), Layout(name='right'))

    header = Text(' CODER TERMINAL UI ', style='bold black on cyan' if theme == 'dark' else 'bold black on bright_white')
    meta = _meta_table(cfg, pr, st)

    top_group = Group(header, _health_line(cfg, last_action, last_rc), meta)
    if toast_msg:
        top_group = Group(header, Text(f'🔔 {toast_msg}', style='bold yellow'), _health_line(cfg, last_action, last_rc), meta)
    layout['top'].update(Panel(top_group, border_style=sty['top'], box=box.ROUNDED))

    left_group = Group(_boss_box(pr), _actions_panel(), _agent_table(cfg))
    if show_help:
        left_group = Group(_boss_box(pr), _actions_panel(), _help_panel(), _agent_table(cfg))
    layout['left'].update(Panel(left_group, title='Control Plane', border_style=sty['left'], box=box.ROUNDED))

    coder_lines = _tail(pr / '.coder' / 'coder_live.log', tail)
    verifier_lines = _tail(pr / '.coder' / 'verifier_live.log', tail)
    proto_lines = _tail(pr / 'Projekt-Plan.md', tail)

    right = Layout()
    if focus == 1:
        right.split_column(Layout(_log_panel('Coder log (focus)', coder_lines, 'yellow')))
    elif focus == 2:
        right.split_column(Layout(_log_panel('Verifier log (focus)', verifier_lines, 'magenta')))
    elif focus == 3:
        right.split_column(Layout(_log_panel('Protocol (focus)', proto_lines, 'blue')))
    else:
        right.split_column(
            Layout(_log_panel('Coder log', coder_lines, 'yellow'), ratio=1),
            Layout(_log_panel('Verifier log', verifier_lines, 'magenta'), ratio=1),
            Layout(_log_panel('Protocol', proto_lines, 'blue'), ratio=1),
        )
    layout['right'].update(right)

    layout['bottom'].update(_footer(status_msg, theme))
    return layout


def _palette_readline(prompt: str = ':') -> str:
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    termios.tcsetattr(fd, termios.TCSADRAIN, old)
    try:
        return input(prompt).strip()
    finally:
        tty.setcbreak(fd)


def _exec_palette(cmd: str, live, fd: int, old, project_root: Path) -> tuple[str, int | None, dict]:
    action, arg = _parse_palette_command(cmd)
    if action == 'cancel':
        return ('palette cancelled', None, {})
    if action == 'help':
        return ('commands: setup,init,code [loops],config,update,uninstall,doctor,status,attach,boss,stop,focus...,tail N,refresh S,theme dark|light', None, {})
    if action == 'tail':
        try:
            return ('tail set', None, {'tail': max(5, int(arg))})
        except Exception:
            return ('invalid tail value', 1, {})
    if action == 'refresh':
        try:
            return ('refresh set', None, {'refresh': max(0.2, float(arg))})
        except Exception:
            return ('invalid refresh value', 1, {})
    if action == 'theme':
        if arg in ('dark', 'light'):
            return (f'theme {arg}', 0, {'theme': arg})
        return ('invalid theme', 1, {})
    if action == 'focus':
        return (f'focus:{arg}', None, {})
    if action == 'setup':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'setup', '--wizard'], cwd=_repo_root(), title='Setup Wizard'), {})
    if action == 'init':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'init', '--wizard'], cwd=_repo_root(), title='Init Wizard'), {})
    if action == 'config':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'config', '--wizard'], cwd=_repo_root(), title='Config Wizard'), {})
    if action == 'update':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'update', '--wizard'], cwd=_repo_root(), title='Update Wizard'), {})
    if action == 'uninstall':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'uninstall', '--wizard'], cwd=_repo_root(), title='Uninstall Wizard'), {})
    if action == 'doctor':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'doctor'], cwd=_repo_root(), title='Doctor'), {})
    if action == 'status':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'status'], cwd=_repo_root(), title='Status'), {})
    if action == 'attach':
        if shutil.which('tmux') is None:
            return (*_tmux_missing(), {})
        return (*_run_interactive(live, fd, old, ['tmux', 'attach', '-t', 'coder-boss'], pause_after=False, title='Boss Attach'), {})
    if action == 'boss':
        m, rc = _run_bg(['python3', '-m', 'coder.orchestrator', 'boss', '--no-attach'], cwd=_repo_root())
        return (m, rc, {})
    if action == 'stop':
        if shutil.which('tmux') is None:
            return (*_tmux_missing(), {})
        rc = subprocess.call(['tmux', 'kill-session', '-t', 'coder-boss'])
        return (f'boss stop rc={rc}', rc, {})
    if action == 'code':
        loops = 1
        if arg:
            try:
                loops = int(arg)
            except Exception:
                return ('invalid code loop count', 1, {})
        m, rc = _start_code_run(loops)
        return (m, rc, {})
    return (f'unknown command: {action}', 1, {})


def run_tui(tail: int = 20, refresh: float = 1.0):
    ui_cfg = _load_ui_cfg()
    tail = int(ui_cfg.get('tail', tail))
    refresh = float(ui_cfg.get('refresh', refresh))
    focus = int(ui_cfg.get('focus', 0))
    theme = ui_cfg.get('theme', 'dark')
    history = ui_cfg.get('history', [])

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setcbreak(fd)

    status_msg = 'ready'
    show_help = False
    last_action = ''
    last_rc: int | None = None
    toast_msg = ''
    toast_ts = 0.0

    try:
        with Live(build_layout(tail, focus, status_msg, show_help, last_action, last_rc, '', theme), refresh_per_second=max(2, int(1 / max(refresh, 0.2))), screen=True) as live:
            while True:
                live.update(build_layout(tail, focus, status_msg, show_help, last_action, last_rc, _toast(toast_msg, toast_ts), theme))
                r, _, _ = select.select([sys.stdin], [], [], refresh)
                if not r:
                    continue
                ch = _read_key(fd)
                if not ch:
                    continue
                if ch == 'q':
                    break
                elif ch == '1':
                    focus = 1; status_msg = 'focus coder'; last_action='focus coder'; last_rc=0
                elif ch == '2':
                    focus = 2; status_msg = 'focus verifier'; last_action='focus verifier'; last_rc=0
                elif ch == '3':
                    focus = 3; status_msg = 'focus protocol'; last_action='focus protocol'; last_rc=0
                elif ch == '0':
                    focus = 0; status_msg = 'focus all'; last_action='focus all'; last_rc=0
                elif ch == 'r':
                    status_msg = 'refreshed'; last_action='refresh'; last_rc=0
                elif ch == 'h':
                    show_help = not show_help
                    status_msg = 'help ' + ('shown' if show_help else 'hidden')
                    last_action='toggle help'; last_rc=0
                elif ch == 't':
                    theme = 'light' if theme == 'dark' else 'dark'
                    status_msg = f'theme {theme}'; last_action='toggle theme'; last_rc=0
                    toast_msg = f'Theme switched to {theme}'; toast_ts = time.time()
                elif ch == 'g':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'setup', '--wizard'], cwd=_repo_root(), title='Setup Wizard')
                    last_action='setup wizard'; last_rc=rc
                elif ch == 'i':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'init', '--wizard'], cwd=_repo_root(), title='Init Wizard')
                    last_action='init wizard'; last_rc=rc
                elif ch == 'c':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'config', '--wizard'], cwd=_repo_root(), title='Config Wizard')
                    last_action='config wizard'; last_rc=rc
                elif ch == 'u':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'update', '--wizard'], cwd=_repo_root(), title='Update Wizard')
                    last_action='update wizard'; last_rc=rc
                elif ch == 'n':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'uninstall', '--wizard'], cwd=_repo_root(), title='Uninstall Wizard')
                    last_action='uninstall wizard'; last_rc=rc
                elif ch == 'w':
                    raw = _prompt_line(live, fd, old, 'Max loops fuer coder code', '1')
                    try:
                        loops = max(1, int(raw))
                    except Exception:
                        status_msg = 'ungueltige loop-Anzahl'
                        last_action='code run'; last_rc=1
                        continue
                    status_msg, rc = _start_code_run(loops)
                    last_action='code run'; last_rc=0 if rc is None else rc
                    toast_msg = f'Code run requested (loops={loops})'; toast_ts = time.time()
                elif ch == 'a':
                    if shutil.which('tmux') is None:
                        status_msg, rc = _tmux_missing()
                    else:
                        status_msg, rc = _run_interactive(live, fd, old, ['tmux', 'attach', '-t', 'coder-boss'], pause_after=False, title='Boss Attach')
                    last_action='attach'; last_rc=rc
                elif ch == 'b':
                    boss_cmd = ['python3', '-m', 'coder.orchestrator', 'boss', '--no-attach']
                    status_msg, rc = _run_bg(boss_cmd, cwd=_repo_root())
                    last_action='boss start'; last_rc=0 if rc is None else rc
                    toast_msg = 'Boss session start requested'; toast_ts = time.time()
                elif ch == 'x':
                    if shutil.which('tmux') is None:
                        status_msg, rc = _tmux_missing()
                    else:
                        rc = subprocess.call(['tmux', 'kill-session', '-t', 'coder-boss'])
                        status_msg = f'boss stop rc={rc}'
                    last_action='stop boss'; last_rc=rc
                elif ch == 'd':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'doctor'], cwd=_repo_root(), title='Doctor')
                    last_action='doctor'; last_rc=rc
                elif ch == 's':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'status'], cwd=_repo_root(), title='Status')
                    last_action='status'; last_rc=rc
                elif ch == ':':
                    cmd = _prompt_line(live, fd, old, 'Palette', '')
                    if cmd:
                        history.append(cmd)
                    out, rc, updates = _exec_palette(cmd, live, fd, old, _current_project_root())
                    if out.startswith('focus:'):
                        m = out.split(':', 1)[1].strip()
                        if m == 'coder': focus = 1
                        elif m == 'verifier': focus = 2
                        elif m == 'protocol': focus = 3
                        elif m == 'all': focus = 0
                        status_msg = f'focus {m}'; last_action=f'focus {m}'; last_rc=0
                    else:
                        status_msg = out; last_action=f'palette: {cmd}'; last_rc=0 if rc is None else rc
                    if 'tail' in updates: tail = updates['tail']
                    if 'refresh' in updates: refresh = updates['refresh']
                    if 'theme' in updates:
                        theme = updates['theme']
                        toast_msg = f'Theme switched to {theme}'
                        toast_ts = time.time()

        _save_ui_cfg({'tail': tail, 'refresh': refresh, 'focus': focus, 'theme': theme, 'history': history})
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
