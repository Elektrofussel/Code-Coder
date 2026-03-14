from __future__ import annotations
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import termios
import tempfile
import tty
import urllib.error
import urllib.request
from pathlib import Path

from .config import load_cfg, save_cfg
from .parallel import normalize_parallel_config, parse_worker_spec, resolve_worker_pool
from .adapters import DEFAULT_CLAUDE_MODEL, login_hint
from .provider_matrix import (
    AGENT_CATALOG,
    agent_default_cmd,
    agent_default_model,
    agent_models,
    agents_for_role,
    ordered_agent_names as ordered_provider_names,
    provider_base_url,
    support_profile_for_roles,
)
from .ui import print_header, print_agent_table, print_kv

CODEX_CFG = Path.home() / '.codex' / 'config.toml'
ZAI_PROFILE = 'zai'
SECRETS_FILE = Path.home() / '.coder' / 'secrets.env'
BASHRC_FILE = Path.home() / '.bashrc'
CLAUDE_PERMISSION_MODES = ['bypassPermissions', 'default', 'acceptEdits', 'dontAsk', 'plan', 'auto']
EXPERIMENTAL_PROVIDER_NAMES = ['openrouter', 'kimi', 'grok', 'gemini']


def _parallel_agent_choices(agents: dict) -> list[str]:
    names = _ordered_agent_names(set(agents.keys()))
    return agents_for_role(names, 'coder')


def _parallel_workers_to_spec(parallel_cfg: dict | None, agents: dict, roles: dict) -> str:
    cfg = normalize_parallel_config({'parallel': parallel_cfg or {}, 'agents': agents, 'roles': roles})
    pool = resolve_worker_pool(cfg)
    items = [str(item.get('agent') or '').strip() for item in (pool.get('workers') or []) if str(item.get('agent') or '').strip()]
    return ','.join(items)


def _prompt_parallel_settings(current_parallel: dict, agents: dict, roles: dict) -> dict:
    current = normalize_parallel_config({'parallel': current_parallel}).get('parallel', {})
    coder_choices = set(_parallel_agent_choices(agents))
    enabled = ask_yes_no('Parallel-Coder Modus aktivieren?', bool(current.get('enabled')))
    if not enabled:
        return {
            'enabled': False,
            'maxWorkers': 1,
            'workers': [],
            'verifierBacklogThreshold': int(current.get('verifierBacklogThreshold') or 2),
        }
    default_spec = _parallel_workers_to_spec(current, agents, roles)
    if not default_spec:
        default_spec = str(roles.get('coder') or 'codex')
    while True:
        raw_spec = ask('Parallel Worker Pool', default_spec).strip().lower()
        parsed = [item for item in parse_worker_spec(raw_spec) if item in coder_choices]
        if parsed:
            break
        print('Bitte mindestens einen gueltigen Coder-Agent im Worker-Pool angeben.')
    max_default = int(current.get('maxWorkers') or len(parsed) or 1)
    max_workers = max(1, min(5, int(ask('Max parallele Coder', str(max_default)))))
    parsed = parsed[:max_workers]
    backlog_default = int(current.get('verifierBacklogThreshold') or 2)
    backlog = max(1, int(ask('Verifier Backlog Schwellwert', str(backlog_default))))
    return {
        'enabled': len(parsed) > 1,
        'maxWorkers': max_workers,
        'workers': [{'agent': item, 'count': 1} for item in parsed],
        'verifierBacklogThreshold': backlog,
    }


def has_whiptail() -> bool:
    return shutil.which('whiptail') is not None and os.environ.get('TERM') not in (None, '', 'dumb')


def _whiptail_capture(args: list[str]) -> str:
    with tempfile.TemporaryFile(mode='w+') as out:
        fd = out.fileno()
        subprocess.run(
            ['whiptail', *args, '--output-fd', str(fd)],
            check=False,
            pass_fds=(fd,),
        )
        out.seek(0)
        return out.read().strip()


def ask(prompt: str, default: str = '') -> str:
    if has_whiptail():
        v = _whiptail_capture(['--title', 'coder setup', '--inputbox', prompt, '10', '90', default])
        return v or default
    v = input(f"{prompt}" + (f" [{default}]" if default else '') + ': ').strip()
    return v or default




def _masked_input(prompt: str) -> str:
    print(f"{prompt}: ", end="", flush=True)
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    chars: list[str] = []
    try:
        tty.setraw(fd)
        while True:
            ch = sys.stdin.read(1)
            if ch in ('\n', '\r'):
                print()
                break
            if ch == '\x03':
                raise KeyboardInterrupt
            if ch in ('\x08', '\x7f'):
                if chars:
                    chars.pop()
                    print('\b \b', end='', flush=True)
                continue
            chars.append(ch)
            print('*', end='', flush=True)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    return ''.join(chars).strip()
def ask_secret(prompt: str) -> str:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return ask(prompt)
    return _masked_input(prompt)


def ask_yes_no(prompt: str, default: bool = True) -> bool:
    if has_whiptail():
        args = ['whiptail', '--title', 'coder setup', '--yesno', prompt, '10', '90']
        if not default:
            args.insert(3, '--defaultno')
        return subprocess.call(args) == 0
    d = 'Y/n' if default else 'y/N'
    v = input(f"{prompt} [{d}]: ").strip().lower()
    if not v:
        return default
    return v in ('y', 'yes', 'j', 'ja')


def choose(prompt: str, options: list[str], default: str) -> str:
    if has_whiptail():
        items = []
        for o in options:
            items.extend([o, '(default)' if o == default else ''])
        v = _whiptail_capture(['--title', 'coder setup', '--menu', prompt, '18', '90', '8', *items])
        return v if v in options else default
    return ask(prompt, default)


def choose_with_arrows(prompt: str, options: list[str], default: str) -> str:
    choices = options[:]
    if default and default not in choices:
        choices.insert(0, default)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return ask(prompt, default if default else choices[0])

    try:
        import curses

        def _menu(stdscr):
            idx = choices.index(default) if default in choices else 0
            curses.curs_set(0)
            stdscr.keypad(True)
            while True:
                stdscr.erase()
                height, width = stdscr.getmaxyx()
                stdscr.addnstr(0, 0, prompt, max(1, width - 1), curses.A_BOLD)
                for row, opt in enumerate(choices, start=2):
                    style = curses.A_REVERSE if (row - 2) == idx else curses.A_NORMAL
                    stdscr.addnstr(row, 0, opt, max(1, width - 1), style)
                hint = 'Pfeiltasten waehlen, Enter bestaetigt.'
                stdscr.addnstr(min(height - 1, len(choices) + 3), 0, hint, max(1, width - 1), curses.A_DIM)
                stdscr.refresh()

                key = stdscr.getch()
                if key in (curses.KEY_UP, ord('k'), ord('K')):
                    idx = (idx - 1) % len(choices)
                elif key in (curses.KEY_DOWN, ord('j'), ord('J')):
                    idx = (idx + 1) % len(choices)
                elif key in (curses.KEY_ENTER, 10, 13):
                    return choices[idx]

        return curses.wrapper(_menu)
    except Exception:
        pass

    idx = choices.index(default) if default in choices else 0
    hint = 'Pfeiltasten waehlen, Enter bestaetigt.'
    lines = 2 + len(choices)
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    first = True

    def render() -> None:
        nonlocal first
        if not first:
            sys.stdout.write(f'\x1b[{lines}A')
        for line_no in range(lines):
            sys.stdout.write('\x1b[2K')
            if line_no == 0:
                sys.stdout.write(prompt + '\n')
            elif line_no <= len(choices):
                opt = choices[line_no - 1]
                prefix = '> ' if (line_no - 1) == idx else '  '
                sys.stdout.write(f'{prefix}{opt}\n')
            else:
                sys.stdout.write(hint + '\n')
        sys.stdout.flush()
        first = False

    idx = choices.index(default) if default in choices else 0
    try:
        tty.setraw(fd)
        sys.stdout.write('\x1b[?25l')
        while True:
            render()
            ch = sys.stdin.read(1)
            if ch in ('\n', '\r'):
                sys.stdout.write('\x1b[?25h')
                sys.stdout.write('\n')
                sys.stdout.flush()
                return choices[idx]
            if ch == '\x03':
                raise KeyboardInterrupt
            if ch in ('k', 'K'):
                idx = (idx - 1) % len(choices)
                continue
            if ch in ('j', 'J'):
                idx = (idx + 1) % len(choices)
                continue
            if ch == '\x1b':
                nxt = sys.stdin.read(1)
                if nxt != '[':
                    continue
                arrow = sys.stdin.read(1)
                if arrow == 'A':
                    idx = (idx - 1) % len(choices)
                elif arrow == 'B':
                    idx = (idx + 1) % len(choices)
    finally:
        sys.stdout.write('\x1b[?25h')
        sys.stdout.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def choose_many_with_arrows(
    prompt: str,
    options: list[tuple[str, str]],
    defaults: list[str] | None = None,
) -> list[str]:
    keys = [key for key, _ in options]
    selected = {key for key in (defaults or []) if key in keys}
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        labels = ', '.join(keys)
        raw = ask(f"{prompt} (kommagetrennt: {labels})", ','.join(defaults or []))
        picked = []
        for part in [x.strip() for x in raw.split(',') if x.strip()]:
            if part in keys and part not in picked:
                picked.append(part)
        return picked

    try:
        import curses

        def _menu(stdscr):
            idx = 0
            curses.curs_set(0)
            stdscr.keypad(True)
            while True:
                stdscr.erase()
                height, width = stdscr.getmaxyx()
                stdscr.addnstr(0, 0, prompt, max(1, width - 1), curses.A_BOLD)
                for row, (key, label) in enumerate(options, start=2):
                    marker = '[x]' if key in selected else '[ ]'
                    text = f'{marker} {label}'
                    style = curses.A_REVERSE if (row - 2) == idx else curses.A_NORMAL
                    stdscr.addnstr(row, 0, text, max(1, width - 1), style)
                hint = 'Pfeiltasten waehlen, Leertaste markiert, Enter bestaetigt.'
                stdscr.addnstr(min(height - 1, len(options) + 3), 0, hint, max(1, width - 1), curses.A_DIM)
                stdscr.refresh()

                key = stdscr.getch()
                if key in (curses.KEY_UP, ord('k'), ord('K')):
                    idx = (idx - 1) % len(options)
                elif key in (curses.KEY_DOWN, ord('j'), ord('J')):
                    idx = (idx + 1) % len(options)
                elif key == ord(' '):
                    current = options[idx][0]
                    if current in selected:
                        selected.remove(current)
                    else:
                        selected.add(current)
                elif key in (curses.KEY_ENTER, 10, 13):
                    return [key for key, _ in options if key in selected]

        return curses.wrapper(_menu)
    except Exception:
        pass

    idx = 0
    hint = 'Pfeiltasten waehlen, Leertaste markiert, Enter bestaetigt.'
    lines = 2 + len(options)
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    first = True

    def render() -> None:
        nonlocal first
        if not first:
            sys.stdout.write(f'\x1b[{lines}A')
        for line_no in range(lines):
            sys.stdout.write('\x1b[2K')
            if line_no == 0:
                sys.stdout.write(prompt + '\n')
            elif line_no <= len(options):
                key, label = options[line_no - 1]
                marker = '[x]' if key in selected else '[ ]'
                prefix = '> ' if (line_no - 1) == idx else '  '
                sys.stdout.write(f'{prefix}{marker} {label}\n')
            else:
                sys.stdout.write(hint + '\n')
        sys.stdout.flush()
        first = False

    try:
        tty.setraw(fd)
        sys.stdout.write('\x1b[?25l')
        while True:
            render()
            ch = sys.stdin.read(1)
            if ch in ('\n', '\r'):
                sys.stdout.write('\x1b[?25h')
                sys.stdout.write('\n')
                sys.stdout.flush()
                return [key for key, _ in options if key in selected]
            if ch == '\x03':
                raise KeyboardInterrupt
            if ch in (' ',):
                current = options[idx][0]
                if current in selected:
                    selected.remove(current)
                else:
                    selected.add(current)
                continue
            if ch in ('k', 'K'):
                idx = (idx - 1) % len(options)
                continue
            if ch in ('j', 'J'):
                idx = (idx + 1) % len(options)
                continue
            if ch == '\x1b':
                nxt = sys.stdin.read(1)
                if nxt != '[':
                    continue
                arrow = sys.stdin.read(1)
                if arrow == 'A':
                    idx = (idx - 1) % len(options)
                elif arrow == 'B':
                    idx = (idx + 1) % len(options)
    finally:
        sys.stdout.write('\x1b[?25h')
        sys.stdout.flush()
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def run_with_loader(cmd: list[str], title: str) -> int:
    print(r"""
   ____          _
  / ___|___   __| | ___ _ __
 | |   / _ \ / _` |/ _ \ '__|
 | |__| (_) | (_| |  __/ |
  \____\___/ \__,_|\___|_|
""")
    print(title)

    env = os.environ.copy()
    env['DEBIAN_FRONTEND'] = 'noninteractive'
    env['APT_LISTCHANGES_FRONTEND'] = 'none'
    env['UCF_FORCE_CONFFNEW'] = '1'

    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, env=env)
    done = False

    def spin():
        frames = ["[=     ]", "[==    ]", "[===   ]", "[ ==== ]", "[  === ]", "[   == ]", "[    = ]"]
        i = 0
        while not done:
            print(f"\r{frames[i % len(frames)]} Bitte warten...", end='', flush=True)
            i += 1
            time.sleep(0.15)

    t = threading.Thread(target=spin, daemon=True)
    t.start()
    rc = proc.wait()
    done = True
    t.join(timeout=0.3)
    print("\r[  OK  ] Fertig.            " if rc == 0 else f"\r[ FAIL ] rc={rc}            ")
    return rc


def run_shell(cmd: str, timeout: int = 60) -> tuple[int, str]:
    try:
        p = subprocess.run(['bash', '-lc', cmd], capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + '\n' + p.stderr).strip()
    except subprocess.TimeoutExpired as e:
        stdout = e.stdout.decode(errors='ignore') if isinstance(e.stdout, bytes) else (e.stdout or '')
        stderr = e.stderr.decode(errors='ignore') if isinstance(e.stderr, bytes) else (e.stderr or '')
        out = (stdout + '\n' + stderr).strip()
        return 124, (out + '\n[TIMEOUT]').strip()


def ensure_system_basics(auto_install: bool = True) -> dict:
    def _has_basic(name: str) -> bool:
        if name == 'bash-completion':
            return Path('/usr/share/bash-completion').exists() or Path('/etc/bash_completion').exists()
        return shutil.which(name) is not None

    needed = ['git', 'curl', 'node', 'npm', 'whiptail', 'bash-completion']
    missing = [b for b in needed if not _has_basic(b)]
    result = {'missing': missing[:], 'installed': []}
    if not missing or not auto_install:
        return result
    if os.geteuid() != 0:
        print(f"WARN missing basics: {missing} (no root)")
        return result

    run_with_loader(['apt-get', '-qq', 'update'], 'Paketindex wird aktualisiert')
    pkg_map = {
        'git': ['git'],
        'curl': ['curl', 'ca-certificates'],
        'node': ['nodejs', 'npm'],
        'npm': ['npm'],
        'whiptail': ['whiptail'],
        'bash-completion': ['bash-completion'],
    }
    ordered = []
    seen = set()
    for m in missing:
        for pkg in pkg_map.get(m, [m]):
            if pkg not in seen:
                seen.add(pkg)
                ordered.append(pkg)

    run_with_loader(['apt-get', '-o', 'Dpkg::Use-Pty=0', 'install', '-y', '-qq', *ordered], 'Basis-Pakete werden installiert')

    result['installed'] = [b for b in needed if _has_basic(b) and b in missing]
    result['missing'] = [b for b in needed if not _has_basic(b)]
    return result


def ensure_cli(agent: str, cmd: str, auto_install: bool) -> tuple[bool, str]:
    if shutil.which(cmd):
        return True, 'already-installed'
    if not auto_install:
        return False, 'missing'
    installers = {
        'claude': ['npm', 'install', '-g', '@anthropic-ai/claude-code'],
        'codex': ['npm', 'install', '-g', '@openai/codex'],
    }
    inst = installers.get(agent)
    if not inst:
        return False, 'no-installer'
    rc = run_with_loader(inst, f'Installing {agent} CLI (silent)')
    return (rc == 0 and shutil.which(cmd) is not None), ('installed' if rc == 0 else 'install-failed')


def interactive_login(agent: str, login_cmd: str) -> tuple[bool, str]:
    print(f"\n--- {agent} login ---")
    cmd = login_cmd
    if agent == 'claude' and login_cmd.strip() in ('claude', 'claude login', 'claude auth login'):
        cmd = 'claude'
        print("Claude: bitte in der UI '/login' ausführen, danach Ctrl+D zurück.")
    print(f"Command: {cmd}")
    if not ask_yes_no(f"{agent}: Login jetzt starten?", True):
        return False, 'user-skipped'
    rc = subprocess.call(['bash', '-lc', cmd])
    ok = ask_yes_no(f"{agent}: Login erfolgreich abgeschlossen?", rc == 0)
    return ok, f'rc={rc}'


def default_probe(agent: str, cmd: str, model: str = '') -> str:
    if agent == 'claude':
        model_flag = f" --model {model}" if model else ''
        return f"{cmd}{model_flag} -p 'Reply exactly: OK'"
    if agent == 'codex':
        return f"tmp=$(mktemp -d); cd $tmp; git init -q; timeout 25 {cmd} exec 'Reply exactly: OK'"
    return 'echo OK'


def auth_probe(cmd: str, timeout: int = 45) -> tuple[bool, str]:
    rc, out = run_shell(cmd, timeout=timeout)
    low = out.lower()
    bad = any(x in low for x in ['unauthorized', 'not logged', 'authentication', 'expired'])
    timeout_hit = rc == 124 or '[timeout]' in low
    return (rc == 0 and not bad and len(out.strip()) > 0 and not timeout_hit), out[-1500:]


def _upsert_managed_block(path: Path, block_name: str, content: str) -> None:
    start = f"# >>> coder managed {block_name} >>>"
    end = f"# <<< coder managed {block_name} <<<"
    body = f"{start}\n{content.rstrip()}\n{end}\n"
    existing = path.read_text(encoding='utf-8', errors='ignore') if path.exists() else ''
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end) + r"\n?", flags=re.S)
    updated = pattern.sub('', existing).rstrip()
    if updated:
        updated += '\n\n'
    updated += body
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(updated, encoding='utf-8')


def _toml_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def ensure_codex_provider_profile(profile: str, provider: str, base_url: str, env_key: str, model: str) -> Path:
    content = (
        f"[model_providers.{provider}]\n"
        f"name = {_toml_str('z.ai')}\n"
        f"base_url = {_toml_str(base_url)}\n"
        f"env_key = {_toml_str(env_key)}\n"
        f"wire_api = {_toml_str('responses')}\n\n"
        f"[profiles.{profile}]\n"
        f"model_provider = {_toml_str(provider)}\n"
        f"model = {_toml_str(model)}\n"
    )
    _upsert_managed_block(CODEX_CFG, f'codex-provider-{provider}', content)
    return CODEX_CFG


def _persist_secret_lines(prefixes: list[str], new_lines: list[str]) -> None:
    SECRETS_FILE.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if SECRETS_FILE.exists():
        lines = [
            l for l in SECRETS_FILE.read_text(encoding='utf-8', errors='ignore').splitlines()
            if l and not any(l.startswith(prefix) for prefix in prefixes)
        ]
    lines += new_lines
    SECRETS_FILE.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    os.chmod(SECRETS_FILE, 0o600)


def _persist_minimax_provider(base: str, key: str) -> None:
    _persist_secret_lines(['MINIMAX_'], [f'MINIMAX_BASE_URL={base}', f'MINIMAX_API_KEY={key}'])


def _persist_zai_provider(base: str, key: str, model: str) -> None:
    _persist_secret_lines(['ZAI_'], [f'ZAI_API_KEY={key}'])
    ensure_codex_provider_profile(ZAI_PROFILE, 'zai', base, 'ZAI_API_KEY', model)


def _persist_openai_provider(env_key: str, key: str) -> None:
    _persist_secret_lines([f'{env_key}='], [f'{env_key}={key}'])


def _apply_pending_provider_actions(agents: dict) -> None:
    for data in agents.values():
        pending = data.pop('_pendingProvider', None)
        if not pending:
            continue
        kind = pending.get('kind')
        if kind == 'minimax':
            _persist_minimax_provider(pending.get('base', ''), pending.get('key', ''))
        elif kind == 'zai':
            _persist_zai_provider(pending.get('base', ''), pending.get('key', ''), pending.get('model', agent_default_model('zai')))
        elif kind == 'openai-provider':
            _persist_openai_provider(str(pending.get('envKey', 'OPENAI_API_KEY')), pending.get('key', ''))


def configure_claude_or_codex(name: str, cmd: str, login_cmd: str, probe_cmd: str, auto_install_cli: bool) -> dict:
    st = {
        'cmd': cmd,
        'available': False,
        'oauthReady': False,
        'loginCmd': login_cmd,
        'authProbeCmd': probe_cmd,
        'authProbeLast': ''
    }
    ok, status = ensure_cli(name, cmd, auto_install_cli)
    st['available'] = ok
    if not ok:
        st['authProbeLast'] = f'cli:{status}'
        return st

    while True:
        login_ok, meta = interactive_login(name, login_cmd)
        probe_ok, probe_out = auth_probe(probe_cmd, timeout=45 if name == 'codex' else 60)
        st['authProbeLast'] = f"{meta}\n\n{probe_out}"
        if login_ok and probe_ok:
            st['oauthReady'] = True
            return st
        if login_ok and name == 'codex' and ('[TIMEOUT]' in probe_out or 'mcp startup' in probe_out.lower()):
            st['oauthReady'] = True
            st['authProbeLast'] = f"{meta}\n\nprobe soft-accepted after codex timeout/hang:\n{probe_out}"
            return st
        print(f"{name}: fehlgeschlagen (login={login_ok}, probe={probe_ok})")
        if ask_yes_no(f"{name}: erneut versuchen?", True):
            continue
        if ask_yes_no("doctor --fix ausführen?", True):
            subprocess.call(['python3', '-m', 'coder.orchestrator', 'doctor', '--fix'])
            continue
        return st


def configure_minimax_provider(persist: bool = True) -> dict:
    secrets = SECRETS_FILE
    base = ask('MiniMax base URL', provider_base_url('minimax'))
    model = choose_with_arrows(
        'MiniMax Modell auswaehlen',
        agent_models('minimax'),
        cfg_model('minimax', agent_default_model('minimax')),
    )
    key = ''
    while not key.strip():
        key = ask_secret('MiniMax API Key')
        if key.strip():
            break
        if not ask_yes_no('MiniMax API Key ist leer. Erneut eingeben?', True):
            break

    _maybe_probe_minimax(model, base, key)

    ok = bool(key.strip())
    result = {
        'mode': 'claude_provider',
        'cmd': 'claude',
        'model': model,
        'available': True,
        'oauthReady': ok,
        'providerConfigured': ok,
        'providerBaseUrl': base,
        'providerKeySource': str(secrets),
        'providerEnvKey': 'MINIMAX_API_KEY',
        'authProbeLast': 'configured' if ok else 'missing minimax api key',
    }
    if persist:
        _persist_minimax_provider(base, key)
    else:
        result['_pendingProvider'] = {'kind': 'minimax', 'base': base, 'key': key}
    return result


def configure_zai_provider(codex_cmd: str, auto_install_cli: bool, persist: bool = True) -> dict:
    secrets = SECRETS_FILE
    ok, status = ensure_cli('codex', codex_cmd, auto_install_cli)
    st = {
        'mode': 'codex_provider',
        'cmd': codex_cmd,
        'yoloFlags': '-a never -s danger-full-access',
        'profile': ZAI_PROFILE,
        'model': agent_default_model('zai'),
        'available': ok,
        'oauthReady': False,
        'providerConfigured': False,
        'providerBaseUrl': '',
        'providerKeySource': str(Path.home() / '.coder' / 'secrets.env'),
        'providerEnvKey': 'ZAI_API_KEY',
        'authProbeLast': '',
    }
    if not ok:
        st['authProbeLast'] = f'cli:{status}'
        return st

    base = ask('z.ai base URL', provider_base_url('zai'))
    model = choose_with_arrows(
        'z.ai Modell auswaehlen',
        agent_models('zai'),
        cfg_model('zai', agent_default_model('zai')),
    )
    key = ''
    while not key.strip():
        key = ask_secret('z.ai API Key')
        if key.strip():
            break
        if not ask_yes_no('z.ai API Key ist leer. Erneut eingeben?', True):
            break

    model = _maybe_probe_zai(model, base, key)

    cfg_path = CODEX_CFG
    if persist:
        _persist_zai_provider(base, key, model)
        cfg_path = CODEX_CFG
    st.update({
        'model': model,
        'oauthReady': bool(key.strip()),
        'providerConfigured': bool(key.strip()),
        'providerBaseUrl': base,
        'providerKeySource': str(secrets),
        'authProbeLast': f'configured via {cfg_path}' if key.strip() else 'missing z.ai api key',
    })
    if not persist:
        st['_pendingProvider'] = {'kind': 'zai', 'base': base, 'key': key, 'model': model}
    return st


def configure_openai_provider(agent_name: str, persist: bool = True) -> dict:
    entry = AGENT_CATALOG[agent_name]
    cfg = load_cfg()
    existing = cfg.get('agents', {}).get(agent_name, {})
    base = ''
    while not base.strip():
        base = ask(f'{agent_name} base URL', existing.get('providerBaseUrl', provider_base_url(agent_name)))
        if base.strip():
            break
        if not ask_yes_no(f'{agent_name} Base URL ist leer. Erneut eingeben?', True):
            break
    selectable = [item for item in agent_models(agent_name) if item]
    if selectable:
        model = choose_with_arrows(
            f'{agent_name} Modell auswaehlen',
            selectable,
            cfg_model(agent_name, agent_default_model(agent_name)),
        )
    else:
        model = ''
        while not model.strip():
            model = ask(f'{agent_name} model', cfg_model(agent_name, agent_default_model(agent_name)))
            if model.strip():
                break
            if not ask_yes_no(f'{agent_name} Modell ist leer. Erneut eingeben?', True):
                break
    key = ''
    while not key.strip():
        key = ask_secret(f'{agent_name} API Key')
        if key.strip():
            break
        if not ask_yes_no(f'{agent_name} API Key ist leer. Erneut eingeben?', True):
            break

    model = _maybe_probe_openai_provider(agent_name, model, base, key)
    result = {
        'mode': 'openai_provider',
        'cmd': entry.default_cmd,
        'model': model,
        'available': shutil.which(entry.default_cmd) is not None if entry.default_cmd else True,
        'oauthReady': bool(key.strip()),
        'providerConfigured': bool(key.strip()),
        'providerBaseUrl': base,
        'providerKeySource': str(SECRETS_FILE),
        'providerEnvKey': entry.provider_env_key,
        'authProbeLast': 'configured' if key.strip() else f'missing {entry.provider_env_key}',
    }
    if persist:
        _persist_openai_provider(entry.provider_env_key, key)
    else:
        result['_pendingProvider'] = {'kind': 'openai-provider', 'envKey': entry.provider_env_key, 'key': key}
    return result


def write_boss_role_brief(workspace: Path, boss: str, coder: str, verifier: str) -> Path:
    p = workspace / '.coder' / 'BOSS_ROLE.md'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"# Boss Role\n\nBoss={boss}\nCoder={coder}\nVerifier={verifier}\n\n"
        "Du bist der Boss/Orchestrator von Code-Coder.\n"
        "Du arbeitest vollautonom und koordinierst den gesamten Ablauf.\n"
        "Diese Umgebung ist eine isolierte LXC/VM-Umgebung; Root-Zugriff ist hier beabsichtigt.\n"
        "Plane konkret, dispatch klar, bewerte strikt und halte dich an das geforderte Ausgabeformat.\n"
        "MiniMax is configured as additional Claude provider (not standalone CLI).\n"
        "Maintain append-only Projekt-Plan.md.\n",
        encoding='utf-8'
    )
    return p


def cfg_model(agent: str, fallback: str) -> str:
    cfg = load_cfg()
    return cfg.get('agents', {}).get(agent, {}).get('model', fallback)


def default_claude_flags() -> str:
    return ''


def default_claude_permission_mode() -> str:
    return 'acceptEdits'


def default_claude_allowed_tools() -> str:
    return 'Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS'


def default_claude_setting_sources() -> str:
    return 'user'


def _choice_default(options: list[str], preferred: str, fallback: str | None = None) -> str:
    if preferred in options:
        return preferred
    if fallback and fallback in options:
        return fallback
    return options[0]


def _remove_managed_block(path: Path, block_name: str) -> None:
    if not path.exists():
        return
    start = f"# >>> coder managed {block_name} >>>"
    end = f"# <<< coder managed {block_name} <<<"
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end) + r"\n?", flags=re.S)
    updated = pattern.sub('', path.read_text(encoding='utf-8', errors='ignore')).rstrip()
    if updated:
        updated += '\n'
    path.write_text(updated, encoding='utf-8')


def _write_managed_block(path: Path, block_name: str, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding='utf-8', errors='ignore') if path.exists() else ''
    _remove_managed_block(path, block_name)
    start = f"# >>> coder managed {block_name} >>>"
    end = f"# <<< coder managed {block_name} <<<"
    block = f"{start}\n{content.rstrip()}\n{end}\n"
    current = path.read_text(encoding='utf-8', errors='ignore') if path.exists() else existing
    current = current.rstrip()
    if current:
        current += '\n\n'
    current += block
    path.write_text(current, encoding='utf-8')


def _filter_secrets(prefixes: list[str]) -> None:
    if not SECRETS_FILE.exists():
        return
    kept = []
    for line in SECRETS_FILE.read_text(encoding='utf-8', errors='ignore').splitlines():
        if line and not any(line.startswith(prefix) for prefix in prefixes):
            kept.append(line)
    text = '\n'.join(kept).strip()
    if text:
        SECRETS_FILE.write_text(text + '\n', encoding='utf-8')
        os.chmod(SECRETS_FILE, 0o600)
    else:
        SECRETS_FILE.unlink(missing_ok=True)


def _secret_label_for_agent(agent_name: str) -> str:
    if agent_name == 'minimax':
        return 'MINIMAX_*'
    entry = AGENT_CATALOG.get(agent_name)
    if entry and entry.provider_env_key:
        return entry.provider_env_key
    return f'{agent_name.upper()}_*'


def _secret_prefixes_for_agent(agent_name: str) -> list[str]:
    if agent_name == 'minimax':
        return ['MINIMAX_']
    entry = AGENT_CATALOG.get(agent_name)
    if entry and entry.provider_env_key:
        return [f'{entry.provider_env_key}=']
    return [f'{agent_name.upper()}_']


def _set_agent_metadata(agents: dict, claude_cmd: str, codex_cmd: str, enable_zai: bool) -> None:
    if 'claude' in agents:
        agents['claude']['loginHint'] = login_hint('claude', claude_cmd)
        agents['claude']['authMethod'] = {'kind': 'oauth_or_device_code'}
    if 'codex' in agents:
        agents['codex']['loginHint'] = login_hint('codex', codex_cmd)
        agents['codex']['authMethod'] = {'kind': 'oauth_or_device_code'}
    if 'minimax' in agents:
        agents['minimax']['authMethod'] = {'kind': 'claude_provider_baseurl'}
    for agent_name in ['zai', *EXPERIMENTAL_PROVIDER_NAMES]:
        if agent_name in agents:
            agents[agent_name]['authMethod'] = {'kind': 'openai_compatible_provider'}


def _role_choices(agents: dict) -> tuple[list[str], list[str], list[str]]:
    names = _ordered_agent_names(set(agents.keys()))
    boss_choices = agents_for_role(names, 'boss')
    coder_choices = agents_for_role(names, 'coder')
    verifier_choices = agents_for_role(names, 'verifier')
    return boss_choices, coder_choices, verifier_choices


def _validate_roles(roles: dict, agents: dict) -> str | None:
    boss_choices, coder_choices, verifier_choices = _role_choices(agents)
    boss = roles.get('boss', '')
    coder = roles.get('coder', '')
    verifier = roles.get('verifier', '')

    if boss not in boss_choices:
        return f"Boss muss einer aus {boss_choices} sein."
    if coder not in coder_choices:
        return f"Coder muss einer aus {coder_choices} sein."
    if verifier not in verifier_choices:
        return f"Verifier muss einer aus {verifier_choices} sein."
    if boss == coder == verifier:
        return 'Boss, Coder und Verifier dürfen nicht alle identisch sein.'
    return None


def _fallback_choices(agents: dict, coder: str) -> list[str]:
    coder_choices = _role_choices(agents)[1]
    return ['-'] + [name for name in coder_choices if name and name != coder]


def _support_profile_rows(roles: dict, fallback: str) -> list[tuple[str, str]]:
    profile = support_profile_for_roles(roles, fallback if fallback != '-' else '')
    return [
        ('Support Path', str(profile.get('label') or '-')),
        ('Support Status', str(profile.get('status') or '-')),
        ('Support Notes', '; '.join(profile.get('notes') or []) or '-'),
    ]


def _choose_roles(agents: dict, current_roles: dict) -> dict:
    boss_choices, coder_choices, verifier_choices = _role_choices(agents)
    if not boss_choices:
        raise SystemExit('Mindestens claude oder codex muss für die Boss-Rolle aktiv sein.')
    if not coder_choices:
        raise SystemExit('Mindestens codex, claude oder zai muss für die Coder-Rolle aktiv sein.')
    if not verifier_choices:
        raise SystemExit('Mindestens minimax oder claude muss für die Verifier-Rolle aktiv sein.')

    defaults = {
        'boss': _choice_default(boss_choices, current_roles.get('boss', ''), 'claude' if 'claude' in boss_choices else boss_choices[0]),
        'coder': _choice_default(coder_choices, current_roles.get('coder', ''), 'codex' if 'codex' in coder_choices else coder_choices[0]),
        'verifier': _choice_default(verifier_choices, current_roles.get('verifier', ''), 'minimax' if 'minimax' in verifier_choices else verifier_choices[0]),
    }

    while True:
        roles = {
            'boss': choose('Boss/Planner', boss_choices, defaults['boss']),
            'coder': choose('Coder', coder_choices, defaults['coder']),
            'verifier': choose('Verifier', verifier_choices, defaults['verifier']),
        }
        err = _validate_roles(roles, agents)
        if not err:
            return roles
        print(f'Ungültige Rollenwahl: {err}')
        defaults = roles


def _test_minimax_model(base_url: str, api_key: str, model: str, cmd: str = 'claude') -> tuple[bool, str]:
    env = os.environ.copy()
    env['ANTHROPIC_BASE_URL'] = base_url
    env['ANTHROPIC_API_KEY'] = api_key
    env['ANTHROPIC_MODEL'] = model
    env['ANTHROPIC_DEFAULT_OPUS_MODEL'] = model
    env['ANTHROPIC_DEFAULT_SONNET_MODEL'] = model
    env['ANTHROPIC_DEFAULT_HAIKU_MODEL'] = model
    try:
        p = subprocess.run(
            [cmd, '--model', model, '-p', 'Reply exactly: OK'],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        out = (p.stdout + '\n' + p.stderr).strip()
        ok = p.returncode == 0 and 'OK' in out
        return ok, out[-1200:]
    except Exception as e:
        return False, str(e)


def _extract_completion_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
                continue
            if not isinstance(item, dict):
                continue
            for key in ('text', 'content', 'value'):
                text = item.get(key)
                if isinstance(text, str) and text.strip():
                    parts.append(text.strip())
                    break
        return ''.join(parts).strip()
    return ''


def _test_openai_provider_model(base_url: str, api_key: str, model: str) -> tuple[bool, int | None, str]:
    url = base_url.rstrip('/') + '/chat/completions'
    payload = {
        'model': model,
        'messages': [{'role': 'user', 'content': 'Reply exactly: OK. Return only the final answer.'}],
        'max_tokens': 64,
    }
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json',
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read().decode('utf-8', errors='ignore')
            parsed = json.loads(raw)
            choices = parsed.get('choices') or []
            content = ''
            reasoning = ''
            finish_reason = ''
            if choices:
                choice = choices[0]
                message = choice.get('message') or {}
                content = _extract_completion_text(message.get('content'))
                reasoning = _extract_completion_text(message.get('reasoning_content'))
                finish_reason = str(choice.get('finish_reason') or '').strip()

            # z.ai reasoning models may return HTTP 200 plus reasoning_content first,
            # with empty message.content when the completion is cut short. For the setup
            # probe we treat any valid 200 response with a choice payload as success,
            # because the goal is model reachability/auth verification, not formatting.
            ok = bool(content) or (resp.status == 200 and bool(choices))
            detail = raw[:1200]
            if ok and not content and (reasoning or finish_reason == 'length'):
                detail = (
                    'reachability confirmed via reasoning-only response'
                    f' (finish_reason={finish_reason or "-"})\n{raw[:1200]}'
                )
            return ok, resp.status, detail
    except urllib.error.HTTPError as e:
        body = e.read().decode('utf-8', errors='ignore')
        return False, e.code, body[:1200]
    except Exception as e:
        return False, None, str(e)


def _test_zai_model(base_url: str, api_key: str, model: str) -> tuple[bool, int | None, str]:
    return _test_openai_provider_model(base_url, api_key, model)


def _maybe_probe_minimax(model: str, base_url: str, api_key: str, cmd: str = 'claude') -> None:
    if not api_key.strip():
        return
    if not ask_yes_no(f'MiniMax Modell {model} jetzt testen?', True):
        return
    ok, detail = _test_minimax_model(base_url, api_key, model, cmd=cmd)
    if ok:
        print(f'MiniMax Modelltest erfolgreich: {model}')
    else:
        print(f'MiniMax Modelltest fehlgeschlagen: {model}\n{detail}')


def _maybe_probe_zai(model: str, base_url: str, api_key: str) -> str:
    if not api_key.strip():
        return model
    if not ask_yes_no(f'z.ai Modell {model} jetzt testen?', True):
        return model

    ok, status, detail = _test_zai_model(base_url, api_key, model)
    if ok:
        print(f'z.ai Modelltest erfolgreich: {model}')
        return model

    print(f'z.ai Modelltest fehlgeschlagen: model={model} status={status or "-"}\n{detail}')
    if model == 'glm-5' and status in (404, 429):
        print('Hinweis: glm-5 ist hier oft nicht freigeschaltet oder providerseitig nicht erreichbar.')
        if ask_yes_no('Automatisch auf glm-4.7 wechseln und erneut testen?', True):
            retry = 'glm-4.7'
            ok2, status2, detail2 = _test_zai_model(base_url, api_key, retry)
            if ok2:
                print(f'z.ai Fallback-Modell erfolgreich: {retry}')
                return retry
            print(f'z.ai Fallback-Modell fehlgeschlagen: model={retry} status={status2 or "-"}\n{detail2}')
    return model


def _maybe_probe_openai_provider(label: str, model: str, base_url: str, api_key: str) -> str:
    if not api_key.strip():
        return model
    if not ask_yes_no(f'{label} Modell {model or "-"} jetzt testen?', True):
        return model
    ok, status, detail = _test_openai_provider_model(base_url, api_key, model)
    if ok:
        print(f'{label} Modelltest erfolgreich: {model}')
        return model
    print(f'{label} Modelltest fehlgeschlagen: model={model or "-"} status={status or "-"}\n{detail}')
    return model


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _completion_targets() -> list[Path]:
    targets: list[Path] = []
    if os.geteuid() == 0:
        targets.extend([
            Path('/usr/share/bash-completion/completions/coder'),
            Path('/etc/bash_completion.d/coder'),
        ])
    else:
        targets.append(Path.home() / '.local' / 'share' / 'bash-completion' / 'completions' / 'coder')
    deduped: list[Path] = []
    for target in targets:
        if target not in deduped:
            deduped.append(target)
    return deduped


def _completion_hook_path() -> Path:
    return BASHRC_FILE


def _completion_hook_content() -> str:
    return """# Load bash-completion and the coder completion script for interactive shells.
case $- in
  *i*) ;;
  *) return ;;
esac
if [ -f /usr/share/bash-completion/bash_completion ]; then
  . /usr/share/bash-completion/bash_completion
elif [ -f /etc/bash_completion ]; then
  . /etc/bash_completion
fi
if [ -f /usr/share/bash-completion/completions/coder ]; then
  . /usr/share/bash-completion/completions/coder
elif [ -f /etc/bash_completion.d/coder ]; then
  . /etc/bash_completion.d/coder
elif command -v coder >/dev/null 2>&1; then
  eval "$(coder completion bash 2>/dev/null)"
fi"""


def _install_bash_completion() -> list[Path]:
    try:
        from .orchestrator import bash_completion_script
        content = bash_completion_script()
    except Exception:
        return []

    written: list[Path] = []
    for target in _completion_targets():
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding='utf-8')
            written.append(target)
        except Exception:
            continue
    try:
        _write_managed_block(_completion_hook_path(), 'coder-bash-completion', _completion_hook_content())
    except Exception:
        pass
    return written


def _remove_bash_completion() -> None:
    for target in _completion_targets():
        target.unlink(missing_ok=True)
    _remove_managed_block(_completion_hook_path(), 'coder-bash-completion')


def _installed_npm_packages() -> list[str]:
    pkgs = []
    if shutil.which('npm') is None:
        return pkgs
    if shutil.which('claude'):
        pkgs.append('@anthropic-ai/claude-code')
    if shutil.which('codex'):
        pkgs.append('@openai/codex')
    return pkgs


def _remove_agent_from_cfg(cfg: dict, agent_name: str) -> dict:
    agents = dict(cfg.get('agents', {}))
    agents.pop(agent_name, None)
    roles = dict(cfg.get('roles', {}))
    boss_choices, coder_choices, verifier_choices = _role_choices(agents)
    choices_map = {
        'boss': boss_choices,
        'coder': coder_choices,
        'verifier': verifier_choices,
    }
    defaults = {'boss': 'claude', 'coder': 'codex', 'verifier': 'minimax'}
    for role_name, current in list(roles.items()):
        if current == agent_name:
            available = choices_map.get(role_name, [])
            preferred = defaults.get(role_name, '')
            roles[role_name] = preferred if preferred in available else (available[0] if available else '')
    valid_fallbacks = [name for name in coder_choices if name and name != roles.get('coder')]
    current_fallback = str(cfg.get('fallbacks', {}).get('coder') or '')
    cfg['fallbacks'] = {'coder': current_fallback} if current_fallback in valid_fallbacks else {}
    cfg['agents'] = agents
    cfg['roles'] = roles
    return cfg


def _has_existing_setup(cfg: dict) -> bool:
    return bool(cfg.get('agents')) or (Path.home() / '.coder' / 'config.json').exists()


def _ordered_agent_names(names: set[str]) -> list[str]:
    return ordered_provider_names(names)


def _agent_summary(name: str, data: dict) -> str:
    model = data.get('model', DEFAULT_CLAUDE_MODEL if name == 'claude' else '')
    cmd = data.get('cmd', '-')
    extras = []
    if model:
        extras.append(f'model={model}')
    if name == 'claude' and data.get('permissionMode'):
        extras.append(f"permission={data.get('permissionMode')}")
    if extras:
        return f"cmd={cmd}, {', '.join(extras)}"
    return f'cmd={cmd}'


def _preview_config_changes(
    before: dict,
    after: dict,
    touched_sections: set[str] | None = None,
    secret_updates: list[str] | None = None,
    secret_removals: list[str] | None = None,
) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    touched = touched_sections or set()

    before_workspace = str(before.get('workspace', '-'))
    after_workspace = str(after.get('workspace', '-'))
    if before_workspace != after_workspace or 'workspace' in touched:
        rows.append(('Workspace', f'{before_workspace} -> {after_workspace}'))

    before_agents = before.get('agents', {})
    after_agents = after.get('agents', {})
    all_agents = set(before_agents) | set(after_agents)
    for name in _ordered_agent_names(all_agents):
        old = before_agents.get(name)
        new = after_agents.get(name)
        if old and not new:
            rows.append((f'Agent {name}', 'entfernen'))
            continue
        if new and not old:
            rows.append((f'Agent {name}', f'einrichten ({_agent_summary(name, new)})'))
            continue
        if old != new and new:
            rows.append((f'Agent {name}', f'aktualisieren ({_agent_summary(name, new)})'))

    before_roles = before.get('roles', {})
    after_roles = after.get('roles', {})
    for role_name in ['boss', 'coder', 'verifier']:
        old = before_roles.get(role_name, '-')
        new = after_roles.get(role_name, '-')
        if old != new or 'roles' in touched:
            rows.append((f'Rolle {role_name}', f'{old} -> {new}'))

    before_fallback = before.get('fallbacks', {}).get('coder', '-')
    after_fallback = after.get('fallbacks', {}).get('coder', '-')
    if before_fallback != after_fallback or 'roles' in touched:
        rows.append(('Coder Fallback', f'{before_fallback} -> {after_fallback}'))
        profile = support_profile_for_roles(after.get('roles', {}), after_fallback if after_fallback != '-' else '')
        rows.append(('Support Path', f"{profile.get('label') or '-'} ({profile.get('status') or '-'})"))

    before_parallel = normalize_parallel_config({'parallel': before.get('parallel', {})}).get('parallel', {})
    after_parallel = normalize_parallel_config({'parallel': after.get('parallel', {})}).get('parallel', {})
    if before_parallel != after_parallel or 'parallel' in touched:
        before_workers = ','.join(str(x.get('agent') or '') for x in (before_parallel.get('workers') or []) if str(x.get('agent') or '').strip())
        after_workers = ','.join(str(x.get('agent') or '') for x in (after_parallel.get('workers') or []) if str(x.get('agent') or '').strip())
        rows.append(('Parallel', f"{before_parallel.get('enabled', False)} -> {after_parallel.get('enabled', False)}"))
        rows.append(('Parallel Workers', f"{before_workers or '-'} -> {after_workers or '-'}"))
        rows.append(('Max Parallel', f"{before_parallel.get('maxWorkers', 1)} -> {after_parallel.get('maxWorkers', 1)}"))
        rows.append(('Verifier Backlog', f"{before_parallel.get('verifierBacklogThreshold', 2)} -> {after_parallel.get('verifierBacklogThreshold', 2)}"))

    for label in secret_updates or []:
        rows.append((f'Secret {label}', 'neu setzen/aktualisieren'))
    for label in secret_removals or []:
        rows.append((f'Secret {label}', 'entfernen'))

    return rows or [('Änderungen', 'keine')]


def _confirm_preview(title: str, rows: list[tuple[str, str]], destructive: bool = False) -> bool:
    print_kv(title, rows)
    prompt = 'Änderungen jetzt anwenden?' if not destructive else 'Diese Änderungen jetzt ausführen?'
    return ask_yes_no(prompt, True)


def _protected_paths() -> list[Path]:
    paths = [Path('/').resolve()]
    for candidate in [Path.home(), _repo_root()]:
        try:
            paths.append(candidate.resolve())
        except Exception:
            continue
    return paths


def _path_is_protected(path: Path | None) -> bool:
    if path is None:
        return True
    try:
        resolved = path.expanduser().resolve()
    except Exception:
        return True
    for protected in _protected_paths():
        if resolved == protected:
            return True
    return False


def _validate_workspace_path(path: Path) -> str | None:
    if _path_is_protected(path):
        return f'Workspace-Pfad ist geschützt: {path}'
    return None


def _prompt_workspace_path(default: str) -> Path:
    while True:
        candidate = Path(ask('Workspace path', default)).expanduser()
        err = _validate_workspace_path(candidate)
        if not err:
            return candidate
        print(err)


def _guarded_delete_path(path: Path | None, label: str, repo_root: Path, extra_protected: list[Path] | None = None) -> bool:
    if path is None:
        return False
    try:
        resolved = path.expanduser().resolve()
    except Exception:
        print(f'{label} nicht löschbar: ungültiger Pfad {path}')
        return False
    protected = set(_protected_paths() + [repo_root.resolve()])
    for extra in extra_protected or []:
        try:
            protected.add(extra.expanduser().resolve())
        except Exception:
            continue
    if resolved in protected:
        print(f'{label} wird nicht gelöscht: geschützter Pfad {resolved}')
        return False
    # Block deletion of ancestor directories of protected paths (e.g. repo root parent)
    for p in protected:
        try:
            p.relative_to(resolved)
            print(f'{label} wird nicht gelöscht: Elternpfad eines geschützten Verzeichnisses {resolved}')
            return False
        except ValueError:
            pass
    if not resolved.exists():
        return False
    shutil.rmtree(resolved, ignore_errors=True)
    return True


def _save_config_after_preview(
    before_cfg: dict,
    next_cfg: dict,
    agents: dict,
    roles: dict,
    workspace: Path,
    preview_title: str,
    preview_sections: set[str],
    secret_updates: list[str],
    secret_removals: list[str],
    summary_title: str,
    summary_items: list[tuple[str, str]],
) -> bool:
    preview_rows = _preview_config_changes(before_cfg, next_cfg, preview_sections, secret_updates, secret_removals)
    if not _confirm_preview(preview_title, preview_rows):
        print('Abgebrochen.')
        return False

    for agent_name in ['minimax', 'zai', *EXPERIMENTAL_PROVIDER_NAMES]:
        if agent_name not in agents:
            _filter_secrets(_secret_prefixes_for_agent(agent_name))
            if agent_name == 'zai':
                _remove_managed_block(CODEX_CFG, 'codex-provider-zai')
    _apply_pending_provider_actions(agents)
    save_cfg(next_cfg)
    completion_paths = _install_bash_completion()

    brief = write_boss_role_brief(workspace, roles['boss'], roles['coder'], roles['verifier'])
    print('\nSaved: ~/.coder/config.json')
    print('Boss brief:', brief)
    if completion_paths:
        print('Bash completion:', ', '.join(str(path) for path in completion_paths))
        print('Hinweis: neue Shell starten oder `eval "$(coder completion bash)"` ausführen.')
    print_agent_table(agents)
    print_kv(summary_title, summary_items)
    return True


def _run_strict_agent_recovery(
    agents: dict,
    strict_agents: list[str],
    required_agents: list[str],
    codex_cmd: str,
    auto_agents: bool,
) -> None:
    while strict_agents and not all(agents[n].get('oauthReady') for n in strict_agents):
        print('\n⚠️ Setup partial:')
        for n in strict_agents:
            if not agents[n].get('oauthReady'):
                print(f" - {n}: {agents[n].get('authProbeLast', 'unknown')}")
        if 'minimax' in strict_agents and not agents['minimax'].get('oauthReady'):
            print("\n→ MiniMax Key ist im Strict Mode Pflicht. Bitte eingeben:")
            agents['minimax'].update(configure_minimax_provider())
            continue
        if 'zai' in required_agents and 'zai' in strict_agents and not agents['zai'].get('oauthReady'):
            print("\n→ z.ai ist als Fallback aktiviert und im Strict Mode Pflicht. Bitte eingeben:")
            agents['zai'] = configure_zai_provider(codex_cmd, auto_agents)
            continue
        missing_provider = next(
            (
                name for name in strict_agents
                if name in EXPERIMENTAL_PROVIDER_NAMES and not agents[name].get('oauthReady')
            ),
            '',
        )
        if missing_provider:
            print(f"\n→ {missing_provider} ist für die aktive Rollen-/Fallback-Konfiguration im Strict Mode Pflicht. Bitte eingeben:")
            agents[missing_provider] = configure_openai_provider(missing_provider)
            continue
        if ask_yes_no('Erneut versuchen?', True):
            continue
        break


def run_init_wizard() -> None:
    cfg = load_cfg()
    print_header('coder init --wizard', 'guided project initialization')
    default_project = cfg.get('lastProjectFile', 'Projekt.md')
    project_file = ask('Pfad zur Projektdatei', default_project)
    no_agents = ask_yes_no('Init ohne Agenten ausführen?', False)
    live = ask_yes_no('Boss Live-Session nach init öffnen?', False)

    # Parallel mode configuration
    agents = cfg.get('agents', {})
    roles = cfg.get('roles', {})
    if agents and roles and ask_yes_no('Parallel-Coder Einstellungen jetzt konfigurieren?', False):
        parallel_cfg = _prompt_parallel_settings(cfg.get('parallel', {}), agents, roles)
        parallel_cfg = normalize_parallel_config({'parallel': parallel_cfg}).get('parallel', {})
        cfg_update = dict(cfg)
        cfg_update['parallel'] = parallel_cfg
        save_cfg(cfg_update)
        print(f"Parallel-Modus: {'aktiviert' if parallel_cfg.get('enabled') else 'deaktiviert'} "
              f"(max {parallel_cfg.get('maxWorkers', 1)} Worker)")

    from .orchestrator import init_project
    init_project(project_file, no_agents=no_agents, live=live)


def run_update_wizard() -> None:
    cfg = load_cfg()
    print_header('coder update --wizard', 'update workspace, coder and agents')
    target = choose(
        'Was soll aktualisiert werden?',
        ['workspace', 'coder', 'agents', 'all'],
        'all',
    )

    if target in ('coder', 'all'):
        root = _repo_root()
        print(f'Update coder repo in {root}')
        subprocess.run(['git', 'fetch', 'origin'], cwd=str(root), check=False)
        subprocess.run(['git', 'merge', '--ff-only', 'origin/main'], cwd=str(root), check=False)
        completion_paths = _install_bash_completion()
        if completion_paths:
            print('Bash completion aktualisiert:', ', '.join(str(path) for path in completion_paths))

    if target in ('agents', 'all'):
        pkgs = _installed_npm_packages()
        if pkgs:
            print(f'Aktualisiere Agent-CLIs: {", ".join(pkgs)}')
            run_with_loader(['npm', 'install', '-g', *pkgs], 'Agent-CLIs werden aktualisiert')

    if target in ('workspace', 'all'):
        default_project = cfg.get('lastProjectFile', 'Projekt.md')
        project_file = ask('Projektdatei für Workspace-Refresh', default_project)
        no_agents = ask_yes_no('Workspace-Refresh ohne Agenten ausführen?', False)
        live = ask_yes_no('Boss Live-Session danach öffnen?', False)
        from .orchestrator import init_project
        init_project(project_file, no_agents=no_agents, live=live)


def run_uninstall_wizard() -> None:
    cfg = load_cfg()
    print_header('coder uninstall --wizard', 'remove agents, config, secrets, workspace or coder installation')
    scope = choose('Was soll entfernt werden?', ['agent', 'cleanup', 'coder'], 'agent')

    if scope == 'agent':
        names = list(cfg.get('agents', {}).keys())
        if not names:
            print('Keine konfigurierten Agenten gefunden.')
            return
        agent_name = choose('Welchen Agent entfernen/anpassen?', names, names[0])
        options = [('config', 'Agent aus coder Config entfernen')]
        defaults = ['config']
        if agent_name in ('minimax', 'zai'):
            options.append(('secrets', 'Provider-Secrets des Agents entfernen'))
        if agent_name == 'zai':
            options.append(('profile', 'z.ai Codex-Profil entfernen'))
        if agent_name in ('claude', 'codex'):
            options.append(('cli', 'Agent CLI global deinstallieren'))
        selected = choose_many_with_arrows(
            f'Welche Komponenten von {agent_name} sollen entfernt werden?',
            options,
            defaults,
        )
        if not selected:
            print('Keine Komponenten ausgewählt. Abgebrochen.')
            return

        preview = [('Agent', agent_name)]
        if 'config' in selected:
            preview.append(('Config', 'Agent-Eintrag entfernen'))
        if 'secrets' in selected:
            preview.append(('Secrets', 'Provider-Secrets entfernen'))
        if 'profile' in selected:
            preview.append(('Codex-Profil', 'z.ai Profil entfernen'))
        if 'cli' in selected:
            preview.append(('CLI', 'global deinstallieren'))
        if not _confirm_preview('Uninstall Preview', preview, destructive=True):
            print('Abgebrochen.')
            return

        if 'config' in selected:
            cfg = _remove_agent_from_cfg(cfg, agent_name)
            save_cfg(cfg)
        if 'secrets' in selected:
            _filter_secrets(_secret_prefixes_for_agent(agent_name))
        if 'profile' in selected and agent_name == 'zai':
            _remove_managed_block(CODEX_CFG, 'codex-provider-zai')
        if 'cli' in selected and shutil.which('npm'):
            pkg = '@anthropic-ai/claude-code' if agent_name == 'claude' else '@openai/codex'
            run_with_loader(['npm', 'uninstall', '-g', pkg], f'{agent_name} CLI wird entfernt')
        print(f'Agent bearbeitet: {agent_name}')
        return

    workspace = Path(cfg.get('workspace', '')).expanduser()
    last_root = Path(cfg.get('lastProjectRoot', '')).expanduser() if cfg.get('lastProjectRoot') else None
    repo_root = _repo_root().resolve()

    options = [
        ('config', '~/.coder/config.json entfernen'),
        ('secrets', '~/.coder/secrets.env entfernen'),
        ('state', '~/.coder state/logs entfernen'),
        ('completion', 'coder Bash-Completion entfernen'),
        ('workspace', f'Workspace löschen ({workspace})' if workspace else 'Workspace löschen'),
        ('last_project', f'Letztes Projekt löschen ({last_root})' if last_root else 'Letztes Projekt löschen'),
        ('profiles', 'z.ai Codex-Profil entfernen'),
        ('cli', 'Claude/Codex CLIs global deinstallieren'),
    ]
    defaults = ['config', 'secrets', 'state', 'completion', 'profiles']
    if scope == 'coder':
        defaults = [key for key, _ in options]
    selected = choose_many_with_arrows(
        'Welche Komponenten sollen entfernt werden?',
        options,
        defaults,
    )
    if not selected:
        print('Keine Komponenten ausgewählt. Abgebrochen.')
        return

    preview = []
    for key, label in options:
        if key in selected:
            preview.append(('Entfernen', label))
    if not _confirm_preview('Uninstall Preview', preview, destructive=True):
        print('Abgebrochen.')
        return

    confirm = ask('Zur Bestätigung REMOVE eingeben', '')
    if confirm != 'REMOVE':
        print('Abgebrochen.')
        return

    try:
        from .orchestrator import boss_stop
        boss_stop()
    except Exception:
        pass

    coder_home = Path.home() / '.coder'
    if 'config' in selected:
        (coder_home / 'config.json').unlink(missing_ok=True)
    if 'secrets' in selected:
        (coder_home / 'secrets.env').unlink(missing_ok=True)
    if 'state' in selected:
        for name in ['state.json', 'runs.log']:
            (coder_home / name).unlink(missing_ok=True)
    if 'completion' in selected:
        _remove_bash_completion()
    if 'profiles' in selected:
        _remove_managed_block(CODEX_CFG, 'codex-provider-zai')
    if 'cli' in selected and shutil.which('npm'):
        pkgs = ['@anthropic-ai/claude-code', '@openai/codex']
        run_with_loader(['npm', 'uninstall', '-g', *pkgs], 'Agent-CLIs werden entfernt')
    if 'workspace' in selected:
        _guarded_delete_path(workspace, 'Workspace', repo_root)
    if 'last_project' in selected and last_root and last_root.exists():
        ws_resolved = workspace.resolve() if workspace.exists() else None
        extra = [workspace] if workspace else []
        if ws_resolved and last_root.resolve() == ws_resolved:
            print(f'Letztes Projekt wird nicht gelöscht: identisch mit Workspace {ws_resolved}')
        else:
            _guarded_delete_path(last_root, 'Letztes Projekt', repo_root, extra_protected=extra)

    print('Uninstall abgeschlossen.')


def run_config_wizard(strict: bool = True) -> None:
    cfg = load_cfg()
    print_header('coder config --wizard', 'manage agents, models, logins and API keys')
    if not cfg:
        print('Keine bestehende Konfiguration gefunden - starte setup wizard.')
        run_wizard(strict=strict)
        return

    before_cfg = json.loads(json.dumps(cfg))
    workspace = _prompt_workspace_path(cfg.get('workspace', os.getcwd()))
    auto_agents = ask_yes_no('Fehlende Agent-CLIs automatisch installieren?', True)

    agents: dict = {}
    secret_updates: list[str] = []
    secret_removals: list[str] = []
    claude_enabled = ask_yes_no('Claude Agent aktiv halten/einrichten?', 'claude' in cfg.get('agents', {}))
    codex_enabled = ask_yes_no('Codex Agent aktiv halten/einrichten?', 'codex' in cfg.get('agents', {}))
    minimax_enabled = ask_yes_no('MiniMax Agent aktiv halten/einrichten?', 'minimax' in cfg.get('agents', {}))
    zai_enabled = ask_yes_no('z.ai Agent aktiv halten/einrichten?', 'zai' in cfg.get('agents', {}))
    experimental_enabled = {
        name: ask_yes_no(f'{name} Agent aktiv halten/einrichten?', name in cfg.get('agents', {}))
        for name in EXPERIMENTAL_PROVIDER_NAMES
    }

    claude_cmd = cfg.get('agents', {}).get('claude', {}).get('cmd', agent_default_cmd('claude'))
    codex_cmd = cfg.get('agents', {}).get('codex', {}).get('cmd', agent_default_cmd('codex'))

    if claude_enabled:
        claude_cmd = ask('Claude command', claude_cmd)
        claude_model = ask('Claude model', cfg_model('claude', DEFAULT_CLAUDE_MODEL))
        claude_yolo = ask('Claude automation flags', cfg.get('agents', {}).get('claude', {}).get('yoloFlags', default_claude_flags()))
        claude_permission_mode = choose(
            'Claude permission mode',
            CLAUDE_PERMISSION_MODES,
            cfg.get('agents', {}).get('claude', {}).get('permissionMode', default_claude_permission_mode()),
        )
        claude_allowed_tools = ask('Claude allowed tools', cfg.get('agents', {}).get('claude', {}).get('allowedTools', default_claude_allowed_tools()))
        claude_setting_sources = ask('Claude setting sources', cfg.get('agents', {}).get('claude', {}).get('settingSources', default_claude_setting_sources()))
        claude_login = ask('Claude login command', cfg.get('agents', {}).get('claude', {}).get('loginCmd', agent_default_cmd('claude')))
        claude_probe = ask('Claude probe command', cfg.get('agents', {}).get('claude', {}).get('authProbeCmd', default_probe('claude', claude_cmd, claude_model)))
        agents['claude'] = {
            'cmd': claude_cmd,
            'model': claude_model,
            'yoloFlags': claude_yolo,
            'permissionMode': claude_permission_mode,
            'allowedTools': claude_allowed_tools,
            'settingSources': claude_setting_sources,
        }
        agents['claude'].update(configure_claude_or_codex('claude', claude_cmd, claude_login, claude_probe, auto_agents))

    if codex_enabled:
        codex_cmd = ask('Codex command', codex_cmd)
        codex_model = ask('Codex model (leer = CLI default)', cfg.get('agents', {}).get('codex', {}).get('model', ''))
        codex_yolo = ask('Codex YOLO flags', cfg.get('agents', {}).get('codex', {}).get('yoloFlags', '-a never -s danger-full-access'))
        codex_login = ask('Codex login command', cfg.get('agents', {}).get('codex', {}).get('loginCmd', f"{agent_default_cmd('codex')} login --device-auth"))
        codex_probe = ask('Codex probe command', cfg.get('agents', {}).get('codex', {}).get('authProbeCmd', default_probe('codex', codex_cmd)))
        agents['codex'] = {'cmd': codex_cmd, 'model': codex_model, 'yoloFlags': codex_yolo}
        agents['codex'].update(configure_claude_or_codex('codex', codex_cmd, codex_login, codex_probe, auto_agents))

    if minimax_enabled:
        agents['minimax'] = {'yoloFlags': ''}
        print('\n--- MiniMax setup ---')
        agents['minimax'].update(configure_minimax_provider(persist=False))
        secret_updates.append(_secret_label_for_agent('minimax'))
    else:
        secret_removals.append(_secret_label_for_agent('minimax'))

    if zai_enabled:
        print('\n--- z.ai setup ---')
        agents['zai'] = configure_zai_provider(codex_cmd, auto_agents, persist=False)
        secret_updates.append(_secret_label_for_agent('zai'))
    else:
        secret_removals.append(_secret_label_for_agent('zai'))

    for agent_name in EXPERIMENTAL_PROVIDER_NAMES:
        if experimental_enabled[agent_name]:
            print(f'\n--- {agent_name} setup ---')
            agents[agent_name] = configure_openai_provider(agent_name, persist=False)
            secret_updates.append(_secret_label_for_agent(agent_name))
        else:
            secret_removals.append(_secret_label_for_agent(agent_name))

    roles = _choose_roles(agents, cfg.get('roles', {}))
    coder = roles['coder']
    fallback_choices = _fallback_choices(agents, coder)
    fallback_default = cfg.get('fallbacks', {}).get('coder', '-')
    fallback = choose('Coder Fallback', fallback_choices, _choice_default(fallback_choices, fallback_default, '-'))
    fallbacks = {'coder': fallback} if fallback != '-' else {}
    parallel_cfg = _prompt_parallel_settings(cfg.get('parallel', {}), agents, roles)

    _set_agent_metadata(agents, claude_cmd, codex_cmd, 'zai' in agents)
    next_cfg = json.loads(json.dumps(cfg))
    next_cfg.update({
        'workspace': str(workspace),
        'agents': agents,
        'roles': roles,
        'fallbacks': fallbacks,
        'parallel': parallel_cfg,
    })
    if not _save_config_after_preview(
        before_cfg,
        next_cfg,
        agents,
        roles,
        workspace,
        'Config Preview',
        {'workspace', 'roles', 'parallel', 'claude', 'codex', 'minimax', 'zai', *EXPERIMENTAL_PROVIDER_NAMES},
        secret_updates,
        secret_removals,
        'Config Summary',
        [('Workspace', str(workspace)), ('Boss', roles['boss']), ('Coder', roles['coder']), ('Verifier', roles['verifier']), ('Coder Fallback', fallbacks.get('coder', '-')), ('Parallel', str(parallel_cfg.get('enabled'))), ('Parallel Workers', _parallel_workers_to_spec(parallel_cfg, agents, roles) or '-'), ('Max Parallel', str(parallel_cfg.get('maxWorkers') or 1)), ('Verifier Backlog', str(parallel_cfg.get('verifierBacklogThreshold') or 2)), *_support_profile_rows(roles, fallbacks.get('coder', '-'))],
    ):
        return

    required = [n for n in _ordered_agent_names({roles['boss'], roles['coder'], roles['verifier'], fallbacks.get('coder', '')}) if n]
    if strict and any(not agents[n].get('oauthReady') for n in required):
        raise SystemExit('STRICT MODE: mindestens ein aktiver Agent ist nicht bereit.')


def run_wizard(strict: bool = True) -> None:
    cfg = load_cfg()
    print_header('coder setup --wizard', 'full onboarding with recovery + provider mode')
    before_cfg = json.loads(json.dumps(cfg))

    edit_mode = False
    selected_sections: set[str] = set()
    if _has_existing_setup(cfg):
        print('Bestehende coder-Einrichtung erkannt.')
        if ask_yes_no('Einstellungen selektiv bearbeiten?', True):
            picked = choose_many_with_arrows(
                'Welche Bereiche sollen bearbeitet werden?',
                [
                    ('basics', 'Basis-Tools pruefen/installieren'),
                    ('workspace', 'Workspace-Pfad'),
                    ('claude', 'Claude Agent'),
                    ('codex', 'Codex Agent'),
                    ('minimax', 'MiniMax Agent'),
                    ('zai', 'z.ai Agent'),
                    ('openrouter', 'OpenRouter Agent'),
                    ('kimi', 'Kimi Agent'),
                    ('grok', 'Grok Agent'),
                    ('gemini', 'Gemini Agent'),
                    ('roles', 'Rollen und Coder-Fallback'),
                    ('parallel', 'Parallel-Coder Pool'),
                ],
                [],
            )
            if not picked:
                print('Keine Bereiche ausgewaehlt. Bestehende Konfiguration bleibt unveraendert.')
                return
            selected_sections = set(picked)
            edit_mode = True
        else:
            print('Bestehende Konfiguration bleibt unveraendert.')
            return

    # Detect root and warn/adjust defaults
    is_root = os.geteuid() == 0
    if is_root:
        print("⚠️ Running as root - Claude wird mit root-kompatibler Vollautomation konfiguriert")

    run_basics = (not edit_mode) or ('basics' in selected_sections)
    run_workspace = (not edit_mode) or ('workspace' in selected_sections)
    run_role_editor = (not edit_mode) or ('roles' in selected_sections)
    run_parallel_editor = (not edit_mode) or ('parallel' in selected_sections)
    selected_agent_sections = {
        name
        for name in ['claude', 'codex', 'minimax', 'zai', *EXPERIMENTAL_PROVIDER_NAMES]
        if (not edit_mode) or (name in selected_sections)
    }
    auto_basics = True
    if run_basics:
        auto_basics = ask_yes_no('Fehlende Basis-Tools automatisch installieren?', True)
        dep = ensure_system_basics(auto_basics)
        print('Basics OK' if not dep['missing'] else f"WARN missing basics: {dep['missing']}")

    workspace = Path(cfg.get('workspace', os.getcwd())).expanduser()
    if run_workspace:
        workspace = _prompt_workspace_path(str(workspace))

    auto_agents = True
    if selected_agent_sections:
        auto_agents = ask_yes_no('Fehlende Agent-CLIs automatisch installieren?', True)

    default_claude_yolo = default_claude_flags()
    claude_cmd = cfg.get('agents', {}).get('claude', {}).get('cmd', agent_default_cmd('claude'))
    codex_cmd = cfg.get('agents', {}).get('codex', {}).get('cmd', agent_default_cmd('codex'))
    agents = json.loads(json.dumps(cfg.get('agents', {}))) if cfg.get('agents') else {}
    secret_updates: list[str] = []
    secret_removals: list[str] = []

    if not edit_mode:
        agents = {}

    if 'claude' in selected_agent_sections:
        claude_enabled = True if not edit_mode else ask_yes_no('Claude Agent aktiv halten/einrichten?', 'claude' in agents)
        if claude_enabled:
            claude_cmd = ask('Claude command', claude_cmd)
            claude_model = ask('Claude model', cfg.get('agents', {}).get('claude', {}).get('model', DEFAULT_CLAUDE_MODEL))
            claude_yolo = ask('Claude automation flags', cfg.get('agents', {}).get('claude', {}).get('yoloFlags', default_claude_yolo))
            claude_permission_mode = choose(
                'Claude permission mode',
                CLAUDE_PERMISSION_MODES,
                cfg.get('agents', {}).get('claude', {}).get('permissionMode', default_claude_permission_mode()),
            )
            claude_allowed_tools = ask('Claude allowed tools', cfg.get('agents', {}).get('claude', {}).get('allowedTools', default_claude_allowed_tools()))
            claude_setting_sources = ask('Claude setting sources', cfg.get('agents', {}).get('claude', {}).get('settingSources', default_claude_setting_sources()))
            claude_login = ask('Claude login command', cfg.get('agents', {}).get('claude', {}).get('loginCmd', agent_default_cmd('claude')))
            claude_probe = ask('Claude probe command', cfg.get('agents', {}).get('claude', {}).get('authProbeCmd', default_probe('claude', claude_cmd, claude_model)))
            agents['claude'] = {
                'cmd': claude_cmd,
                'model': claude_model,
                'yoloFlags': claude_yolo,
                'permissionMode': claude_permission_mode,
                'allowedTools': claude_allowed_tools,
                'settingSources': claude_setting_sources,
            }
            agents['claude'].update(configure_claude_or_codex('claude', claude_cmd, claude_login, claude_probe, auto_agents))
        else:
            agents.pop('claude', None)

    if 'codex' in selected_agent_sections:
        codex_enabled = True if not edit_mode else ask_yes_no('Codex Agent aktiv halten/einrichten?', 'codex' in agents)
        if codex_enabled:
            codex_cmd = ask('Codex command', codex_cmd)
            codex_model = ask('Codex model (leer = CLI default)', cfg.get('agents', {}).get('codex', {}).get('model', ''))
            codex_yolo = ask('Codex YOLO flags', cfg.get('agents', {}).get('codex', {}).get('yoloFlags', '-a never -s danger-full-access'))
            codex_login = ask('Codex login command', cfg.get('agents', {}).get('codex', {}).get('loginCmd', f"{agent_default_cmd('codex')} login --device-auth"))
            codex_probe = ask('Codex probe command', cfg.get('agents', {}).get('codex', {}).get('authProbeCmd', default_probe('codex', codex_cmd)))
            agents['codex'] = {'cmd': codex_cmd, 'model': codex_model, 'yoloFlags': codex_yolo}
            agents['codex'].update(configure_claude_or_codex('codex', codex_cmd, codex_login, codex_probe, auto_agents))
        else:
            agents.pop('codex', None)

    if 'minimax' in selected_agent_sections:
        minimax_enabled = True if not edit_mode else ask_yes_no('MiniMax Agent aktiv halten/einrichten?', 'minimax' in agents)
        if minimax_enabled:
            agents['minimax'] = {'yoloFlags': ''}
            print('\n--- MiniMax setup ---')
            agents['minimax'].update(configure_minimax_provider(persist=False))
            secret_updates.append(_secret_label_for_agent('minimax'))
        else:
            agents.pop('minimax', None)
            secret_removals.append(_secret_label_for_agent('minimax'))

    if 'zai' in selected_agent_sections:
        print('\n--- z.ai setup ---')
        prompt = 'z.ai als Fallback-Coder einrichten?' if not edit_mode else 'z.ai Agent aktiv halten/einrichten?'
        zai_enabled = ask_yes_no(prompt, bool(cfg.get('fallbacks', {}).get('coder') == 'zai' or 'zai' in cfg.get('agents', {})))
        if zai_enabled:
            agents['zai'] = configure_zai_provider(codex_cmd, auto_agents, persist=False)
            secret_updates.append(_secret_label_for_agent('zai'))
        else:
            agents.pop('zai', None)
            secret_removals.append(_secret_label_for_agent('zai'))

    for agent_name in EXPERIMENTAL_PROVIDER_NAMES:
        if agent_name not in selected_agent_sections:
            continue
        enabled = ask_yes_no(
            f'{agent_name} Agent aktiv halten/einrichten?',
            agent_name in agents if edit_mode else False,
        )
        if enabled:
            print(f'\n--- {agent_name} setup ---')
            agents[agent_name] = configure_openai_provider(agent_name, persist=False)
            secret_updates.append(_secret_label_for_agent(agent_name))
        else:
            agents.pop(agent_name, None)
            secret_removals.append(_secret_label_for_agent(agent_name))

    if not selected_agent_sections and not agents:
        raise SystemExit('Keine Agenten konfiguriert. Bitte mindestens einen Agenten aktivieren.')

    if run_role_editor:
        print('\n--- Rollen ---')
        roles = _choose_roles(agents, cfg.get('roles', {}))
    else:
        roles = dict(cfg.get('roles', {}))
        role_error = _validate_roles(roles, agents)
        if role_error:
            print(f'Vorhandene Rollen sind nach den Agent-Aenderungen ungueltig: {role_error}')
            print('\n--- Rollen ---')
            roles = _choose_roles(agents, roles)

    _set_agent_metadata(agents, claude_cmd, codex_cmd, 'zai' in agents)

    if run_role_editor:
        fallback_choices = _fallback_choices(agents, roles['coder'])
        fallback_default = cfg.get('fallbacks', {}).get('coder', '-')
        fallback = choose('Coder Fallback', fallback_choices, _choice_default(fallback_choices, fallback_default, '-'))
        fallbacks = {'coder': fallback} if fallback != '-' else {}
    else:
        fallback = cfg.get('fallbacks', {}).get('coder', '')
        valid_fallbacks = [n for n in _role_choices(agents)[1] if n in agents and n != roles.get('coder')]
        fallbacks = {'coder': fallback} if fallback in valid_fallbacks else {}

    current_parallel = cfg.get('parallel', {})
    if run_parallel_editor:
        parallel_cfg = _prompt_parallel_settings(current_parallel, agents, roles)
    else:
        parallel_cfg = normalize_parallel_config({'parallel': current_parallel}).get('parallel', {})

    required_agents = [
        name
        for name in _ordered_agent_names({roles.get('boss', ''), roles.get('coder', ''), roles.get('verifier', ''), fallbacks.get('coder', '')})
        if name in agents
    ]
    strict_agents = required_agents if not edit_mode else [n for n in required_agents if n in selected_agent_sections or 'roles' in selected_sections]
    if strict and strict_agents and any(not agents[n].get('oauthReady') for n in strict_agents):
        _run_strict_agent_recovery(agents, strict_agents, required_agents, codex_cmd, auto_agents)
        roles = _choose_roles(agents, roles) if _validate_roles(roles, agents) else roles
        fallback_choices = _fallback_choices(agents, roles['coder'])
        current_fallback = fallbacks.get('coder', '')
        fallbacks = {'coder': current_fallback} if current_fallback and current_fallback in fallback_choices else {}
    next_cfg = json.loads(json.dumps(cfg))
    next_cfg.update({'workspace': str(workspace), 'agents': agents, 'roles': roles, 'fallbacks': fallbacks, 'parallel': parallel_cfg})
    preview_sections = set(selected_sections) if edit_mode else {'basics', 'workspace', 'claude', 'codex', 'minimax', 'zai', *EXPERIMENTAL_PROVIDER_NAMES, 'roles', 'parallel'}
    if not _save_config_after_preview(
        before_cfg,
        next_cfg,
        agents,
        roles,
        workspace,
        'Setup Preview',
        preview_sections,
        secret_updates,
        secret_removals,
        'Setup Summary',
        [('Workspace', str(workspace)), ('Strict', str(strict)), ('Boss', roles['boss']), ('Coder', roles['coder']), ('Verifier', roles['verifier']), ('Coder Fallback', fallbacks.get('coder', '-')), ('Parallel', str(parallel_cfg.get('enabled'))), ('Parallel Workers', _parallel_workers_to_spec(parallel_cfg, agents, roles) or '-'), ('Max Parallel', str(parallel_cfg.get('maxWorkers') or 1)), ('Verifier Backlog', str(parallel_cfg.get('verifierBacklogThreshold') or 2)), *_support_profile_rows(roles, fallbacks.get('coder', '-'))],
    ):
        return

    final_active_agents = [
        name
        for name in _ordered_agent_names({roles.get('boss', ''), roles.get('coder', ''), roles.get('verifier', ''), fallbacks.get('coder', '')})
        if name in agents
    ]
    all_ready = all(agents[n].get('oauthReady') for n in final_active_agents)
    if all_ready:
        print('\n✅ Setup complete.')
    else:
        print('\n⚠️ Setup partial: at least one agent not ready.')
        if strict:
            raise SystemExit('STRICT MODE: setup failed. Re-run wizard or use --no-strict.')

    print('\nNext: coder init Projekt.md')
