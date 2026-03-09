from __future__ import annotations
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from .config import load_cfg, save_cfg
from .adapters import is_available, login_hint, AgentSpec, run_agent
from .ui import print_header, print_agent_table, print_kv


def has_whiptail() -> bool:
    return shutil.which('whiptail') is not None and os.environ.get('TERM') not in (None, '', 'dumb')


def ask(prompt: str, default: str = '') -> str:
    if has_whiptail():
        cmd = ['whiptail', '--title', 'coder setup', '--inputbox', prompt, '10', '90', default, '--stdout']
        p = subprocess.run(cmd, capture_output=True, text=True)
        v = (p.stdout or '').strip()
        return v or default
    p = f"{prompt}" + (f" [{default}]" if default else '') + ': '
    v = input(p).strip()
    return v or default


def ask_secret(prompt: str) -> str:
    if has_whiptail():
        p = subprocess.run(['whiptail','--title','coder setup','--passwordbox',prompt,'10','90','--stdout'], capture_output=True, text=True)
        return (p.stdout or '').strip()
    return input(f"{prompt}: " ).strip()


def ask_yes_no(prompt: str, default: bool = True) -> bool:
    if has_whiptail():
        args = ['whiptail', '--title', 'coder setup', '--yesno', prompt, '10', '90']
        if default:
            args.insert(1, '--defaultno')  # keep explicit choice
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
            items.extend([o, '' if o != default else '(default)'])
        cmd = ['whiptail', '--title', 'coder setup', '--menu', prompt, '18', '90', '8', *items, '--stdout']
        p = subprocess.run(cmd, capture_output=True, text=True)
        v = (p.stdout or '').strip()
        return v if v in options else default
    return ask(prompt, default)


def run(cmd: list[str]) -> int:
    try:
        return subprocess.run(cmd).returncode
    except Exception:
        return 1


def run_shell(cmd: str, cwd: str | None = None) -> tuple[int, str]:
    p = subprocess.run(['bash', '-lc', cmd], cwd=cwd, capture_output=True, text=True)
    return p.returncode, (p.stdout + '\n' + p.stderr).strip()


def run_with_loader(cmd: list[str], title: str) -> int:
    banner = r"""
   ____          _            
  / ___|___   __| | ___ _ __  
 | |   / _ \ / _` |/ _ \ '__| 
 | |__| (_) | (_| |  __/ |    
  \____\___/ \__,_|\___|_|    
"""
    print(banner)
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


def ensure_system_basics(auto_install: bool = True) -> dict:
    needed = ['git', 'curl', 'node', 'npm', 'whiptail']
    missing = [b for b in needed if shutil.which(b) is None]
    result = {'missing': missing[:], 'installed': []}
    if not missing or not auto_install:
        return result
    if os.geteuid() != 0:
        print(f"WARN: Missing basics {missing}, aber kein root für Auto-Install.")
        return result

    print("Setup bereitet die Basis lautlos vor...")
    run_with_loader(['apt-get', 'update', '-qq'], 'Paketindex wird aktualisiert')
    pkg_map = {
        'git': ['git'],
        'curl': ['curl', 'ca-certificates'],
        'node': ['nodejs', 'npm'],
        'npm': ['npm'],
        'whiptail': ['whiptail'],
    }
    pkgs = []
    for m in missing:
        pkgs.extend(pkg_map.get(m, [m]))
    # dedupe
    seen = set(); ordered = []
    for p in pkgs:
        if p not in seen:
            seen.add(p); ordered.append(p)
    run_with_loader(['apt-get', '-o', 'Dpkg::Use-Pty=0', 'install', '-y', '-qq'] + ordered, 'Basis-Pakete werden installiert')

    result['installed'] = [b for b in needed if shutil.which(b) is not None and b in missing]
    result['missing'] = [b for b in needed if shutil.which(b) is None]
    return result


def ensure_agent_cli(agent: str, cmd: str, auto_install: bool = True) -> tuple[bool, str]:
    if agent == 'minimax':
        return True, 'provider-mode'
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
    if agent == 'claude' and login_cmd.strip() in ('claude login','claude auth login'):
        cmd = 'claude'
        print('Hinweis: Claude CLI nutzt i.d.R. /login innerhalb der TUI (nicht als Subcommand).')
        print("Bitte in Claude dann '/login' ausführen, danach mit Ctrl+D zurück zum Wizard.")
    print(f"Command: {cmd}")
    if not ask_yes_no(f"{agent}: Login jetzt starten?", True):
        return False, 'user-skipped-login'
    rc = subprocess.call(['bash', '-lc', cmd])
    ok = ask_yes_no(f"{agent}: OAuth/Device Anmeldung erfolgreich abgeschlossen?", rc == 0)
    return ok, f'login-rc={rc}'


def default_probe_cmd(agent: str, cmd: str) -> str:
    if agent == 'codex':
        return f"tmp=$(mktemp -d); cd $tmp; git init -q; {cmd} exec 'Reply exactly: OK'"
    if agent == 'claude':
        return f"{cmd} -p 'Reply exactly: OK'"
    return 'echo OK'


def auth_probe(probe_cmd: str) -> tuple[bool, str]:
    rc, out = run_shell(probe_cmd)
    low = out.lower()
    bad = any(x in low for x in ['unauthorized', 'not logged', 'authentication', 'expired'])
    return (rc == 0 and not bad and len(out.strip()) > 0), out[-1800:]


def write_boss_role_brief(workspace: Path, boss_agent: str, coder_agent: str, verifier_agent: str) -> Path:
    p = workspace / '.coder' / 'BOSS_ROLE.md'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"# Boss Role Brief\n\n"
        f"Boss: {boss_agent}\nCoder: {coder_agent}\nVerifier: {verifier_agent}\n\n"
        "Pflichten:\n"
        "- Projekt planen und steuern\n"
        "- Coder/Verifier orchestrieren\n"
        "- Projekt-Plan.md append-only führen\n"
        "- Statusfragen aus Logs beantworten\n",
        encoding='utf-8'
    )
    return p


def configure_claude_or_codex(name: str, cmd: str, login_cmd: str, probe_cmd: str, auto_install_cli: bool) -> dict:
    st = {'cmd': cmd, 'loginCmd': login_cmd, 'authProbeCmd': probe_cmd, 'available': False, 'oauthReady': False, 'authProbeLast': ''}
    ok, status = ensure_agent_cli(name, cmd, auto_install=auto_install_cli)
    st['available'] = ok
    if not ok:
        st['authProbeLast'] = f'cli-install:{status}'
        return st

    while True:
        login_ok, login_meta = interactive_login(name, login_cmd)
        probe_ok, probe_out = auth_probe(probe_cmd)
        st['authProbeLast'] = f"{login_meta}\n\n{probe_out}"
        if login_ok and probe_ok:
            st['oauthReady'] = True
            return st
        print(f"{name}: setup failed (login={login_ok}, probe={probe_ok})")
        if ask_yes_no(f"{name}: erneut versuchen?", True):
            continue
        if ask_yes_no("Soll doctor --fix ausgeführt werden?", True):
            subprocess.call(['python3', '-m', 'coder.orchestrator', 'doctor', '--fix'])
            continue
        break
    return st


def configure_minimax_provider(workspace: Path) -> dict:
    base_url = ask('MiniMax base URL', 'https://api.minimax.io/anthropic')
    api_key = ask('MiniMax API Key (wird lokal in ~/.coder/secrets.env gespeichert)', '')
    secrets = Path.home() / '.coder' / 'secrets.env'
    secrets.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    if secrets.exists():
        lines = secrets.read_text(encoding='utf-8', errors='ignore').splitlines()
    # remove old entries
    lines = [l for l in lines if not l.startswith('MINIMAX_API_KEY=') and not l.startswith('MINIMAX_BASE_URL=')]
    lines.append(f'MINIMAX_API_KEY={api_key}')
    lines.append(f'MINIMAX_BASE_URL={base_url}')
    secrets.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    os.chmod(secrets, 0o600)

    provider_ok = bool(api_key.strip())
    return {
        'mode': 'claude_provider',
        'cmd': 'claude',
        'available': True,
        'oauthReady': provider_ok,
        'providerConfigured': provider_ok,
        'providerBaseUrl': base_url,
        'providerKeySource': str(secrets),
        'authProbeLast': 'configured' if provider_ok else 'missing api key',
    }


def run_wizard(strict: bool = True) -> None:
    cfg = load_cfg()
    print_header('coder setup --wizard', 'full onboarding with recovery + provider mode')

    auto_install = ask_yes_no('Fehlende Basis-Tools automatisch installieren?', True)
    dep = ensure_system_basics(auto_install=auto_install)
    print('Basics OK' if not dep['missing'] else f"WARN missing basics: {dep['missing']}")

    workspace = Path(ask('Workspace path', cfg.get('workspace', os.getcwd()))).expanduser()

    claude_cmd = ask('Claude command', cfg.get('agents', {}).get('claude', {}).get('cmd', 'claude'))
    codex_cmd = ask('Codex command', cfg.get('agents', {}).get('codex', {}).get('cmd', 'codex'))

    auto_install_agents = ask_yes_no('Fehlende Agent-CLIs automatisch installieren?', True)

    claude_yolo = ask('Claude YOLO flags', cfg.get('agents', {}).get('claude', {}).get('yoloFlags', '--dangerously-skip-permissions'))
    codex_yolo = ask('Codex YOLO flags', cfg.get('agents', {}).get('codex', {}).get('yoloFlags', '--yolo'))

    boss = choose('Boss/Planner', ['claude', 'codex', 'minimax'], cfg.get('roles', {}).get('boss', 'claude'))
    coder = choose('Coder', ['claude', 'codex', 'minimax'], cfg.get('roles', {}).get('coder', 'codex'))
    verifier = choose('Verifier', ['claude', 'codex', 'minimax'], cfg.get('roles', {}).get('verifier', 'minimax'))

    claude_login = ask('Claude login command', cfg.get('agents', {}).get('claude', {}).get('loginCmd', 'claude'))
    codex_login = ask('Codex login command', cfg.get('agents', {}).get('codex', {}).get('loginCmd', 'codex login --device-auth'))

    claude_probe = ask('Claude probe command', cfg.get('agents', {}).get('claude', {}).get('authProbeCmd', default_probe_cmd('claude', claude_cmd)))
    codex_probe = ask('Codex probe command', cfg.get('agents', {}).get('codex', {}).get('authProbeCmd', default_probe_cmd('codex', codex_cmd)))

    agents = {
        'claude': {'cmd': claude_cmd, 'yoloFlags': claude_yolo},
        'codex': {'cmd': codex_cmd, 'yoloFlags': codex_yolo},
        'minimax': {'yoloFlags': ''},
    }

    agents['claude'].update(configure_claude_or_codex('claude', claude_cmd, claude_login, claude_probe, auto_install_agents))
    agents['codex'].update(configure_claude_or_codex('codex', codex_cmd, codex_login, codex_probe, auto_install_agents))
    agents['minimax'].update(configure_minimax_provider(workspace))

    # metadata
    agents['claude']['loginHint'] = login_hint('claude', claude_cmd)
    agents['codex']['loginHint'] = login_hint('codex', codex_cmd)
    agents['claude']['authMethod'] = {'kind': 'oauth_or_device_code'}
    agents['codex']['authMethod'] = {'kind': 'oauth_or_device_code'}
    agents['minimax']['authMethod'] = {'kind': 'claude_provider_baseurl'}

    cfg.update({'workspace': str(workspace), 'agents': agents, 'roles': {'boss': boss, 'coder': coder, 'verifier': verifier}})
    save_cfg(cfg)

    brief = write_boss_role_brief(workspace, boss, coder, verifier)
    print('\nSaved: ~/.coder/config.json')
    print('Boss brief:', brief)
    print_agent_table(agents)
    print_kv('Setup Summary', [('Workspace', str(workspace)), ('Strict', str(strict)), ('Boss', boss), ('Coder', coder), ('Verifier', verifier)])

    all_ready = all(agents[n].get('oauthReady') for n in ['claude', 'codex', 'minimax'])
    if all_ready:
        print('\n✅ Setup complete (Claude + Codex + MiniMax provider).')
    else:
        print('\n⚠️ Setup partial: at least one agent not ready.')
        if strict:
            raise SystemExit('STRICT MODE: setup failed. Re-run wizard or use --no-strict.')

    print('\nNext: coder init Projekt.md')
