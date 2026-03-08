from __future__ import annotations
import argparse
from datetime import datetime
from pathlib import Path
from .config import load_cfg, append_log, set_state, get_state
from .adapters import AgentSpec, run_agent


def ts() -> str:
    return datetime.now().isoformat(timespec='seconds')


def log(msg: str) -> None:
    append_log(f"[{ts()}] {msg}")


def write_role_files(ws: Path, roles: dict, plan: str) -> None:
    (ws / 'CLAUDE.md').write_text(f"# Boss: {roles['boss']}\n\n{plan}\n", encoding='utf-8')
    (ws / 'AGENT.md').write_text(f"# Coder: {roles['coder']}\n\nArbeite in kleinen Schritten, liefere Diffs + kurze Changelogs.\n", encoding='utf-8')
    (ws / 'CLAUDE_VERIFIER.md').write_text(f"# Verifier: {roles['verifier']}\n\nFinde Bugs, Risiken, fehlende Tests; gib konkrete Fix-Vorschläge.\n", encoding='utf-8')


def fallback_plan(requirements: str) -> str:
    return (
        '## PLAN\n'
        '1. Anforderungen extrahieren und strukturieren\n'
        '2. Repo-Struktur + Baseline-Dateien anlegen\n'
        '3. Iterativ implementieren (Task-Pakete)\n'
        '4. Jede Etappe verifizieren und nachbessern\n'
        '5. Abschluss mit Test- und Verify-Report\n\n'
        '## Anforderungen\n' + requirements
    )


def agent_from_cfg(cfg: dict, role_key: str) -> AgentSpec:
    role_name = cfg['roles'][role_key]
    cmd = cfg['agents'][role_name]['cmd']
    return AgentSpec(name=role_name, cmd=cmd)


def run(project_file: str, max_loops: int = 3, no_agents: bool = False) -> None:
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')

    ws = Path(cfg['workspace']).expanduser().resolve()
    pf = (ws / project_file).resolve() if not Path(project_file).is_absolute() else Path(project_file)
    if not pf.exists():
        raise SystemExit(f'Projektdatei nicht gefunden: {pf}')

    requirements = pf.read_text(encoding='utf-8', errors='ignore')
    roles = cfg['roles']

    set_state({'status': 'running', 'started': ts(), 'project': str(pf), 'roles': roles})
    log(f"run started | project={pf}")

    boss = agent_from_cfg(cfg, 'boss')
    coder = agent_from_cfg(cfg, 'coder')
    verifier = agent_from_cfg(cfg, 'verifier')

    plan = fallback_plan(requirements)
    if not no_agents:
        try:
            prompt = f"Du bist der Boss-Planer. Analysiere diese Anforderungen und gib einen präzisen Implementierungsplan:\n\n{requirements}"
            plan = run_agent(boss, prompt, ws, timeout=900)
            log('boss: plan created by agent')
        except Exception as e:
            log(f'boss fallback plan (reason: {e})')

    (ws / '.coder').mkdir(exist_ok=True)
    (ws / '.coder/PLAN.md').write_text(plan, encoding='utf-8')
    write_role_files(ws, roles, plan)

    for i in range(1, max_loops + 1):
        log(f'loop {i}: coding start')
        coding_prompt = (
            f"Arbeite Schritt {i} des Plans ab."
            f"\nPlan:\n{plan}\n"
            f"\nDatei mit Anforderungen: {pf.name}\n"
            "Erzeuge/ändere Code im Workspace. Gib am Ende eine kurze Änderungszusammenfassung."
        )

        coder_out = '[SKIPPED: no-agents mode]'
        if not no_agents:
            try:
                coder_out = run_agent(coder, coding_prompt, ws, timeout=1800)
            except Exception as e:
                coder_out = f'[coder failed] {e}'
        (ws / '.coder' / f'coder_loop_{i}.md').write_text(coder_out, encoding='utf-8')

        verify_prompt = (
            f"Prüfe die Ergebnisse von Loop {i}."
            f"\nPlan:\n{plan}\n"
            f"\nCoder-Output:\n{coder_out[:5000]}\n"
            "Gib: (1) Findings, (2) must-fix, (3) done/not done."
        )

        verify_out = '[SKIPPED: no-agents mode]'
        if not no_agents:
            try:
                verify_out = run_agent(verifier, verify_prompt, ws, timeout=1200)
            except Exception as e:
                verify_out = f'[verifier failed] {e}'
        (ws / '.coder' / f'verifier_loop_{i}.md').write_text(verify_out, encoding='utf-8')

        log(f'loop {i}: verify complete')
        if 'not done' not in verify_out.lower() and 'must-fix' not in verify_out.lower():
            log(f'loop {i}: accepted')
            break

    set_state({'status': 'idle', 'finished': ts(), 'last_project': str(pf), 'roles': roles})
    log('run finished')
    print('Run abgeschlossen. Siehe .coder/ und ~/.coder/runs.log')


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
        run_wizard()
        return
    if a.cmd == 'run':
        run(a.project, a.max_loops, a.no_agents)
        return
    if a.cmd == 'status':
        status()
        return
    if a.cmd == 'logs':
        logs(a.n)
        return
    p.print_help()


if __name__ == '__main__':
    main()
