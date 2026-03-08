from __future__ import annotations
import argparse
from datetime import datetime
from pathlib import Path
from .config import load_cfg, save_cfg, append_log, set_state, get_state
from .adapters import AgentSpec, run_agent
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
    cmd = cfg['agents'][role_name]['cmd']
    return AgentSpec(name=role_name, cmd=cmd)


def write_control_files(project_root: Path, roles: dict, plan: str, requirements: str) -> None:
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
    (coder_dir / 'BOSS_PLAN.md').write_text(plan, encoding='utf-8')
    (verifier_dir / 'MiniMax.md').write_text(
        "# Verifier Kontext\n\n"
        "Prüfe Qualität, Fehler, Risiken, Testabdeckung und gib konkrete Fixaufträge.\n",
        encoding='utf-8'
    )
    (project_root / '.coder').mkdir(exist_ok=True)
    (project_root / '.coder' / 'PLAN.md').write_text(plan, encoding='utf-8')
    (project_root / '.coder' / 'REQUIREMENTS.md').write_text(requirements, encoding='utf-8')


def init_project(project_file: str, no_agents: bool = False, name: str | None = None) -> None:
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
    plan = fallback_plan(requirements)
    if not no_agents:
        try:
            plan_prompt = (
                "Du bist der Boss-Planer. Lies die Anforderungen und erstelle einen präzisen Plan, "
                "inkl. Ordnerstruktur und Etappen für Coder+Verifier.\n\n" + requirements
            )
            plan = run_agent(boss, plan_prompt, project_root, timeout=900)
        except Exception as e:
            log(f'init: fallback plan (reason: {e})')

    write_control_files(project_root, roles, plan, requirements)

    # persist last initialized project
    cfg['lastProjectRoot'] = str(project_root)
    cfg['lastProjectFile'] = str(src)
    save_cfg(cfg)

    set_state({'status': 'idle', 'lastInit': ts(), 'projectRoot': str(project_root), 'roles': roles})
    log(f'init finished | project={project_root}')
    print(f"Init abgeschlossen: {project_root}")


def run(project_file: str, max_loops: int = 3, no_agents: bool = False) -> None:
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')

    # run happens in last initialized project, or workspace fallback
    project_root = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    if not project_root.exists():
        raise SystemExit(f'Projekt-Root nicht gefunden: {project_root}')

    # if explicit project_file exists absolute, use as requirements context
    req_path = Path(project_file)
    if not req_path.is_absolute():
        req_path = Path(cfg.get('lastProjectFile', project_file))
    req_path = req_path.expanduser()

    roles = cfg['roles']
    set_state({'status': 'running', 'started': ts(), 'projectRoot': str(project_root), 'roles': roles})
    log(f"run started | root={project_root}")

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

    s_run = sub.add_parser('run')
    s_run.add_argument('--project', default='Projekt.md')
    s_run.add_argument('--max-loops', type=int, default=3)
    s_run.add_argument('--no-agents', action='store_true')

    sub.add_parser('status')
    s_logs = sub.add_parser('logs')
    s_logs.add_argument('-n', type=int, default=80)

    a = p.parse_args()
    if a.cmd == 'setup' and a.wizard:
        from .wizard import run_wizard
        run_wizard(); return
    if a.cmd == 'init':
        init_project(a.project_file, a.no_agents, a.name); return
    if a.cmd == 'run':
        run(a.project, a.max_loops, a.no_agents); return
    if a.cmd == 'status':
        status(); return
    if a.cmd == 'logs':
        logs(a.n); return
    p.print_help()


if __name__ == '__main__':
    main()
