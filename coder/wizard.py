from __future__ import annotations
import os
import shutil
import subprocess
from pathlib import Path
from .config import load_cfg, save_cfg
from .adapters import is_available, login_hint


def ask(prompt: str, default: str = '') -> str:
    p = f"{prompt}" + (f" [{default}]" if default else '') + ': '
    v = input(p).strip()
    return v or default


def ask_yes_no(prompt: str, default: bool = True) -> bool:
    d = 'Y/n' if default else 'y/N'
    v = input(f"{prompt} [{d}]: ").strip().lower()
    if not v:
        return default
    return v in ('y', 'yes', 'j', 'ja')


def run(cmd: list[str], check: bool = False) -> int:
    try:
        p = subprocess.run(cmd, check=check)
        return p.returncode
    except Exception:
        return 1


def run_shell(cmd: str, cwd: str | None = None) -> tuple[int, str]:
    p = subprocess.run(['bash', '-lc', cmd], cwd=cwd, capture_output=True, text=True)
    return p.returncode, (p.stdout + '\n' + p.stderr).strip()


def ensure_system_basics(auto_install: bool = True) -> dict:
    needed = ['git', 'curl', 'node', 'npm']
    missing = [b for b in needed if shutil.which(b) is None]
    result = {'missing': missing[:], 'installed': []}
    if not missing:
        return result

    if not auto_install:
        return result

    if os.geteuid() != 0:
        print(f"WARN: Missing basics {missing}, aber kein root für Auto-Install.")
        return result

    print(f"Installiere fehlende Basics: {', '.join(missing)}")
    subprocess.run(['apt-get', 'update', '-qq'], check=False)
    pkg_map = {
        'git': ['git'],
        'curl': ['curl', 'ca-certificates'],
        'node': ['nodejs', 'npm'],
        'npm': ['npm'],
    }
    pkgs = []
    for m in missing:
        pkgs.extend(pkg_map.get(m, [m]))
    seen = set(); ordered=[]
    for p in pkgs:
        if p not in seen:
            seen.add(p); ordered.append(p)
    subprocess.run(['apt-get', 'install', '-y', '-qq'] + ordered, check=False)
    result['installed'] = [b for b in needed if shutil.which(b) is not None and b in missing]
    result['missing'] = [b for b in needed if shutil.which(b) is None]
    return result


def ensure_agent_cli(agent: str, cmd: str, auto_install: bool = True) -> tuple[bool, str]:
    if shutil.which(cmd):
        return True, 'already-installed'
    if not auto_install:
        return False, 'missing'

    installers = {
        'claude': ['npm', 'install', '-g', '@anthropic-ai/claude-code'],
        'codex': ['npm', 'install', '-g', '@openai/codex'],
        'minimax': ['npm', 'install', '-g', '@minimax-ai/cli'],
    }
    inst = installers.get(agent)
    if not inst:
        return False, 'no-installer'

    print(f"Installiere {agent} CLI via: {' '.join(inst)}")
    rc = run(inst)
    if rc == 0 and shutil.which(cmd):
        return True, 'installed'
    return False, 'install-failed'


def interactive_login(agent: str, cmd: str, custom_login_cmd: str = '') -> bool:
    login_cmd = custom_login_cmd.strip() or login_hint(agent, cmd)
    print(f"\n--- {agent} Login ---")
    print(f"Starte Login flow: {login_cmd}")
    print("Hinweis: OAuth/Device-Flow im Terminal/Browser abschließen (kein API-Key).")
    if not ask_yes_no(f"{agent}: Login jetzt starten?", True):
        return False

    rc = subprocess.call(['bash', '-lc', login_cmd])
    if rc != 0:
        print(f"WARN: {agent} login command returned rc={rc}")
    ok = ask_yes_no(f"{agent}: OAuth/Device Anmeldung erfolgreich abgeschlossen?", False)
    return ok


def default_probe_cmd(agent: str, cmd: str) -> str:
    if agent == 'codex':
        return f"tmp=$(mktemp -d); cd $tmp; git init -q; {cmd} exec 'Reply exactly: OK'"
    if agent == 'claude':
        return f"{cmd} -p 'Reply exactly: OK'"
    if agent == 'minimax':
        return f"{cmd} -p 'Reply exactly: OK'"
    return f"{cmd} --help"


def auth_probe(agent: str, probe_cmd: str) -> tuple[bool, str]:
    rc, out = run_shell(probe_cmd)
    low = out.lower()
    if rc == 0 and ('ok' in low or len(out.strip()) > 0) and 'not logged' not in low and 'unauthorized' not in low and 'login' not in low:
        return True, out[:500]
    return False, out[-500:]


def write_boss_role_brief(workspace: Path, boss_agent: str, coder_agent: str, verifier_agent: str) -> Path:
    p = workspace / '.coder' / 'BOSS_ROLE.md'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"# Boss Role Brief\n\n"
        f"Du bist der Boss-Agent ({boss_agent}).\n\n"
        f"Team:\n"
        f"- Coder: {coder_agent}\n"
        f"- Verifier: {verifier_agent}\n\n"
        "Pflichten:\n"
        "1) Anforderungen verstehen und in Plan übersetzen\n"
        "2) Coder in Etappen steuern\n"
        "3) Verifier-Feedback auswerten\n"
        "4) Bei must-fix neue Aufgaben formulieren\n"
        "5) Fortschritt append-only in Projekt-Plan.md dokumentieren\n"
        "6) Bei User-Statusfragen den aktuellen Stand aus Logs erklären\n",
        encoding='utf-8'
    )
    return p


def run_wizard(strict: bool = True) -> None:
    cfg = load_cfg()
    print('\n=== coder setup --wizard ===')
    print('Mode: OpenClaw-like per-agent setup (deps -> cli -> oauth/device login -> probe).')

    auto_install = ask_yes_no('Fehlende Basis-Tools automatisch installieren (git/curl/node/npm)?', True)
    dep = ensure_system_basics(auto_install=auto_install)
    if dep['missing']:
        print(f"WARN: Fehlende Basics: {dep['missing']}")
    else:
        print('Basics OK')

    workspace = ask('Workspace path', cfg.get('workspace', os.getcwd()))

    print('\nCommands:')
    claude_cmd = ask('Claude command', cfg.get('agents', {}).get('claude', {}).get('cmd', 'claude'))
    codex_cmd = ask('Codex command', cfg.get('agents', {}).get('codex', {}).get('cmd', 'codex'))
    minimax_cmd = ask('MiniMax command', cfg.get('agents', {}).get('minimax', {}).get('cmd', 'minimax'))

    auto_install_agents = ask_yes_no('Fehlende Agent-CLIs automatisch installieren?', True)
    for a, c in [('claude', claude_cmd), ('codex', codex_cmd), ('minimax', minimax_cmd)]:
        ok, status = ensure_agent_cli(a, c, auto_install=auto_install_agents)
        print(f"agent-install {a}: {status} | available={ok}")

    print('\nYOLO Flags (für Boss Live-CLI & noninteractive Aufrufe):')
    claude_yolo = ask('Claude YOLO flags', cfg.get('agents', {}).get('claude', {}).get('yoloFlags', ''))
    codex_yolo = ask('Codex YOLO flags', cfg.get('agents', {}).get('codex', {}).get('yoloFlags', '--yolo'))
    minimax_yolo = ask('MiniMax YOLO flags', cfg.get('agents', {}).get('minimax', {}).get('yoloFlags', ''))

    print('\nRoles:')
    boss = ask('Boss/Planner (claude|codex|minimax)', cfg.get('roles', {}).get('boss', 'claude'))
    coder = ask('Coder (claude|codex|minimax)', cfg.get('roles', {}).get('coder', 'codex'))
    verifier = ask('Verifier (claude|codex|minimax)', cfg.get('roles', {}).get('verifier', 'minimax'))

    print('\nOAuth/Device Login (separat pro Agent, ohne API-Key):')
    claude_login_cmd = ask('Claude login command', cfg.get('agents', {}).get('claude', {}).get('loginCmd', login_hint('claude', claude_cmd)))
    codex_login_cmd = ask('Codex login command', cfg.get('agents', {}).get('codex', {}).get('loginCmd', login_hint('codex', codex_cmd)))
    minimax_login_cmd = ask('MiniMax login command', cfg.get('agents', {}).get('minimax', {}).get('loginCmd', login_hint('minimax', minimax_cmd)))

    claude_auth = interactive_login('claude', claude_cmd, claude_login_cmd) if is_available(claude_cmd) else False
    codex_auth = interactive_login('codex', codex_cmd, codex_login_cmd) if is_available(codex_cmd) else False
    minimax_auth = interactive_login('minimax', minimax_cmd, minimax_login_cmd) if is_available(minimax_cmd) else False

    # hard verification probes (OpenClaw-like post-auth validation)
    print('\nPost-login Auth Probes:')
    claude_probe_cmd = ask('Claude auth probe command', cfg.get('agents', {}).get('claude', {}).get('authProbeCmd', default_probe_cmd('claude', claude_cmd)))
    codex_probe_cmd = ask('Codex auth probe command', cfg.get('agents', {}).get('codex', {}).get('authProbeCmd', default_probe_cmd('codex', codex_cmd)))
    minimax_probe_cmd = ask('MiniMax auth probe command', cfg.get('agents', {}).get('minimax', {}).get('authProbeCmd', default_probe_cmd('minimax', minimax_cmd)))

    claude_probe_ok, claude_probe_out = auth_probe('claude', claude_probe_cmd) if is_available(claude_cmd) else (False, 'cmd missing')
    codex_probe_ok, codex_probe_out = auth_probe('codex', codex_probe_cmd) if is_available(codex_cmd) else (False, 'cmd missing')
    minimax_probe_ok, minimax_probe_out = auth_probe('minimax', minimax_probe_cmd) if is_available(minimax_cmd) else (False, 'cmd missing')

    print(f"probe claude: {claude_probe_ok}")
    print(f"probe codex : {codex_probe_ok}")
    print(f"probe minimax: {minimax_probe_ok}")

    agents = {
        'claude': {
            'cmd': claude_cmd, 'yoloFlags': claude_yolo,
            'available': is_available(claude_cmd), 'loginHint': login_hint('claude', claude_cmd),
            'loginCmd': claude_login_cmd, 'authMethod': {'kind': 'oauth_or_device_code'},
            'oauthReady': bool(claude_auth and claude_probe_ok),
            'authProbeCmd': claude_probe_cmd,
            'authProbeLast': claude_probe_out,
        },
        'codex': {
            'cmd': codex_cmd, 'yoloFlags': codex_yolo,
            'available': is_available(codex_cmd), 'loginHint': login_hint('codex', codex_cmd),
            'loginCmd': codex_login_cmd, 'authMethod': {'kind': 'oauth_or_device_code'},
            'oauthReady': bool(codex_auth and codex_probe_ok),
            'authProbeCmd': codex_probe_cmd,
            'authProbeLast': codex_probe_out,
        },
        'minimax': {
            'cmd': minimax_cmd, 'yoloFlags': minimax_yolo,
            'available': is_available(minimax_cmd), 'loginHint': login_hint('minimax', minimax_cmd),
            'loginCmd': minimax_login_cmd, 'authMethod': {'kind': 'oauth_or_device_code'},
            'oauthReady': bool(minimax_auth and minimax_probe_ok),
            'authProbeCmd': minimax_probe_cmd,
            'authProbeLast': minimax_probe_out,
        },
    }

    cfg.update({
        'workspace': str(Path(workspace).expanduser()),
        'agents': agents,
        'roles': {'boss': boss, 'coder': coder, 'verifier': verifier},
    })
    save_cfg(cfg)

    brief = write_boss_role_brief(Path(workspace).expanduser(), boss, coder, verifier)

    print('\nGespeichert: ~/.coder/config.json')
    print('Boss-Rollenbrief:', brief)
    print('Agent-Status:')
    for k, v in agents.items():
        print(f"- {k}: available={v['available']} oauthReady={v['oauthReady']} yolo='{v['yoloFlags']}'")

    all_ready = all(v.get('oauthReady') for v in agents.values())
    if all_ready:
        print('\n✅ Setup vollständig: alle 3 Agenten separat eingerichtet (OAuth/Device + Probe OK).')
    else:
        print('\n⚠️ Setup teilweise: mindestens ein Agent nicht OAuth-fertig (oder Probe fehlgeschlagen).')
        if strict:
            raise SystemExit('STRICT MODE: setup failed because not all agents are oauthReady. Use --no-strict to allow partial setup.')

    print('\nWeiter mit: coder init Projekt.md')
