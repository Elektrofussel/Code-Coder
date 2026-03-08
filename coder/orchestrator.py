from __future__ import annotations
import argparse
import re
import subprocess
from datetime import datetime
from pathlib import Path
from .config import load_cfg, save_cfg, append_log, set_state, get_state
from .adapters import AgentSpec, run_agent, open_live_cli
from .scaffold import create_project_tree


def ts() -> str:
    return datetime.now().isoformat(timespec='seconds')


def log(msg: str) -> None:
    append_log(f"[{ts()}] {msg}")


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
    return AgentSpec(name=role_name, cmd=a['cmd'], yolo_flags=a.get('yoloFlags', ''))


def build_boss_init_assignment(requirements: str, project_root: Path, roles: dict, req_file: Path) -> str:
    return (
        f"Du bist der Boss/Projekt-Manager ({roles['boss']}).\n"
        f"Kernaufgabe: Initialisiere das Projekt auf Basis der Anforderungen aus: {req_file}\n\n"
        "WICHTIG:\n"
        f"- Arbeitsverzeichnis: {project_root}\n"
        "- Coder arbeitet im Projekt-Root\n"
        "- /Coder enthält NUR Steuerung/Anweisungen\n"
        "- /Verifier enthält NUR Verifier-Kontext\n\n"
        "Erwartetes Ergebnis:\n"
        "1) Präziser Implementierungsplan\n"
        "2) Konkrete Ordner-/Dateistruktur\n"
        "3) Optional: ein BASH-Codeblock, der Initialstruktur anlegt\n\n"
        "Falls du einen Bash-Block lieferst, nutze nur sichere, relative Kommandos im aktuellen Workspace.\n\n"
        "ANFORDERUNGEN:\n"
        + requirements
    )


def extract_first_bash_block(text: str) -> str | None:
    m = re.search(r"```bash\n(.*?)```", text, flags=re.S | re.I)
    return m.group(1).strip() if m else None


def write_control_files(project_root: Path, roles: dict, plan: str, requirements: str, assignment: str, boss_raw: str) -> None:
    coder_dir = project_root / 'Coder'
    verifier_dir = project_root / 'Verifier'

    (coder_dir / 'AGENTS.md').write_text(
        f"# AGENTS (Coder)\n\n"
        f"Boss: {roles['boss']}\n"
        f"Coder: {roles['coder']}\n"
        f"Verifier: {roles['verifier']}\n\n"
        f"Arbeitsverzeichnis für Coder: {project_root}\n"
        f"In diesem Ordner nur Steuerung/Anweisungen.\n",
        encoding='utf-8'
    )
    (coder_dir / 'BOSS_ASSIGNMENT.md').write_text(assignment, encoding='utf-8')
    (coder_dir / 'BOSS_PLAN.md').write_text(plan, encoding='utf-8')
    (coder_dir / 'BOSS_RAW_OUTPUT.md').write_text(boss_raw or '', encoding='utf-8')

    (verifier_dir / 'MiniMax.md').write_text(
        "# Verifier Kontext\n\n"
        "Prüfe Qualität, Fehler, Risiken, Testabdeckung und gib konkrete Fixaufträge.\n",
        encoding='utf-8'
    )

    (project_root / '.coder').mkdir(exist_ok=True)
    (project_root / '.coder' / 'PLAN.md').write_text(plan, encoding='utf-8')
    (project_root / '.coder' / 'REQUIREMENTS.md').write_text(requirements, encoding='utf-8')


def open_boss_live(cfg: dict, project_root: Path, mode: str) -> None:
    boss = agent_from_cfg(cfg, 'boss')
    brief = project_root / 'Coder' / ('LIVE_INIT_INSTRUCTION.md' if mode == 'init' else 'LIVE_CODE_INSTRUCTION.md')
    if mode == 'init':
        txt = (
            "# Live Boss Init\n\n"
            "Du bist Boss. Lies Coder/BOSS_ASSIGNMENT.md und führe den Init-Prozess live.\n"
            "Erstelle/aktualisiere Plan und Initialstruktur im Projekt-Root.\n"
        )
    else:
        txt = (
            "# Live Boss Code\n\n"
            "Du bist Boss. Nutze .coder/PLAN.md und steuere Coder+Verifier iterativ bis done.\n"
        )
    brief.write_text(txt, encoding='utf-8')
    print(f"\n[Live Boss CLI] mode={mode}")
    print(f"Projekt: {project_root}")
    print(f"Lies zuerst: {brief}")
    print("Du bist jetzt direkt im Boss-CLI und kannst live chatten.\n")
    rc = open_live_cli(boss, project_root)
    print(f"Boss CLI beendet (rc={rc})")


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
    assignment = build_boss_init_assignment(requirements, project_root, roles, src)
    plan = fallback_plan(requirements)
    boss_raw = ''

    if not no_agents:
        try:
            boss_raw = run_agent(boss, assignment, project_root, timeout=1200)
            plan = boss_raw
            log('init: boss assignment processed by agent')
            bash_block = extract_first_bash_block(boss_raw)
            if bash_block:
                (project_root / '.coder').mkdir(exist_ok=True)
                (project_root / '.coder' / 'boss_init.sh').write_text(bash_block + '\n', encoding='utf-8')
                subprocess.run(['bash', str(project_root / '.coder' / 'boss_init.sh')], cwd=str(project_root), check=False)
                log('init: executed boss-provided bash scaffold')
        except Exception as e:
            log(f'init: fallback plan (reason: {e})')

    write_control_files(project_root, roles, plan, requirements, assignment, boss_raw)

    cfg['lastProjectRoot'] = str(project_root)
    cfg['lastProjectFile'] = str(src)
    save_cfg(cfg)

    set_state({'status': 'idle', 'lastInit': ts(), 'projectRoot': str(project_root), 'roles': roles})
    log(f'init finished | project={project_root}')
    print(f"Init abgeschlossen: {project_root}")

    if live:
        open_boss_live(cfg, project_root, mode='init')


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
        open_boss_live(cfg, project_root, mode='code')

    for i in range(1, max_loops + 1):
        log(f'loop {i}: coding start')
        coding_prompt = (
            f"Arbeite Schritt {i} des Plans ab.\nPlan:\n{plan}\n"
            "Arbeitsverzeichnis ist das Projekt-Root. Liefere am Ende Zusammenfassung."
        )

        coder_out = '[SKIPPED: no-agents mode]'
        if not no_agents:
            try:
                coder_out = run_agent(coder, coding_prompt, project_root, timeout=1800)
            except Exception as e:
                coder_out = f'[coder failed] {e}'
        (project_root / '.coder' / f'coder_loop_{i}.md').write_text(coder_out, encoding='utf-8')

        verify_prompt = (
            f"Prüfe die Ergebnisse von Loop {i}.\nPlan:\n{plan}\n"
            f"\nCoder-Output:\n{coder_out[:5000]}\n"
            "Gib Findings, must-fix, done/not done."
        )

        verify_out = '[SKIPPED: no-agents mode]'
        if not no_agents:
            try:
                verify_out = run_agent(verifier, verify_prompt, project_root, timeout=1200)
            except Exception as e:
                verify_out = f'[verifier failed] {e}'
        (project_root / '.coder' / f'verifier_loop_{i}.md').write_text(verify_out, encoding='utf-8')

        log(f'loop {i}: verify complete')
        if 'not done' not in verify_out.lower() and 'must-fix' not in verify_out.lower():
            log(f'loop {i}: accepted')
            break

    set_state({'status': 'idle', 'finished': ts(), 'projectRoot': str(project_root), 'roles': roles})
    log('run finished')
    print(f'Run abgeschlossen in: {project_root}')


def status() -> None:
    print(get_state())


def logs(lines: int = 80) -> None:
    from .config import LOG
    if not LOG.exists():
        print('Keine Logs')
        return
    for l in LOG.read_text(encoding='utf-8', errors='ignore').splitlines()[-lines:]:
        print(l)


def main() -> None:
    p = argparse.ArgumentParser(prog='coder')
    sub = p.add_subparsers(dest='cmd')

    s_setup = sub.add_parser('setup')
    s_setup.add_argument('--wizard', action='store_true')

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

    sub.add_parser('status')
    s_logs = sub.add_parser('logs')
    s_logs.add_argument('-n', type=int, default=80)

    a = p.parse_args()
    if a.cmd == 'setup' and a.wizard:
        from .wizard import run_wizard
        run_wizard(); return
    if a.cmd == 'init':
        init_project(a.project_file, a.no_agents, a.name, live=not a.no_live); return
    if a.cmd == 'run':
        run(a.project, a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'code':
        run(a.project, a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'status':
        status(); return
    if a.cmd == 'logs':
        logs(a.n); return
    p.print_help()


if __name__ == '__main__':
    main()
