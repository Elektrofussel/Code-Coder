from __future__ import annotations
import os
import shutil
import subprocess
from pathlib import Path
from .config import load_cfg, save_cfg
from .adapters import is_available, login_hint, AgentSpec, run_agent
from .ui import print_header, print_agent_table, print_kv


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
    seen = set(); ordered = []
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


def interactive_login(agent: str, cmd: str, custom_login_cmd: str = '') -> tuple[bool, str]:
    login_cmd = custom_login_cmd.strip() or login_hint(agent, cmd)
    print(f"\n--- {agent} Login ---")
    print(f"Starte Login flow: {login_cmd}")
    print("Hinweis: OAuth/Device-Flow im Terminal/Browser abschließen (kein API-Key).")
    if not ask_yes_no(f"{agent}: Login jetzt starten?", True):
        return False, 'user-skipped-login'
    rc = subprocess.call(['bash', '-lc', login_cmd])
    if rc != 0:
        print(f"WARN: {agent} login command returned rc={rc}")
    ok = ask_yes_no(f"{agent}: OAuth/Device Anmeldung erfolgreich abgeschlossen?", False)
    return ok, f'login-rc={rc}'


def default_probe_cmd(agent: str, cmd: str) -> str:
    if agent == 'codex':
        return f"tmp=$(mktemp -d); cd $tmp; git init -q; {cmd} exec 'Reply exactly: OK'"
    if agent == 'claude':
        return f"{cmd} -p 'Reply exactly: OK'"
    if agent == 'minimax':
        return f"{cmd} -p 'Reply exactly: OK'"
    return f"{cmd} --help"


def auth_probe(probe_cmd: str) -> tuple[bool, str]:
    rc, out = run_shell(probe_cmd)
    low = out.lower()
    looks_auth_error = any(x in low for x in ['unauthorized', 'not logged', 'login', 'authentication', 'expired'])
    ok = rc == 0 and not looks_auth_error and (len(out.strip()) > 0)
    return ok, out[-2000:]


def write_boss_role_brief(workspace: Path, boss_agent: str, coder_agent: str, verifier_agent: str) -> Path:
    p = workspace / '.coder' / 'BOSS_ROLE.md'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        f"# Boss Role Brief\n\n"
        f"Du bist der Boss-Agent ({boss_agent}).\n\n"
        f"Team:\n- Coder: {coder_agent}\n- Verifier: {verifier_agent}\n\n"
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


def handover_to_helper(helper_name: str, helper_cmd: str, workspace: Path, failed_agent: str, context_md: str) -> None:
    handover_file = workspace / '.coder' / f'SETUP_HANDOVER_{failed_agent}.md'
    handover_file.parent.mkdir(parents=True, exist_ok=True)
    handover_file.write_text(context_md, encoding='utf-8')
    print(f"Handover-Datei geschrieben: {handover_file}")

    spec = AgentSpec(name=helper_name, cmd=helper_cmd)
    prompt = (
        f"Du bist {helper_name} und sollst beim Setup von '{failed_agent}' helfen. "
        f"Lies die Datei {handover_file} und gib dem User konkrete Schritt-für-Schritt Anweisungen, "
        "um OAuth/Device Login erfolgreich abzuschließen."
    )
    try:
        out = run_agent(spec, prompt, workspace, timeout=900)
        print("\n--- Helper Agent Guidance ---\n")
        print(out[:5000])
        print("\n--- Ende Guidance ---\n")
    except Exception as e:
        print(f"Helper Agent konnte nicht ausgeführt werden: {e}")


def configure_one_agent(
    name: str,
    cmd: str,
    login_cmd: str,
    probe_cmd: str,
    auto_install_cli: bool,
    workspace: Path,
    agents_state: dict,
) -> dict:
    state = {
        'cmd': cmd,
        'loginCmd': login_cmd,
        'authProbeCmd': probe_cmd,
        'available': False,
        'oauthReady': False,
        'authProbeLast': '',
    }

    ok, status = ensure_agent_cli(name, cmd, auto_install=auto_install_cli)
    state['available'] = ok
    print(f"agent-install {name}: {status} | available={ok}")
    if not ok:
        state['authProbeLast'] = f'cli-install:{status}'
        return state

    while True:
        login_ok, login_meta = interactive_login(name, cmd, login_cmd)
        probe_ok, probe_out = auth_probe(probe_cmd)
        state['authProbeLast'] = f"{login_meta}\n\n{probe_out}"

        if login_ok and probe_ok:
            state['oauthReady'] = True
            print(f"{name}: OAuth + Probe erfolgreich.")
            return state

        print(f"{name}: Setup fehlgeschlagen (login_ok={login_ok}, probe_ok={probe_ok}).")
        if ask_yes_no(f"{name}: nochmal versuchen?", True):
            continue

        if ask_yes_no(f"{name}: coder doctor --fix jetzt ausführen?", True):
            subprocess.call(['python3', '-m', 'coder.orchestrator', 'doctor', '--fix'])
            if ask_yes_no(f"{name}: nach doctor nochmal versuchen?", True):
                continue

        healthy = [k for k, v in agents_state.items() if v.get('available') and v.get('oauthReady')]
        if healthy and ask_yes_no(f"{name}: Hilfe von bereits eingerichtetem Agent holen?", True):
            helper = ask(f"Helper Agent wählen ({'/'.join(healthy)})", healthy[0])
            helper_cmd = agents_state.get(helper, {}).get('cmd', '')
            if helper_cmd:
                context_md = f"""# Setup Handover

Failed Agent: {name}
Workspace: {workspace}
Role: setup-wizard
Project: coder
Crash Point: OAuth/Probe

## Terminal Output

```
{state['authProbeLast']}
```
"""
                handover_to_helper(helper, helper_cmd, workspace, name, context_md)
                if ask_yes_no(f"{name}: nach Helper-Hilfe erneut versuchen?", True):
                    continue

        return state


def run_wizard(strict: bool = True) -> None:
    cfg = load_cfg()
    print_header('coder setup --wizard', 'OpenClaw-style agent onboarding with recovery')
    print('Mode: OpenClaw-like per-agent setup (deps -> cli -> oauth/device login -> probe).')

    auto_install = ask_yes_no('Fehlende Basis-Tools automatisch installieren (git/curl/node/npm)?', True)
    dep = ensure_system_basics(auto_install=auto_install)
    if dep['missing']:
        print(f"WARN: Fehlende Basics: {dep['missing']}")
    else:
        print('Basics OK')

    workspace = Path(ask('Workspace path', cfg.get('workspace', os.getcwd()))).expanduser()

    print('\nCommands:')
    claude_cmd = ask('Claude command', cfg.get('agents', {}).get('claude', {}).get('cmd', 'claude'))
    codex_cmd = ask('Codex command', cfg.get('agents', {}).get('codex', {}).get('cmd', 'codex'))
    minimax_cmd = ask('MiniMax command', cfg.get('agents', {}).get('minimax', {}).get('cmd', 'minimax'))

    auto_install_agents = ask_yes_no('Fehlende Agent-CLIs automatisch installieren?', True)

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

    print('\nPost-login Auth Probes:')
    claude_probe_cmd = ask('Claude auth probe command', cfg.get('agents', {}).get('claude', {}).get('authProbeCmd', default_probe_cmd('claude', claude_cmd)))
    codex_probe_cmd = ask('Codex auth probe command', cfg.get('agents', {}).get('codex', {}).get('authProbeCmd', default_probe_cmd('codex', codex_cmd)))
    minimax_probe_cmd = ask('MiniMax auth probe command', cfg.get('agents', {}).get('minimax', {}).get('authProbeCmd', default_probe_cmd('minimax', minimax_cmd)))

    agents_state = {
        'claude': {'cmd': claude_cmd, 'yoloFlags': claude_yolo},
        'codex': {'cmd': codex_cmd, 'yoloFlags': codex_yolo},
        'minimax': {'cmd': minimax_cmd, 'yoloFlags': minimax_yolo},
    }

    # configure agents one by one, with recovery loops
    agents_state['claude'].update(configure_one_agent('claude', claude_cmd, claude_login_cmd, claude_probe_cmd, auto_install_agents, workspace, agents_state))
    agents_state['codex'].update(configure_one_agent('codex', codex_cmd, codex_login_cmd, codex_probe_cmd, auto_install_agents, workspace, agents_state))
    agents_state['minimax'].update(configure_one_agent('minimax', minimax_cmd, minimax_login_cmd, minimax_probe_cmd, auto_install_agents, workspace, agents_state))

    # add metadata fields
    for n in ['claude', 'codex', 'minimax']:
        agents_state[n]['loginHint'] = login_hint(n, agents_state[n]['cmd'])
        agents_state[n]['authMethod'] = {'kind': 'oauth_or_device_code'}

    cfg.update({
        'workspace': str(workspace),
        'agents': agents_state,
        'roles': {'boss': boss, 'coder': coder, 'verifier': verifier},
    })
    save_cfg(cfg)

    brief = write_boss_role_brief(workspace, boss, coder, verifier)

    print('\nGespeichert: ~/.coder/config.json')
    print('Boss-Rollenbrief:', brief)
    print_agent_table(agents_state)


    print_kv('Setup Summary', [
        ('Workspace', str(workspace)),
        ('Strict Mode', str(strict)),
        ('Boss', boss),
        ('Coder', coder),
        ('Verifier', verifier),
    ])

    all_ready = all(v.get('oauthReady') for v in agents_state.values())
    if all_ready:
        print('\n✅ Setup vollständig: alle 3 Agenten separat eingerichtet (OAuth/Device + Probe OK).')
    else:
        print('\n⚠️ Setup teilweise: mindestens ein Agent nicht OAuth-fertig (oder Probe fehlgeschlagen).')
        if strict:
            raise SystemExit('STRICT MODE: setup failed because not all agents are oauthReady. Use --no-strict to allow partial setup.')

    print('\nWeiter mit: coder init Projekt.md')
