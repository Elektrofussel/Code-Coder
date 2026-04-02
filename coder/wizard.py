from __future__ import annotations
import json
from typing import Any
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
from .parallel import migrate_static_to_dynamic_parallel, normalize_parallel_config, parse_worker_spec, resolve_worker_pool
from .adapters import DEFAULT_CLAUDE_MODEL, login_hint
from .setupflow import installer as setupflow_installer
from .setupflow import prompts as setupflow_prompts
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
EXPERIMENTAL_PROVIDER_NAMES = ['openrouter', 'grok']  # kimi + gemini nutzen jetzt OAuth CLI, kein API-Key


def _parallel_agent_choices(agents: dict) -> list[str]:
    names = _ordered_agent_names(set(agents.keys()))
    return agents_for_role(names, 'coder')


def _parallel_workers_to_spec(parallel_cfg: dict | None, agents: dict, roles: dict) -> str:
    cfg = normalize_parallel_config({'parallel': parallel_cfg or {}, 'agents': agents, 'roles': roles})
    pool = resolve_worker_pool(cfg)
    items = [str(item.get('agent') or '').strip() for item in (pool.get('workers') or []) if str(item.get('agent') or '').strip()]
    return ','.join(items)


def _prompt_parallel_settings(current_parallel: dict, agents: dict, roles: dict, fallbacks: dict | None = None) -> dict:
    current = normalize_parallel_config({'parallel': current_parallel}).get('parallel', {})
    coder_choices = set(_parallel_agent_choices(agents))
    enabled = ask_yes_no('Parallel-Coder Modus aktivieren?', bool(current.get('enabled')))
    if not enabled:
        return {
            'enabled': False,
            'bossDynamicScaling': False,
            'maxWorkersLimit': 1,
            'maxWorkers': 1,
            'workers': [],
            'allowFallbackAsWorker': False,
            'fallbackWorkerPolicy': 'disabled',
            'verifierBacklogThreshold': int(current.get('verifierBacklogThreshold') or 2),
        }

    # Intelligente Parallel-Konfiguration
    print('\n--- Intelligente Parallel-Konfiguration ---')
    dynamic = ask_yes_no(
        'Soll der Boss die Anzahl der Worker dynamisch bestimmen? (empfohlen)',
        bool(current.get('bossDynamicScaling', True)),
    )

    max_limit_default = int(current.get('maxWorkersLimit') or 6)
    max_limit = max(1, min(10, int(ask(
        'Maximale Worker-Obergrenze (Boss darf nicht mehr als X Worker starten)',
        str(max_limit_default),
    ))))

    # Fallback-Agent als Worker
    fallbacks = fallbacks or {}
    fallback_coder = str(fallbacks.get('coder') or '').strip().lower()
    allow_fallback = False
    fallback_policy = 'disabled'
    if fallback_coder and fallback_coder in agents:
        allow_fallback = ask_yes_no(
            f'Darf der Boss den Fallback-Agent ({fallback_coder}) als zusaetzlichen Worker nutzen?',
            bool(current.get('allowFallbackAsWorker', False)),
        )
        if allow_fallback:
            print('  explicit = Boss muss Fallback aktiv anfordern (sicherer)')
            print('  auto     = Fallback wird automatisch zugeteilt bei Bedarf')
            fallback_policy = choose('Fallback-Worker-Policy', ['explicit', 'auto'], 'explicit')

    # Optional: Default-Worker-Pool (fuer nicht-dynamischen Modus oder als Basis)
    workers_parsed: list[str] = []
    if not dynamic:
        default_spec = _parallel_workers_to_spec(current, agents, roles)
        if not default_spec:
            default_spec = str(roles.get('coder') or 'codex')
        while True:
            raw_spec = ask('Parallel Worker Pool (statisch)', default_spec).strip().lower()
            workers_parsed = [item for item in parse_worker_spec(raw_spec) if item in coder_choices]
            if workers_parsed:
                break
            print('Bitte mindestens einen gueltigen Coder-Agent im Worker-Pool angeben.')
        workers_parsed = workers_parsed[:max_limit]

    backlog_default = int(current.get('verifierBacklogThreshold') or 2)
    backlog = max(1, int(ask('Verifier Backlog Schwellwert', str(backlog_default))))

    result = {
        'enabled': True,
        'bossDynamicScaling': dynamic,
        'maxWorkersLimit': max_limit,
        'maxWorkers': max_limit if dynamic else max(1, len(workers_parsed)),
        'workers': [{'agent': item, 'count': 1} for item in workers_parsed] if not dynamic else [],
        'allowFallbackAsWorker': allow_fallback,
        'fallbackWorkerPolicy': fallback_policy,
        'verifierBacklogThreshold': backlog,
    }
    return result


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
    return setupflow_prompts.ask(
        prompt,
        default,
        has_whiptail=has_whiptail(),
        capture=_whiptail_capture,
    )




def _masked_input(prompt: str) -> str:
    return setupflow_prompts.masked_input(prompt)


def ask_secret(prompt: str) -> str:
    return setupflow_prompts.ask_secret(
        prompt,
        ask_fn=ask,
        masked_input_fn=_masked_input,
    )


def ask_yes_no(prompt: str, default: bool = True) -> bool:
    return setupflow_prompts.ask_yes_no(
        prompt,
        default,
        has_whiptail=has_whiptail(),
        call_fn=subprocess.call,
    )


def choose(prompt: str, options: list[str], default: str) -> str:
    return setupflow_prompts.choose(
        prompt,
        options,
        default,
        has_whiptail=has_whiptail(),
        capture=_whiptail_capture,
        ask_fn=ask,
    )


def choose_with_arrows(prompt: str, options: list[str], default: str) -> str:
    return setupflow_prompts.choose_with_arrows(
        prompt,
        options,
        default,
        ask_fn=ask,
    )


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

        def _menu(stdscr: Any) -> list[str]:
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

    def spin() -> None:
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


def _resolve_cli_path(cmd: str) -> str | None:
    return setupflow_installer.resolve_cli_path(cmd)


def _installer_script() -> Path:
    return setupflow_installer.installer_script(_repo_root())


def _run_agent_installer(title: str, *, install_claude: bool = True, install_codex: bool = False) -> int:
    return setupflow_installer.run_agent_installer(
        _installer_script(),
        title,
        run_with_loader_fn=run_with_loader,
        install_claude=install_claude,
        install_codex=install_codex,
    )


def ensure_cli(agent: str, cmd: str, auto_install: bool) -> tuple[bool, str]:
    return setupflow_installer.ensure_cli(
        agent,
        cmd,
        auto_install,
        resolve_cli_path_fn=_resolve_cli_path,
        run_agent_installer_fn=_run_agent_installer,
    )


def interactive_login(agent: str, login_cmd: str) -> tuple[bool, str]:
    return setupflow_installer.interactive_login(
        agent,
        login_cmd,
        ask_yes_no_fn=ask_yes_no,
        call_fn=subprocess.call,
    )


def default_probe(agent: str, cmd: str, model: str = '') -> str:
    return setupflow_installer.default_probe(agent, cmd, model)


def auth_probe(cmd: str, timeout: int = 45) -> tuple[bool, str]:
    return setupflow_installer.auth_probe(cmd, run_shell_fn=run_shell, timeout=timeout)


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
    for agent_name in ('kimi', 'gemini'):
        if agent_name in agents:
            agents[agent_name]['authMethod'] = {'kind': 'oauth_or_device_code'}
            agents[agent_name]['loginHint'] = login_hint(agent_name, agent_name)


def _role_choices(agents: dict) -> tuple[list[str], list[str], list[str]]:
    # Only offer agents that are installed and authenticated.
    # If the fields are absent (legacy/manual config), treat as eligible.
    ready = {n for n, a in agents.items() if a.get('available', True) and a.get('oauthReady', True)}
    names = _ordered_agent_names(ready)
    boss_choices = agents_for_role(names, 'boss', agents)
    coder_choices = agents_for_role(names, 'coder', agents)
    verifier_choices = agents_for_role(names, 'verifier', agents)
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
        raise SystemExit('Kein Agent ist aktuell fuer die Boss-Rolle freigegeben.')
    if not coder_choices:
        raise SystemExit('Kein Agent ist aktuell fuer die Coder-Rolle freigegeben.')
    if not verifier_choices:
        raise SystemExit('Kein Agent ist aktuell fuer die Verifier-Rolle freigegeben.')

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


def _extract_completion_text(value: Any) -> str:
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
        rows.append(('Dynamic Scaling', f"{before_parallel.get('bossDynamicScaling', False)} -> {after_parallel.get('bossDynamicScaling', False)}"))
        rows.append(('Max Workers Limit', f"{before_parallel.get('maxWorkersLimit', 6)} -> {after_parallel.get('maxWorkersLimit', 6)}"))
        rows.append(('Fallback as Worker', f"{before_parallel.get('allowFallbackAsWorker', False)} -> {after_parallel.get('allowFallbackAsWorker', False)}"))
        rows.append(('Fallback Policy', f"{before_parallel.get('fallbackWorkerPolicy', '-')} -> {after_parallel.get('fallbackWorkerPolicy', '-')}"))
        if before_workers or after_workers:
            rows.append(('Parallel Workers', f"{before_workers or '-'} -> {after_workers or '-'}"))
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
        parallel_cfg = _prompt_parallel_settings(cfg.get('parallel', {}), agents, roles, fallbacks=cfg.get('fallbacks', {}))
        parallel_cfg = normalize_parallel_config({'parallel': parallel_cfg}).get('parallel', {})
        cfg_update = dict(cfg)
        cfg_update['parallel'] = parallel_cfg
        save_cfg(cfg_update)
        mode_label = 'intelligent dynamisch' if parallel_cfg.get('bossDynamicScaling') else 'statisch'
        print(f"Parallel-Modus: {'aktiviert' if parallel_cfg.get('enabled') else 'deaktiviert'} "
              f"({mode_label}, Limit={parallel_cfg.get('maxWorkersLimit', 6)} Worker)")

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
        has_claude = _resolve_cli_path('claude') is not None
        has_codex = bool(_installed_npm_packages())
        if has_claude or has_codex:
            selected = []
            if has_claude:
                selected.append('Claude')
            if has_codex:
                selected.append('Codex')
            print(f'Aktualisiere Agent-CLIs ueber den zentralen Installer: {", ".join(selected)}')
            _run_agent_installer(
                'Agent-CLIs werden aktualisiert',
                install_claude=has_claude,
                install_codex=has_codex,
            )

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
        if 'cli' in selected:
            if agent_name == 'claude':
                print('Claude CLI wird ueber den Installer als globaler Wrapper + Runner-User verwaltet.')
                print('Falls noetig manuell entfernen: sudo rm -f /usr/local/bin/claude /usr/local/lib/code-coder/claude-exec /etc/sudoers.d/code-coder-claude && sudo userdel -r claude-code')
            elif shutil.which('npm'):
                run_with_loader(['npm', 'uninstall', '-g', '@openai/codex'], f'{agent_name} CLI wird entfernt')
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
    if 'cli' in selected:
        if shutil.which('npm') and shutil.which('codex'):
            run_with_loader(['npm', 'uninstall', '-g', '@openai/codex'], 'Codex CLI wird entfernt')
        if _resolve_cli_path('claude'):
            print('Claude CLI wird ueber den Installer als globaler Wrapper + Runner-User verwaltet.')
            print('Falls noetig manuell entfernen: sudo rm -f /usr/local/bin/claude /usr/local/lib/code-coder/claude-exec /etc/sudoers.d/code-coder-claude && sudo userdel -r claude-code')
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



def _format_agent_row(name: str, entry: dict, roles: dict) -> tuple[str, str, str, str]:
    """Return (name, active_roles, model, status) for display."""
    active_roles = [r for r, a in roles.items() if a == name]
    role = ', '.join(active_roles) if active_roles else '-'
    model = entry.get('model', '-') or '-'
    cmd = entry.get('cmd', '-')
    available = 'yes' if cmd and shutil.which(cmd) else 'NO'
    return name, role, model, available


def _allowed_roles_for_agent(name: str, agents: dict) -> list[str]:
    from .provider_matrix import configured_agent_roles

    return list(configured_agent_roles(name, agents))


def _print_agents_table(agents: dict, roles: dict) -> None:
    """Print a formatted table of agents and their config."""
    try:
        from rich.console import Console
        from rich.table import Table
        console = Console()
        table = Table(title="Eingerichtete Agents")
        table.add_column("Agent", style="cyan")
        table.add_column("Aktive Rollen", style="magenta")
        table.add_column("Erlaubte Rollen", style="blue")
        table.add_column("Model", style="green")
        table.add_column("CLI", style="yellow")
        table.add_column("Verfuegbar", style="red" if False else "green")

        for name in sorted(agents.keys()):
            entry = agents[name]
            active_roles = [r for r, a in roles.items() if a == name]
            role_val = ', '.join(active_roles) if active_roles else '-'
            allowed_roles = ', '.join(_allowed_roles_for_agent(name, agents)) or '-'
            model_val = entry.get('model', '-') or '-'
            cmd = entry.get('cmd', '')
            avail_val = 'yes' if (cmd and shutil.which(cmd)) else 'NO'
            style = "green" if avail_val == 'yes' else "red"
            table.add_row(name, role_val, allowed_roles, model_val, cmd or '-', f"[{style}]{avail_val}[/{style}]")

        console.print(table)
    except ImportError:
        # Fallback: plain text
        print("\nEingerichtete Agents:")
        print(f"  {'Agent':<12} {'Aktiv':<18} {'Erlaubt':<22} {'Model':<25} {'CLI':<15} {'Verfuegbar'}")
        print("  " + "-" * 105)
        for name in sorted(agents.keys()):
            entry = agents[name]
            active_roles = [r for r, a in roles.items() if a == name]
            role_val = ', '.join(active_roles) if active_roles else '-'
            allowed_roles = ', '.join(_allowed_roles_for_agent(name, agents)) or '-'
            model_val = entry.get('model', '-') or '-'
            cmd = entry.get('cmd', '-')
            avail_val = 'yes' if (cmd and shutil.which(cmd)) else 'NO'
            print(f"  {name:<12} {role_val:<18} {allowed_roles:<22} {model_val:<25} {cmd or '-':<15} {avail_val}")


def run_agents_wizard(
    wizard: bool = False,
    list_agents: bool = False,
    set_roles: list[str] | None = None,
    set_models: list[str] | None = None,
    as_json: bool = False,
) -> None:
    """Manage agents, roles and models without re-authentication.

    Args:
        wizard: Run interactive wizard.
        list_agents: Show agents table and exit.
        set_roles: Non-interactive role changes, e.g. ['coder=zai', 'verifier=claude'].
        set_models: Non-interactive model changes, e.g. ['minimax=MiniMax-M2.5'].
        as_json: Output config as JSON.
    """
    from .config import load_cfg, save_cfg
    from .provider_matrix import AGENT_CATALOG, agents_for_role

    cfg = load_cfg()
    agents = cfg.get('agents', {})
    roles = cfg.get('roles', {})
    fallbacks = cfg.get('fallbacks', {})

    # --json: dump current config and exit
    if as_json:
        import json
        output = {
            'agents': {},
            'roles': dict(roles),
            'fallbacks': dict(fallbacks),
        }
        for name, entry in agents.items():
            output['agents'][name] = {
                'cmd': entry.get('cmd', ''),
                'model': entry.get('model', ''),
                'active_roles': [r for r, a in roles.items() if a == name],
                'allowed_roles': _allowed_roles_for_agent(name, agents),
            }
        print(json.dumps(output, indent=2, ensure_ascii=False))
        return

    # --list: show table and exit
    if list_agents and not wizard:
        _print_agents_table(agents, roles)
        print()
        print("Rollen: boss, coder, verifier")
        print("Fallouts: coder_fallback =" , fallbacks.get('coder', '-'))
        return

    # Non-interactive --set-role changes
    if set_roles:
        role_map = {'boss': 'boss', 'coder': 'coder', 'verifier': 'verifier'}
        errors = []
        for spec in set_roles:
            if '=' not in spec:
                errors.append(f"  {spec}: Muss ROLE=AGENT sein (z.B. coder=zai)")
                continue
            role_key, agent_name = spec.split('=', 1)
            role_key = role_key.strip().lower()
            agent_name = agent_name.strip().lower()
            if role_key not in role_map:
                errors.append(f"  {role_key}: Ungültige Rolle (boss/coder/verifier)")
                continue
            if agent_name not in agents:
                errors.append(f"  {agent_name}: Agent nicht in config (verfügbar: {', '.join(sorted(agents.keys()))})")
                continue
            # Validate agent can do this role
            available = list(agents.keys())
            choices = agents_for_role(available, role_key, agents)
            if agent_name not in choices:
                errors.append(f"  {agent_name}: Kann nicht {role_key} sein ({', '.join(choices) or 'keine'})")
                continue
            roles[role_key] = agent_name

        if errors:
            print("Fehler bei --set-role:")
            for e in errors:
                print(e)
            raise SystemExit(1)

        cfg['roles'] = roles
        save_cfg(cfg)
        print("Rollen aktualisiert:")
        for r, a in roles.items():
            print(f"  {r} = {a}")
        _print_agents_table(agents, roles)
        return

    # Non-interactive --set-model changes
    if set_models:
        errors = []
        for spec in set_models:
            if '=' not in spec:
                errors.append(f"  {spec}: Muss AGENT=MODEL sein (z.B. minimax=MiniMax-M2.5)")
                continue
            agent_name, model = spec.split('=', 1)
            agent_name = agent_name.strip().lower()
            model = model.strip()
            if agent_name not in agents:
                errors.append(f"  {agent_name}: Agent nicht in config (verfügbar: {', '.join(sorted(agents.keys()))})")
                continue
            agents[agent_name]['model'] = model

        if errors:
            print("Fehler bei --set-model:")
            for e in errors:
                print(e)
            raise SystemExit(1)

        cfg['agents'] = agents
        save_cfg(cfg)
        print("Modelle aktualisiert:")
        for name, entry in agents.items():
            if entry.get('model'):
                print(f"  {name} = {entry['model']}")
        _print_agents_table(agents, roles)
        return

    # --wizard: interactive management
    if wizard:
        print("\n=== Agent-Verwaltung (ohne Re-Auth) ===")
        print(f"Aktuelle Konfiguration:")
        _print_agents_table(agents, roles)
        print()

        print("Erlaubte Rollen je Agent aendern:")
        for name in sorted(agents.keys()):
            current_allowed = set(_allowed_roles_for_agent(name, agents))
            print(f"  [{name}] aktuell: {', '.join(sorted(current_allowed)) or '-'}")
            updated_roles: list[str] = []
            for role_name, label in (('boss', 'Boss'), ('coder', 'Coder'), ('verifier', 'Verifier')):
                if ask_yes_no(f"{name}: {label}-Rolle erlauben?", role_name in current_allowed):
                    updated_roles.append(role_name)
            agents[name]['allowedRoles'] = updated_roles
            print(f"    -> erlaubt: {', '.join(updated_roles) or '-'}")

        # Role assignment
        print("Rollen ändern:")
        boss_choices = agents_for_role(sorted(agents.keys()), 'boss', agents)
        coder_choices = agents_for_role(sorted(agents.keys()), 'coder', agents)
        verifier_choices = agents_for_role(sorted(agents.keys()), 'verifier', agents)

        missing = [label for label, choices in (('Boss', boss_choices), ('Coder', coder_choices), ('Verifier', verifier_choices)) if not choices]
        if missing:
            raise SystemExit(f"Keine freigegebenen Agents fuer: {', '.join(missing)}")

        defaults = {
            'boss': roles.get('boss', ''),
            'coder': roles.get('coder', ''),
            'verifier': roles.get('verifier', ''),
        }
        if boss_choices:
            roles['boss'] = choose('Boss', boss_choices, defaults.get('boss', ''))
        if coder_choices:
            roles['coder'] = choose('Coder', coder_choices, defaults.get('coder', ''))
        if verifier_choices:
            roles['verifier'] = choose('Verifier', verifier_choices, defaults.get('verifier', ''))

        # Fallbacks konfigurieren (Boss, Coder, Verifier — jeweils optional)
        print("\nFallbacks konfigurieren (Optional, '-' = kein Fallback):")
        for role_key, role_label, role_agent_choices in (
            ('boss', 'Boss', boss_choices),
            ('coder', 'Coder', coder_choices),
            ('verifier', 'Verifier', verifier_choices),
        ):
            current_role_agent = roles.get(role_key, '')
            fb_choices = ['-'] + [n for n in role_agent_choices if n != current_role_agent]
            current_fb = str(fallbacks.get(role_key, ''))
            if len(fb_choices) <= 1:
                print(f"  {role_label}-Fallback: kein anderer Agent verfuegbar")
                fallbacks.pop(role_key, None)
                continue
            fb_default = current_fb if current_fb in fb_choices else '-'
            new_fb = choose(f'{role_label}-Fallback', fb_choices, fb_default)
            if new_fb and new_fb != '-':
                fallbacks[role_key] = new_fb
                print(f"    -> {role_label}-Fallback: {new_fb}")
            else:
                fallbacks.pop(role_key, None)
                print(f"    -> {role_label}: kein Fallback")

        # Model changes per agent
        print("\nModelle ändern (Enter = keine Änderung):")
        for name in sorted(agents.keys()):
            entry = agents[name]
            catalog_entry = AGENT_CATALOG.get(name)
            current_model = entry.get('model', '') or (catalog_entry.default_model if catalog_entry else '')
            if catalog_entry and catalog_entry.selectable_models:
                options = list(catalog_entry.selectable_models)
                default = current_model if current_model in options else (options[0] if options else '')
                print(f"  [{name}] Aktuelles Model: {current_model or '-'}")
                new_model = choose(f"Model für {name}", options, default)
                if new_model and new_model != current_model:
                    agents[name]['model'] = new_model
                    print(f"    -> {new_model}")
            elif entry.get('provider_base_url'):
                # Provider-based agents (minimax etc.) can have arbitrary model
                hint = f"Model für {name} [{current_model or 'aktuell'}]"
                new_model = ask(hint, current_model or '')
                if new_model.strip() and new_model.strip() != current_model:
                    agents[name]['model'] = new_model.strip()
                    print(f"    -> {new_model.strip()}")

        cfg['roles'] = roles
        cfg['fallbacks'] = fallbacks
        cfg['agents'] = agents
        save_cfg(cfg)
        print("\nKonfiguration gespeichert:")
        _print_agents_table(agents, roles)
        return

    # No flags: show help
    print("Usage: coder agents [--list] [--wizard] [--set-role ROLE=AGENT] [--set-model AGENT=MODEL] [--json]")
    print()
    print("  --list              Alle Agents mit Rollen und Modellen anzeigen")
    print("  --wizard            Interaktive Verwaltung (Rollen, Modelle)")
    print("  --set-role ROLE=AGENT   Rolle setzen, z.B. --set-role coder=zai")
    print("  --set-model AGENT=MODEL  Model setzen, z.B. --set-model minimax=MiniMax-M2.5")
    print("  --json              Ausgabe als JSON")
    print()
    _print_agents_table(agents, roles)
    print()
    print("Beispiele:")
    print("  coder agents --list")
    print("  coder agents --wizard")
    print("  coder agents --set-role coder=zai --set-role verifier=minimax")
    print("  coder agents --set-model minimax=MiniMax-M2.5")



def run_config_wizard(strict: bool = True) -> None:
    """Deprecated: Redirects to Control Center setup."""
    from .control_center.setup import run_interactive_setup_wizard
    run_interactive_setup_wizard()


def run_wizard(strict: bool = True) -> None:
    """Deprecated: Redirects to Control Center setup.
    
    .. deprecated:: 2.6.0
        Use :func:`run_interactive_setup_wizard` from :mod:`control_center.setup` instead.
    """
    import warnings
    warnings.warn(
        "run_wizard() is deprecated since v2.6.0. "
        "Use control_center.setup.run_interactive_setup_wizard() instead.",
        DeprecationWarning,
        stacklevel=2
    )
    from .control_center.setup import run_interactive_setup_wizard
    run_interactive_setup_wizard()
