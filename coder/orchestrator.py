from __future__ import annotations
import argparse
import shutil
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from .config import load_cfg, save_cfg, append_log, set_state, get_state
from .adapters import AgentSpec, DEFAULT_CLAUDE_MODEL, run_agent, build_cmd
from .scaffold import create_project_tree
from .ui import print_header, print_agent_table, print_kv, tail_lines, HAS_RICH

BOSS_SESSION = 'coder-boss'


def ts() -> str:
    return datetime.now().isoformat(timespec='seconds')


def log(msg: str) -> None:
    append_log(f"[{ts()}] {msg}")


def boss_identity(role_name: str) -> str:
    if role_name == 'claude':
        return 'Claude Code (Opus 4.6)'
    if role_name == 'codex':
        return 'Codex'
    if role_name == 'minimax':
        return 'MiniMax'
    return role_name


def fallback_plan(requirements: str) -> str:
    return (
        '## PLAN\n'
        '1. Anforderungen extrahieren und strukturieren\n'
        '2. Projekt-Workspace anlegen\n'
        '3. Iterativ implementieren\n'
        '4. Verifizieren und nachbessern\n'
        '5. Abschlussbericht\n\n'
        '## Anforderungen\n' + requirements
    )


def agent_from_cfg(cfg: dict, role_key: str) -> AgentSpec:
    role_name = cfg['roles'][role_key]
    a = cfg['agents'][role_name]
    model = a.get('model', '')
    if role_name == 'claude' and not model:
        model = DEFAULT_CLAUDE_MODEL
    return AgentSpec(name=role_name, cmd=a['cmd'], yolo_flags=a.get('yoloFlags', ''), model=model)


def protocol_path(project_root: Path) -> Path:
    return project_root / 'Projekt-Plan.md'


def append_protocol(project_root: Path, agent: str, action: str, details: str) -> None:
    p = protocol_path(project_root)
    with p.open('a', encoding='utf-8') as f:
        f.write(f"\n## [{ts()}] {agent} | {action}\n{details.strip()}\n")


def read_protocol(project_root: Path) -> str:
    p = protocol_path(project_root)
    return p.read_text(encoding='utf-8', errors='ignore') if p.exists() else ''


def extract_json(text: str) -> dict | None:
    m = re.search(r"```json\n(.*?)```", text, flags=re.S | re.I)
    candidate = m.group(1).strip() if m else text.strip()
    if not candidate:
        return None
    # try direct
    try:
        return json.loads(candidate)
    except Exception:
        pass
    # try first object region
    m2 = re.search(r"\{.*\}", candidate, flags=re.S)
    if m2:
        try:
            return json.loads(m2.group(0))
        except Exception:
            return None
    return None


def build_boss_init_assignment(requirements: str, project_root: Path, roles: dict, req_file: Path, protocol_existing: str) -> str:
    boss_name = boss_identity(roles['boss'])
    schema = {
        "summary": "string",
        "project_name": "string",
        "structure": ["relative/path"],
        "plan_steps": [{"id": "S1", "title": "...", "goal": "..."}],
        "coder_instructions": "string",
        "verifier_instructions": "string",
        "init_commands": ["mkdir -p src tests"],
    }
    return (
        f"# DU BIST DER BOSS/ORCHESTRATOR\n"
        f"Boss-Agent: {boss_name}\n"
        f"Du wirst als {roles['boss']} ausgeführt.\n"
        f"Deine Aufgaben als Boss/Projekt-Manager:\n"
        f"1. Lese die Projektanforderungen aus: {req_file}\n"
        f"2. Erstelle die Projektstruktur in: {project_root}\n"
        f"3. Erstelle einen konkreten Plan\n"
        f"4. STEURE {roles['coder']} (Coder) und {roles['verifier']} (Verifier)\n\n"
        "ROLLEN:\n"
        f"- BOSS/ORCHESTRATOR: DU ({boss_name}) - koordiniert alles\n"
        f"- CODER: {roles['coder']} - setzt Code um\n"
        f"- VERIFIER: {roles['verifier']} - prüft Code auf Fehler und Vollständigkeit\n\n"
        "WICHTIG - SO ARBEITEST DU:\n"
        f"- Arbeitsverzeichnis: {project_root}\n"
        f"- Erstelle Ordner: Coder/ und Verifier/\n"
        f"- Nutze bash commands um {roles['coder']} zu steuern\n"
        f"- Dokumentiere ALLES in Projekt-Plan.md (APPEND-ONLY)\n\n"
        "ANTWORTE NUR ALS JSON nach diesem Schema:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
        + "\n\nANFORDERUNGEN:\n" + requirements
        + "\n\nBESTEHENDES PROTOKOLL:\n" + (protocol_existing or '(leer)')
    )


def build_coder_prompt(plan_text: str, step_index: int, roles: dict) -> str:
    """
    This prompt is sent to the Boss to orchestrate the loop.
    The Boss coordinates the configured Coder and Verifier agents.
    """
    boss_name = boss_identity(roles['boss'])
    schema = {
        "loop": step_index,
        "status": "done|partial|blocked",
        "changes": ["file: description"],
        "tests": ["command + result"],
        "notes": "string",
    }
    return (
        f"# LOOP {step_index} - DU BIST DER ORCHESTRATOR ({boss_name})\n\n"
        f"DU BIST {roles['boss']} ({boss_name}). Du koordinierst {roles['coder']} und {roles['verifier']}.\n\n"
        f"Plan (folgende Schritte umsetzen):\n{plan_text}\n\n"
        "DEINE AUFGABEN IN DIESEM LOOP:\n"
        f"1. Implementiere die Steps mit {roles['coder']} (bash commands)\n"
        f"2. Verifiziere mit {roles['verifier']}\n"
        f"3. Bewerte die Ergebnisse\n"
        f"4. Dokumentiere alles APPEND-ONLY in Projekt-Plan.md\n\n"
        "WICHTIG:\n"
        "- DU bist der Boss/Orchestrator - DU führst die Arbeit aus\n"
        f"- Nutze bash commands direkt im Projekt-Root\n"
        "- Implementiere alle Steps des Plans komplett\n"
        "- Prüfe auf Fehler und Vollständigkeit\n"
        "- Wenn fertig, status=done\n\n"
        "ANTWORTE NUR ALS JSON:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )


def build_verifier_prompt(plan_text: str, loop: int, coder_raw: str) -> str:
    schema = {
        "loop": loop,
        "status": "accepted|needs_fix|blocked",
        "must_fix": ["..."] ,
        "findings": ["..."],
        "risk_level": "low|medium|high",
        "summary": "string",
    }
    return (
        f"Prüfe Loop {loop}.\nPlan:\n{plan_text}\n\nCoder-Output:\n{coder_raw[:7000]}\n\n"
        "ANTWORTE NUR ALS JSON nach diesem Schema:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )


def write_control_files(project_root: Path, roles: dict, plan: str, requirements: str, assignment: str, boss_raw: str) -> None:
    coder_dir = project_root / 'Coder'
    verifier_dir = project_root / 'Verifier'

    (coder_dir / 'AGENTS.md').write_text(
        f"# AGENTS (Coder)\n\nBoss: {roles['boss']}\nCoder: {roles['coder']}\nVerifier: {roles['verifier']}\n\n"
        f"Arbeitsverzeichnis für Coder: {project_root}\nIn diesem Ordner nur Steuerung/Anweisungen.\n",
        encoding='utf-8'
    )
    (coder_dir / 'BOSS_ASSIGNMENT.md').write_text(assignment, encoding='utf-8')
    (coder_dir / 'BOSS_PLAN.md').write_text(plan, encoding='utf-8')
    (coder_dir / 'BOSS_RAW_OUTPUT.md').write_text(boss_raw or '', encoding='utf-8')

    (verifier_dir / 'MiniMax.md').write_text(
        "# Verifier Kontext\n\nPrüfe Qualität, Fehler, Risiken, Testabdeckung und gib konkrete Fixaufträge.\n",
        encoding='utf-8'
    )

    d = project_root / '.coder'
    d.mkdir(exist_ok=True)
    (d / 'PLAN.md').write_text(plan, encoding='utf-8')
    (d / 'REQUIREMENTS.md').write_text(requirements, encoding='utf-8')
    for f in ['coder_live.log', 'verifier_live.log', 'boss_live.log']:
        (d / f).touch(exist_ok=True)


def open_boss_live(cfg: dict, project_root: Path, mode: str, attach: bool = True) -> None:
    boss = agent_from_cfg(cfg, 'boss')
    brief = project_root / 'Coder' / ('LIVE_INIT_INSTRUCTION.md' if mode == 'init' else 'LIVE_CODE_INSTRUCTION.md')
    brief.write_text(
        "# Live Boss Session\n\n"
        "Lies zuerst: Coder/BOSS_ASSIGNMENT.md, Coder/BOSS_PLAN.md, .coder/coder_live.log, .coder/verifier_live.log, Projekt-Plan.md\n"
        "Bei Statusfragen liefere Kontext aus Logs + Protokoll. Nutze intern /status coder bzw. /status verifier Semantik.\n"
        "Jede Aktivität append-only nach Projekt-Plan.md.\n",
        encoding='utf-8'
    )

    cmd = build_cmd(boss)
    tmux_cmd = ' '.join([subprocess.list2cmdline([c]) if ' ' in c else c for c in cmd])
    subprocess.run(['tmux', 'new-session', '-d', '-A', '-s', BOSS_SESSION, '-c', str(project_root), tmux_cmd], check=False)

    if attach:
        print(f"\n[Live Boss CLI] Session={BOSS_SESSION} | Projekt={project_root}\n")
        subprocess.call(['tmux', 'attach', '-t', BOSS_SESSION])


def boss_attach() -> None:
    subprocess.call(['tmux', 'attach', '-t', BOSS_SESSION])


def boss_stop() -> None:
    subprocess.run(['tmux', 'kill-session', '-t', BOSS_SESSION], check=False)


def init_project(project_file: str, no_agents: bool = False, name: str | None = None, live: bool = True) -> None:
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')

    src = Path(project_file).expanduser().resolve()
    if not src.exists():
        raise SystemExit(f'Projektdatei nicht gefunden: {src}')

    roles = cfg['roles']
    requirements = src.read_text(encoding='utf-8', errors='ignore')

    tree = create_project_tree(Path('/root'), src, project_name_override=name)
    project_root = tree['projectRoot']

    boss = agent_from_cfg(cfg, 'boss')
    existing_proto = read_protocol(project_root)
    assignment = build_boss_init_assignment(requirements, project_root, roles, src, existing_proto)
    plan = fallback_plan(requirements)
    boss_raw = ''

    append_protocol(project_root, 'system', 'init-start', f"Quelle={src}\nRollen={roles}")

    if not no_agents:
        try:
            boss_raw = run_agent(boss, assignment, project_root, timeout=1200)
            parsed = extract_json(boss_raw)
            if parsed:
                (project_root / '.coder').mkdir(exist_ok=True)
                (project_root / '.coder' / 'boss_init.json').write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding='utf-8')
                steps = parsed.get('plan_steps') or []
                plan_lines = ["## PLAN (Boss JSON)"]
                for i, st in enumerate(steps, start=1):
                    title = st.get('title') if isinstance(st, dict) else str(st)
                    plan_lines.append(f"{i}. {title}")
                if len(plan_lines) == 1:
                    plan_lines.append(parsed.get('summary') or 'Plan via Boss JSON')
                plan = '\n'.join(plan_lines)
                for c in parsed.get('init_commands', []) if isinstance(parsed, dict) else []:
                    subprocess.run(['bash', '-lc', c], cwd=str(project_root), check=False)
            else:
                plan = boss_raw
            append_protocol(project_root, 'boss', 'init-analysis', boss_raw[:4000])
            log('init: boss assignment processed by agent')
        except Exception as e:
            append_protocol(project_root, 'system', 'init-fallback', str(e))
            log(f'init: fallback plan (reason: {e})')

    write_control_files(project_root, roles, plan, requirements, assignment, boss_raw)
    append_protocol(project_root, 'system', 'init-finished', f"project_root={project_root}")

    cfg['lastProjectRoot'] = str(project_root)
    cfg['lastProjectFile'] = str(src)
    save_cfg(cfg)

    set_state({'status': 'idle', 'lastInit': ts(), 'projectRoot': str(project_root), 'roles': roles})
    log(f'init finished | project={project_root}')
    print(f"Init abgeschlossen: {project_root}")

    if live:
        open_boss_live(cfg, project_root, mode='init', attach=True)


def run(project_file: str, max_loops: int = 3, no_agents: bool = False, live: bool = True) -> None:
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')

    project_root = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    if not project_root.exists():
        raise SystemExit(f'Projekt-Root nicht gefunden: {project_root}')

    req_path = Path(project_file)
    if not req_path.is_absolute():
        req_path = Path(cfg.get('lastProjectFile', project_file))
    req_path = req_path.expanduser()

    roles = cfg['roles']
    set_state({'status': 'running', 'started': ts(), 'projectRoot': str(project_root), 'roles': roles})
    log(f"run started | root={project_root}")
    append_protocol(project_root, 'system', 'run-start', f"loops={max_loops}")

    # Boss orchestrates the entire flow
    boss = agent_from_cfg(cfg, 'boss')
    coder = agent_from_cfg(cfg, 'coder')
    verifier = agent_from_cfg(cfg, 'verifier')

    plan_path = project_root / '.coder' / 'PLAN.md'
    if not plan_path.exists():
        if req_path.exists():
            plan = fallback_plan(req_path.read_text(encoding='utf-8', errors='ignore'))
            plan_path.parent.mkdir(parents=True, exist_ok=True)
            plan_path.write_text(plan, encoding='utf-8')
        else:
            raise SystemExit('Kein Plan gefunden. Bitte zuerst: coder init <datei>')

    plan = plan_path.read_text(encoding='utf-8', errors='ignore')

    if live:
        open_boss_live(cfg, project_root, mode='code', attach=True)

    for i in range(1, max_loops + 1):
        append_protocol(project_root, 'boss', f'loop-{i}-dispatch', f"Boss orchestriert {roles['coder']} + {roles['verifier']}")
        
        # The Boss orchestrates the entire loop - sends prompts to the configured Coder and Verifier.
        coding_prompt = build_coder_prompt(plan, i, roles)

        # Run the configured Boss agent for orchestration.
        boss_out = '[SKIPPED: no-agents mode]'
        boss_json = None
        if not no_agents:
            try:
                boss_out = run_agent(boss, coding_prompt, project_root, timeout=1800)
                boss_json = extract_json(boss_out)
            except Exception as e:
                boss_out = f'[boss orchestration failed] {e}'
        
        # Log Boss output
        (project_root / '.coder' / f'boss_loop_{i}.md').write_text(boss_out, encoding='utf-8')
        if boss_json:
            (project_root / '.coder' / f'boss_loop_{i}.json').write_text(json.dumps(boss_json, ensure_ascii=False, indent=2), encoding='utf-8')
        with (project_root / '.coder' / 'boss_live.log').open('a', encoding='utf-8') as f:
            f.write(f"\n[{ts()}] LOOP {i}\n{boss_out}\n")
        
        append_protocol(project_root, 'boss', f'loop-{i}-orchestration', (json.dumps(boss_json, ensure_ascii=False) if boss_json else boss_out[:2500]))

        # Check if the Boss indicates the work is done
        accepted = False
        if boss_json:
            status = str(boss_json.get('status', '')).lower()
            accepted = status == 'done' and not boss_json.get('changes', [])
            # If there are changes, there are still things to do
            if boss_json.get('changes'):
                accepted = False
        
        if accepted or not boss_json:
            append_protocol(project_root, 'boss', f'loop-{i}-accepted', 'Projekt abgeschlossen')
            break

    set_state({'status': 'idle', 'finished': ts(), 'projectRoot': str(project_root), 'roles': roles})
    append_protocol(project_root, 'system', 'run-finished', 'Run abgeschlossen')
    log('run finished')
    print(f'Run abgeschlossen in: {project_root}')


def status() -> None:
    st = get_state()
    print_header('coder status')
    items=[(k, str(v)) for k,v in st.items()]
    print_kv('Session State', items if items else [('state','empty')])


def logs(lines: int = 80) -> None:
    from .config import LOG
    if not LOG.exists():
        print('Keine Logs')
        return
    for l in LOG.read_text(encoding='utf-8', errors='ignore').splitlines()[-lines:]:
        print(l)




def agent_status(which: str, tail: int = 120) -> None:
    cfg = load_cfg()
    project_root = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    log_file = project_root / '.coder' / (f"{which}_live.log")
    print_header(f'agent-status: {which}', str(log_file))
    lines = tail_lines(log_file, tail)
    for l in lines:
        print(l)



def doctor(fix: bool = False, repair: bool = False, dry_run: bool = False) -> None:
    cfg = load_cfg()
    print('# coder doctor')
    issues: list[str] = []
    actions: list[str] = []

    if not cfg:
        issues.append('config missing (~/.coder/config.json)')
        print('FAIL: config missing (~/.coder/config.json). Run: coder setup --wizard')
        return

    workspace = Path(cfg.get('workspace','')).expanduser()
    print(f"workspace: {workspace} | {'OK' if workspace.exists() else 'MISSING'}")
    if not workspace.exists():
        issues.append('workspace missing')
        if fix:
            workspace.mkdir(parents=True, exist_ok=True)
            actions.append(f'created workspace {workspace}')

    roles = cfg.get('roles', {})
    for rk in ['boss','coder','verifier']:
        rv = roles.get(rk)
        print(f'role.{rk}: {rv}')
        if rv not in ('claude','codex','minimax'):
            issues.append(f'invalid role.{rk}={rv}')

    agents = cfg.get('agents', {})
    for name in ['claude','codex','minimax']:
        a = agents.get(name, {})
        cmd = a.get('cmd')
        yf = a.get('yoloFlags','')
        model = a.get('model', DEFAULT_CLAUDE_MODEL if name == 'claude' else '')
        avail = subprocess.call(['bash','-lc', f'command -v {cmd} >/dev/null 2>&1']) == 0 if cmd else False
        print(f"agent.{name}: cmd={cmd} | model={model or '-'} | available={avail} | yoloFlags={yf!r} | oauthReady={a.get('oauthReady')}")
        if not cmd:
            issues.append(f'agent.{name}.cmd missing')
        if not a.get('oauthReady', False):
            issues.append(f'agent.{name}.oauthReady false')

    pr = Path(cfg.get('lastProjectRoot','') or '/root').expanduser().resolve()
    print(f"lastProjectRoot: {pr} | {'OK' if pr.exists() else 'MISSING'}")
    if pr.exists():
        proto = pr / 'Projekt-Plan.md'
        c_log = pr / '.coder' / 'coder_live.log'
        v_log = pr / '.coder' / 'verifier_live.log'
        print(f"protocol: {proto} | {'OK' if proto.exists() else 'MISSING'}")
        print(f"coder_log: {c_log} | {'OK' if c_log.exists() else 'MISSING'}")
        print(f"verifier_log: {v_log} | {'OK' if v_log.exists() else 'MISSING'}")
        if fix:
            (pr / '.coder').mkdir(exist_ok=True)
            if not proto.exists():
                proto.write_text(f"\n## [{ts()}] system | doctor-fix\nCreated missing protocol file\n", encoding='utf-8')
                actions.append(f'created {proto}')
            if not c_log.exists():
                c_log.touch(); actions.append(f'created {c_log}')
            if not v_log.exists():
                v_log.touch(); actions.append(f'created {v_log}')

    tmux_alive = subprocess.call(['tmux','has-session','-t', BOSS_SESSION], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    print(f"boss_session({BOSS_SESSION}): {'RUNNING' if tmux_alive else 'STOPPED'}")

    if fix and actions:
        print('FIX actions:')
        for a in actions:
            print('-', a)

    # --repair: ask Boss agent for a repair plan based on diagnostics
    if repair:
        boss = agent_from_cfg(cfg, 'boss')
        diag = {
            'issues': issues,
            'workspace': str(workspace),
            'lastProjectRoot': str(pr),
            'roles': roles,
            'agents': agents,
        }
        prompt = (
            'Du bist der Boss. Analysiere diese Diagnose und liefere NUR JSON mit Schema '            '{"summary":string,"repairs":["bash command"],"notes":string}. '            'Kommandos sollen lokal sicher sein (mkdir/touch/ln/sed/git etc). Keine destruktiven Kommandos.\n\n'
            + json.dumps(diag, ensure_ascii=False, indent=2)
        )
        try:
            out = run_agent(boss, prompt, pr if pr.exists() else Path('/root'), timeout=900)
            parsed = extract_json(out)
            print('REPAIR analysis:')
            print(out[:1200])
            if parsed and isinstance(parsed.get('repairs'), list):
                (pr / '.coder').mkdir(exist_ok=True)
                (pr / '.coder' / 'doctor_repair.json').write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding='utf-8')
                planned = []
                for cmd in parsed['repairs']:
                    if not isinstance(cmd, str) or not cmd.strip():
                        continue
                    # basic safety filter
                    banned = [' rm -rf /', 'mkfs', 'dd if=', 'shutdown', 'reboot']
                    if any(b in f' {cmd} ' for b in banned):
                        print(f'SKIP unsafe repair cmd: {cmd}')
                        continue
                    planned.append(cmd)

                if dry_run:
                    print('REPAIR dry-run commands:')
                    for c in planned:
                        print('-', c)
                else:
                    for c in planned:
                        subprocess.run(['bash', '-lc', c], cwd=str(pr if pr.exists() else Path('/root')), check=False)
                    print('REPAIR executed suggested commands (where safe).')
        except Exception as e:
            print(f'REPAIR failed: {e}')

    print('RESULT:', 'OK' if not issues else 'WARN/FAIL')




def dashboard(tail: int = 40) -> None:
    cfg = load_cfg()
    print_header('coder dashboard', 'Live-ish project overview')
    if not cfg:
        print('No config. Run: coder setup --wizard')
        return
    pr = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    agents = cfg.get('agents', {})
    print_agent_table(agents)
    print_kv('Project', [('Root', str(pr)), ('Protocol', str(pr/'Projekt-Plan.md'))])
    print('\n--- coder log ---')
    for l in tail_lines(pr/'.coder'/'coder_live.log', tail):
        print(l)
    print('\n--- verifier log ---')
    for l in tail_lines(pr/'.coder'/'verifier_live.log', tail):
        print(l)


def main() -> None:
    p = argparse.ArgumentParser(prog='coder')
    sub = p.add_subparsers(dest='cmd')

    s_setup = sub.add_parser('setup')
    s_setup.add_argument('--wizard', action='store_true')
    s_setup.add_argument('--no-strict', action='store_true')

    s_init = sub.add_parser('init')
    s_init.add_argument('project_file')
    s_init.add_argument('--no-agents', action='store_true')
    s_init.add_argument('--name', default=None)
    s_init.add_argument('--no-live', action='store_true')

    s_run = sub.add_parser('run')
    s_run.add_argument('--project', default='Projekt.md')
    s_run.add_argument('--max-loops', type=int, default=3)
    s_run.add_argument('--no-agents', action='store_true')
    s_run.add_argument('--no-live', action='store_true')

    s_code = sub.add_parser('code')
    s_code.add_argument('--project', default='Projekt.md')
    s_code.add_argument('--max-loops', type=int, default=3)
    s_code.add_argument('--no-agents', action='store_true')
    s_code.add_argument('--no-live', action='store_true')

    sub.add_parser('boss')
    sub.add_parser('attach')
    sub.add_parser('stop')

    sub.add_parser('status')
    sub.add_parser('version')
    s_doc = sub.add_parser('doctor')
    s_doc.add_argument('--fix', action='store_true')
    s_doc.add_argument('--repair', action='store_true')
    s_doc.add_argument('--dry-run', action='store_true')

    s_dash = sub.add_parser('dashboard')
    s_dash.add_argument('--tail', type=int, default=40)

    s_ast = sub.add_parser('agent-status')
    s_ast.add_argument('agent', choices=['coder','verifier'])
    s_ast.add_argument('--tail', type=int, default=120)

    s_tui = sub.add_parser('tui')
    s_tui.add_argument('--tail', type=int, default=20)
    s_tui.add_argument('--refresh', type=float, default=1.0)

    s_logs = sub.add_parser('logs')
    s_logs.add_argument('-n', type=int, default=80)

    a = p.parse_args()
    if a.cmd == 'setup' and a.wizard:
        from .wizard import run_wizard
        run_wizard(strict=not a.no_strict); return
    if a.cmd == 'init':
        init_project(a.project_file, a.no_agents, a.name, live=not a.no_live); return
    if a.cmd == 'run':
        run(a.project, a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'code':
        run(a.project, a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'boss':
        cfg = load_cfg(); pr = Path(cfg.get('lastProjectRoot') or '/root').expanduser().resolve(); open_boss_live(cfg, pr, mode='code', attach=True); return
    if a.cmd == 'attach':
        boss_attach(); return
    if a.cmd == 'stop':
        boss_stop(); return
    if a.cmd == 'status':
        status(); return
    if a.cmd == 'version':
        try:
            import subprocess as _sp
            v = _sp.check_output(['git','rev-parse','--short','HEAD'], cwd=str(Path(__file__).resolve().parents[1]), text=True).strip()
        except Exception:
            v = 'unknown'
        print(f'coder version: {v}')
        return
    if a.cmd == 'doctor':
        doctor(a.fix, a.repair, a.dry_run); return
    if a.cmd == 'dashboard':
        dashboard(a.tail); return
    if a.cmd == 'agent-status':
        agent_status(a.agent, a.tail); return
    if a.cmd == 'tui':
        from .tui import run_tui
        run_tui(a.tail, a.refresh); return
    if a.cmd == 'logs':
        logs(a.n); return
    p.print_help()


if __name__ == '__main__':
    main()
