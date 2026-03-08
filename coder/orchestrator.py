from __future__ import annotations
from pathlib import Path
from datetime import datetime
import argparse
from .config import load_cfg, append_log, set_state, get_state

def write_agent_files(ws: Path, plan: str, roles: dict):
    (ws/'CLAUDE.md').write_text(f"# Boss ({roles['boss']})\n\n{plan}\n", encoding='utf-8')
    (ws/'AGENT.md').write_text(f"# Coder ({roles['coder']})\n\nImplementiere den Plan etappenweise.\n", encoding='utf-8')
    (ws/'CLAUDE_VERIFIER.md').write_text(f"# Verifier ({roles['verifier']})\n\nPrüfe Korrektheit, Fehler, Verbesserungen.\n", encoding='utf-8')

def run(project_file: str):
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')
    ws = Path(cfg['workspace']).expanduser().resolve()
    pf = (ws/project_file).resolve() if not Path(project_file).is_absolute() else Path(project_file)
    if not pf.exists():
        raise SystemExit(f'Projektdatei nicht gefunden: {pf}')
    roles = cfg['roles']
    text = pf.read_text(encoding='utf-8', errors='ignore')
    ts = datetime.now().isoformat(timespec='seconds')
    append_log(f'[{ts}] run started | project={pf}')
    set_state({'status':'running','project':str(pf),'started':ts,'roles':roles})

    plan = """## PLAN
1) Anforderungen extrahieren
2) Workspace-Struktur erstellen
3) Iterativ implementieren
4) Verifizieren und nachbessern
5) Abschlussbericht erzeugen
"""
    write_agent_files(ws, plan, roles)
    (ws/'.coder').mkdir(exist_ok=True)
    (ws/'.coder/PLAN.md').write_text(plan + '\n\n## Anforderungen\n' + text, encoding='utf-8')
    for step in ['analyze','scaffold','code-pass-1','verify-pass-1','code-pass-2','verify-final']:
        append_log(f"[{datetime.now().isoformat(timespec='seconds')}] {step}")

    set_state({'status':'idle','last_project':str(pf),'finished':datetime.now().isoformat(timespec='seconds'),'roles':roles})
    append_log(f"[{datetime.now().isoformat(timespec='seconds')}] run finished")
    print('Run abgeschlossen. Siehe .coder/PLAN.md und ~/.coder/runs.log')

def status():
    print(get_state())

def logs(lines: int=80):
    from .config import LOG
    if not LOG.exists():
        print('Keine Logs')
        return
    for l in LOG.read_text(encoding='utf-8', errors='ignore').splitlines()[-lines:]:
        print(l)

def main():
    p=argparse.ArgumentParser(prog='coder')
    sub=p.add_subparsers(dest='cmd')
    s_setup=sub.add_parser('setup'); s_setup.add_argument('--wizard', action='store_true')
    s_run=sub.add_parser('run'); s_run.add_argument('--project', default='Projekt.md')
    sub.add_parser('status')
    s_logs=sub.add_parser('logs'); s_logs.add_argument('-n', type=int, default=80)
    a=p.parse_args()
    if a.cmd=='setup' and a.wizard:
        from .wizard import run_wizard
        run_wizard(); return
    if a.cmd=='run': run(a.project); return
    if a.cmd=='status': status(); return
    if a.cmd=='logs': logs(a.n); return
    p.print_help()

if __name__=='__main__':
    main()
