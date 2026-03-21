from __future__ import annotations
import argparse
import os
import signal
import shutil
import json
import re
import subprocess
import time
import hashlib
import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from .benchmark import main as benchmark_main
from .config import load_cfg, save_cfg, append_log, set_state, get_state
from .adapters import AgentSpec, DEFAULT_CLAUDE_MODEL, run_agent, build_cmd
from .provider_matrix import (
    agent_execution_mode,
    agents_for_role,
    ordered_agent_names,
    support_profile_for_roles,
)
from .parallel import (
    apply_parallel_changes,
    cleanup_parallel_runs,
    collect_workspace_changes,
    detect_parallel_conflicts,
    detect_verifier_conflicts,
    normalize_dispatch_tasks,
    normalize_parallel_config,
    parallel_dir,
    prioritize_verifier_tasks,
    resolve_worker_pool,
    run_parallel_tasks,
    task_queue_path,
    verifier_queue_path,
    workers_state_path,
    write_parallel_json,
)
from .schemas import (
    validate_output as schemas_validate_output,
    OutputVerdict,
    ErrorClass,
    _normalize_payload,
    _validate_fields,
    is_safe_payload,
    classify_error,
)
from .release import APP_VERSION
from .scaffold import create_project_tree
from .ui import print_header, print_agent_table, print_kv, tail_lines, HAS_RICH

BOSS_SESSION = 'coder-boss'
CODER_HOME = Path.home() / '.coder'
SECRETS_FILE = CODER_HOME / 'secrets.env'
WATCHDOG_FILE = 'agent_watchdog.json'
CURRENT_RUN_FILE = 'current_run.json'
SUPERVISOR_FILE = 'supervisor_state.json'
RESUME_POINTS_FILE = 'resume_points.json'
RECOVERY_HISTORY_FILE = 'recovery_history.json'
PAUSE_REQUEST_FILE = 'pause_request.json'
RUNS_DIR = 'runs'
PROTOCOL_BASE = 'Projekt-Plan'
PROTOCOL_ROTATE_BYTES = 1_000_000
WATCHDOG_GRACE_SECONDS = 30
WATCHDOG_STARTING_SECONDS = 3
WATCHDOG_SLOW_RATIO = 0.6
WATCHDOG_SLOW_MIN_SECONDS = 20
WARMUP_DIRNAME = 'agent-handshakes'
WARMUP_MAX_ATTEMPTS = 3
RECOVERY_HISTORY_LIMIT = 60
RESUME_CHECKPOINT_LIMIT = 60
INLINE_AUTO_RECOVERY_LIMIT = 1
COMMAND_OPTIONS: dict[str, list[str]] = {
    'setup': ['--wizard', '--no-strict', '-h', '--help'],
    'init': ['--wizard', '--no-agents', '--no-live', '-h', '--help'],
    'run': ['--project', '--max-loops', '--no-agents', '--no-live', '--warmup', '--warmup-refresh', '--parallel', '--max-parallel', '--workers', '--worker-timeout', '--dry-run', '-h', '--help'],
    'code': ['--project', '--max-loops', '--no-agents', '--no-live', '--warmup', '--warmup-refresh', '--parallel', '--max-parallel', '--workers', '--worker-timeout', '--dry-run', '-h', '--help'],
    'recover': ['--max-loops', '--no-agents', '--no-live', '-h', '--help'],
    'pause': ['--reason', '-h', '--help'],
    'resume': ['--max-loops', '--no-agents', '--no-live', '-h', '--help'],
    'retry': ['boss', 'coder', 'verifier', '--loop', '--max-loops', '--no-agents', '--no-live', '-h', '--help'],
    'restart-loop': ['--loop', '--max-loops', '--no-agents', '--no-live', '-h', '--help'],
    'uninstall': ['--wizard', '-h', '--help'],
    'update': ['--wizard', '-h', '--help'],
    'config': ['--wizard', '--no-strict', '--export', '--import', '--with-secrets', '-h', '--help'],
    'boss': ['--no-attach', '-h', '--help'],
    'attach': ['-h', '--help'],
    'stop': ['-h', '--help'],
    'status': ['-h', '--help'],
    'version': ['-h', '--help'],
    'doctor': ['--fix', '--repair', '--dry-run', '-h', '--help'],
    'dashboard': ['--tail', '-h', '--help'],
    'agent-status': ['coder', 'verifier', '--tail', '-h', '--help'],
    'benchmark': ['--quick', '--full', '--json', '--project', '--no-probe', '-h', '--help'],
    'tui': ['--tail', '--refresh', '-h', '--help'],
    'logs': ['-n', '-h', '--help'],
    'completion': ['bash', '-h', '--help'],
    'admin': ['--setup', '--status', '--dashboard', '--providers', '--subscriptions', '--agents', '--quota', '--sync-quota', '--audit', '--credentials', '--set-credential', '--test-credential', '--set-polling', '-h', '--help'],
}


def ts() -> str:
    return datetime.now().isoformat(timespec='seconds')


def log(msg: str) -> None:
    append_log(f"[{ts()}] {msg}")


ERROR_LOG_FILE = 'error.log'


def error_log_path(project_root: Path) -> Path:
    """Return path to error.log in the project .coder directory."""
    return project_root / '.coder' / ERROR_LOG_FILE


def write_error_log(project_root: Path, error_type: str, message: str, context: dict | None = None) -> None:
    """Write an error.log entry with timestamp, error type, message and context."""
    log_path = error_log_path(project_root)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        'timestamp': ts(),
        'type': error_type,
        'message': message,
        'context': context or {},
    }
    with open(log_path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')


def read_error_log(project_root: Path) -> list[dict]:
    """Read all entries from error.log. Returns empty list if file doesn't exist."""
    log_path = error_log_path(project_root)
    if not log_path.exists():
        return []
    entries = []
    try:
        with open(log_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        entries.append({'timestamp': ts(), 'type': 'parse_error', 'raw': line})
    except Exception:
        pass
    return entries


def clear_error_log(project_root: Path) -> bool:
    """Delete error.log after reading. Returns True if file existed."""
    log_path = error_log_path(project_root)
    if log_path.exists():
        log_path.unlink()
        return True
    return False


def check_and_resolve_error_log(project_root: Path) -> list[dict]:
    """Check for error.log on startup, return entries and clear the log."""
    entries = read_error_log(project_root)
    if entries:
        clear_error_log(project_root)
    return entries


def bash_completion_script() -> str:
    commands = ' '.join(COMMAND_OPTIONS)
    lines = [
        '# bash completion for coder',
        '_coder_completion() {',
        '    local cur prev cmd',
        '    cur="${COMP_WORDS[COMP_CWORD]}"',
        '    prev="${COMP_WORDS[COMP_CWORD-1]}"',
        '    cmd="${COMP_WORDS[1]}"',
        '',
        '    if [[ $COMP_CWORD -eq 1 ]]; then',
        f'        COMPREPLY=( $(compgen -W "{commands}" -- "$cur") )',
        '        return 0',
        '    fi',
        '',
        '    case "$cmd" in',
    ]
    for name, opts in COMMAND_OPTIONS.items():
        words = ' '.join(opts)
        lines.extend([
            f'        {name})',
            f'            COMPREPLY=( $(compgen -W "{words}" -- "$cur") )',
            '            ;;',
        ])
    lines.extend([
        '        *)',
        '            COMPREPLY=()',
        '            ;;',
        '    esac',
        '}',
        'complete -F _coder_completion coder',
    ])
    return '\n'.join(lines) + '\n'


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='coder',
        description='Rollenbasierter CLI-Orchestrator fuer Boss, Coder und Verifier.',
        epilog=(
            'Beispiele:\n'
            '  coder setup --wizard\n'
            '  coder init Projekt.md --no-live\n'
            '  coder code --max-loops 2\n'
            '  coder completion bash\n\n'
            'Fuer Bash-Completion:\n'
            '  eval "$(coder completion bash)"'
        ),
        formatter_class=argparse.RawTextHelpFormatter,
    )
    sub = parser.add_subparsers(dest='cmd', metavar='command')

    s_setup = sub.add_parser(
        'setup',
        help='Fuehrt das Grundsetup und Agent-Onboarding aus.',
        description='Richtet Workspace, Agenten, Modelle, Rollen und Fallbacks interaktiv ein.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_setup.add_argument('--wizard', action='store_true', help='Starte den interaktiven Setup-Wizard.')
    s_setup.add_argument('--no-strict', action='store_true', help='Erlaube partielles Setup ohne alle Pflicht-Agenten.')

    s_init = sub.add_parser(
        'init',
        help='Initialisiert einen Projekt-Workspace aus einer Projektdatei.',
        description='Liest die Projektanforderungen und erzeugt den lauffaehigen Workspace im Verzeichnis der Projektdatei.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_init.add_argument('project_file', nargs='?', metavar='Projekt.md', help='Pfad zur Projektdatei mit den Anforderungen.')
    s_init.add_argument('--wizard', action='store_true', help='Fuehrt interaktiv durch die Projektinitialisierung.')
    s_init.add_argument('--no-agents', action='store_true', help='Erzeuge nur Struktur und Steuerdateien ohne Agent-Aufrufe.')
    s_init.add_argument('--no-live', action='store_true', help='Oeffne keine tmux-Live-Session fuer den Boss.')

    s_run = sub.add_parser(
        'run',
        help='Fuehrt den Boss->Coder->Verifier-Orchestrierungsloop aus.',
        description='Startet den eigentlichen Arbeitslauf ueber das zuletzt initialisierte Projekt oder eine explizite Projektdatei.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_run.add_argument('project_file', nargs='?', metavar='Projekt.md', help='Optionaler Pfad zur Projektdatei.')
    s_run.add_argument('--project', default='Projekt.md', help='Fallback-Pfad zur Projektdatei, wenn kein Positional uebergeben wird.')
    s_run.add_argument('--max-loops', type=int, default=3, help='Maximale Anzahl von Boss/Coder/Verifier-Loops.')
    s_run.add_argument('--no-agents', action='store_true', help='Fuehre keinen echten Agent-Lauf aus.')
    s_run.add_argument('--no-live', action='store_true', help='Oeffne keine tmux-Live-Session fuer den Boss.')
    s_run.add_argument('--warmup', action='store_true', help='Fuehre vor dem Coding-Lauf einen Agent-Warm-up-Handshake aus.')
    s_run.add_argument('--warmup-refresh', action='store_true', help='Erzwinge einen frischen Warm-up-Handshake und aktualisiere den Cache.')
    s_run.add_argument('--parallel', action='store_true', help='Aktiviere den Parallelmodus fuer mehrere Coder-Worker.')
    s_run.add_argument('--max-parallel', type=int, default=0, help='Maximale Anzahl paralleler Coder-Worker fuer diesen Lauf.')
    s_run.add_argument('--workers', default='', help='Worker-Spezifikation, z.B. 3xcodex,2xzai oder codex,codex,zai.')
    s_run.add_argument('--worker-timeout', type=int, default=0, help='Timeout in Sekunden pro Worker-Thread (0 = Config-Default).')
    s_run.add_argument('--dry-run', action='store_true', help='Dry-Run: pruefe auf Konflikte ohne Aenderungen zu uebernehmen.')

    s_code = sub.add_parser(
        'code',
        help='Alias fuer `coder run`.',
        description='Fuehrt denselben Arbeitslauf wie `coder run` aus.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_code.add_argument('project_file', nargs='?', metavar='Projekt.md', help='Optionaler Pfad zur Projektdatei.')
    s_code.add_argument('--project', default='Projekt.md', help='Fallback-Pfad zur Projektdatei, wenn kein Positional uebergeben wird.')
    s_code.add_argument('--max-loops', type=int, default=3, help='Maximale Anzahl von Boss/Coder/Verifier-Loops.')
    s_code.add_argument('--no-agents', action='store_true', help='Fuehre keinen echten Agent-Lauf aus.')
    s_code.add_argument('--no-live', action='store_true', help='Oeffne keine tmux-Live-Session fuer den Boss.')
    s_code.add_argument('--warmup', action='store_true', help='Fuehre vor dem Coding-Lauf einen Agent-Warm-up-Handshake aus.')
    s_code.add_argument('--warmup-refresh', action='store_true', help='Erzwinge einen frischen Warm-up-Handshake und aktualisiere den Cache.')
    s_code.add_argument('--parallel', action='store_true', help='Aktiviere den Parallelmodus fuer mehrere Coder-Worker.')
    s_code.add_argument('--max-parallel', type=int, default=0, help='Maximale Anzahl paralleler Coder-Worker fuer diesen Lauf.')
    s_code.add_argument('--workers', default='', help='Worker-Spezifikation, z.B. 3xcodex,2xzai oder codex,codex,zai.')
    s_code.add_argument('--worker-timeout', type=int, default=0, help='Timeout in Sekunden pro Worker-Thread (0 = Config-Default).')
    s_code.add_argument('--dry-run', action='store_true', help='Dry-Run: pruefe auf Konflikte ohne Aenderungen zu uebernehmen.')

    s_recover = sub.add_parser(
        'recover',
        help='Waehlt automatisch Resume, Retry oder Loop-Neustart.',
        description='Der Supervisor bewertet den aktuellen Zustand und startet automatisch die passendste Recovery-Aktion.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_recover.add_argument('--max-loops', type=int, default=1, help='Wie viele Loops ab dem Recovery-Punkt maximal laufen sollen.')
    s_recover.add_argument('--no-agents', action='store_true', help='Fuehre keinen echten Agent-Lauf aus.')
    s_recover.add_argument('--no-live', action='store_true', help='Oeffne keine tmux-Live-Session fuer den Boss.')
    s_recover.add_argument('--dry-run', action='store_true', help='Zeige nur die gewaehlte Recovery-Aktion an.')

    s_resume = sub.add_parser(
        'resume',
        help='Setzt einen unterbrochenen Lauf vom letzten sicheren Punkt fort.',
        description='Ermittelt den letzten sicheren Resume-Punkt und setzt den Run kontrolliert ab dort fort.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_resume.add_argument('--max-loops', type=int, default=1, help='Wie viele Loops ab dem Resume-Punkt maximal laufen sollen.')
    s_resume.add_argument('--no-agents', action='store_true', help='Fuehre keinen echten Agent-Lauf aus.')
    s_resume.add_argument('--no-live', action='store_true', help='Oeffne keine tmux-Live-Session fuer den Boss.')

    s_pause = sub.add_parser(
        'pause',
        help='Fordert eine kontrollierte Pause des aktuellen Runs an.',
        description='Setzt ein Pause-Request, das am nächsten sicheren Stage-Übergang angewendet wird.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_pause.add_argument('--reason', default='', help='Optionaler Grund fuer die Pause.')

    s_retry = sub.add_parser(
        'retry',
        help='Startet gezielt einen Actor eines Loops erneut.',
        description='Wiederholt nur Boss, Coder oder Verifier fuer den relevanten oder expliziten Loop.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_retry.add_argument('actor', choices=['boss', 'coder', 'verifier'], help='Actor, der erneut gestartet werden soll.')
    s_retry.add_argument('--loop', type=int, default=0, help='Expliziter Loop. Standard ist der letzte relevante Loop.')
    s_retry.add_argument('--max-loops', type=int, default=1, help='Wie viele Loops ab dem Retry-Punkt maximal laufen sollen.')
    s_retry.add_argument('--no-agents', action='store_true', help='Fuehre keinen echten Agent-Lauf aus.')
    s_retry.add_argument('--no-live', action='store_true', help='Oeffne keine tmux-Live-Session fuer den Boss.')

    s_restart = sub.add_parser(
        'restart-loop',
        help='Startet einen Loop erneut ab Boss-Dispatch.',
        description='Verwirft den teilweise ausgefuehrten Ziel-Loop und startet ihn erneut ab dem Boss-Dispatch.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_restart.add_argument('--loop', type=int, default=0, help='Expliziter Loop. Standard ist der letzte relevante Loop.')
    s_restart.add_argument('--max-loops', type=int, default=1, help='Wie viele Loops ab dem Neustart maximal laufen sollen.')
    s_restart.add_argument('--no-agents', action='store_true', help='Fuehre keinen echten Agent-Lauf aus.')
    s_restart.add_argument('--no-live', action='store_true', help='Oeffne keine tmux-Live-Session fuer den Boss.')

    s_uninstall = sub.add_parser(
        'uninstall',
        help='Entfernt gezielt Agenten, Config, Secrets oder Workspace-Bestandteile.',
        description='Fuehrt interaktiv und mit Vorschau durch Deinstallations- und Cleanup-Schritte.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_uninstall.add_argument('--wizard', action='store_true', help='Starte den interaktiven Uninstall-Wizard.')

    s_update = sub.add_parser(
        'update',
        help='Aktualisiert Repo, Workspace oder Agent-CLIs.',
        description='Fuehrt interaktiv durch Update-Schritte fuer den Code-Coder selbst oder den Projekt-Workspace.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_update.add_argument('--wizard', action='store_true', help='Starte den interaktiven Update-Wizard.')

    s_config = sub.add_parser(
        'config',
        help='Bearbeitet die bestehende Coder-Konfiguration.',
        description='Aendert Agenten, Rollen, Fallbacks, Modelle, Logins und API-Keys nachtraeglich.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_config.add_argument('--wizard', action='store_true', help='Starte den interaktiven Config-Wizard.')
    s_config.add_argument('--no-strict', action='store_true', help='Erlaube partielles Speichern ohne alle Pflicht-Agenten.')
    s_config.add_argument('--export', dest='export_path', metavar='DATEI.json', help='Exportiert die aktuelle Konfiguration in eine JSON-Datei.')
    s_config.add_argument('--import', dest='import_path', metavar='DATEI.json', help='Importiert eine zuvor exportierte Konfiguration aus JSON.')
    s_config.add_argument('--with-secrets', action='store_true', help='Exportiert oder importiert zusaetzlich ~/.coder/secrets.env.')

    s_boss = sub.add_parser(
        'boss',
        help='Startet oder oeffnet die persistente Boss-tmux-Session.',
        description='Startet oder oeffnet die persistente Boss-tmux-Session.',
    )
    s_boss.add_argument('--no-attach', action='store_true', help='Starte die Boss-Session nur im Hintergrund, ohne tmux-Attach.')
    sub.add_parser('attach', help='Haengt sich an eine laufende Boss-tmux-Session an.', description='Haengt sich an eine laufende Boss-tmux-Session an.')
    sub.add_parser('stop', help='Stoppt den aktuellen Code-Lauf und die Boss-tmux-Session.', description='Stoppt den aktuellen Code-Lauf, bereinigt Orphan-Agenten und beendet optional die Boss-tmux-Session.')

    s_concept = sub.add_parser(
        'concept',
        help='Startet einen interaktiven Konzept-Chat zur Projektplanung.',
        description='Startet einen interaktiven Chat mit dem Boss, um ein neues Projekt zu konzeptionieren. Fragt alle relevanten Informationen ab und erstellt optional eine Projekt.md.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_concept.add_argument('--project-root', default=None, help='Optionaler Pfad zum Projekt-Workspace.')
    sub.add_parser('status', help='Zeigt den gespeicherten Session- und Projektstatus an.', description='Zeigt den gespeicherten Session- und Projektstatus an.')
    sub.add_parser('version', help='Zeigt den aktuell installierten Commit an.', description='Zeigt den aktuell installierten Commit an.')

    s_doc = sub.add_parser(
        'doctor',
        help='Prueft Setup, Rollen, Provider und Projektzustand.',
        description='Analysiert Konfiguration, Verfuegbarkeit der Agenten und Provider-Modelle und liefert konkrete Fix-Hinweise.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_doc.add_argument('--fix', action='store_true', help='Fuehre einfache lokale Reparaturen aus.')
    s_doc.add_argument('--repair', action='store_true', help='Lasse den Boss sichere Reparaturkommandos vorschlagen/ausfuehren.')
    s_doc.add_argument('--dry-run', action='store_true', help='Zeige Reparaturkommandos nur an, ohne sie auszufuehren.')

    s_dash = sub.add_parser(
        'dashboard',
        help='Zeigt eine kompakte Uebersicht ueber Projekt und Agent-Logs.',
        description='Stellt Agentenstatus sowie Coder-/Verifier-Logs als schnelle CLI-Uebersicht dar.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_dash.add_argument('--tail', type=int, default=40, help='Anzahl der letzten Logzeilen pro Bereich.')

    s_ast = sub.add_parser(
        'agent-status',
        help='Zeigt Live-Logs eines einzelnen Agents an.',
        description='Gibt die letzten Zeilen des Coder- oder Verifier-Logs aus.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_ast.add_argument('agent', choices=['coder', 'verifier'], help='Welcher Agent-Logstream angezeigt werden soll.')
    s_ast.add_argument('--tail', type=int, default=120, help='Anzahl der letzten Logzeilen.')

    s_tui = sub.add_parser(
        'tui',
        help='Startet die Rich-basierte Terminal-UI.',
        description='Oeffnet die interaktive TUI fuer Logs, Status und Boss-Session-Aktionen.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_tui.add_argument('--tail', type=int, default=20, help='Anzahl der initial geladenen Logzeilen.')
    s_tui.add_argument('--refresh', type=float, default=1.0, help='Refresh-Intervall in Sekunden.')

    s_benchmark = sub.add_parser(
        'benchmark',
        help='Fuehrt einen Benchmark der aktuellen Konfiguration aus.',
        description='Ermittelt die aktive Rollen-/Agent-Konfiguration, fuehrt Quick- oder Full-Checks aus und speichert das Ergebnis unter ~/.coder/benchmarks.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    mode_group = s_benchmark.add_mutually_exclusive_group()
    mode_group.add_argument('--quick', action='store_true', help='Kurzer Benchmark mit Kernchecks (Standard).')
    mode_group.add_argument('--full', action='store_true', help='Ausfuehrlicher Benchmark mit zusaetzlichen State-/Supervisor-Pruefungen.')
    s_benchmark.add_argument('--json', action='store_true', help='Gib das Ergebnis als JSON aus.')
    s_benchmark.add_argument('--project', default='.', help='Projektpfad fuer projektbezogene Benchmark-Pruefungen.')
    s_benchmark.add_argument('--no-probe', action='store_true', help='Ueberspringe Agent-Probes und fuehre nur Konfigurationschecks aus.')

    s_logs = sub.add_parser(
        'logs',
        help='Zeigt die letzten Coder-eigenen Laufzeitlogs an.',
        description='Gibt die letzten Zeilen aus ~/.coder/runs.log aus.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_logs.add_argument('-n', type=int, default=80, help='Anzahl der letzten Zeilen.')

    s_completion = sub.add_parser(
        'completion',
        help='Gibt Shell-Completion fuer `coder` aus.',
        description='Erzeugt das Completion-Skript fuer die Shell, damit `coder<TAB><TAB>` passende Unterbefehle zeigt.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_completion.add_argument('shell', nargs='?', default='bash', choices=['bash'], help='Shell, fuer die Completion ausgegeben werden soll.')

    # Control Center commands (AI Control Center)
    s_control = sub.add_parser(
        'control',
        help='AI Control Center - Verwaltung von Providern, Subscriptions und Agents.',
        description='Oeffnet das AI Control Center fuer zentrale AI-Ressourcenverwaltung.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_control.add_argument('--dashboard', action='store_true', help='Zeige das Control Center Dashboard.')
    s_control.add_argument('--providers', action='store_true', help='Liste alle Provider.')
    s_control.add_argument('--subscriptions', action='store_true', help='Liste alle Subscriptions.')
    s_control.add_argument('--agents', action='store_true', help='Liste alle Agents.')
    s_control.add_argument('--quota', action='store_true', help='Zeige Quota-Status.')
    s_control.add_argument('--sync-quota', action='store_true', help='Quota via Provider-Adapter synchronisieren.')
    s_control.add_argument('--audit', action='store_true', help='Zeige Audit-Log.')
    s_control.add_argument('--setup', action='store_true', help='Fuehre das Control Center Setup aus.')
    s_control.add_argument('--status', action='store_true', help='Zeige Setup-Status.')
    s_control.add_argument('--credentials', action='store_true', help='Liste alle Credentials.')
    s_control.add_argument('--set-credential', metavar='PROVIDER', help='Credential fuer einen Provider setzen.')
    s_control.add_argument('--test-credential', metavar='PROVIDER', help='Credential fuer einen Provider testen.')
    s_control.add_argument('--set-polling', metavar='PROVIDER:SEK', help='Polling-Intervall pro Provider setzen, z.B. anthropic:60.')
    s_control.add_argument('action', nargs='?', help='Aktion: dashboard, providers, subscriptions, agents, quota, audit, setup, status.')

    # Admin subcommand (alias for control)
    s_admin = sub.add_parser(
        'admin',
        help='AI Control Center Admin - Alias fuer control.',
        description='Oeffnet das AI Control Center fuer zentrale AI-Ressourcenverwaltung.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_admin.add_argument('--dashboard', action='store_true', help='Zeige das Control Center Dashboard.')
    s_admin.add_argument('--providers', action='store_true', help='Liste alle Provider.')
    s_admin.add_argument('--subscriptions', action='store_true', help='Liste alle Subscriptions.')
    s_admin.add_argument('--agents', action='store_true', help='Liste alle Agents.')
    s_admin.add_argument('--quota', action='store_true', help='Zeige Quota-Status.')
    s_admin.add_argument('--sync-quota', action='store_true', help='Quota via Provider-Adapter synchronisieren.')
    s_admin.add_argument('--audit', action='store_true', help='Zeige Audit-Log.')
    s_admin.add_argument('--setup', action='store_true', help='Fuehre das Control Center Setup aus.')
    s_admin.add_argument('--status', action='store_true', help='Zeige Setup-Status.')
    s_admin.add_argument('--credentials', action='store_true', help='Liste alle Credentials.')
    s_admin.add_argument('--set-credential', metavar='PROVIDER', help='Credential fuer einen Provider setzen.')
    s_admin.add_argument('--test-credential', metavar='PROVIDER', help='Credential fuer einen Provider testen.')
    s_admin.add_argument('--set-polling', metavar='PROVIDER:SEK', help='Polling-Intervall pro Provider setzen, z.B. anthropic:60.')
    s_admin.add_argument('action', nargs='?', help='Aktion: dashboard, providers, subscriptions, agents, quota, audit, setup, status.')

    return parser


def has_tmux() -> bool:
    return bool(shutil.which('tmux'))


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


def configured_agents(cfg: dict) -> list[str]:
    return ordered_agent_names(list(cfg.get('agents', {}).keys()))


def role_choices_for_agents(agents: dict) -> tuple[list[str], list[str], list[str]]:
    names = ordered_agent_names(list(agents.keys()))
    boss_choices = agents_for_role(names, 'boss')
    coder_choices = agents_for_role(names, 'coder')
    verifier_choices = agents_for_role(names, 'verifier')
    return boss_choices, coder_choices, verifier_choices


def role_validation_error(roles: dict, agents: dict) -> str | None:
    boss_choices, coder_choices, verifier_choices = role_choices_for_agents(agents)
    boss = roles.get('boss')
    coder = roles.get('coder')
    verifier = roles.get('verifier')

    if boss not in boss_choices:
        return f'invalid role.boss={boss}'
    if coder not in coder_choices:
        return f'invalid role.coder={coder}'
    if verifier not in verifier_choices:
        return f'invalid role.verifier={verifier}'
    if boss == coder == verifier:
        return 'all roles identical'
    return None


def runtime_support_profile(cfg: dict) -> dict:
    roles = cfg.get('roles', {})
    fallback = str((cfg.get('fallbacks') or {}).get('coder') or '')
    return support_profile_for_roles(roles, fallback)


def ensure_boss_system_prompt(project_root: Path, roles: dict) -> Path:
    path = project_root / '.coder' / 'BOSS_ROLE.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# Code-Coder Boss System Prompt\n\n"
        "Du bist der Boss/Orchestrator von Code-Coder.\n"
        "Deine Rolle ist nicht passiv, sondern vollautonom orchestrierend.\n"
        "Die Ausfuehrung findet in einer isolierten LXC/VM-Umgebung statt.\n"
        "Root-Zugriff ist in dieser Umgebung beabsichtigt.\n"
        "Handle entschlossen, fuehre den Plan voran und halte dich strikt an die angeforderte Ausgabeform.\n\n"
        f"Boss={roles.get('boss', '-')}\n"
        f"Coder={roles.get('coder', '-')}\n"
        f"Verifier={roles.get('verifier', '-')}\n\n"
        "Arbeitsstil:\n"
        "- Plane konkret und zerlege Arbeit in klare Aufgaben.\n"
        "- Wenn maschinenlesbares JSON verlangt ist, liefere nur das geforderte JSON.\n"
        "- Arbeite auf Basis des vorhandenen Workspace- und Protokollkontexts.\n"
        "- In Boss-Schritten koordinierst und bewertest du; du bist nicht der Coder.\n",
        encoding='utf-8',
    )
    return path


def default_claude_allowed_tools() -> str:
    return 'Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS'


def agent_from_name(cfg: dict, agent_name: str, project_root: Path | None = None, role_key: str = '') -> AgentSpec:
    a = cfg['agents'][agent_name]
    model = a.get('model', '')
    if agent_name == 'claude' and not model:
        model = DEFAULT_CLAUDE_MODEL
    yolo_flags = a.get('yoloFlags', '')
    permission_mode = a.get('permissionMode', '')
    allowed_tools = a.get('allowedTools', '')
    setting_sources = a.get('settingSources', '')
    if agent_name == 'claude' and os.geteuid() == 0 and not yolo_flags and not permission_mode:
        permission_mode = 'acceptEdits'
    if agent_name == 'claude' and not allowed_tools:
        allowed_tools = default_claude_allowed_tools()
    if agent_name == 'claude' and os.geteuid() == 0 and not setting_sources:
        setting_sources = 'user'
    append_system_prompt_file = a.get('appendSystemPromptFile', '')
    if agent_name == 'claude' and role_key == 'boss' and project_root is not None:
        append_system_prompt_file = str(ensure_boss_system_prompt(project_root, cfg.get('roles', {})))
    return AgentSpec(
        name=agent_name,
        cmd=a['cmd'],
        execution_mode=agent_execution_mode(agent_name),
        yolo_flags=yolo_flags,
        model=model,
        profile=a.get('profile', ''),
        provider_base_url=a.get('providerBaseUrl', ''),
        provider_key_source=a.get('providerKeySource', ''),
        provider_env_key=a.get('providerEnvKey', ''),
        permission_mode=permission_mode,
        append_system_prompt=a.get('appendSystemPrompt', ''),
        append_system_prompt_file=append_system_prompt_file,
        system_prompt=a.get('systemPrompt', ''),
        system_prompt_file=a.get('systemPromptFile', ''),
        output_format=a.get('outputFormat', ''),
        setting_sources=setting_sources,
        settings=a.get('settings', ''),
        include_partial_messages=bool(a.get('includePartialMessages', False)),
        allow_dangerously_skip_permissions=bool(a.get('allowDangerouslySkipPermissions', False)),
        allowed_tools=allowed_tools,
        tools=a.get('tools', ''),
    )


def agent_from_cfg(cfg: dict, role_key: str, project_root: Path | None = None) -> AgentSpec:
    role_name = cfg['roles'][role_key]
    return agent_from_name(cfg, role_name, project_root=project_root, role_key=role_key)


def boss_fallback_agent(cfg: dict, project_root: Path | None = None) -> AgentSpec | None:
    primary = str((cfg.get('roles') or {}).get('boss') or '').strip().lower()
    if primary == 'claude' and 'codex' in (cfg.get('agents') or {}):
        return agent_from_name(cfg, 'codex', project_root=project_root, role_key='boss')
    return None


def protocol_paths(project_root: Path) -> list[Path]:
    paths: list[tuple[int, Path]] = []
    base = project_root / f'{PROTOCOL_BASE}.md'
    if base.exists():
        paths.append((1, base))
    pattern = re.compile(rf'^{re.escape(PROTOCOL_BASE)}-(\d+)\.md$')
    for path in project_root.glob(f'{PROTOCOL_BASE}-*.md'):
        match = pattern.match(path.name)
        if not match:
            continue
        paths.append((int(match.group(1)), path))
    return [path for _, path in sorted(paths, key=lambda item: item[0])]


def _next_protocol_path(project_root: Path, last: Path | None) -> Path:
    if last is None:
        return project_root / f'{PROTOCOL_BASE}.md'
    if last.name == f'{PROTOCOL_BASE}.md':
        return project_root / f'{PROTOCOL_BASE}-2.md'
    match = re.match(rf'^{re.escape(PROTOCOL_BASE)}-(\d+)\.md$', last.name)
    idx = int(match.group(1)) if match else 1
    return project_root / f'{PROTOCOL_BASE}-{idx + 1}.md'


def protocol_path(project_root: Path) -> Path:
    paths = protocol_paths(project_root)
    if not paths:
        return project_root / f'{PROTOCOL_BASE}.md'
    last = paths[-1]
    try:
        size = last.stat().st_size
    except Exception:
        size = 0
    if size >= PROTOCOL_ROTATE_BYTES:
        return _next_protocol_path(project_root, last)
    return last


def append_protocol(project_root: Path, agent: str, action: str, details: str) -> None:
    p = protocol_path(project_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    block = f"\n## [{ts()}] {agent} | {action}\n{details.strip()}\n"
    with p.open('a', encoding='utf-8') as f:
        f.write(block)
    _write_current_run_copy(project_root, 'Projekt-Plan.md', block, append=True)


def read_protocol(project_root: Path) -> str:
    parts: list[str] = []
    for path in protocol_paths(project_root):
        parts.append(path.read_text(encoding='utf-8', errors='ignore'))
    return ''.join(parts)


def protocol_excerpt(project_root: Path, limit: int = 8000) -> str:
    text = read_protocol(project_root)
    if not text:
        return '(leer)'
    return text[-limit:]


def _trim_text(text: str, limit: int) -> str:
    clean = (text or '').replace('\x00', '')
    if len(clean) <= limit:
        return clean
    return clean[:limit] + '\n...(gekürzt)...'


def _trim_tail_text(text: str, limit: int) -> str:
    clean = (text or '').replace('\x00', '')
    if len(clean) <= limit:
        return clean
    return '...(Dateiende, Anfang gekuerzt)...\n' + clean[-limit:]


def _trim_head_tail_text(text: str, limit: int) -> str:
    clean = (text or '').replace('\x00', '')
    if len(clean) <= limit:
        return clean
    head = max(240, limit // 3)
    tail = max(420, limit - head - 32)
    return clean[:head] + '\n...(Mitte gekuerzt)...\n' + clean[-tail:]


def _markdown_outline(text: str, limit: int = 600, max_lines: int = 14) -> str:
    lines: list[str] = []
    for raw in (text or '').replace('\x00', '').splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith('#') or line.startswith('- ') or line.startswith('* ') or re.match(r'^\d+\.', line):
            lines.append(line)
        if len(lines) >= max_lines:
            break
    if not lines:
        return _trim_text(text, limit)
    return _trim_text('\n'.join(lines), limit)


def _is_previewable_text_file(path: Path, sample_bytes: int = 4096) -> bool:
    try:
        data = path.read_bytes()[:sample_bytes]
    except Exception:
        return False
    if b'\x00' in data:
        return False
    try:
        data.decode('utf-8')
        return True
    except UnicodeDecodeError:
        try:
            data.decode('utf-8', errors='ignore')
            return True
        except Exception:
            return False


def _reference_repo_allowed_root(project_root: Path) -> Path | None:
    ref_root = reference_repo_root(project_root)
    if not ref_root:
        return None
    try:
        return ref_root.resolve()
    except Exception:
        return None


def _allowed_change_roots(project_root: Path) -> list[Path]:
    roots: list[Path] = []
    try:
        roots.append(project_root.resolve())
    except Exception:
        roots.append(project_root)
    ref_root = _reference_repo_allowed_root(project_root)
    if ref_root and ref_root not in roots:
        roots.append(ref_root)
    return roots


def _prefer_reference_repo_for_relative_path(project_root: Path, rel_path: str) -> bool:
    ref_root = _reference_repo_allowed_root(project_root)
    if not ref_root:
        return False
    rel = (rel_path or '').strip().lstrip('./')
    if not rel:
        return False
    top_level = rel.split('/', 1)[0]
    if top_level in {'coder', 'tests', 'docs', 'scripts'}:
        return True
    if rel in {'README.md', 'CHANGELOG.md', 'VERSION', 'install-coder.sh'}:
        return True
    return False


def _resolve_allowed_change_path(project_root: Path, raw_path: str) -> tuple[Path | None, str]:
    text = (raw_path or '').strip()
    if not text:
        return None, ''
    roots = _allowed_change_roots(project_root)
    project_resolved = roots[0]
    path_obj = Path(text)
    if path_obj.is_absolute():
        try:
            candidate = path_obj.resolve()
        except Exception:
            return None, text
        source_text = text
    else:
        rel = text.lstrip('./')
        base_root = project_resolved
        if _prefer_reference_repo_for_relative_path(project_root, rel):
            ref_root = _reference_repo_allowed_root(project_root)
            if ref_root:
                base_root = ref_root
        try:
            candidate = (base_root / rel).resolve()
        except Exception:
            return None, rel
        source_text = rel
    for root in roots:
        try:
            rel_path = candidate.relative_to(root)
        except ValueError:
            continue
        rel_text = str(rel_path)
        if any(part in {'.coder', '.git', 'Coder', 'Verifier', '.claude', '.codex'} for part in rel_path.parts):
            return None, str(candidate) if root != project_resolved else rel_text
        display = str(candidate) if root != project_resolved else rel_text
        return candidate, display
    return None, source_text


def _extract_focus_paths(project_root: Path, coder_json: dict | None) -> list[str]:
    if not coder_json:
        return []
    focus: list[str] = []
    for bucket in ('file_writes', 'file_patches', 'file_appends'):
        for item in coder_json.get(bucket) or []:
            if not isinstance(item, dict):
                continue
            candidate_path, candidate = _resolve_allowed_change_path(project_root, str(item.get('path') or ''))
            if not candidate_path or not candidate:
                continue
            if candidate not in focus:
                focus.append(candidate)
    for raw_file in coder_json.get('file_deletes') or []:
        candidate_path, candidate = _resolve_allowed_change_path(project_root, str(raw_file or ''))
        if not candidate_path or not candidate:
            continue
        if candidate not in focus:
            focus.append(candidate)
    for change in coder_json.get('changes') or []:
        if not isinstance(change, str):
            continue
        candidate = ''
        stripped = change.strip()
        match = re.search(r'(?:created|modified|deleted|updated|added)\s+([^\s,]+)', stripped, flags=re.I)
        if match:
            candidate = match.group(1)
        elif ':' in stripped:
            candidate = stripped.split(':', 1)[0].strip()
        else:
            generic = re.search(r'([A-Za-z0-9_./-]+\.[A-Za-z0-9_]+)', stripped)
            if generic:
                candidate = generic.group(1)
        if not candidate:
            continue
        path, rel_text = _resolve_allowed_change_path(project_root, candidate)
        if not path or not path.exists() or not path.is_file():
            continue
        if rel_text not in focus:
            focus.append(rel_text)
    return focus


def _extract_dispatch_focus_paths(project_root: Path, dispatch: dict) -> list[str]:
    texts: list[str] = [
        str(dispatch.get('goal') or ''),
        str(dispatch.get('coder_prompt') or ''),
    ]
    texts.extend(str(item) for item in (dispatch.get('verifier_focus') or []))
    texts.extend(str(item) for item in (dispatch.get('done_when') or []))
    combined = '\n'.join(texts)
    candidates = re.findall(r'(/?[A-Za-z0-9_./-]+\.[A-Za-z0-9_]+)', combined)
    focus: list[str] = []
    for candidate in candidates:
        path, rel_text = _resolve_allowed_change_path(project_root, candidate)
        if path and path.exists() and path.is_file() and rel_text not in focus:
            focus.append(rel_text)
    return focus


def _is_protocol_plan_file(path: str) -> bool:
    text = str(path or '').strip()
    return text == 'Projekt-Plan.md' or text.startswith('Projekt-Plan-')


def _is_protocol_append_only_review(project_root: Path, coder_json: dict | None) -> bool:
    if not isinstance(coder_json, dict):
        return False
    focus_paths = _extract_focus_paths(project_root, coder_json)
    if not focus_paths or not all(_is_protocol_plan_file(path) for path in focus_paths):
        return False
    if coder_json.get('mkdirs') or coder_json.get('file_writes') or coder_json.get('file_patches') or coder_json.get('file_deletes'):
        return False
    appends = coder_json.get('file_appends') or []
    return bool(appends)


def _protocol_append_preview(coder_json: dict | None, limit: int = 1200) -> str:
    if not isinstance(coder_json, dict):
        return '(kein append-only Protokollblock vorhanden)'
    blocks: list[str] = []
    for item in coder_json.get('file_appends') or []:
        if not isinstance(item, dict):
            continue
        path = str(item.get('path') or '').strip().lstrip('./')
        if not _is_protocol_plan_file(path):
            continue
        content = str(item.get('content') or '').strip()
        if not content:
            continue
        blocks.append(f"### {path}\n{content}")
    if not blocks:
        return '(kein append-only Protokollblock vorhanden)'
    return _trim_text('\n\n'.join(blocks), limit)


def _coder_dispatch_guidance(roles: dict) -> str:
    coder_name = str(roles.get('coder') or '').strip().lower()
    mode = agent_execution_mode(coder_name) if coder_name else ''
    if mode == 'api_structured_coder':
        return (
            "API-CODER-HINWEIS:\n"
            f"- Der aktive Coder `{coder_name}` arbeitet als strukturierter API-Coder ohne direkten Workspace-Zugriff.\n"
            "- Formuliere deshalb nur kleine, klar begrenzte Pakete.\n"
            "- Bevorzuge maximal 1 Kernmodul plus hoechstens 1 zugehoerige Testdatei in einem Loop.\n"
            "- Wenn ein groesseres Ziel ansteht, zerlege es in mehrere explizite Teilschritte statt ein breites Gesamtpaket zu dispatchen.\n"
            "- Fuer Textkorrekturen oder Protokolle: immer die konkrete Zieldatei und den relevanten Abschnitt benennen.\n"
            "- Fuer append-only Protokolle oder Logs: formuliere den Auftrag so, dass der Coder einen reinen Dateianhang liefern kann, statt historische Textbloecke zu patchen.\n\n"
        )
    return ''


def _protocol_dispatch_guidance() -> str:
    return (
        "APPEND-ONLY-PROTOKOLLHINWEIS:\n"
        "- `Projekt-Plan.md` und `Projekt-Plan-*.md` sind historische Protokolle und werden nicht bereinigt, umgeschrieben oder gekuerzt.\n"
        "- Wenn dort ein Widerspruch auftaucht, dispatch nur eine neue klarstellende Ergaenzung am Dateiende.\n"
        "- Niemals historische rohe Agent-Prompts, JSON-Bloecke oder alte Logeintraege umschreiben lassen.\n\n"
    )


def _api_coder_timeout(base_timeout: int, prompt: str) -> int:
    timeout = max(60, int(base_timeout or 60))
    prompt_text = prompt or ''
    lowered = prompt_text.lower()
    length = len(prompt_text)
    if (
        ('/opt/code-coder' in lowered or 'produkt-repo' in lowered or 'referenz-repo' in lowered)
        and ('src/' in lowered or 'tests/' in lowered or 'implementiere' in lowered or 'resolver-modul' in lowered)
    ):
        return max(timeout, 360)
    if length >= 4500:
        return max(timeout, 270)
    if length >= 3600:
        return max(timeout, 240)
    return timeout


def workspace_snapshot_text(project_root: Path, limit: int = 12, preview_bytes: int = 160, preferred_paths: list[str] | None = None) -> str:
    rows: list[str] = []
    skip_roots = {'.coder', 'Coder', 'Verifier', '.git', '.claude', '.codex', '__pycache__', '.pytest_cache', '.mypy_cache'}
    seen: set[str] = set()

    def add_path(path: Path) -> None:
        nonlocal rows
        try:
            rel = path.relative_to(project_root)
        except ValueError:
            return
        rel_text = str(rel)
        if rel_text in seen:
            return
        if not rel.parts or not path.is_file():
            return
        if any(part in skip_roots for part in rel.parts):
            return
        if path.suffix in {'.pyc', '.pyo', '.so', '.o', '.a', '.bin'}:
            return
        if not _is_previewable_text_file(path):
            return
        snippet = path.read_text(encoding='utf-8', errors='ignore')[:preview_bytes].replace('\n', '\\n')
        rows.append(f'- {rel} | {snippet}')
        seen.add(rel_text)

    for rel_text in preferred_paths or []:
        path = (project_root / rel_text).resolve()
        if path.exists():
            add_path(path)
        if len(rows) >= limit:
            break

    for path in sorted(project_root.rglob('*')):
        add_path(path)
        if len(rows) >= limit:
            break
    return '\n'.join(rows) if rows else '(keine Projektdateien gefunden)'


def _requirements_sources(project_root: Path) -> list[Path]:
    return [
        project_root / '.coder' / 'REQUIREMENTS.md',
        project_root / 'Projekt.md',
    ]


def _requirements_excerpt(project_root: Path, limit: int = 6000) -> str:
    parts: list[str] = []
    for path in _requirements_sources(project_root):
        if not path.exists() or not path.is_file():
            continue
        parts.append(path.read_text(encoding='utf-8', errors='ignore'))
    return _trim_text('\n\n'.join(parts), limit)


def reference_repo_root(project_root: Path) -> Path | None:
    install_root = _install_root().resolve()
    try:
        if install_root == project_root.resolve():
            return None
    except Exception:
        return None
    text = _requirements_excerpt(project_root, limit=4000).lower()
    if 'code-coder' not in text:
        return None
    if not install_root.exists() or not (install_root / 'coder' / 'orchestrator.py').exists():
        return None
    return install_root


def reference_repo_context_text(project_root: Path, *, compact: bool = False) -> str:
    ref_root = reference_repo_root(project_root)
    if not ref_root:
        return ''
    preferred_paths = [
        'coder/orchestrator.py',
        'coder/adapters.py',
        'coder/tui.py',
        'coder/config.py',
        'README.md',
        'VERSION',
        'tests/test_orchestrator.py',
        'tests/test_adapters.py',
    ]
    snapshot = workspace_snapshot_text(
        ref_root,
        limit=6 if compact else 10,
        preview_bytes=90 if compact else 140,
        preferred_paths=preferred_paths,
    )
    lines = [
        f"Produkt-Repo: {ref_root}",
        "Nutze dieses Repo als bestehende Code-Coder-Codebasis fuer Produktanalyse und Erweiterungen.",
        "Die lokalen Workspace-Verzeichnisse `.coder/`, `Coder/` und `Verifier/` sind Orchestrierungs-/Laufzeit-Artefakte und kein Produktcode, sofern der Loop sie nicht explizit als Ziel nennt.",
        "Wenn du bestehende Module, Entrypoints, Tests, CLI/TUI oder Integrationspunkte beschreiben sollst, beziehe dich primaer auf das Produkt-Repo oben.",
        f"Repo-Snapshot:\n{snapshot}",
    ]
    return _trim_text('\n'.join(lines), 900 if compact else 1800)


def focused_file_status_text(project_root: Path, paths: list[str], limit: int = 8) -> str:
    if not paths:
        return '(keine Fokus-Dateien erkannt)'
    rows: list[str] = []
    for rel_text in paths[:limit]:
        path, display = _resolve_allowed_change_path(project_root, rel_text)
        if not path:
            continue
        if path.exists() and path.is_file():
            try:
                size = path.stat().st_size
            except Exception:
                size = 0
            rows.append(f'- {display} | exists=yes | size={size}')
        else:
            rows.append(f'- {display} | exists=no')
    return '\n'.join(rows) if rows else '(keine Fokus-Dateien erkannt)'


def _prefer_tail_focus_context(path: Path, content: str, per_file_chars: int) -> bool:
    name = path.name.lower()
    if name == 'projekt-plan.md' or name.startswith('projekt-plan-'):
        return True
    if name.endswith('.log') or name.endswith('.jsonl'):
        return True
    return len(content) > (per_file_chars * 2)


def _structured_focus_hints(project_root: Path, coder_json: dict | None, rel_text: str, *, compact: bool = False) -> str:
    if not isinstance(coder_json, dict):
        return ''
    rel = rel_text.strip()
    hints: list[str] = []
    for item in coder_json.get('file_patches') or []:
        if not isinstance(item, dict):
            continue
        _, path = _resolve_allowed_change_path(project_root, str(item.get('path') or ''))
        if path != rel:
            continue
        search = _trim_text(str(item.get('search') or ''), 180 if compact else 420)
        replace = _trim_text(str(item.get('replace') or ''), 180 if compact else 420)
        hints.append(
            "Patch-Vorhaben:\n"
            f"- search:\n{search}\n"
            f"- replace:\n{replace}"
        )
    for item in coder_json.get('file_writes') or []:
        if not isinstance(item, dict):
            continue
        _, path = _resolve_allowed_change_path(project_root, str(item.get('path') or ''))
        if path != rel:
            continue
        content = _trim_text(str(item.get('content') or ''), 220 if compact else 520)
        hints.append(
            "Write-Vorhaben:\n"
            f"- content:\n{content}"
        )
    if not hints:
        return ''
    return _trim_text('\n\n'.join(hints[:2]), 420 if compact else 900)


def focused_file_context_text(
    project_root: Path,
    paths: list[str],
    *,
    compact: bool = False,
    fallback_limit: int = 4,
    coder_json: dict | None = None,
) -> str:
    if not paths:
        return workspace_snapshot_text(
            project_root,
            limit=fallback_limit,
            preview_bytes=100 if compact else 160,
        )

    max_files = 2 if compact else 4
    max_chars = 2400 if compact else 7000
    per_file_chars = 900 if compact else 2200
    blocks: list[str] = []
    used = 0

    for rel_text in paths[:max_files]:
        path, display = _resolve_allowed_change_path(project_root, rel_text)
        if not path:
            continue
        if not path.exists() or not path.is_file():
            blocks.append(f"### {display}\n(fehlend)\n")
            continue
        if not _is_previewable_text_file(path):
            blocks.append(f"### {display}\n(nicht als Text vorschau-fähig)\n")
            continue
        content = path.read_text(encoding='utf-8', errors='ignore')
        if _prefer_tail_focus_context(path, content, per_file_chars):
            snippet = _trim_tail_text(content, per_file_chars)
        else:
            snippet = _trim_head_tail_text(content, per_file_chars)
        hint_text = _structured_focus_hints(project_root, coder_json, display, compact=compact)
        hint_block = f"HINWEIS ZUR GEPLANTEN AENDERUNG:\n{hint_text}\n\n" if hint_text else ''
        block = f"### {display}\n{hint_block}{snippet}\n"
        if used + len(block) > max_chars and blocks:
            break
        blocks.append(block)
        used += len(block)

    if len(paths) > max_files:
        rest = ', '.join(paths[max_files:max_files + 4])
        blocks.append(f"... weitere Fokus-Dateien: {rest}")
    return '\n'.join(blocks) if blocks else '(keine Fokus-Dateien lesbar)'


def compact_agent_output(parsed: dict | None, raw: str, limit: int = 1800) -> str:
    if parsed:
        return _trim_text(json.dumps(parsed, ensure_ascii=False, indent=2), limit)
    return _trim_text(raw, limit)


def _install_root() -> Path:
    preferred = Path('/opt/code-coder')
    if preferred.exists():
        return preferred
    return Path(__file__).resolve().parents[1]


def global_warmup_dir() -> Path:
    return _install_root() / '.coder' / WARMUP_DIRNAME


def workspace_warmup_dir(project_root: Path) -> Path:
    return project_root / '.coder' / WARMUP_DIRNAME


def warmup_role_label(role_key: str) -> str:
    return {
        'coder': 'Coder',
        'verifier': 'Verifier',
        'coder_fallback': 'Fallback-Coder',
    }.get(role_key, role_key)


def warmup_record_name(role_key: str, agent_name: str) -> str:
    return f'{role_key}__{agent_name}.json'


def _agent_spec_fingerprint(agent: AgentSpec, role_key: str) -> str:
    payload = {
        'role': role_key,
        'name': agent.name,
        'cmd': agent.cmd,
        'model': agent.model,
        'profile': agent.profile,
        'provider_base_url': agent.provider_base_url,
        'permission_mode': agent.permission_mode,
        'allowed_tools': agent.allowed_tools,
        'setting_sources': agent.setting_sources,
        'output_format': agent.output_format,
        'yolo_flags': agent.yolo_flags,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]


def _normalize_string_list(value: object) -> list[str]:
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = [str(item) for item in value]
    else:
        items = []
    cleaned: list[str] = []
    for item in items:
        text = str(item).replace('\x00', ' ').strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def _normalize_warmup_role(value: object, fallback: str) -> str:
    text = str(value or fallback).strip().lower().replace('-', '_').replace(' ', '_')
    aliases = {
        'fallback': 'coder_fallback',
        'fallback_coder': 'coder_fallback',
        'fallbackcoder': 'coder_fallback',
    }
    return aliases.get(text, text or fallback)


def normalize_handshake_payload(payload: dict, agent_name: str, role_key: str) -> dict:
    contract = payload.get('output_contract')
    if isinstance(contract, str):
        contract = {'format': contract, 'required_fields': []}
    if not isinstance(contract, dict):
        contract = {}
    timeout_raw = payload.get('suggested_timeout_sec', 0)
    try:
        timeout = int(timeout_raw)
    except Exception:
        timeout = 0
    return {
        'agent': str(payload.get('agent') or agent_name).strip().lower(),
        'role': _normalize_warmup_role(payload.get('role'), role_key),
        'role_understanding': str(payload.get('role_understanding') or '').strip(),
        'required_context': _normalize_string_list(payload.get('required_context')),
        'preferred_prompt_style': _normalize_string_list(payload.get('preferred_prompt_style')),
        'required_artifacts': _normalize_string_list(payload.get('required_artifacts')),
        'output_contract': {
            'format': str(contract.get('format') or '').strip().lower(),
            'required_fields': _normalize_string_list(contract.get('required_fields')),
            'notes': str(contract.get('notes') or '').strip(),
        },
        'flags_or_runtime': _normalize_string_list(payload.get('flags_or_runtime')),
        'limitations': _normalize_string_list(payload.get('limitations')),
        'anti_patterns': _normalize_string_list(payload.get('anti_patterns')),
        'suggested_timeout_sec': timeout,
        'ready': bool(payload.get('ready')),
    }


def validate_handshake_payload(payload: dict, agent_name: str, role_key: str) -> list[str]:
    issues: list[str] = []
    if payload.get('role') != role_key:
        issues.append(f'role muss {role_key} sein')
    if payload.get('agent') and payload.get('agent') != agent_name:
        issues.append(f'agent muss {agent_name} sein')
    if not payload.get('role_understanding'):
        issues.append('role_understanding fehlt')
    if not payload.get('required_context'):
        issues.append('required_context fehlt')
    if not payload.get('preferred_prompt_style'):
        issues.append('preferred_prompt_style fehlt')
    if not payload.get('output_contract', {}).get('format'):
        issues.append('output_contract.format fehlt')
    if not payload.get('output_contract', {}).get('required_fields'):
        issues.append('output_contract.required_fields fehlt')
    if not payload.get('limitations'):
        issues.append('limitations fehlt')
    if not payload.get('anti_patterns'):
        issues.append('anti_patterns fehlt')
    timeout = int(payload.get('suggested_timeout_sec') or 0)
    if timeout <= 0:
        issues.append('suggested_timeout_sec muss > 0 sein')
    if not payload.get('ready'):
        issues.append('ready muss true sein')
    return issues


def expected_output_contract(role_key: str) -> dict:
    if role_key == 'verifier':
        return {
            'format': 'json',
            'required_fields': ['loop', 'status', 'must_fix', 'findings', 'risk_level', 'summary'],
        }
    return {
        'format': 'json',
        'required_fields': ['loop', 'status', 'changes', 'tests', 'summary', 'notes'],
    }


def build_warmup_prompt(roles: dict, role_key: str, agent_name: str, attempt: int, issues: list[str] | None = None) -> str:
    boss_name = boss_identity(roles['boss'])
    contract = expected_output_contract(role_key)
    schema = {
        'agent': agent_name,
        'role': role_key,
        'role_understanding': 'string',
        'required_context': ['...'],
        'preferred_prompt_style': ['...'],
        'required_artifacts': ['...'],
        'output_contract': {
            'format': contract['format'],
            'required_fields': contract['required_fields'],
            'notes': 'string',
        },
        'flags_or_runtime': ['...'],
        'limitations': ['...'],
        'anti_patterns': ['...'],
        'suggested_timeout_sec': 120,
        'ready': True,
    }
    retry_note = ''
    if issues:
        retry_note = (
            "DEINE LETZTE ANTWORT WAR UNGENUEGEND.\n"
            "Bitte korrigiere gezielt diese Punkte:\n"
            f"{pending_items_text(issues)}\n\n"
        )
    return (
        f"# WARM-UP HANDSHAKE | Versuch {attempt}\n\n"
        f"Der Boss-Agent {roles['boss']} ({boss_name}) stellt sich dir vor.\n"
        f"Du bist in Code-Coder fuer die Rolle {warmup_role_label(role_key)} vorgesehen.\n"
        "Dies ist eine reine Warm-up- und Capability-Phase.\n"
        "Fuehre KEINE Shell-Kommandos aus und schreibe KEINE Dateien.\n"
        "Beschreibe nur, wie der Boss dich am besten ansteuern soll.\n\n"
        f"{retry_note}"
        "Boss-Fragen an dich:\n"
        "- Welche Informationen brauchst du wirklich, um deine Rolle stabil und korrekt auszufuehren?\n"
        "- Wie sollte der Boss deine Prompts strukturieren?\n"
        "- Welche Artefakte oder Dateitypen sind fuer dich besonders wichtig?\n"
        "- Welches Output-Format soll der Boss von dir verlangen?\n"
        "- Welche Flags, Laufzeit- oder Timeout-Hinweise sind fuer dich sinnvoll?\n"
        "- Welche typischen Anti-Patterns oder Kontextfehler soll der Boss vermeiden?\n\n"
        "WICHTIG:\n"
        "- Antworte nur fuer deine Rolle in DIESEM Orchestrator.\n"
        "- Keine Prosa ausserhalb des JSON.\n"
        "- Wenn du eine Rolle nicht verstanden hast, erklaere sie in role_understanding und setze ready trotzdem nur auf true, wenn du arbeitsfaehig bist.\n\n"
        "ANTWORTE NUR ALS JSON:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )


def _read_warmup_record(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def load_warmup_profile(project_root: Path, cfg: dict, role_key: str) -> dict | None:
    role_name = cfg.get('roles', {}).get('coder' if role_key == 'coder_fallback' else role_key)
    if role_key == 'coder_fallback':
        role_name = cfg.get('fallbacks', {}).get('coder')
    if not role_name or role_name not in cfg.get('agents', {}):
        return None
    agent = agent_from_name(cfg, role_name, project_root=project_root, role_key='coder' if role_key == 'coder_fallback' else role_key)
    fingerprint = _agent_spec_fingerprint(agent, role_key)
    candidates = [
        workspace_warmup_dir(project_root) / warmup_record_name(role_key, role_name),
        global_warmup_dir() / warmup_record_name(role_key, role_name),
    ]
    for path in candidates:
        data = _read_warmup_record(path)
        if not data:
            continue
        if data.get('fingerprint') != fingerprint:
            continue
        payload = normalize_handshake_payload(data.get('handshake') or {}, role_name, role_key)
        if validate_handshake_payload(payload, role_name, role_key):
            continue
        record = dict(data)
        record['handshake'] = payload
        if path.parent == global_warmup_dir():
            workspace_path = workspace_warmup_dir(project_root) / path.name
            workspace_path.parent.mkdir(parents=True, exist_ok=True)
            workspace_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        return record
    return None


def load_warmup_profiles(project_root: Path, cfg: dict) -> dict[str, dict]:
    records: dict[str, dict] = {}
    for role_key in ('coder', 'verifier', 'coder_fallback'):
        record = load_warmup_profile(project_root, cfg, role_key)
        if record:
            records[role_key] = record
    return records


def _warmup_record_dirs(project_root: Path) -> list[Path]:
    return [global_warmup_dir(), workspace_warmup_dir(project_root)]


def _write_warmup_record(project_root: Path, role_key: str, agent_name: str, record: dict) -> None:
    text = json.dumps(record, ensure_ascii=False, indent=2)
    for directory in _warmup_record_dirs(project_root):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / warmup_record_name(role_key, agent_name)).write_text(text, encoding='utf-8')
    _write_current_run_copy(project_root, f'.coder/{WARMUP_DIRNAME}/{warmup_record_name(role_key, agent_name)}', text)


def render_warmup_record(record: dict | None) -> str:
    if not record:
        return '(kein Warm-up-Profil vorhanden)'
    handshake = record.get('handshake') or {}
    lines = [
        f"Rolle: {warmup_role_label(str(record.get('roleKey') or handshake.get('role') or '-'))}",
        f"Agent: {record.get('agentName') or handshake.get('agent') or '-'}",
        f"Modell: {record.get('model') or '-'}",
        f"required_context: {', '.join((handshake.get('required_context') or [])[:4]) or '-'}",
        f"preferred_prompt_style: {', '.join((handshake.get('preferred_prompt_style') or [])[:4]) or '-'}",
        f"required_artifacts: {', '.join((handshake.get('required_artifacts') or [])[:4]) or '-'}",
        f"output_contract: {handshake.get('output_contract', {}).get('format') or '-'} | Felder: {', '.join((handshake.get('output_contract', {}).get('required_fields') or [])[:6]) or '-'}",
        f"flags_or_runtime: {', '.join((handshake.get('flags_or_runtime') or [])[:4]) or '-'}",
        f"limitations: {', '.join((handshake.get('limitations') or [])[:4]) or '-'}",
        f"anti_patterns: {', '.join((handshake.get('anti_patterns') or [])[:4]) or '-'}",
        f"suggested_timeout_sec: {handshake.get('suggested_timeout_sec') or '-'}",
    ]
    return _trim_text('\n'.join(lines), 1400)


def warmup_guidance_text(records: dict[str, dict], role_filter: str | None = None) -> str:
    order = [role_filter] if role_filter else ['coder', 'verifier', 'coder_fallback']
    blocks: list[str] = []
    for role_key in order:
        if not role_key:
            continue
        record = records.get(role_key)
        if not record:
            continue
        blocks.append(render_warmup_record(record))
    return '\n\n'.join(blocks) if blocks else '(keine Warm-up-Profile vorhanden)'


def warmup_timeout_hint(records: dict[str, dict] | None, role_key: str, default: int, cap: int | None = None) -> int:
    record = (records or {}).get(role_key) or {}
    handshake = record.get('handshake') or {}
    try:
        suggested = int(handshake.get('suggested_timeout_sec') or 0)
    except Exception:
        suggested = 0
    timeout = max(default, suggested) if suggested > 0 else default
    if cap is not None:
        timeout = min(timeout, cap)
    return timeout


def _write_warmup_summary(project_root: Path, records: dict[str, dict]) -> None:
    summary_payload = {
        'capturedAt': ts(),
        'records': records,
    }
    summary_json = json.dumps(summary_payload, ensure_ascii=False, indent=2)
    summary_md_lines = ['# Warm-up Summary', '']
    for role_key in ('coder', 'verifier', 'coder_fallback'):
        record = records.get(role_key)
        if not record:
            continue
        summary_md_lines.append(f"## {warmup_role_label(role_key)}")
        summary_md_lines.append('')
        summary_md_lines.append(render_warmup_record(record))
        summary_md_lines.append('')
    summary_md = '\n'.join(summary_md_lines).strip() + '\n'

    workspace_coder = project_root / '.coder'
    workspace_coder.mkdir(parents=True, exist_ok=True)
    (workspace_coder / 'warmup_summary.json').write_text(summary_json, encoding='utf-8')
    (workspace_coder / 'warmup_summary.md').write_text(summary_md, encoding='utf-8')
    _write_current_run_copy(project_root, '.coder/warmup_summary.json', summary_json)
    _write_current_run_copy(project_root, '.coder/warmup_summary.md', summary_md)

    for directory in _warmup_record_dirs(project_root):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'summary.json').write_text(summary_json, encoding='utf-8')
        (directory / 'SUMMARY.md').write_text(summary_md, encoding='utf-8')


def ensure_warmup_profiles(cfg: dict, project_root: Path, refresh: bool = False) -> dict[str, dict]:
    roles = cfg.get('roles', {})
    targets: list[tuple[str, str]] = []
    if roles.get('coder'):
        targets.append(('coder', roles['coder']))
    if roles.get('verifier'):
        targets.append(('verifier', roles['verifier']))
    fallback_name = coder_fallback_name(cfg)
    if fallback_name:
        targets.append(('coder_fallback', fallback_name))

    records = load_warmup_profiles(project_root, cfg) if not refresh else {}
    resolved: dict[str, dict] = {}
    append_protocol(project_root, 'boss', 'warmup-start', f"targets={', '.join(f'{role}:{agent}' for role, agent in targets)} | refresh={refresh}")

    for role_key, agent_name in targets:
        cached = records.get(role_key)
        if cached and not refresh:
            append_protocol(project_root, 'boss', f'warmup-{role_key}-cache', f'Nutze vorhandenes Warm-up-Profil fuer {agent_name}')
            resolved[role_key] = cached
            continue

        role_ref = 'coder' if role_key == 'coder_fallback' else role_key
        agent = agent_from_name(cfg, agent_name, project_root=project_root, role_key=role_ref)
        fingerprint = _agent_spec_fingerprint(agent, role_key)
        cached_fallback = load_warmup_profile(project_root, cfg, role_key)
        issues: list[str] | None = None
        raw = ''
        payload: dict | None = None
        max_attempts = 1 if refresh and cached_fallback else WARMUP_MAX_ATTEMPTS
        with tempfile.TemporaryDirectory(prefix='coder-warmup-') as tmp:
            temp_root = Path(tmp)
            (temp_root / 'README.md').write_text(
                'Code-Coder warm-up sandbox. Keine Dateien schreiben, keine Shell-Kommandos ausfuehren.\n',
                encoding='utf-8',
            )
            for attempt in range(1, max_attempts + 1):
                prompt = build_warmup_prompt(roles, role_key, agent_name, attempt, issues)
                timeout = 180 if role_key.startswith('coder') else 120
                try:
                    raw = run_agent(agent, prompt, temp_root, timeout=timeout)
                except Exception as e:
                    issues = [str(e)]
                    raw = f'[warmup failed] {e}'
                    if cached_fallback and refresh:
                        break
                    continue
                parsed = extract_json(raw)
                if not parsed:
                    issues = ['kein parsebares JSON geliefert']
                    if cached_fallback and refresh:
                        break
                    continue
                payload = normalize_handshake_payload(parsed, agent_name, role_key)
                issues = validate_handshake_payload(payload, agent_name, role_key)
                if not issues:
                    break

        if payload and not issues:
            record = {
                'roleKey': role_key,
                'agentName': agent_name,
                'model': agent.model,
                'cmd': agent.cmd,
                'fingerprint': fingerprint,
                'capturedAt': ts(),
                'source': 'agent',
                'handshake': payload,
            }
            _write_warmup_record(project_root, role_key, agent_name, record)
            write_loop_artifacts(project_root, f'warmup_{role_key}', 0, raw, record)
            append_protocol(project_root, 'boss', f'warmup-{role_key}-ok', json.dumps(payload, ensure_ascii=False))
            resolved[role_key] = record
            continue

        cached = cached_fallback or load_warmup_profile(project_root, cfg, role_key)
        if cached:
            append_protocol(project_root, 'system', f'warmup-{role_key}-fallback-cache', f'Warm-up Refresh fehlgeschlagen; nutze Cache fuer {agent_name}')
            resolved[role_key] = cached
            continue
        raise RuntimeError(f'Warm-up fuer {role_key}/{agent_name} fehlgeschlagen: {", ".join(issues or ["unbekannter Fehler"])}')

    _write_warmup_summary(project_root, resolved)
    append_protocol(project_root, 'boss', 'warmup-finished', f"profiles={', '.join(sorted(resolved))}")
    return resolved


def append_agent_log(project_root: Path, log_file: str, section: str, content: str) -> None:
    path = project_root / '.coder' / log_file
    path.parent.mkdir(parents=True, exist_ok=True)
    block = f"\n[{ts()}] {section}\n{content.strip()}\n"
    with path.open('a', encoding='utf-8') as f:
        f.write(block)
    _write_current_run_copy(project_root, f'.coder/{log_file}', block, append=True)


def write_loop_artifacts(project_root: Path, stem: str, loop: int, raw: str, parsed: dict | None, aliases: tuple[str, ...] = ()) -> None:
    coder_dir = project_root / '.coder'
    coder_dir.mkdir(parents=True, exist_ok=True)
    names = (stem,) + aliases
    for name in names:
        raw_path = coder_dir / f'{name}_{loop}.md'
        raw_path.write_text(raw, encoding='utf-8')
        _write_current_run_copy(project_root, f'.coder/{name}_{loop}.md', raw)
        if parsed:
            text = json.dumps(parsed, ensure_ascii=False, indent=2)
            (coder_dir / f'{name}_{loop}.json').write_text(text, encoding='utf-8')
            _write_current_run_copy(project_root, f'.coder/{name}_{loop}.json', text)


def loop_state_path(project_root: Path) -> Path:
    return project_root / '.coder' / 'loop_state.json'


def load_loop_state(project_root: Path) -> dict:
    path = loop_state_path(project_root)
    if not path.exists():
        return {'last_loop': 0, 'pending_items': [], 'history': []}
    try:
        return json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        return {'last_loop': 0, 'pending_items': [], 'history': []}


def save_loop_state(project_root: Path, state: dict) -> None:
    path = loop_state_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    _write_current_run_copy(project_root, '.coder/loop_state.json', json.dumps(state, ensure_ascii=False, indent=2) + '\n')
    try:
        supervisor_snapshot(project_root, persist=True)
    except Exception:
        pass


def current_run_path(project_root: Path) -> Path:
    return project_root / '.coder' / CURRENT_RUN_FILE


def load_current_run(project_root: Path) -> dict:
    path = current_run_path(project_root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def save_current_run(project_root: Path, data: dict) -> None:
    path = current_run_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    try:
        supervisor_snapshot(project_root, persist=True)
    except Exception:
        pass


def supervisor_state_path(project_root: Path) -> Path:
    return project_root / '.coder' / SUPERVISOR_FILE


def resume_points_path(project_root: Path) -> Path:
    return project_root / '.coder' / RESUME_POINTS_FILE


def recovery_history_path(project_root: Path) -> Path:
    return project_root / '.coder' / RECOVERY_HISTORY_FILE


def pause_request_path(project_root: Path) -> Path:
    return project_root / '.coder' / PAUSE_REQUEST_FILE


def load_resume_points_state(project_root: Path) -> dict:
    path = resume_points_path(project_root)
    if not path.exists():
        return {
            'runId': '',
            'latestLoop': 0,
            'safePoint': 'none',
            'resumeable': False,
            'reason': '',
            'pendingItems': [],
            'lastReviewStatus': '',
            'checkpoints': [],
        }
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault('runId', '')
    data.setdefault('latestLoop', 0)
    data.setdefault('safePoint', 'none')
    data.setdefault('resumeable', False)
    data.setdefault('reason', '')
    data.setdefault('pendingItems', [])
    data.setdefault('lastReviewStatus', '')
    data.setdefault('checkpoints', [])
    return data


def save_resume_points_state(project_root: Path, data: dict) -> None:
    path = resume_points_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    checkpoints = list(data.get('checkpoints') or [])[-RESUME_CHECKPOINT_LIMIT:]
    payload = dict(data)
    payload['checkpoints'] = checkpoints
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    path.write_text(text, encoding='utf-8')
    _write_current_run_copy(project_root, f'.coder/{RESUME_POINTS_FILE}', text + '\n')


def record_resume_checkpoint(
    project_root: Path,
    run_meta: dict,
    loop: int,
    safe_point: str,
    *,
    status: str = 'ok',
    detail: str = '',
    pending_items: list[str] | None = None,
    review_status: str = '',
) -> None:
    data = load_resume_points_state(project_root)
    checkpoint = {
        'ts': ts(),
        'runId': str(run_meta.get('runId') or data.get('runId') or ''),
        'loop': int(loop or 0),
        'safePoint': safe_point,
        'status': status,
        'detail': detail[:300],
        'reviewStatus': review_status,
    }
    data['runId'] = checkpoint['runId']
    data['latestLoop'] = max(int(data.get('latestLoop', 0) or 0), checkpoint['loop'])
    data['safePoint'] = safe_point
    data['pendingItems'] = [str(item) for item in (pending_items or data.get('pendingItems') or []) if str(item).strip()]
    data['lastReviewStatus'] = review_status or str(data.get('lastReviewStatus') or '')
    checkpoints = list(data.get('checkpoints') or [])
    checkpoints.append(checkpoint)
    data['checkpoints'] = checkpoints[-RESUME_CHECKPOINT_LIMIT:]
    save_resume_points_state(project_root, data)


def load_recovery_history(project_root: Path) -> dict:
    path = recovery_history_path(project_root)
    if not path.exists():
        return {'updatedAt': '', 'lastEvent': {}, 'events': []}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault('updatedAt', '')
    data.setdefault('lastEvent', {})
    data.setdefault('events', [])
    return data


def save_recovery_history(project_root: Path, data: dict) -> None:
    path = recovery_history_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(data)
    payload['events'] = list(payload.get('events') or [])[-RECOVERY_HISTORY_LIMIT:]
    payload['updatedAt'] = payload.get('updatedAt') or ts()
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    path.write_text(text, encoding='utf-8')
    _write_current_run_copy(project_root, f'.coder/{RECOVERY_HISTORY_FILE}', text + '\n')


def record_recovery_event(
    project_root: Path,
    actor: str,
    phase: str,
    action: str,
    outcome: str,
    *,
    detail: str = '',
    retries: int = 0,
    loop: int = 0,
) -> dict:
    history = load_recovery_history(project_root)
    event = {
        'ts': ts(),
        'runId': str(load_current_run(project_root).get('runId') or ''),
        'actor': actor,
        'phase': phase,
        'loop': int(loop or 0),
        'action': action,
        'outcome': outcome,
        'retries': int(retries or 0),
        'detail': detail.replace('\x00', ' ')[:400],
    }
    events = list(history.get('events') or [])
    events.append(event)
    history['events'] = events[-RECOVERY_HISTORY_LIMIT:]
    history['lastEvent'] = event
    history['updatedAt'] = event['ts']
    save_recovery_history(project_root, history)
    return event


def supervisor_mark_run(project_root: Path, status: str, **fields: object) -> dict:
    current = load_current_run(project_root)
    updated = dict(current)
    updated['status'] = status
    for key, value in fields.items():
        updated[key] = value
    save_current_run(project_root, updated)
    return updated


def supervisor_mark_actor(
    project_root: Path,
    actor: str,
    phase: str,
    status: str,
    *,
    timeout_s: int = 0,
    detail: str = '',
    recovery: str = '',
    retries: int = 0,
) -> None:
    watchdog_mark(
        project_root,
        actor,
        phase,
        status,
        timeout_s=timeout_s,
        detail=detail,
        recovery=recovery,
        retries=retries,
    )


def load_pause_request_state(project_root: Path) -> dict:
    path = pause_request_path(project_root)
    if not path.exists():
        return {'runId': '', 'requestedAt': '', 'requestedBy': '', 'reason': '', 'appliedAt': ''}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault('runId', '')
    data.setdefault('requestedAt', '')
    data.setdefault('requestedBy', '')
    data.setdefault('reason', '')
    data.setdefault('appliedAt', '')
    return data


def save_pause_request_state(project_root: Path, data: dict) -> None:
    path = pause_request_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        'runId': str(data.get('runId') or ''),
        'requestedAt': str(data.get('requestedAt') or ''),
        'requestedBy': str(data.get('requestedBy') or ''),
        'reason': str(data.get('reason') or '')[:300],
        'appliedAt': str(data.get('appliedAt') or ''),
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    path.write_text(text, encoding='utf-8')
    _write_current_run_copy(project_root, f'.coder/{PAUSE_REQUEST_FILE}', text + '\n')


def clear_pause_request(project_root: Path) -> None:
    path = pause_request_path(project_root)
    if path.exists():
        try:
            path.unlink()
        except Exception:
            save_pause_request_state(project_root, {'runId': '', 'requestedAt': '', 'requestedBy': '', 'reason': '', 'appliedAt': ''})


def request_pause_run(project_root: Path, reason: str = '', requested_by: str = 'cli') -> dict:
    current = load_current_run(project_root)
    payload = {
        'runId': str(current.get('runId') or ''),
        'requestedAt': ts(),
        'requestedBy': requested_by,
        'reason': (reason or '').strip()[:300],
        'appliedAt': '',
    }
    save_pause_request_state(project_root, payload)
    append_protocol(
        project_root,
        'system',
        'pause-requested',
        f"requested_by={payload['requestedBy']}\nreason={payload['reason'] or '-'}",
    )
    return payload


def load_supervisor_state(project_root: Path) -> dict:
    path = supervisor_state_path(project_root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def save_supervisor_state(project_root: Path, data: dict) -> None:
    path = supervisor_state_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    path.write_text(text, encoding='utf-8')
    _write_current_run_copy(project_root, f'.coder/{SUPERVISOR_FILE}', text + '\n')
    resume = data.get('resume') or {}
    resume_state = load_resume_points_state(project_root)
    resume_state.update(resume)
    save_resume_points_state(project_root, resume_state)


def current_run_dir(project_root: Path) -> Path | None:
    run_id = str(load_current_run(project_root).get('runId') or '').strip()
    if not run_id:
        return None
    return project_root / '.coder' / RUNS_DIR / run_id


def _write_current_run_copy(project_root: Path, relative: str, content: str, append: bool = False) -> None:
    run_dir = current_run_dir(project_root)
    if run_dir is None:
        return
    target = run_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = 'a' if append else 'w'
    with target.open(mode, encoding='utf-8') as f:
        f.write(content)


def _runtime_glob_paths(project_root: Path) -> list[Path]:
    coder_dir = project_root / '.coder'
    patterns = [
        '*_handoff_*.md',
        'boss_dispatch_*.json',
        'boss_dispatch_*.md',
        'coder_loop_*.json',
        'coder_loop_*.md',
        'verifier_loop_*.json',
        'verifier_loop_*.md',
        'boss_review_*.json',
        'boss_review_*.md',
        'boss_loop_*.json',
        'boss_loop_*.md',
    ]
    paths: list[Path] = []
    for pattern in patterns:
        paths.extend(sorted(coder_dir.glob(pattern)))
    return paths


def _runtime_root_paths(project_root: Path) -> list[Path]:
    return [
        project_root / '.coder' / 'boss_live.log',
        project_root / '.coder' / 'coder_live.log',
        project_root / '.coder' / 'verifier_live.log',
        project_root / '.coder' / 'loop_state.json',
        project_root / '.coder' / WATCHDOG_FILE,
        project_root / '.coder' / SUPERVISOR_FILE,
        project_root / '.coder' / RESUME_POINTS_FILE,
        project_root / '.coder' / RECOVERY_HISTORY_FILE,
    ]


def _archive_runtime_paths(project_root: Path, run_id: str) -> None:
    prev = load_current_run(project_root)
    prev_dir = current_run_dir(project_root) if prev else None
    if prev_dir is not None and prev_dir.exists():
        return
    paths = [path for path in _runtime_root_paths(project_root) if path.exists()]
    paths.extend(path for path in _runtime_glob_paths(project_root) if path.exists())
    if not paths:
        return
    archive_dir = project_root / '.coder' / RUNS_DIR / f'legacy-{run_id}'
    for path in paths:
        rel = path.relative_to(project_root)
        target = archive_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(target))


def _reset_runtime_files(project_root: Path) -> None:
    for path in _runtime_root_paths(project_root):
        try:
            if path.exists():
                path.unlink()
        except IsADirectoryError:
            shutil.rmtree(path, ignore_errors=True)
    for path in _runtime_glob_paths(project_root):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def prepare_run_workspace(project_root: Path, roles: dict, max_loops: int, initial_loop_state: dict | None = None) -> dict:
    run_id = datetime.now().strftime('%Y%m%dT%H%M%S')
    _archive_runtime_paths(project_root, run_id)
    _reset_runtime_files(project_root)
    coder_dir = project_root / '.coder'
    coder_dir.mkdir(parents=True, exist_ok=True)
    run_dir = project_root / '.coder' / RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        'runId': run_id,
        'startedAt': ts(),
        'pid': os.getpid(),
        'projectRoot': str(project_root),
        'roles': roles,
        'status': 'running',
        'maxLoops': int(max_loops),
    }
    save_current_run(project_root, meta)
    for name in ('boss_live.log', 'coder_live.log', 'verifier_live.log'):
        (coder_dir / name).touch()
        _write_current_run_copy(project_root, f'.coder/{name}', '')
    save_loop_state(project_root, initial_loop_state or {'last_loop': 0, 'pending_items': [], 'history': []})
    return meta


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _read_proc_cmdline(pid: int) -> str:
    try:
        raw = Path(f'/proc/{pid}/cmdline').read_bytes()
    except Exception:
        return ''
    return raw.replace(b'\x00', b' ').decode('utf-8', errors='ignore').strip()


def _read_proc_cwd(pid: int) -> str:
    try:
        return os.readlink(f'/proc/{pid}/cwd')
    except Exception:
        return ''


def _read_proc_ppid(pid: int) -> int:
    try:
        raw = Path(f'/proc/{pid}/stat').read_text(encoding='utf-8', errors='ignore').split()
        return int(raw[3])
    except Exception:
        return 0


def _collect_descendants(root_pid: int) -> set[int]:
    parents: dict[int, list[int]] = {}
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        ppid = _read_proc_ppid(pid)
        parents.setdefault(ppid, []).append(pid)
    seen: set[int] = set()
    pending = [root_pid]
    while pending:
        pid = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        pending.extend(parents.get(pid, []))
    return seen


def _is_agent_process(cmdline: str) -> bool:
    markers = (
        'python3 -m coder.orchestrator code',
        'python3 -m coder.orchestrator run',
        'claude --model',
        '/usr/bin/codex',
        '@openai/codex',
    )
    return any(marker in cmdline for marker in markers)


def _candidate_agent_pids(project_root: Path) -> list[int]:
    project_str = str(project_root)
    pids: list[int] = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        cmdline = _read_proc_cmdline(pid)
        if not cmdline or not _is_agent_process(cmdline):
            continue
        cwd = _read_proc_cwd(pid)
        if cwd == project_str or project_str in cmdline:
            pids.append(pid)
    return sorted(set(pids))


def _terminate_pids(pids: set[int], force_after: float = 2.0) -> list[int]:
    targets = sorted(pid for pid in pids if pid > 1 and pid != os.getpid())
    if not targets:
        return []
    for pid in targets:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except Exception:
            pass
    deadline = time.time() + force_after
    alive = {pid for pid in targets if _pid_alive(pid)}
    while alive and time.time() < deadline:
        time.sleep(0.1)
        alive = {pid for pid in alive if _pid_alive(pid)}
    for pid in sorted(alive):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except Exception:
            pass
    time.sleep(0.05)
    return targets


def cleanup_orphan_agent_processes(project_root: Path, keep: set[int] | None = None) -> list[int]:
    keep = keep or set()
    stale = {pid for pid in _candidate_agent_pids(project_root) if pid not in keep}
    return _terminate_pids(stale)


def _mark_watchdog_terminal(project_root: Path, status: str, detail: str) -> None:
    data = load_watchdog(project_root)
    now = ts()
    changed = False
    for actor, raw in (data.get('actors') or {}).items():
        if str(raw.get('status', '')) in ('running', 'recovering'):
            raw['status'] = status
            raw['updatedAt'] = now
            raw['heartbeatAt'] = now
            raw['detail'] = detail[:500]
            changed = True
    if changed:
        data['updatedAt'] = now
        data['lastRecovery'] = f'[{now}] system: {detail[:120]}'
        save_watchdog(project_root, data)


def reconcile_runtime_state(cfg: dict | None = None, repair: bool = True) -> dict:
    cfg = cfg or load_cfg()
    state = get_state()
    if str(state.get('status', 'idle')) != 'running':
        return state
    project_root = Path(
        state.get('projectRoot')
        or cfg.get('lastProjectRoot')
        or cfg.get('workspace', '/root')
    ).expanduser().resolve()
    run_meta = load_current_run(project_root) if project_root.exists() else {}
    run_pid = int(state.get('runPid') or run_meta.get('pid') or 0)
    if run_pid and _pid_alive(run_pid):
        return state
    reason = f'run pid {run_pid} is not alive' if run_pid else 'run pid missing'
    killed: list[int] = []
    if repair and project_root.exists():
        killed = cleanup_orphan_agent_processes(project_root)
        _mark_watchdog_terminal(project_root, 'stale', f'Stale runtime bereinigt: {reason}')
    corrected = dict(state)
    corrected['status'] = 'idle'
    corrected['finished'] = ts()
    corrected['projectRoot'] = str(project_root)
    corrected['roles'] = state.get('roles') or cfg.get('roles', {})
    corrected['staleRuntime'] = True
    corrected['staleReason'] = reason
    corrected.pop('runPid', None)
    if killed:
        corrected['recoveredPids'] = killed[:20]
    if repair:
        set_state(corrected)
        if run_meta:
            run_meta['status'] = 'stale'
            run_meta['finishedAt'] = corrected['finished']
            run_meta['staleReason'] = reason
            save_current_run(project_root, run_meta)
        if project_root.exists():
            supervisor_snapshot(project_root, cfg=cfg, persist=True)
    return corrected


def stop_active_run(project_root: Path | None = None, stop_boss: bool = True) -> dict:
    cfg = load_cfg()
    state = get_state()
    project_root = project_root or Path(
        state.get('projectRoot')
        or cfg.get('lastProjectRoot')
        or cfg.get('workspace', '/root')
    ).expanduser().resolve()
    run_meta = load_current_run(project_root) if project_root.exists() else {}
    keep: set[int] = set()
    target_pids: set[int] = set()
    run_pid = int(state.get('runPid') or run_meta.get('pid') or 0)
    if run_pid and _pid_alive(run_pid):
        target_pids |= _collect_descendants(run_pid)
    killed = _terminate_pids(target_pids)
    killed += cleanup_orphan_agent_processes(project_root, keep=keep) if project_root.exists() else []
    if stop_boss and has_tmux():
        subprocess.run(['tmux', 'kill-session', '-t', BOSS_SESSION], check=False)
    roles = state.get('roles') or cfg.get('roles', {})
    finished_at = ts()
    set_state({
        'status': 'idle',
        'finished': finished_at,
        'projectRoot': str(project_root),
        'roles': roles,
        'stopped': True,
        'stoppedPids': sorted(set(killed))[:20],
    })
    if project_root.exists():
        _mark_watchdog_terminal(project_root, 'stopped', 'Lauf manuell gestoppt')
    if run_meta:
        run_meta['status'] = 'stopped'
        run_meta['finishedAt'] = finished_at
        run_meta['stoppedPids'] = sorted(set(killed))[:20]
        save_current_run(project_root, run_meta)
    clear_pause_request(project_root)
    if project_root.exists():
        supervisor_snapshot(project_root, cfg=cfg, persist=True)
    return {'projectRoot': str(project_root), 'killedPids': sorted(set(killed))}


def maybe_apply_pause_request(
    project_root: Path,
    cfg: dict,
    roles: dict,
    run_meta: dict,
    *,
    stage: str,
    loop: int,
) -> bool:
    pause = load_pause_request_state(project_root)
    if not pause.get('requestedAt'):
        return False
    paused_at = ts()
    reason = str(pause.get('reason') or '').strip()
    detail = f'Pause vor {stage} in Loop {loop}' if loop else f'Pause vor {stage}'
    note = reason or detail
    pause['appliedAt'] = paused_at
    save_pause_request_state(project_root, pause)
    append_protocol(
        project_root,
        'system',
        'run-paused',
        f"stage={stage}\nloop={loop or '-'}\nreason={note}",
    )
    record_recovery_event(
        project_root,
        'supervisor',
        f'pause-{stage}',
        'pause',
        'paused',
        detail=note,
        loop=loop,
    )
    _mark_watchdog_terminal(project_root, 'paused', f'Lauf pausiert: {note}')
    run_meta['status'] = 'paused'
    run_meta['finishedAt'] = paused_at
    run_meta['pausedAt'] = paused_at
    run_meta['pauseReason'] = note
    save_current_run(project_root, run_meta)
    set_state({
        'status': 'paused',
        'finished': paused_at,
        'projectRoot': str(project_root),
        'roles': roles,
        'runId': run_meta['runId'],
        'pauseReason': note,
    })
    clear_pause_request(project_root)
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    print(f'Run pausiert in: {project_root}')
    return True


def pause_run(reason: str = '') -> None:
    cfg = load_cfg()
    state = reconcile_runtime_state(cfg, repair=True)
    project_root = Path(
        state.get('projectRoot')
        or cfg.get('lastProjectRoot')
        or cfg.get('workspace', '/root')
    ).expanduser().resolve()
    if not project_root.exists():
        raise SystemExit(f'Projekt-Root nicht gefunden: {project_root}')
    current = load_current_run(project_root)
    current_status = str((current.get('status') or state.get('status') or 'idle')).lower()
    if current_status == 'paused':
        print(f'Run ist bereits pausiert: {project_root}')
        return
    active_run = current_status in ('running', 'warmup', 'recovering', 'degraded') or bool(state.get('runPid'))
    if not active_run:
        raise SystemExit('Kein aktiver Run gefunden, der pausiert werden kann.')
    payload = request_pause_run(project_root, reason=reason, requested_by='cli')
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    print(f"Pause angefordert fuer: {project_root} | reason={payload.get('reason') or '-'}")


def watchdog_path(project_root: Path) -> Path:
    return project_root / '.coder' / WATCHDOG_FILE


def load_watchdog(project_root: Path) -> dict:
    path = watchdog_path(project_root)
    if not path.exists():
        return {'updatedAt': '', 'lastRecovery': '', 'actors': {}, 'history': []}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        return {'updatedAt': '', 'lastRecovery': '', 'actors': {}, 'history': []}
    data.setdefault('updatedAt', '')
    data.setdefault('lastRecovery', '')
    data.setdefault('actors', {})
    data.setdefault('history', [])
    return data


def save_watchdog(project_root: Path, data: dict) -> None:
    path = watchdog_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    data['history'] = (data.get('history') or [])[-30:]
    text = json.dumps(data, ensure_ascii=False, indent=2)
    path.write_text(text, encoding='utf-8')
    _write_current_run_copy(project_root, f'.coder/{WATCHDOG_FILE}', text + '\n')
    try:
        supervisor_snapshot(project_root, persist=True)
    except Exception:
        pass


def _parse_ts(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return None


def watchdog_mark(
    project_root: Path,
    actor: str,
    phase: str,
    status: str,
    timeout_s: int = 0,
    detail: str = '',
    recovery: str = '',
    retries: int = 0,
) -> None:
    data = load_watchdog(project_root)
    now = ts()
    actors = data.setdefault('actors', {})
    current = actors.get(actor, {})
    started_at = current.get('startedAt') if current.get('status') in ('running', 'recovering') else now
    entry = {
        'actor': actor,
        'phase': phase,
        'status': status,
        'timeoutSec': int(timeout_s or 0),
        'startedAt': started_at,
        'heartbeatAt': now,
        'updatedAt': now,
        'detail': detail[:500],
        'recovery': recovery[:200],
        'retries': int(retries or 0),
    }
    started_dt = _parse_ts(started_at)
    if status not in ('running', 'recovering') and started_dt:
        entry['durationSec'] = max(0, int((datetime.now() - started_dt).total_seconds()))
    actors[actor] = entry
    data['updatedAt'] = now
    if recovery:
        data['lastRecovery'] = f'[{now}] {actor}: {recovery}'
    data.setdefault('history', []).append(
        {
            'ts': now,
            'actor': actor,
            'phase': phase,
            'status': status,
            'detail': detail[:200],
            'recovery': recovery[:120],
        }
    )
    save_watchdog(project_root, data)


def watchdog_begin(project_root: Path, actor: str, phase: str, timeout_s: int, detail: str = '') -> None:
    watchdog_mark(project_root, actor, phase, 'running', timeout_s=timeout_s, detail=detail)


def watchdog_recover(project_root: Path, actor: str, phase: str, timeout_s: int, detail: str, recovery: str, retries: int = 0) -> None:
    watchdog_mark(
        project_root,
        actor,
        phase,
        'recovering',
        timeout_s=timeout_s,
        detail=detail,
        recovery=recovery,
        retries=retries,
    )


def watchdog_end(project_root: Path, actor: str, phase: str, status: str, detail: str = '') -> None:
    watchdog_mark(project_root, actor, phase, status, detail=detail)


def watchdog_snapshot(project_root: Path) -> dict:
    data = load_watchdog(project_root)
    now = datetime.now()
    actors_out: dict[str, dict] = {}
    active: list[str] = []
    stuck: list[str] = []
    starting: list[str] = []
    slow: list[str] = []
    for actor, raw in (data.get('actors') or {}).items():
        status = str(raw.get('status', 'idle'))
        heartbeat = _parse_ts(str(raw.get('heartbeatAt', '')))
        age = max(0, int((now - heartbeat).total_seconds())) if heartbeat else 0
        timeout_s = int(raw.get('timeoutSec') or 0)
        active_status = status in ('running', 'recovering', 'dispatch', 'warmup', 'starting', 'slow')
        stale = active_status and timeout_s > 0 and age > timeout_s + WATCHDOG_GRACE_SECONDS
        starting_now = active_status and age <= WATCHDOG_STARTING_SECONDS
        slow_threshold = max(WATCHDOG_SLOW_MIN_SECONDS, int(timeout_s * WATCHDOG_SLOW_RATIO)) if timeout_s > 0 else 0
        slow_now = active_status and not stale and not starting_now and timeout_s > 0 and age >= slow_threshold
        item = dict(raw)
        item['ageSec'] = age
        item['stale'] = stale
        item['starting'] = starting_now
        item['slow'] = slow_now
        actors_out[actor] = item
        if active_status:
            active.append(actor)
        if starting_now:
            starting.append(actor)
        if slow_now:
            slow.append(actor)
        if stale:
            stuck.append(actor)
    return {
        'updatedAt': data.get('updatedAt', ''),
        'lastRecovery': data.get('lastRecovery', ''),
        'actors': actors_out,
        'activeActors': active,
        'startingActors': starting,
        'slowActors': slow,
        'stuckActors': stuck,
    }


def _canonical_actor_status(raw_status: str, stale: bool, slow: bool = False, starting: bool = False) -> str:
    status = str(raw_status or 'idle').strip().lower()
    if stale:
        return 'stuck'
    if status == 'starting' or starting:
        return 'starting'
    if status == 'slow' or slow:
        return 'slow'
    if status in ('running', 'dispatch', 'warmup'):
        return 'running'
    if status in ('recovering', 'retrying'):
        return 'recovering'
    if status in ('partial', 'partial_success', 'degraded'):
        return 'degraded'
    if status in ('blocked', 'failed', 'stale'):
        return 'blocked'
    if status in ('accepted', 'implemented', 'done', 'ok', 'finished', 'idle', 'stopped'):
        return 'finished'
    return status or 'idle'


def _latest_runtime_artifact_json(project_root: Path, stem: str) -> tuple[int, dict | None]:
    coder_dir = project_root / '.coder'
    pattern = re.compile(rf'^{re.escape(stem)}_(\d+)\.json$')
    latest_loop = 0
    latest_data: dict | None = None
    if not coder_dir.exists():
        return 0, None
    for path in coder_dir.iterdir():
        match = pattern.match(path.name)
        if not match:
            continue
        loop = int(match.group(1))
        if loop >= latest_loop:
            latest_loop = loop
            try:
                data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
            except Exception:
                data = None
            latest_data = data if isinstance(data, dict) else None
    return latest_loop, latest_data


def load_loop_artifact(project_root: Path, stem: str, loop: int) -> tuple[str, dict | None]:
    coder_dir = project_root / '.coder'
    raw_path = coder_dir / f'{stem}_{loop}.md'
    json_path = coder_dir / f'{stem}_{loop}.json'
    raw = raw_path.read_text(encoding='utf-8', errors='ignore') if raw_path.exists() else ''
    parsed: dict | None = None
    if json_path.exists():
        try:
            data = json.loads(json_path.read_text(encoding='utf-8', errors='ignore'))
        except Exception:
            data = None
        parsed = data if isinstance(data, dict) else None
    elif raw:
        parsed = extract_json(raw)
    return raw, parsed


def _history_before_loop(history: list[dict], loop: int) -> list[dict]:
    trimmed: list[dict] = []
    for entry in history:
        try:
            entry_loop = int(entry.get('loop', 0) or 0)
        except Exception:
            entry_loop = 0
        if entry_loop and entry_loop < loop:
            trimmed.append(entry)
    return trimmed


def resolve_runtime_recovery_action(
    project_root: Path,
    action: str,
    *,
    actor: str = '',
    loop: int = 0,
) -> dict:
    cfg = load_cfg()
    resume = load_resume_points_state(project_root)
    loop_state = load_loop_state(project_root)
    current = load_current_run(project_root)
    latest_loop = int(loop or resume.get('latestLoop') or loop_state.get('last_loop', 0) or 0)
    safe_point = str(resume.get('safePoint') or 'none')
    pending_items = [str(item) for item in (loop_state.get('pending_items') or []) if str(item).strip()]
    history = list(loop_state.get('history') or [])
    run_id = str(current.get('runId') or resume.get('runId') or '')
    last_review_status = str(resume.get('lastReviewStatus') or '').lower()
    start_loop = max(1, latest_loop or 1)
    resume_stage = 'dispatch'
    cached: dict[str, object] = {}
    note = ''

    if action == 'resume':
        if safe_point == 'after_review':
            if last_review_status == 'done':
                return {
                    'ok': False,
                    'message': 'Projekt ist bereits abgeschlossen; kein Resume noetig.',
                }
            start_loop = max(1, latest_loop + 1)
            resume_stage = 'dispatch'
            note = f'Resume ab Loop {start_loop} nach abgeschlossenem Review von Loop {latest_loop}'
            seed_history = history
        elif safe_point == 'after_verifier':
            resume_stage = 'review'
            note = f'Resume fuer Boss-Review von Loop {start_loop}'
            seed_history = _history_before_loop(history, start_loop)
        elif safe_point == 'after_coder':
            resume_stage = 'verifier'
            note = f'Resume fuer Verifier von Loop {start_loop}'
            seed_history = _history_before_loop(history, start_loop)
        elif safe_point == 'after_dispatch':
            resume_stage = 'coder'
            note = f'Resume fuer Coder von Loop {start_loop}'
            seed_history = _history_before_loop(history, start_loop)
        else:
            resume_stage = 'dispatch'
            note = f'Resume startet Loop {start_loop} neu ab Dispatch'
            seed_history = _history_before_loop(history, start_loop)
    elif action == 'restart':
        start_loop = max(1, loop or latest_loop or 1)
        resume_stage = 'dispatch'
        note = f'Loop {start_loop} wird komplett neu gestartet'
        seed_history = _history_before_loop(history, start_loop)
    elif action == 'retry':
        start_loop = max(1, loop or latest_loop or 1)
        if actor == 'coder':
            resume_stage = 'coder'
            note = f'Coder fuer Loop {start_loop} wird erneut gestartet'
        elif actor == 'verifier':
            resume_stage = 'verifier'
            note = f'Verifier fuer Loop {start_loop} wird erneut gestartet'
        else:
            resume_stage = 'review' if safe_point in ('after_verifier', 'after_review') else 'dispatch'
            note = f'Boss fuer Loop {start_loop} wird erneut gestartet ({resume_stage})'
        seed_history = _history_before_loop(history, start_loop)
    else:
        return {'ok': False, 'message': f'Unbekannte Recovery-Aktion: {action}'}

    if resume_stage in ('coder', 'verifier', 'review'):
        dispatch_raw, dispatch_json = load_loop_artifact(project_root, 'boss_dispatch', start_loop)
        if not dispatch_json:
            return {'ok': False, 'message': f'Kein Boss-Dispatch fuer Loop {start_loop} gefunden.'}
        cached['dispatch_raw'] = dispatch_raw
        cached['dispatch_json'] = dispatch_json
    if resume_stage in ('verifier', 'review'):
        coder_raw, coder_json = load_loop_artifact(project_root, 'coder_loop', start_loop)
        if not coder_json:
            return {'ok': False, 'message': f'Kein Coder-Ergebnis fuer Loop {start_loop} gefunden.'}
        cached['coder_raw'] = coder_raw
        cached['coder_json'] = coder_json
        cached['coder_used'] = str(next((item.get('coder') for item in history if int(item.get('loop', 0) or 0) == start_loop and item.get('coder')), cfg.get('roles', {}).get('coder', '')))
    if resume_stage == 'review':
        verifier_raw, verifier_json = load_loop_artifact(project_root, 'verifier_loop', start_loop)
        if not verifier_json:
            return {'ok': False, 'message': f'Kein Verifier-Ergebnis fuer Loop {start_loop} gefunden.'}
        cached['verifier_raw'] = verifier_raw
        cached['verifier_json'] = verifier_json

    seed_last_loop = 0
    if seed_history:
        try:
            seed_last_loop = max(int(entry.get('loop', 0) or 0) for entry in seed_history)
        except Exception:
            seed_last_loop = max(0, start_loop - 1)
    elif action == 'resume' and resume_stage == 'dispatch' and start_loop > 1:
        seed_last_loop = start_loop - 1

    return {
        'ok': True,
        'action': action,
        'actor': actor,
        'startLoop': start_loop,
        'resumeStage': resume_stage,
        'seedLoopState': {
            'last_loop': seed_last_loop,
            'pending_items': pending_items,
            'history': seed_history[-20:],
        },
        'cachedArtifacts': cached,
        'note': note,
        'sourceRunId': run_id,
        'safePoint': safe_point,
    }


def _recent_recovery_score(history: dict, actor_names: set[str], loop: int) -> int:
    score = 0
    for event in list(history.get('events') or [])[-12:]:
        try:
            event_loop = int(event.get('loop', 0) or 0)
        except Exception:
            event_loop = 0
        if loop and event_loop != loop:
            continue
        actor = str(event.get('actor') or '')
        if actor not in actor_names:
            continue
        outcome = str(event.get('outcome') or '').lower()
        action = str(event.get('action') or '').lower()
        if outcome in ('recovering', 'blocked', 'requested') or action in ('retry', 'retry_compact', 'restart_loop', 'resume'):
            score += 1
    return score


def recommend_runtime_recovery(project_root: Path, cfg: dict | None = None) -> dict:
    cfg = cfg or load_cfg()
    snap = supervisor_snapshot(project_root, cfg=cfg, persist=True)
    roles = snap.get('roles') or cfg.get('roles', {})
    resume = snap.get('resume') or {}
    recovery = snap.get('recovery') or {}
    safe_point = str(resume.get('safePoint') or 'none')
    latest_loop = int(resume.get('latestLoop') or (snap.get('loopState') or {}).get('lastLoop') or 0)
    run_status = str((snap.get('state') or {}).get('status') or 'idle').lower()
    blocked = set(str(item) for item in (snap.get('blockedActors') or []))
    recovering = set(str(item) for item in (snap.get('recoveringActors') or []))
    degraded = set(str(item) for item in (snap.get('degradedActors') or []))
    stuck = set(str(item) for item in (snap.get('stuckActors') or []))
    troubled = blocked | recovering | degraded | stuck
    verifier_names = {str(roles.get('verifier') or '')} - {''}
    boss_names = {str(roles.get('boss') or '')} - {''}
    coder_names = {str(roles.get('coder') or ''), str((cfg.get('fallbacks') or {}).get('coder') or '')} - {''}
    primary_coder_mode = agent_execution_mode(str(roles.get('coder') or ''))
    history = {'events': list(recovery.get('events') or [])}
    last_review_status = str(resume.get('lastReviewStatus') or '').lower()

    if run_status in ('finished', 'stopped'):
        return {'ok': False, 'message': f'Kein Recovery-Bedarf: Laufstatus ist {run_status}.'}
    if not troubled and not bool(resume.get('resumeable')):
        return {'ok': False, 'message': 'Kein Recovery-Bedarf erkannt.'}
    if last_review_status == 'done':
        return {'ok': False, 'message': 'Projekt ist bereits abgeschlossen.'}

    if verifier_names & troubled and safe_point in ('after_coder', 'after_verifier', 'after_review'):
        if _recent_recovery_score(history, verifier_names, latest_loop) >= 2:
            return {
                'ok': True,
                'action': 'restart',
                'loop': latest_loop or 1,
                'actor': 'verifier',
                'reason': f'Verifier bleibt fuer Loop {latest_loop or 1} instabil; Loop wird komplett neu gestartet.',
            }
        return {
            'ok': True,
            'action': 'retry',
            'actor': 'verifier',
            'loop': latest_loop or 1,
            'reason': f'Verifier ist auffaellig ({safe_point}); gezielter Retry fuer Loop {latest_loop or 1}.',
        }

    if coder_names & troubled and safe_point in ('after_dispatch', 'after_coder', 'after_verifier', 'after_review'):
        if primary_coder_mode == 'api_structured_coder' and safe_point in ('after_review', 'after_verifier'):
            return {
                'ok': True,
                'action': 'restart',
                'loop': latest_loop or 1,
                'actor': 'coder',
                'reason': f'API-Coder blieb fuer Loop {latest_loop or 1} nach Review/Verifier zu unpraezise oder instabil; Boss soll den Loop neu und kleiner dispatchen.',
            }
        if _recent_recovery_score(history, coder_names, latest_loop) >= 2:
            return {
                'ok': True,
                'action': 'restart',
                'loop': latest_loop or 1,
                'actor': 'coder',
                'reason': f'Coder bleibt fuer Loop {latest_loop or 1} instabil; Loop wird komplett neu gestartet.',
            }
        return {
            'ok': True,
            'action': 'retry',
            'actor': 'coder',
            'loop': latest_loop or 1,
            'reason': f'Coder ist auffaellig ({safe_point}); gezielter Retry fuer Loop {latest_loop or 1}.',
        }

    if boss_names & troubled:
        if _recent_recovery_score(history, boss_names, latest_loop) >= 2:
            return {
                'ok': True,
                'action': 'restart',
                'loop': latest_loop or 1,
                'actor': 'boss',
                'reason': f'Boss bleibt fuer Loop {latest_loop or 1} instabil; Loop wird komplett neu gestartet.',
            }
        return {
            'ok': True,
            'action': 'retry',
            'actor': 'boss',
            'loop': latest_loop or 1,
            'reason': f'Boss ist auffaellig; gezielter Retry fuer Loop {latest_loop or 1}.',
        }

    if bool(resume.get('resumeable')) and safe_point != 'none':
        return {
            'ok': True,
            'action': 'resume',
            'loop': latest_loop or 1,
            'actor': '',
            'reason': f'Letzter sicherer Punkt {safe_point}; Lauf kann kontrolliert fortgesetzt werden.',
        }

    if run_status in ('blocked', 'recovering', 'degraded', 'resumeable') and latest_loop:
        return {
            'ok': True,
            'action': 'restart',
            'loop': latest_loop,
            'actor': '',
            'reason': f'Laufstatus ist {run_status}; Loop {latest_loop} wird konservativ neu gestartet.',
        }

    return {'ok': False, 'message': 'Supervisor konnte keine sinnvolle Recovery-Aktion ableiten.'}


def plan_inline_auto_recovery(
    project_root: Path,
    cfg: dict,
    current_loop: int,
    used_counts: dict[int, int],
) -> dict | None:
    recommendation = recommend_runtime_recovery(project_root, cfg=cfg)
    if not recommendation.get('ok'):
        return None
    action = str(recommendation.get('action') or '')
    actor = str(recommendation.get('actor') or '')
    target_loop = int(recommendation.get('loop') or current_loop or 0)
    if target_loop != current_loop:
        return None
    if used_counts.get(current_loop, 0) >= INLINE_AUTO_RECOVERY_LIMIT:
        return None
    plan = resolve_runtime_recovery_action(project_root, action, actor=actor, loop=target_loop)
    if not plan.get('ok'):
        return None
    merged = dict(plan)
    merged['recommendation'] = recommendation
    return merged


def apply_inline_auto_recovery(
    project_root: Path,
    loop: int,
    plan: dict,
    used_counts: dict[int, int],
) -> str:
    recommendation = plan.get('recommendation') or {}
    action = str(recommendation.get('action') or plan.get('action') or '')
    actor = str(recommendation.get('actor') or '')
    reason = str(recommendation.get('reason') or plan.get('note') or '').strip()
    used_counts[loop] = used_counts.get(loop, 0) + 1
    append_protocol(
        project_root,
        'system',
        f'loop-{loop}-auto-recover',
        f"action={action}\nactor={actor or '-'}\nreason={reason or '-'}",
    )
    record_recovery_event(
        project_root,
        actor or 'supervisor',
        f'loop-{loop}-auto-recover',
        f'auto_{action or "recover"}',
        'requested',
        detail=reason or f'Inline-Recovery fuer Loop {loop}',
        retries=used_counts[loop],
        loop=loop,
    )
    return reason or f'Auto-Recovery: {action} fuer Loop {loop}'


def _resume_snapshot(project_root: Path, run_meta: dict, loop_state: dict) -> dict:
    dispatch_loop, _ = _latest_runtime_artifact_json(project_root, 'boss_dispatch')
    coder_loop, _ = _latest_runtime_artifact_json(project_root, 'coder_loop')
    verifier_loop, _ = _latest_runtime_artifact_json(project_root, 'verifier_loop')
    review_loop, review = _latest_runtime_artifact_json(project_root, 'boss_review')
    latest_loop = max(dispatch_loop, coder_loop, verifier_loop, review_loop, int(loop_state.get('last_loop', 0) or 0))
    if review_loop:
        safe_point = 'after_review'
    elif verifier_loop:
        safe_point = 'after_verifier'
    elif coder_loop:
        safe_point = 'after_coder'
    elif dispatch_loop:
        safe_point = 'after_dispatch'
    elif (project_root / '.coder' / 'PLAN.md').exists():
        safe_point = 'plan_ready'
    else:
        safe_point = 'none'

    run_status = str(run_meta.get('status', '')).lower()
    resumeable = run_status in ('stale', 'blocked', 'recovering', 'paused')
    reason = str(run_meta.get('staleReason') or '')
    if run_status == 'running':
        pid = int(run_meta.get('pid') or 0)
        if pid and not _pid_alive(pid):
            resumeable = True
            reason = reason or f'run pid {pid} is not alive'
    stored = load_resume_points_state(project_root)
    stored_run_id = str(stored.get('runId') or '')
    current_run_id = str(run_meta.get('runId') or stored_run_id)
    if stored_run_id and current_run_id and stored_run_id == current_run_id:
        latest_loop = max(latest_loop, int(stored.get('latestLoop', 0) or 0))
        stored_safe_point = str(stored.get('safePoint') or '').strip()
        if stored_safe_point:
            safe_point = stored_safe_point
        if stored.get('pendingItems'):
            loop_pending = [str(item) for item in (stored.get('pendingItems') or []) if str(item).strip()]
        else:
            loop_pending = [str(item) for item in (loop_state.get('pending_items') or []) if str(item).strip()]
        last_review_status = str(stored.get('lastReviewStatus') or str((review or {}).get('status') or '')).lower()
    else:
        loop_pending = [str(item) for item in (loop_state.get('pending_items') or []) if str(item).strip()]
        last_review_status = str((review or {}).get('status') or '').lower()
    return {
        'runId': current_run_id,
        'latestLoop': latest_loop,
        'safePoint': safe_point,
        'resumeable': resumeable,
        'reason': reason,
        'pendingItems': loop_pending,
        'lastReviewStatus': last_review_status,
        'checkpoints': list(stored.get('checkpoints') or [])[-8:],
    }


def _supervisor_run_status(state: dict, run_meta: dict, actor_states: list[str], resume: dict) -> str:
    base = str(state.get('status') or run_meta.get('status') or 'idle').lower()
    if run_meta.get('status') == 'finished':
        return 'finished'
    if run_meta.get('status') == 'stopped':
        return 'stopped'
    if run_meta.get('status') == 'paused' or base == 'paused':
        return 'paused'
    if run_meta.get('status') == 'stale' or resume.get('resumeable'):
        return 'resumeable'
    if base == 'warmup':
        return 'warmup'
    if 'blocked' in actor_states:
        return 'blocked'
    if 'recovering' in actor_states or 'stuck' in actor_states:
        return 'recovering'
    if 'degraded' in actor_states:
        return 'degraded'
    if base == 'running' or run_meta.get('status') == 'running':
        return 'running'
    if base in ('blocked', 'stopped', 'finished', 'idle'):
        return base
    return base or 'idle'


def build_supervisor_state(
    project_root: Path,
    cfg: dict | None = None,
    state: dict | None = None,
    run_meta: dict | None = None,
    watch: dict | None = None,
) -> dict:
    cfg = cfg or load_cfg()
    state = state or get_state()
    run_meta = run_meta or load_current_run(project_root)
    watch = watch or watchdog_snapshot(project_root)
    loop_state = load_loop_state(project_root)
    recovery = load_recovery_history(project_root)
    pause = load_pause_request_state(project_root)
    roles = run_meta.get('roles') or state.get('roles') or cfg.get('roles', {})
    pause_requested = bool(pause.get('requestedAt'))
    pause_reason = str(pause.get('reason') or run_meta.get('pauseReason') or '')
    pause_applied_at = str(pause.get('appliedAt') or run_meta.get('pausedAt') or '')

    actors: dict[str, dict] = {}
    active: list[str] = []
    stuck: list[str] = []
    starting: list[str] = []
    slow: list[str] = []
    degraded: list[str] = []
    recovering: list[str] = []
    blocked: list[str] = []
    actor_states: list[str] = []
    for actor, raw in (watch.get('actors') or {}).items():
        canonical = _canonical_actor_status(
            str(raw.get('status', 'idle')),
            bool(raw.get('stale')),
            slow=bool(raw.get('slow')),
            starting=bool(raw.get('starting')),
        )
        item = dict(raw)
        item['supervisorStatus'] = canonical
        actors[actor] = item
        actor_states.append(canonical)
        if canonical in ('starting', 'running', 'slow', 'recovering'):
            active.append(actor)
        if canonical == 'starting':
            starting.append(actor)
        if canonical == 'slow':
            slow.append(actor)
        if canonical == 'stuck':
            stuck.append(actor)
        if canonical == 'degraded':
            degraded.append(actor)
        if canonical == 'recovering':
            recovering.append(actor)
        if canonical == 'blocked':
            blocked.append(actor)

    resume = _resume_snapshot(project_root, run_meta, loop_state)
    run_status = _supervisor_run_status(state, run_meta, actor_states, resume)
    run_pid = int(state.get('runPid') or run_meta.get('pid') or 0)
    run_alive = bool(run_pid and _pid_alive(run_pid))

    supervisor = {
        'updatedAt': ts(),
        'projectRoot': str(project_root),
        'roles': roles,
        'state': {
            'status': run_status,
            'projectRoot': str(project_root),
            'roles': roles,
            'runId': str(run_meta.get('runId') or state.get('runId') or ''),
            'runPid': run_pid,
            'runAlive': run_alive,
            'staleRuntime': bool(state.get('staleRuntime')),
            'staleReason': str(state.get('staleReason') or ''),
        },
        'run': run_meta,
        'actors': actors,
        'activeActors': active,
        'startingActors': starting,
        'slowActors': slow,
        'stuckActors': stuck,
        'degradedActors': degraded,
        'recoveringActors': recovering,
        'blockedActors': blocked,
        'watchdog': {
            'updatedAt': watch.get('updatedAt', ''),
            'lastRecovery': watch.get('lastRecovery', ''),
        },
        'recovery': {
            'updatedAt': recovery.get('updatedAt', ''),
            'lastDecision': recovery.get('lastEvent') or {},
            'events': list(recovery.get('events') or [])[-10:],
        },
        'pause': {
            'requested': pause_requested or str(run_meta.get('status') or '').lower() == 'paused',
            'requestedAt': str(pause.get('requestedAt') or pause_applied_at),
            'requestedBy': str(pause.get('requestedBy') or ''),
            'reason': pause_reason,
            'appliedAt': pause_applied_at,
        },
        'resume': resume,
        'loopState': {
            'lastLoop': int(loop_state.get('last_loop', 0) or 0),
            'pendingItems': [str(item) for item in (loop_state.get('pending_items') or []) if str(item).strip()],
        },
    }
    return supervisor


def supervisor_snapshot(project_root: Path, cfg: dict | None = None, persist: bool = False) -> dict:
    if not project_root.exists():
        return {
            'updatedAt': '',
            'projectRoot': str(project_root),
            'roles': (cfg or load_cfg()).get('roles', {}),
            'state': {'status': 'idle', 'projectRoot': str(project_root), 'roles': (cfg or load_cfg()).get('roles', {})},
            'run': {},
            'actors': {},
            'activeActors': [],
            'startingActors': [],
            'slowActors': [],
            'stuckActors': [],
            'degradedActors': [],
            'recoveringActors': [],
            'blockedActors': [],
            'watchdog': {'updatedAt': '', 'lastRecovery': ''},
            'recovery': {'updatedAt': '', 'lastDecision': {}, 'events': []},
            'pause': {'requested': False, 'requestedAt': '', 'requestedBy': '', 'reason': '', 'appliedAt': ''},
            'resume': {'runId': '', 'latestLoop': 0, 'safePoint': 'none', 'resumeable': False, 'reason': '', 'pendingItems': [], 'lastReviewStatus': '', 'checkpoints': []},
            'loopState': {'lastLoop': 0, 'pendingItems': []},
        }
    data = build_supervisor_state(project_root, cfg=cfg)
    if persist:
        save_supervisor_state(project_root, data)
    return data


def export_config_bundle(path_str: str, with_secrets: bool = False) -> Path:
    target = Path(path_str).expanduser().resolve()
    bundle = {
        'version': 3,
        'appVersion': APP_VERSION,
        'exportedAt': ts(),
        'config': load_cfg(),
        'state': get_state(),
    }
    if with_secrets and SECRETS_FILE.exists():
        bundle['secretsEnv'] = SECRETS_FILE.read_text(encoding='utf-8', errors='ignore')

    # Export CC data (providers, subscriptions, agents, config, secrets)
    try:
        from .control_center.registry import (
            CC_PROVIDERS, CC_SUBSCRIPTIONS, CC_AGENTS, CC_CONFIG as CC_CFG_FILE,
            is_control_center_initialized,
        )
        from .control_center.credentials import SECRETS_FILE as CC_SECRETS, MASTER_KEY_FILE

        if is_control_center_initialized():
            cc_data: dict = {}
            for label, path in [('providers', CC_PROVIDERS), ('subscriptions', CC_SUBSCRIPTIONS),
                                ('agents', CC_AGENTS), ('config', CC_CFG_FILE)]:
                if path.exists():
                    try:
                        cc_data[label] = json.loads(path.read_text(encoding='utf-8'))
                    except Exception:
                        pass
            if with_secrets:
                if CC_SECRETS.exists():
                    try:
                        cc_data['secrets'] = json.loads(CC_SECRETS.read_text(encoding='utf-8'))
                    except Exception:
                        pass
                if MASTER_KEY_FILE.exists():
                    cc_data['masterKey'] = MASTER_KEY_FILE.read_text(encoding='utf-8').strip()
            bundle['controlCenter'] = cc_data
    except ImportError:
        pass

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(target, 0o600)
    return target


def import_config_bundle(path_str: str, with_secrets: bool = False) -> tuple[Path, bool]:
    source = Path(path_str).expanduser().resolve()
    bundle = json.loads(source.read_text(encoding='utf-8'))
    cfg = bundle.get('config')
    if not isinstance(cfg, dict):
        raise SystemExit('Ungültiger Config-Export: config fehlt oder ist kein Objekt')
    save_cfg(cfg)
    state = bundle.get('state')
    if isinstance(state, dict):
        set_state(state)
    imported_secrets = False
    if with_secrets and isinstance(bundle.get('secretsEnv'), str):
        SECRETS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SECRETS_FILE.write_text(bundle['secretsEnv'], encoding='utf-8')
        os.chmod(SECRETS_FILE, 0o600)
        imported_secrets = True

    # Import CC data if present
    cc_data = bundle.get('controlCenter')
    if isinstance(cc_data, dict):
        try:
            from .control_center.registry import (
                CC_BASE, CC_PROVIDERS, CC_SUBSCRIPTIONS, CC_AGENTS,
                CC_CONFIG as CC_CFG_FILE, ensure_cc_dir,
            )
            from .control_center.credentials import SECRETS_FILE as CC_SECRETS, MASTER_KEY_FILE
            import stat

            ensure_cc_dir()
            for label, path in [('providers', CC_PROVIDERS), ('subscriptions', CC_SUBSCRIPTIONS),
                                ('agents', CC_AGENTS), ('config', CC_CFG_FILE)]:
                if label in cc_data and isinstance(cc_data[label], (dict, list)):
                    path.write_text(json.dumps(cc_data[label], indent=2, ensure_ascii=False), encoding='utf-8')

            if with_secrets:
                if 'secrets' in cc_data and isinstance(cc_data['secrets'], dict):
                    CC_SECRETS.parent.mkdir(parents=True, exist_ok=True)
                    CC_SECRETS.write_text(json.dumps(cc_data['secrets'], indent=2, ensure_ascii=False), encoding='utf-8')
                    os.chmod(CC_SECRETS, stat.S_IRUSR | stat.S_IWUSR)
                    imported_secrets = True
                if 'masterKey' in cc_data and isinstance(cc_data['masterKey'], str):
                    MASTER_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
                    MASTER_KEY_FILE.write_text(cc_data['masterKey'], encoding='utf-8')
                    os.chmod(MASTER_KEY_FILE, stat.S_IRUSR | stat.S_IWUSR)
        except ImportError:
            pass

    return source, imported_secrets


def handoff_path(project_root: Path, agent_name: str, loop: int) -> Path:
    safe = agent_name.replace('/', '-')
    return project_root / '.coder' / f'{safe}_handoff_{loop}.md'


def write_handoff(project_root: Path, agent_name: str, loop: int, content: str) -> None:
    path = handoff_path(project_root, agent_name, loop)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')
    _write_current_run_copy(project_root, str(path.relative_to(project_root)), content)


def pending_items_text(items: list[str]) -> str:
    if not items:
        return '(keine offenen Punkte)'
    return '\n'.join(f'- {item}' for item in items)


def collect_pending_items(dispatch: dict, verifier_json: dict | None, review_json: dict | None) -> list[str]:
    if str((review_json or {}).get('status', '')).lower() == 'done':
        return []
    items: list[str] = []
    if verifier_json:
        for value in verifier_json.get('must_fix', []) or []:
            if isinstance(value, str) and value.strip():
                items.append(value.strip())
        if str(verifier_json.get('status', '')).lower() != 'accepted':
            for value in verifier_json.get('findings', []) or []:
                if isinstance(value, str) and value.strip():
                    items.append(value.strip())
    if review_json:
        for value in review_json.get('changes_required', []) or []:
            if isinstance(value, str) and value.strip():
                items.append(value.strip())
    deduped: list[str] = []
    for item in items:
        if item not in deduped:
            deduped.append(item)
    return deduped


def normalize_review_result(review_json: dict | None, verifier_json: dict | None, coder_json: dict | None) -> dict | None:
    if not review_json:
        return review_json
    verifier_status = str((verifier_json or {}).get('status', '')).lower()
    coder_status = str((coder_json or {}).get('status', '')).lower()
    review_status = str(review_json.get('status', '')).lower()

    if verifier_status == 'blocked' and review_status != 'blocked':
        review_json = dict(review_json)
        review_json['status'] = 'blocked'
        review_json['decision'] = 'Verifier meldet Blocker; Boss-Abschluss wurde überschrieben.'
        return review_json
    if verifier_status == 'needs_fix' and review_status == 'done':
        review_json = dict(review_json)
        review_json['status'] = 'continue'
        review_json['decision'] = 'Verifier fordert Fixes; done wurde auf continue überschrieben.'
        return review_json
    if coder_status == 'blocked' and review_status == 'done':
        review_json = dict(review_json)
        review_json['status'] = 'continue'
        review_json['decision'] = 'Coder meldet Blocker/Partial; done wurde auf continue überschrieben.'
        return review_json
    return review_json


def _failure_kind(detail: str, parsed: dict | None = None) -> str:
    """Delegate to schemas.classify_error() for error classification."""
    return classify_error(detail, parsed).value


def boss_recovery_policy(stage: str, detail: str, attempt: int, max_attempts: int, parsed: dict | None = None) -> dict:
    # Use ErrorClass from schemas for classification
    error_class = classify_error(detail, parsed)
    kind = error_class.value
    if attempt < max_attempts:
        action = 'retry'
        summary = f'Boss-{stage} wird erneut versucht ({attempt}/{max_attempts})'
    elif stage == 'init':
        action = 'fallback_plan'
        summary = 'Boss-Init bleibt fehlerhaft; Fallback-Plan wird verwendet'
    else:
        action = 'block'
        summary = f'Boss-{stage} bleibt fehlerhaft; Lauf wird blockiert'
    return {
        'actor': 'boss',
        'stage': stage,
        'kind': kind,
        'action': action,
        'summary': summary,
        'detail': str(detail or ''),
        'retries': int(attempt),
    }


def coder_recovery_policy(
    agent_name: str,
    detail: str,
    attempt: int,
    total_attempts: int,
    parsed: dict | None = None,
) -> dict:
    # Use ErrorClass from schemas for classification
    error_class = classify_error(detail, parsed)
    status = str((parsed or {}).get('status', '')).lower()
    if status in ('implemented', 'accepted', 'done', 'ok'):
        action = 'accept'
        summary = f'{agent_name} hat einen verwertbaren Coder-Output geliefert'
    elif status in ('partial', 'partial_success', 'degraded'):
        action = 'accept_partial'
        summary = f'{agent_name} liefert nur Teilfortschritt; Ergebnis wird als partial akzeptiert'
    elif attempt < total_attempts:
        action = 'fallback'
        summary = f'{agent_name} bleibt fehlerhaft; naechster Coder-Versuch startet'
    else:
        action = 'block'
        summary = f'{agent_name} bleibt fehlerhaft; kein weiterer Coder verfuegbar'
    return {
        'actor': agent_name,
        'stage': 'coder',
        'kind': error_class.value,
        'action': action,
        'summary': summary,
        'detail': str(detail or status or ''),
        'retries': int(attempt),
    }


def verifier_recovery_policy(detail: str, attempt: int, max_attempts: int, parsed: dict | None = None) -> dict:
    # Use ErrorClass from schemas for classification
    error_class = classify_error(detail, parsed)
    if parsed:
        return {
            'actor': 'verifier',
            'stage': 'verifier',
            'kind': 'ok',
            'action': 'accept',
            'summary': 'Verifier-Review ist verwertbar',
            'detail': '',
            'retries': int(attempt),
        }
    if attempt < max_attempts:
        action = 'retry_compact'
        summary = f'Verifier wird mit kompakterem Kontext erneut gestartet ({attempt}/{max_attempts})'
    else:
        action = 'block'
        summary = 'Verifier konnte keinen verlässlichen Review liefern'
    return {
        'actor': 'verifier',
        'stage': 'verifier',
        'kind': error_class.value,
        'action': action,
        'summary': summary,
        'detail': str(detail or ''),
        'retries': int(attempt),
    }


def coder_fallback_name(cfg: dict) -> str | None:
    fallback = cfg.get('fallbacks', {}).get('coder')
    if not fallback or fallback == cfg.get('roles', {}).get('coder'):
        return None
    if fallback not in cfg.get('agents', {}):
        return None
    return fallback


def _extract_balanced_object(text: str) -> str | None:
    depth = 0
    in_string = False
    escape = False
    start: int | None = None
    for idx, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == '{':
            if depth == 0:
                start = idx
            depth += 1
        elif ch == '}':
            if depth == 0:
                continue
            depth -= 1
            if depth == 0 and start is not None:
                return text[start : idx + 1]
    return None


def _repair_jsonish(text: str) -> str:
    out: list[str] = []
    in_string = False
    escape = False
    for ch in text:
        if in_string:
            if escape:
                out.append(ch)
                escape = False
                continue
            if ch == '\\':
                out.append(ch)
                escape = True
                continue
            if ch == '"':
                out.append(ch)
                in_string = False
                continue
            if ch == '\n':
                out.append('\\n')
                continue
            if ch == '\r':
                out.append('\\r')
                continue
            if ch == '\t':
                out.append('\\t')
                continue
            if ch == '\x00':
                continue
            out.append(ch)
            continue
        if ch == '"':
            in_string = True
        out.append(ch)
    return ''.join(out)


def extract_json(text: str) -> dict | None:
    candidates: list[str] = []
    fenced = re.search(r"```json\s*(.*?)```", text, flags=re.S | re.I)
    if fenced and fenced.group(1).strip():
        candidates.append(fenced.group(1).strip())
    stripped = text.strip()
    if stripped:
        candidates.append(stripped)
    balanced = _extract_balanced_object(stripped)
    if balanced:
        candidates.append(balanced)
    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        variants = [candidate]
        candidate_balanced = _extract_balanced_object(candidate)
        if candidate_balanced and candidate_balanced not in variants:
            variants.append(candidate_balanced)
        repaired = _repair_jsonish(candidate)
        if repaired not in variants:
            variants.append(repaired)
        if candidate_balanced:
            repaired_balanced = _repair_jsonish(candidate_balanced)
            if repaired_balanced not in variants:
                variants.append(repaired_balanced)
        for variant in variants:
            try:
                return json.loads(variant)
            except Exception:
                continue
    return None


def _normalize_text_value(value: object, fallback: str = '') -> str:
    if value is None:
        return fallback
    return str(value).replace('\x00', '').strip()


def _normalize_text_list(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    normalized: list[str] = []
    for value in values:
        text = _normalize_text_value(value)
        if text:
            normalized.append(text)
    return normalized


def normalize_stage_payload(stage: str, payload: dict | None, loop: int = 0) -> dict | None:
    """Normalize payload - now delegates to schemas module."""
    if not isinstance(payload, dict):
        return None
    return _normalize_payload(stage, payload, loop)


def validate_stage_payload(stage: str, payload: dict | None) -> list[str]:
    """Validate payload - now delegates to schemas module."""
    if not isinstance(payload, dict):
        return ['payload missing']
    return _validate_fields(stage, payload)


def build_boss_init_assignment(requirements: str, project_root: Path, roles: dict, req_file: Path, protocol_existing: str) -> str:
    boss_name = boss_identity(roles['boss'])
    schema = {
        "summary": "string",
        "project_name": "string",
        "structure": ["relative/path"],
        "plan_steps": [{"id": "S1", "title": "...", "goal": "..."}],
        "init_commands": ["mkdir -p src tests"],
    }
    return (
        f"# DU BIST DER BOSS/ORCHESTRATOR\n"
        f"Boss-Agent: {boss_name}\n"
        f"Du wirst als {roles['boss']} ausgeführt.\n"
        f"Deine Aufgaben als Boss/Projekt-Manager:\n"
        f"1. Lese die Projektanforderungen aus: {req_file}\n"
        f"2. Nutze das Verzeichnis der Projektdatei als Workspace: {project_root}\n"
        f"3. Erstelle einen konkreten Plan\n"
        f"4. STEURE {roles['coder']} (Coder) und {roles['verifier']} (Verifier)\n\n"
        "ROLLEN:\n"
        f"- BOSS/ORCHESTRATOR: DU ({boss_name}) - koordiniert alles\n"
        f"- CODER: {roles['coder']} - setzt Code um\n"
        f"- VERIFIER: {roles['verifier']} - prüft Code auf Fehler und Vollständigkeit\n\n"
        "WICHTIG - SO ARBEITEST DU:\n"
        f"- Arbeitsverzeichnis: {project_root}\n"
        "- In diesem Schritt nur analysieren und planen; schreibe keine Dateien und fuehre keine Shell-Kommandos aus.\n"
        "- Die Workspace-Struktur und Steuerdateien erstellt der Orchestrator fuer dich.\n"
        f"- Formuliere konkrete Arbeitsaufträge für {roles['coder']} und Prüfschwerpunkte für {roles['verifier']}\n"
        f"- Dokumentiere ALLES in Projekt-Plan.md (APPEND-ONLY)\n\n"
        "FORMATREGELN:\n"
        "- Antworte mit einem einzelnen JSON-Objekt und sonst nichts.\n"
        "- Keine Markdown-Codeblöcke, keine Backticks, keine Prosa vor oder nach dem JSON.\n"
        "- Alle String-Felder nur als Klartext, ohne eingebettete Codeblöcke.\n\n"
        "ANTWORTE NUR ALS JSON nach diesem Schema:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
        + "\n\nANFORDERUNGEN:\n" + requirements
        + "\n\nBESTEHENDES PROTOKOLL:\n" + (protocol_existing or '(leer)')
    )


def build_boss_dispatch_prompt(
    plan_text: str,
    step_index: int,
    roles: dict,
    project_root: Path,
    protocol_recent: str,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None = None,
    parallel_plan: dict | None = None,
    ultra_compact: bool = False,
    minimal: bool = False,
    verifier_backlog_count: int = 0,
    error_log_entries: list[dict] | None = None,
) -> str:
    boss_name = boss_identity(roles['boss'])
    compact_boss = str(roles.get('boss') or '').strip().lower() in ('codex', 'claude')
    parallel_plan = parallel_plan or {}
    parallel_enabled = bool(parallel_plan.get('enabled'))

    # Error log recovery section - if there were previous errors, Boss MUST resolve them
    error_recovery_section = ''
    if error_log_entries:
        lines = ['FEHLER-LOG VORHERIGER LOOPS — DU MUSST DIESE FEHLER ZUERST LÖSEN:']
        for err in error_log_entries[-5:]:  # Last 5 errors max
            err_type = str(err.get('type') or 'unknown')
            err_msg = str(err.get('message') or '')
            err_ctx = err.get('context') or {}
            lines.append(f"  - {err_type}: {err_msg}")
            if err_ctx.get('last_action'):
                lines.append(f"    Letzte Aktion: {err_ctx['last_action']}")
            if err_ctx.get('worker_id'):
                lines.append(f"    Worker: {err_ctx['worker_id']}")
        error_recovery_section = '\n'.join(lines) + '\n\n'
    schema = {
        "loop": step_index,
        "status": "dispatch|done|blocked",
        "summary": "string",
        "goal": "string",
        "coder_prompt": "string",
        "verifier_focus": ["..."],
        "done_when": ["..."],
        "notes": "string",
    }
    if parallel_enabled:
        schema["coding_tasks"] = [
            {
                "id": "task-1",
                "title": "string",
                "goal": "string",
                "summary": "string",
                "coder_prompt": "string",
                "verifier_focus": ["..."],
                "done_when": ["..."],
                "priority": "high|medium|low",
                "focus_paths": ["relative/path"],
            }
        ]
        schema["parallel_strategy"] = "string"
    ref_repo_section = reference_repo_context_text(project_root, compact=True)
    if compact_boss:
        ref_repo_section = _trim_text(ref_repo_section, 140 if ultra_compact else 520)
    warmup_limit = 40 if minimal else (60 if ultra_compact else (220 if parallel_enabled and compact_boss else (320 if compact_boss else 900)))
    plan_limit = 120 if minimal else (180 if ultra_compact else (700 if parallel_enabled and compact_boss else (1100 if compact_boss else 2200)))
    protocol_limit = 80 if minimal else (160 if ultra_compact else (800 if parallel_enabled and compact_boss else (1200 if compact_boss else 2600)))
    warmup_section = _trim_text(warmup_guidance_text(warmup_profiles or {}), warmup_limit)
    plan_section = _markdown_outline(plan_text, plan_limit) if minimal else _trim_text(plan_text, plan_limit)
    protocol_section = _markdown_outline(protocol_recent, protocol_limit, max_lines=8) if minimal else _trim_text(protocol_recent, protocol_limit)
    coder_guidance = _coder_dispatch_guidance(roles)
    protocol_guidance = _protocol_dispatch_guidance()
    if minimal:
        schema_text = (
            '{"loop":1,"status":"dispatch|done|blocked","goal":"...","coder_prompt":"...",'
            '"verifier_focus":["..."],"done_when":["..."],'
            '"coding_tasks":[{"id":"task-1","goal":"...","coder_prompt":"...",'
            '"done_when":["..."],"focus_paths":["relative/path"]}]}'
            if parallel_enabled else
            '{"loop":1,"status":"dispatch|done|blocked","goal":"...","coder_prompt":"...",'
            '"verifier_focus":["..."],"done_when":["..."]}'
        )
        parallel_note = (
            f"PARALLEL: max {int(parallel_plan.get('maxWorkers') or 1)} tasks; nur getrennte Ziele; "
            "sonst nur EIN coder_prompt.\n\n"
            if parallel_enabled else ""
        )
        return (
            f"# LOOP {step_index} BOSS DISPATCH ({boss_name})\n\n"
            f"Projekt={project_root}\nBoss={roles['boss']}\nCoder={roles['coder']}\nVerifier={roles['verifier']}\n\n"
            "Nur planen. Keine Dateien. Keine Shell. Nur JSON.\n"
            "Nur real vorhandene Dateien zaehlen als umgesetzt.\n\n"
            + parallel_note
            + f"OFFENE PUNKTE:\n{_trim_text(pending_items_text(open_items), 180)}\n\n"
            + f"PLAN-OUTLINE:\n{plan_section}\n\n"
            + f"PROTOKOLL-OUTLINE:\n{protocol_section}\n\n"
            + "SCHEMA:\n"
            + schema_text
        )
    if ultra_compact:
        schema_text = (
            '{"loop":1,"status":"dispatch|done|blocked","summary":"...","goal":"...",'
            '"coder_prompt":"...","verifier_focus":["..."],"done_when":["..."],"notes":"...",'
            '"coding_tasks":[{"id":"task-1","title":"...","goal":"...","coder_prompt":"...",'
            '"verifier_focus":["..."],"done_when":["..."],"priority":"high|medium|low",'
            '"focus_paths":["relative/path"]}],"parallel_strategy":"..."}'
            if parallel_enabled else
            '{"loop":1,"status":"dispatch|done|blocked","summary":"...","goal":"...",'
            '"coder_prompt":"...","verifier_focus":["..."],"done_when":["..."],"notes":"..."}'
        )
        backlog_note = (
            f"VERIFIER-BACKLOG: {verifier_backlog_count} Tasks ausstehend — dispatch bevorzugt weniger Tasks. "
            if parallel_enabled and verifier_backlog_count > 0 else ""
        )
        parallel_note = (
            f"PARALLEL: bis zu {int(parallel_plan.get('maxWorkers') or 1)} coding_tasks; nur klar getrennte Aufgaben; "
            "bei Unsicherheit nur EIN coder_prompt.\n\n"
            f"{backlog_note}"
            if parallel_enabled else ""
        )
        ref_repo_line = f"REFERENZ-REPO:\n{ref_repo_section}\n\n" if ref_repo_section else ""
        return (
            f"# LOOP {step_index} BOSS DISPATCH ({boss_name})\n\n"
            f"Projekt={project_root}\nBoss={roles['boss']}\nCoder={roles['coder']}\nVerifier={roles['verifier']}\n\n"
            "Nur planen. Keine Dateioperationen. Keine Shell-Kommandos. Nur ein JSON-Objekt.\n"
            "Waehle den kleinstmoeglichen naechsten umsetzbaren Slice.\n"
            "Nur physisch sichtbare Dateien im REFERENZ-REPO gelten als umgesetzt.\n\n"
            + parallel_note
            + f"OFFENE PUNKTE:\n{pending_items_text(open_items)}\n\n"
            + f"PLAN-KERN:\n{plan_section}\n\n"
            + f"PROTOKOLL-KERN:\n{protocol_section}\n\n"
            + f"WARMUP-HINWEISE:\n{warmup_section}\n\n"
            + ref_repo_line
            + error_recovery_section
            + "JSON-REGELN:\n"
            "- kein Markdown\n"
            "- keine Prosa ausserhalb des JSON\n"
            "- coding_tasks nur wenn wirklich parallelisierbar\n\n"
            + "SCHEMA:\n"
            + schema_text
        )
    repo_truth_note = (
        "PRODUKT-REPO-WAHRHEITSREGEL:\n"
        "- Nur physisch vorhandene Dateien im REFERENZ-REPO zaehlen als umgesetzt.\n"
        "- Historische Claims ohne realen Dateistand bleiben offen.\n\n"
        if compact_boss else
        "PRODUKT-REPO-WAHRHEITSREGEL:\n"
        "- Fuer Selbstverbesserungs- oder Repo-Erweiterungsaufgaben zaehlen nur physisch vorhandene Dateien im REFERENZ-REPO als umgesetzt.\n"
        "- Alte Protokoll-Eintraege, historische JSON-Artefakte oder behauptete fruehere Erfolge ersetzen keinen realen Dateistand.\n"
        "- Wenn eine frueher behauptete Produktdatei im REFERENZ-REPO aktuell fehlt, behandle den Teil weiterhin als offen.\n\n"
    )
    return (
        f"# LOOP {step_index} - BOSS DISPATCH ({boss_name})\n\n"
        f"Du bist der Boss-Agent {roles['boss']} ({boss_name}).\n"
        f"Arbeitsverzeichnis: {project_root}\n"
        f"Coder-Agent: {roles['coder']}\n"
        f"Verifier-Agent: {roles['verifier']}\n\n"
        "Deine Aufgabe:\n"
        "1. Lies Plan und aktuelles Protokoll.\n"
        "2. Entscheide das NÄCHSTE konkrete Arbeitspaket für den Coder.\n"
        "3. Formuliere einen expliziten Prompt für den Coder.\n"
        "4. Definiere, worauf der Verifier danach achten soll.\n"
        "5. Wenn das Projekt bereits vollständig ist, setze status=done.\n"
        "6. Wenn der Lauf blockiert ist, setze status=blocked.\n\n"
        "WICHTIG:\n"
        "- Du bist reiner Planer/Orchestrator und fuehrst selbst keine Dateioperationen aus.\n"
        "- Liefere ein EINZELNES fokussiertes Arbeitspaket pro Loop.\n"
        "- coder_prompt muss direkt an den Coder weitergereicht werden können.\n"
        "- done_when muss messbare Akzeptanzkriterien für diesen Loop enthalten.\n\n"
        + (
            "PARALLELMODUS:\n"
            f"- Du darfst bis zu {int(parallel_plan.get('maxWorkers') or 1)} klar getrennte coding_tasks erzeugen.\n"
            "- Zerlege nur wirklich unabhaengige Arbeitspakete.\n"
            "- Vermeide parallele Aufgaben mit demselben Zielpfad.\n"
            "- Halte coding_tasks extrem kompakt und fokussiert.\n"
            "- Wenn keine sinnvolle Parallelisierung moeglich ist, liefere nur das normale einzelne coder_prompt.\n"
            + (
                f"- VERIFIER-BACKLOG: {verifier_backlog_count} Task(s) stehen noch zur Prüfung aus. "
                "Dispatche in diesem Loop bevorzugt nur EINE Aufgabe.\n"
                if verifier_backlog_count > 0 else ""
            )
            + "\n"
            if parallel_enabled else ""
        )
        + ("- Halte deinen Output und das Arbeitspaket bewusst kompakt.\n\n" if compact_boss else "")
        + ("- ULTRA-COMPACT: Liefere nur die kleinstmoegliche verwertbare Dispatch-Entscheidung fuer diesen Loop.\n\n" if ultra_compact else "")
        + coder_guidance
        + protocol_guidance
        + (f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n" if ref_repo_section else "")
        + (repo_truth_note if ref_repo_section else "")
        + f"AGENT-HANDSHAKES:\n{warmup_section}\n\n"
        + error_recovery_section
        + "FORMATREGELN:\n"
        "- Ein einzelnes JSON-Objekt, sonst nichts.\n"
        "- Keine Markdown-Codeblöcke und keine Prosa außerhalb des JSON.\n\n"
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{pending_items_text(open_items)}\n\n"
        f"PLAN:\n{plan_section}\n\n"
        f"AKTUELLES PROTOKOLL:\n{protocol_section}\n\n"
        "ANTWORTE NUR ALS JSON:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )


def build_coder_execution_prompt(
    plan_text: str,
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch: dict,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None = None,
) -> str:
    schema = {
        "loop": loop,
        "status": "implemented|partial|blocked",
        "changes": ["file: description"],
        "tests": ["command + result"],
        "summary": "string",
        "notes": "string",
        "mkdirs": ["relative/path"],
        "file_patches": [{"path": "relative/path", "search": "exact old text", "replace": "new text"}],
        "file_appends": [{"path": "relative/path", "content": "text appended at end"}],
        "file_writes": [{"path": "relative/path", "content": "full file content"}],
        "file_deletes": ["relative/path"],
    }
    verifier_focus = dispatch.get('verifier_focus') or []
    done_when = dispatch.get('done_when') or []
    coder_profiles = {
        key: value for key, value in (warmup_profiles or {}).items()
        if key in ('coder', 'coder_fallback')
    }
    warmup_text = _trim_text(warmup_guidance_text(coder_profiles), 1200)
    ref_repo_section = reference_repo_context_text(project_root, compact=False)
    plan_section = _trim_text(plan_text, 1800)
    boss_summary = _trim_text(str(dispatch.get('summary', '')), 500)
    boss_goal = _trim_text(str(dispatch.get('goal', '')), 700)
    coder_explicit = _trim_text(str(dispatch.get('coder_prompt', '')), 5000)
    return (
        f"# LOOP {loop} - CODER EXECUTION\n\n"
        f"Du bist der Coder-Agent {roles['coder']}.\n"
        f"Arbeitsverzeichnis: {project_root}\n"
        "Du arbeitest DIREKT im Workspace und setzt den Boss-Auftrag um.\n"
        "Ändere die Projektdateien im Workspace. Antworte nur als JSON.\n"
        "WENN du keinen direkten Workspace-Zugriff hast, liefere stattdessen strukturierte Dateioperationen.\n"
        "Verwende dann relative Pfade innerhalb des Projekts in mkdirs, file_patches, file_appends, file_writes und file_deletes.\n"
        "Wenn der Boss explizit absolute Pfade innerhalb eines REFERENZ-REPOS nennt, darfst du genau diese absoluten Pfade verwenden.\n"
        "Bevorzuge file_patches fuer bestehende Dateien, damit der Output kompakt bleibt.\n"
        "Nutze file_appends fuer append-only Dateien wie Projektprotokolle oder Logs.\n"
        "Nutze file_writes nur fuer neue Dateien oder wenn ein kompletter kleiner Dateiinhalt sinnvoller ist.\n"
        "file_patches.search muss exakt im Zielfile vorkommen; replace ist der neue Text fuer genau diesen Treffer.\n"
        "file_appends.content ist der neue Textblock, der am Dateiende angehaengt wird.\n"
        "file_writes.content muss immer den vollständigen Ziel-Dateiinhalt enthalten.\n\n"
        + (f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n" if ref_repo_section else "")
        + f"PLAN:\n{plan_section}\n\n"
        f"BOSS SUMMARY:\n{boss_summary}\n\n"
        f"BOSS GOAL:\n{boss_goal}\n\n"
        f"EXPLIZITER CODER-PROMPT:\n{coder_explicit}\n\n"
        f"AKZEPTANZKRITERIEN DIESES LOOPS:\n{json.dumps(done_when, ensure_ascii=False, indent=2)}\n\n"
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{pending_items_text(open_items)}\n\n"
        f"VERIFIER-FOKUS ZUR ORIENTIERUNG:\n{json.dumps(verifier_focus, ensure_ascii=False, indent=2)}\n\n"
        f"WARM-UP-PROFILE FUER CODER/FALLBACK:\n{warmup_text}\n\n"
        "FORMATREGELN:\n"
        "- Antworte mit einem einzelnen JSON-Objekt und ohne Markdown-Codeblöcke.\n"
        "- Beschreibe Änderungen als Klartext, nicht als eingebettete Quellcodeblöcke.\n\n"
        "ANTWORTE NUR ALS JSON:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )


def build_api_coder_prompt(
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch: dict,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None = None,
) -> str:
    schema = {
        "loop": loop,
        "status": "implemented|partial|blocked",
        "changes": ["file: description"],
        "tests": ["command + result"],
        "summary": "string",
        "notes": "string",
        "mkdirs": ["relative/path"],
        "file_patches": [{"path": "relative/path", "search": "exact old text", "replace": "new text"}],
        "file_appends": [{"path": "relative/path", "content": "text appended at end"}],
        "file_writes": [{"path": "relative/path", "content": "full file content"}],
        "file_deletes": ["relative/path"],
    }
    coder_profiles = {
        key: value for key, value in (warmup_profiles or {}).items()
        if key in ('coder', 'coder_fallback')
    }
    warmup_text = _trim_text(warmup_guidance_text(coder_profiles), 280)
    boss_goal = _trim_text(str(dispatch.get('goal', '')), 220)
    coder_explicit = _trim_text(str(dispatch.get('coder_prompt', '')), 1600)
    repo_scan_focus = any(
        token in (boss_goal + '\n' + coder_explicit).lower()
        for token in ('repo-scan', 'integrationskarte', 'integrationspunkte', 'produkt-repo', 'referenz-repo')
    )
    ref_repo_section = reference_repo_context_text(project_root, compact=not repo_scan_focus)
    ref_repo_section = _trim_text(ref_repo_section, 520 if repo_scan_focus else 220)
    done_when = json.dumps((dispatch.get('done_when') or [])[:3], ensure_ascii=False, indent=2)
    verifier_focus = json.dumps((dispatch.get('verifier_focus') or [])[:3], ensure_ascii=False, indent=2)
    open_items_text = pending_items_text((open_items or [])[:6])
    focus_paths = _extract_dispatch_focus_paths(project_root, dispatch)
    focus_status = _trim_text(focused_file_status_text(project_root, focus_paths, limit=4), 220) if focus_paths else ''
    focus_context = _trim_text(
        focused_file_context_text(project_root, focus_paths, compact=True, fallback_limit=2, coder_json=None),
        500,
    ) if focus_paths else ''
    protocol_focus = any(path == 'Projekt-Plan.md' or path.startswith('Projekt-Plan-') for path in focus_paths)
    parts = [
        f"# LOOP {loop} - API CODER EXECUTION\n\n",
        f"Du bist der Coder-Agent {roles['coder']}.\n",
        f"Arbeitsverzeichnis: {project_root}\n",
        "Du hast KEINEN direkten Workspace-Zugriff.\n",
        "Liefere deshalb ausschliesslich strukturierte Dateioperationen als JSON.\n",
        "Nutze bevorzugt file_patches fuer bestehende Dateien.\n",
        "Nutze file_appends fuer append-only Dateien oder Protokolle, wenn am Dateiende nur ein neuer Block angehaengt werden soll.\n",
        "Wenn ein Suchtext mehrfach vorkommt, muss file_patches.search den umgebenden eindeutigen Absatz oder die ganze Zielzeile enthalten.\n",
        "Wenn der Auftrag fuer einen Loop zu gross ist, implementiere die kleinste in sich nuetzliche Teilschicht, setze status=partial und benenne den Rest klar in notes.\n",
        "Behaupte keine physischen Dateiaenderungen, die nicht in mkdirs/file_patches/file_appends/file_writes/file_deletes beschrieben sind.\n\n",
    ]
    if ref_repo_section:
        parts.append(f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n")
        parts.append(
            "REFERENZ-REPO-ANALYSEREGEL:\n"
            "- Nenne nur Pfade, Dateien, Module oder Entry-Points, die im eingebetteten Referenz-Snapshot sichtbar sind oder explizit im Auftrag genannt werden.\n"
            "- Wenn ein Bereich aus dem Snapshot nicht belastbar ableitbar ist, markiere ihn als offen/unklar statt generische Standardstrukturen zu erfinden.\n\n"
        )
    parts.extend([
        f"BOSS GOAL:\n{boss_goal}\n\n",
        f"KONKRETER ARBEITSAUFTRAG:\n{coder_explicit}\n\n",
        f"AKZEPTANZKRITERIEN:\n{done_when}\n\n",
        f"VERIFIER-FOKUS:\n{verifier_focus}\n\n",
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{open_items_text}\n\n",
    ])
    if focus_paths:
        parts.extend([
            f"ZIELDATEIEN:\n{pending_items_text(focus_paths)}\n\n",
            f"DATEI-STATUS:\n{focus_status}\n\n",
            f"DATEI-KONTEXT:\n{focus_context}\n\n",
        ])
    if protocol_focus:
        parts.extend([
            "APPEND-ONLY-PROTOKOLLREGEL:\n",
            "- Wenn `Projekt-Plan.md` betroffen ist, darfst du historische Protokollbloecke nicht umschreiben oder bereinigen.\n",
            "- Aendere keine rohen Boss-/Coder-/Verifier-Prompts oder JSON-Protokolleintraege im Verlauf der Datei.\n",
            "- Loese Widersprueche nur durch einen neuen klarstellenden Eintrag am Dateiende.\n",
            "- Fuer solche Aufgaben ist `file_appends` fast immer besser geeignet als `file_patches`.\n",
            "- Nenne fuer Analyseaufgaben konkrete Symbolnamen, Funktionen, Klassen oder Subcommands statt generischer Beschreibungen wie nur 'Orchestrator class'.\n",
            "- Wenn der Auftrag nur durch Umschreiben alter Protokollbloecke loesbar waere, liefere status=blocked oder status=partial mit einer kurzen Begruendung.\n\n",
        ])
    parts.extend([
        f"WARM-UP-PROFIL:\n{warmup_text}\n\n",
        "FORMATREGELN:\n",
        "- Gib ein einzelnes JSON-Objekt aus und sonst nichts.\n",
        "- Kein Markdown, keine Code-Fences, keine Prosa vor oder nach dem JSON.\n",
        "- Verwende nur relative Projektpfade.\n",
        "- Halte den Output kompakt.\n\n",
        "ANTWORTE NUR ALS JSON:\n",
        json.dumps(schema, ensure_ascii=False, indent=2),
    ])
    return ''.join(parts)


def apply_structured_changes_to_workspace(workspace: Path, project_root: Path, coder_json: dict | None) -> list[str]:
    """Apply structured coder changes to a specific workspace (used for parallel worker workspaces)."""
    if not isinstance(coder_json, dict):
        return []

    applied: list[str] = []

    # Helper to convert absolute paths to workspace-relative paths
    def to_workspace_path(raw_path: str) -> str:
        raw = str(raw_path).strip()
        if not raw:
            return ''
        # If it's an absolute path, try to make it relative to project_root
        if Path(raw).is_absolute():
            try:
                p = Path(raw)
                # Try to make it relative to workspace
                if p.is_relative_to(workspace):
                    return str(p.relative_to(workspace))
                # Try to make it relative to project_root
                if p.is_relative_to(project_root):
                    return str(p.relative_to(project_root))
            except ValueError:
                pass
        return raw

    # Handle mkdirs
    for raw_dir in coder_json.get('mkdirs') or []:
        try:
            rel_path = to_workspace_path(raw_dir)
            if rel_path:
                path = workspace / rel_path
                path.mkdir(parents=True, exist_ok=True)
                applied.append(f'created {rel_path}/')
        except Exception:
            pass

    # Handle file_writes
    for item in coder_json.get('file_writes') or []:
        if not isinstance(item, dict):
            continue
        try:
            raw_path = str(item.get('path') or '')
            if not raw_path:
                continue
            rel_path = to_workspace_path(raw_path)
            if not rel_path:
                continue
            path = workspace / rel_path
            content = str(item.get('content') or '')
            existed = path.exists()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
            applied.append(f'{"modified" if existed else "created"} {rel_path}')
        except Exception:
            pass

    # Handle file_deletes
    for raw_file in coder_json.get('file_deletes') or []:
        try:
            rel_path = to_workspace_path(raw_file)
            if not rel_path:
                continue
            path = workspace / rel_path
            if path.exists() and path.is_file():
                path.unlink()
                applied.append(f'deleted {rel_path}')
            else:
                applied.append(f'skipped_missing {rel_path}')
        except Exception:
            pass

    return applied


def apply_structured_coder_changes(project_root: Path, coder_json: dict | None, is_workspace: bool = False, real_project_root: Path | None = None) -> list[str]:
    """Apply structured coder changes to project_root or worker workspace.

    Args:
        project_root: Target directory for changes (project root or worker workspace)
        coder_json: Coder result JSON with file_writes, mkdirs, etc.
        is_workspace: If True, write to workspace instead of project_root
        real_project_root: The actual project root (needed when is_workspace=True to resolve absolute paths)
    """
    if not isinstance(coder_json, dict):
        return []

    applied: list[str] = []
    skipped: list[str] = []
    structured_requested = any(
        coder_json.get(key) for key in ('mkdirs', 'file_writes', 'file_patches', 'file_appends', 'file_deletes')
    )

    # Determine the actual target and source paths
    target_root = project_root  # Where files will be written
    source_root = real_project_root if is_workspace else project_root  # What paths are relative to

    # Helper to convert absolute paths to workspace-relative when is_workspace=True
    def _resolve_for_workspace(raw_path: str) -> tuple[Path | None, str]:
        if not is_workspace:
            return _resolve_allowed_change_path(project_root, raw_path)
        # For workspace, handle absolute paths from API-based coders
        path_str = str(raw_path).strip()
        if not path_str:
            return None, ''
        p = Path(path_str)
        if p.is_absolute():
            try:
                # Try to make it relative to real_project_root
                if source_root and p.is_relative_to(source_root):
                    rel = str(p.relative_to(source_root))
                    # Write to workspace (target_root), not project_root!
                    return target_root / rel, rel
            except ValueError:
                pass
        # Fall back to normal resolution
        return _resolve_allowed_change_path(project_root, raw_path)

    for raw_dir in coder_json.get('mkdirs') or []:
        path, rel = _resolve_for_workspace(str(raw_dir))
        if not path:
            if rel:
                skipped.append(rel)
            continue
        path.mkdir(parents=True, exist_ok=True)
        applied.append(f'created {rel}/')

    for item in coder_json.get('file_writes') or []:
        if not isinstance(item, dict):
            continue
        path, rel = _resolve_for_workspace(str(item.get('path') or ''))
        if not path:
            if item.get('path'):
                skipped.append(str(item.get('path')))
            continue
        content = str(item.get('content') or '')
        existed = path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        applied.append(f'{"modified" if existed else "created"} {rel}')

    for item in coder_json.get('file_patches') or []:
        if not isinstance(item, dict):
            continue
        path, rel = _resolve_for_workspace(str(item.get('path') or ''))
        if not path:
            if item.get('path'):
                skipped.append(str(item.get('path')))
            continue
        if not path.exists() or not path.is_file():
            skipped.append(f'{rel or item.get("path")} (missing patch target)')
            continue
        search = str(item.get('search') or '')
        replace = str(item.get('replace') or '')
        if not search:
            skipped.append(f'{rel} (empty patch search)')
            continue
        content = path.read_text(encoding='utf-8', errors='ignore')
        hits = content.count(search)
        if hits != 1:
            skipped.append(f'{rel} (patch search hits={hits})')
            continue
        updated = content.replace(search, replace, 1)
        if updated == content:
            continue
        path.write_text(updated, encoding='utf-8')
        applied.append(f'modified {rel}')

    for item in coder_json.get('file_appends') or []:
        if not isinstance(item, dict):
            continue
        path, rel = _resolve_for_workspace(str(item.get('path') or ''))
        if not path:
            if item.get('path'):
                skipped.append(str(item.get('path')))
            continue
        content = str(item.get('content') or '')
        if not content:
            skipped.append(f'{rel} (empty append content)')
            continue
        existed = path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as f:
            f.write(content)
        applied.append(f'{"appended" if existed else "created"} {rel}')

    for raw_file in coder_json.get('file_deletes') or []:
        path, rel = _resolve_for_workspace(str(raw_file))
        if not path:
            if rel:
                skipped.append(rel)
            continue
        if path.exists() and path.is_file():
            path.unlink()
            applied.append(f'deleted {rel}')

    if applied:
        existing = [str(item) for item in (coder_json.get('changes') or []) if str(item).strip()]
        merged: list[str] = []
        for item in existing + applied:
            if item not in merged:
                merged.append(item)
        coder_json['changes'] = merged

    if skipped:
        note = f"Übersprungene strukturierte Pfade: {', '.join(skipped[:6])}"
        existing_note = str(coder_json.get('notes') or '').strip()
        coder_json['notes'] = f"{existing_note}\n{note}".strip() if existing_note else note

    status = str(coder_json.get('status') or '').lower()
    if structured_requested and skipped and not applied and status in ('implemented', 'partial_success'):
        coder_json['status'] = 'blocked'
        summary = str(coder_json.get('summary') or '').strip()
        failure_note = 'Keine strukturierten Änderungen konnten im Workspace angewendet werden.'
        coder_json['summary'] = f'{summary} {failure_note}'.strip() if summary else failure_note
    elif structured_requested and skipped and applied and status == 'implemented':
        coder_json['status'] = 'partial_success'

    return applied


def parallel_runtime_settings(cfg: dict, enabled: bool = False, max_parallel: int = 0, workers: str = '', worker_timeout: int = 0) -> dict:
    runtime_cfg = dict(cfg)
    runtime_cfg['parallel'] = dict(cfg.get('parallel') or {})
    if enabled:
        runtime_cfg['parallel']['enabled'] = True
    if max_parallel:
        runtime_cfg['parallel']['maxWorkers'] = int(max_parallel)
    if workers:
        runtime_cfg['parallel']['workers'] = [{'agent': item, 'count': 1} for item in workers.split(',') if item.strip()]
    if worker_timeout > 0:
        runtime_cfg['parallel']['workerTimeoutSecs'] = int(worker_timeout)
    return resolve_worker_pool(runtime_cfg, override_workers=workers, override_max=max_parallel)


def parallel_runtime_snapshot(project_root: Path, cfg: dict) -> dict:
    settings = resolve_worker_pool(cfg)
    task_queue = {}
    verifier_queue = {}
    workers_state = {}
    for path, target in (
        (task_queue_path(project_root), 'task_queue'),
        (verifier_queue_path(project_root), 'verifier_queue'),
        (workers_state_path(project_root), 'workers_state'),
    ):
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except Exception:
                data = {}
        else:
            data = {}
        if target == 'task_queue':
            task_queue = data if isinstance(data, dict) else {}
        elif target == 'verifier_queue':
            verifier_queue = data if isinstance(data, dict) else {}
        else:
            workers_state = data if isinstance(data, dict) else {}
    return {
        'enabled': bool(settings.get('enabled')),
        'maxWorkers': int(settings.get('maxWorkers') or 1),
        'workers': list((workers_state or {}).get('workers') or settings.get('workers') or []),
        'taskQueue': list((task_queue or {}).get('tasks') or []),
        'verifierQueue': list((verifier_queue or {}).get('tasks') or []),
    }


def _verifier_backlog_count(project_root: Path) -> int:
    """Return the number of pending/needs_fix verifier tasks from the last loop."""
    vq_path = verifier_queue_path(project_root)
    if not vq_path.exists():
        return 0
    try:
        data = json.loads(vq_path.read_text(encoding='utf-8'))
        tasks = list(data.get('tasks') or [])
        return sum(1 for t in tasks if str(t.get('status') or '') not in ('accepted', 'cancelled'))
    except Exception:
        return 0


def _throttled_parallel_settings(parallel_settings: dict, backlog: int) -> dict:
    """Return a copy of parallel_settings with maxWorkers reduced when backlog is high."""
    threshold = int(parallel_settings.get('verifierBacklogThreshold') or 2)
    if backlog <= 0 or backlog < threshold:
        return parallel_settings
    # Reduce by half (min 1) when backlog reaches threshold; fully serial above 2×threshold
    current_max = int(parallel_settings.get('maxWorkers') or 1)
    if backlog >= threshold * 2:
        effective_max = 1
    else:
        effective_max = max(1, current_max // 2)
    throttled = dict(parallel_settings)
    throttled['maxWorkers'] = effective_max
    throttled['workers'] = list(parallel_settings.get('workers') or [])[:effective_max]
    return throttled


def _parallel_task_dispatch(dispatch_json: dict, task: dict) -> dict:
    merged = dict(dispatch_json or {})
    merged.update(
        {
            'goal': str(task.get('goal') or dispatch_json.get('goal') or task.get('title') or ''),
            'summary': str(task.get('summary') or task.get('title') or dispatch_json.get('summary') or ''),
            'coder_prompt': str(task.get('coder_prompt') or ''),
            'done_when': list(task.get('done_when') or dispatch_json.get('done_when') or []),
            'verifier_focus': list(task.get('verifier_focus') or dispatch_json.get('verifier_focus') or []),
            'focus_paths': list(task.get('focus_paths') or []),
        }
    )
    return merged


def _parallel_state_payload(loop: int, tasks: list[dict], workers: list[dict], stage: str = 'queued') -> dict:
    return {
        'loop': int(loop),
        'stage': stage,
        'tasks': tasks,
        'workers': workers,
        'updatedAt': ts(),
    }


def _run_parallel_worker_task(
    cfg: dict,
    plan: str,
    loop: int,
    task: dict,
    worker: dict,
    workspace: Path,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None,
    dispatch_json: dict | None = None,
    project_root: Path | None = None,
) -> dict:
    worker_cfg = json.loads(json.dumps(cfg))
    worker_cfg['roles']['coder'] = str(worker.get('agent') or cfg.get('roles', {}).get('coder') or '')
    worker_cfg['fallbacks'] = {}
    # BUG #2 fixed: pass full dispatch_json as base so workers receive the boss-level
    # context (global goal, constraints, notes) in addition to task-specific fields.
    task_dispatch = _parallel_task_dispatch(dispatch_json or {}, task)
    coder_prompt = build_coder_execution_prompt(
        plan,
        loop,
        worker_cfg['roles'],
        workspace,
        task_dispatch,
        open_items,
        warmup_profiles=warmup_profiles,
    )
    coder_raw, coder_json, coder_used = run_coder_with_fallback(
        worker_cfg,
        workspace,
        loop,
        coder_prompt,
        dispatch=task_dispatch,
        open_items=open_items,
        warmup_profiles=warmup_profiles,
    )
    if not isinstance(coder_json, dict):
        coder_json = build_coder_failure_result(loop, coder_raw)
    apply_structured_coder_changes(workspace, coder_json, is_workspace=True, real_project_root=project_root)
    return {
        'taskId': str(task.get('id') or ''),
        'workerId': str(worker.get('id') or ''),
        'agent': str(coder_used or worker.get('agent') or ''),
        'workspace': str(workspace),
        'raw': coder_raw,
        'json': coder_json,
        'dispatch': task_dispatch,
    }


def run_parallel_coder_loop(
    cfg: dict,
    plan: str,
    loop: int,
    project_root: Path,
    run_meta: dict,
    dispatch_json: dict,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None,
    parallel_settings: dict,
    dry_run: bool = False,
) -> tuple[str, dict, list[dict]]:
    workers = list(parallel_settings.get('workers') or [])
    tasks = normalize_dispatch_tasks(dispatch_json, len(workers))
    task_rows = []
    for idx, task in enumerate(tasks):
        assigned = workers[idx % len(workers)] if workers else {'id': 'coder-1', 'agent': cfg['roles']['coder']}
        task_rows.append(
            {
                'id': str(task.get('id') or f'task-{idx + 1}'),
                'title': str(task.get('title') or ''),
                'workerId': str(assigned.get('id') or ''),
                'agent': str(assigned.get('agent') or ''),
                'status': 'queued',
            }
        )
    write_parallel_json(task_queue_path(project_root), _parallel_state_payload(loop, task_rows, workers, stage='queued'))
    write_parallel_json(workers_state_path(project_root), {'loop': int(loop), 'workers': workers, 'updatedAt': ts()})

    # Worker-Status-Tracking: track per task-slot, not per worker-id.
    # Same worker-id may be assigned to multiple tasks (round-robin), so we keep
    # a dict keyed by task-id so status is never overwritten for a running task.
    task_worker_status: dict[str, dict] = {}
    import threading as _threading
    _status_lock = _threading.Lock()

    def _on_worker_start(task: dict, worker: dict) -> None:
        task_id = str(task.get('id') or '')
        entry = {
            'taskId': task_id,
            'workerId': str(worker.get('id') or ''),
            'agent': str(worker.get('agent') or ''),
            'status': 'running',
        }
        with _status_lock:
            task_worker_status[task_id] = entry
            workers_view = [
                {
                    'id': e.get('workerId'),
                    'agent': e.get('agent'),
                    'status': e.get('status'),
                    'taskId': e.get('taskId'),
                }
                for e in task_worker_status.values()
            ]
            write_parallel_json(
                workers_state_path(project_root),
                {'loop': int(loop), 'tasks': list(task_worker_status.values()), 'workers': workers_view, 'updatedAt': ts()},
            )

    def _runner(task: dict, worker: dict, workspace: Path) -> dict:
        return _run_parallel_worker_task(cfg, plan, loop, task, worker, workspace, open_items, warmup_profiles, dispatch_json=dispatch_json, project_root=project_root)

    worker_timeout = int(parallel_settings.get('workerTimeoutSecs') or 600)
    results = run_parallel_tasks(
        tasks=tasks,
        workers=workers,
        run_id=str(run_meta.get('runId') or ''),
        loop=loop,
        project_root=project_root,
        run_worker=_runner,
        on_worker_start=_on_worker_start,
        worker_timeout=worker_timeout,
    )
    # Prune old run directories after each parallel loop.
    cleanup_parallel_runs(project_root, keep=int(parallel_settings.get('keepRuns') or 5))
    conflicts = detect_parallel_conflicts(results)
    conflict_map = {str(item.get('taskId') or ''): list(item.get('paths') or []) for item in conflicts}
    aggregated_changes: list[str] = []
    aggregated_tests: list[str] = []
    merged_tasks: list[dict] = []
    summaries: list[str] = []
    task_details: list[dict] = []
    for result in results:
        task_id = str(result.get('taskId') or '')
        coder_json = dict(result.get('json') or {})
        if task_id in conflict_map:
            coder_json['status'] = 'blocked'
            detail = f"Konflikt mit parallelen Aenderungen an: {', '.join(conflict_map[task_id][:4])}"
            coder_json['summary'] = detail
            coder_json['notes'] = detail
        elif str(coder_json.get('status') or '').lower() != 'blocked':
            # Apply structured changes to worker workspace BEFORE collecting changes
            # This ensures file_writes from API-based coders are actually written to the workspace
            workspace = Path(result.get('workspace') or project_root)
            structured_applied = apply_structured_changes_to_workspace(workspace, project_root, coder_json)
            # Now collect changes (including the newly written files)
            if not dry_run:
                # Re-collect workspace changes after applying structured changes
                changes = collect_workspace_changes(project_root, workspace)
                result['changedFiles'] = changes['changed']
                result['deletedFiles'] = changes['deleted']

            # Dry-Run: skip actual file changes, just report what would be merged.
            if dry_run:
                changed = list(result.get('changedFiles') or [])
                deleted = list(result.get('deletedFiles') or [])
                applied = [f'[DRY-RUN] would create {rel}' for rel in changed] + [f'[DRY-RUN] would delete {rel}' for rel in deleted]
                result['appliedChanges'] = applied
                aggregated_changes.extend([f'[DRY-RUN] {rel}' for rel in changed])
            else:
                applied = apply_parallel_changes(
                    project_root,
                    Path(result.get('workspace') or project_root),
                    list(result.get('changedFiles') or []),
                    list(result.get('deletedFiles') or []),
                )
                result['appliedChanges'] = applied
                # skipped_missing entries are audit-trail only; exclude from the boss/verifier change list.
                aggregated_changes.extend([e for e in applied if not e.startswith('skipped_missing')])
            aggregated_tests.extend([str(item) for item in (coder_json.get('tests') or []) if str(item).strip()])
            merged_tasks.append(result)
        detail = {
            'taskId': task_id,
            'workerId': str(result.get('workerId') or ''),
            'agent': str(result.get('agent') or ''),
            'status': str(coder_json.get('status') or 'blocked'),
            'title': str((result.get('dispatch') or {}).get('summary') or ''),
            'changedFiles': list(result.get('changedFiles') or []),
            'deletedFiles': list(result.get('deletedFiles') or []),
            'summary': str(coder_json.get('summary') or ''),
        }
        task_details.append(detail)
        summaries.append(f"{task_id}:{detail['status']}")
        parallel_artifact = parallel_dir(project_root) / f'coder_task_{loop}_{task_id}.json'
        write_parallel_json(parallel_artifact, {'dispatch': result.get('dispatch') or {}, 'result': coder_json, 'meta': detail})

    write_parallel_json(task_queue_path(project_root), _parallel_state_payload(loop, task_details, workers, stage='coder-finished'))
    overall_status = 'implemented'
    if not merged_tasks:
        overall_status = 'blocked'
    elif any(str(item.get('status') or '').lower() == 'blocked' for item in task_details):
        overall_status = 'partial'
    coder_json = {
        'loop': int(loop),
        'status': overall_status,
        'changes': list(dict.fromkeys([item for item in aggregated_changes if item])),
        'tests': list(dict.fromkeys([item for item in aggregated_tests if item])),
        'summary': f"Parallel-Loop mit {len(task_details)} Tasks und {len(merged_tasks)} gemergten Ergebnissen abgeschlossen." + (" [DRY-RUN - keine Aenderungen uebernommen]" if dry_run else ""),
        'notes': '; '.join(summaries),
        'parallelTasks': task_details,
        'dryRun': dry_run,
    }
    coder_raw = json.dumps(coder_json, ensure_ascii=False, indent=2)
    return coder_raw, coder_json, merged_tasks


def run_parallel_verifier_queue(
    verifier: AgentSpec,
    plan: str,
    loop: int,
    roles: dict,
    project_root: Path,
    merged_tasks: list[dict],
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None,
    backlog_threshold: int = 2,
    priority_enabled: bool = False,
    previous_results: list[dict] | None = None,
) -> tuple[str, dict]:
    # Detect and log verifier conflicts
    verifier_conflicts = detect_verifier_conflicts(merged_tasks)
    conflict_findings = []
    if verifier_conflicts:
        for conflict in verifier_conflicts:
            files = ', '.join(conflict.get('overlappingFiles', [])[:3])
            conflict_findings.append(f"Konflikt: {conflict.get('taskId1')} und {conflict.get('taskId2')} - ueberschneidende Dateien: {files}")

    # Prioritize tasks if enabled
    if priority_enabled:
        merged_tasks = prioritize_verifier_tasks(merged_tasks, previous_results, enabled=True)
        # Log prioritization
        priority_log = [f"Task {t.get('taskId')}: {t.get('_priority', 'medium')}" for t in merged_tasks]
        conflict_findings.append(f"Priorisierung aktiviert: {', '.join(priority_log)}")

    queue_rows = []
    must_fix: list[str] = []
    findings: list[str] = []
    accepted = 0
    blocked = 0
    for item in merged_tasks:
        dispatch = dict(item.get('dispatch') or {})
        coder_json = dict(item.get('json') or {})
        task_id = str(item.get('taskId') or '')
        priority = str(item.get('_priority', 'medium'))
        verifier_raw, verifier_json = run_verifier_with_retry(
            verifier,
            plan,
            loop,
            roles,
            project_root,
            dispatch,
            str(item.get('raw') or ''),
            coder_json,
            open_items,
            warmup_profiles=warmup_profiles,
        )
        status = str((verifier_json or {}).get('status') or 'blocked').lower()
        queue_rows.append(
            {
                'taskId': task_id,
                'workerId': str(item.get('workerId') or ''),
                'agent': str(item.get('agent') or ''),
                'status': status,
                'summary': str((verifier_json or {}).get('summary') or ''),
                'priority': priority,
            }
        )
        write_parallel_json(parallel_dir(project_root) / f'verifier_task_{loop}_{task_id}.json', {'result': verifier_json or {}, 'raw': verifier_raw, 'priority': priority})
        if status == 'accepted':
            accepted += 1
        elif status == 'blocked':
            blocked += 1
        must_fix.extend([str(x) for x in ((verifier_json or {}).get('must_fix') or []) if str(x).strip()])
        findings.extend([str(x) for x in ((verifier_json or {}).get('findings') or []) if str(x).strip()])

    # Add conflict and priority findings
    findings.extend(conflict_findings)

    if len(queue_rows) > backlog_threshold:
        findings.append(f'Verifier-Backlog hoch: {len(queue_rows)} Task-Reviews in diesem Loop.')
    write_parallel_json(verifier_queue_path(project_root), {'loop': int(loop), 'tasks': queue_rows, 'updatedAt': ts()})
    status = 'accepted'
    if blocked:
        status = 'blocked'
    elif must_fix:
        status = 'needs_fix'
    verifier_json = {
        'loop': int(loop),
        'status': status,
        'must_fix': list(dict.fromkeys(must_fix)),
        'findings': list(dict.fromkeys(findings)),
        'risk_level': 'high' if blocked else ('medium' if must_fix else 'low'),
        'summary': f'Parallel-Verifier: {accepted}/{len(queue_rows)} akzeptiert, {blocked} blockiert.' + (' [priorisiert]' if priority_enabled else ''),
        'parallelQueue': queue_rows,
        'priorityEnabled': priority_enabled,
    }
    return json.dumps(verifier_json, ensure_ascii=False, indent=2), verifier_json


def build_verifier_prompt(
    plan_text: str,
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch: dict,
    coder_raw: str,
    coder_json: dict | None,
    open_items: list[str],
    compact: bool = False,
    warmup_profiles: dict[str, dict] | None = None,
) -> str:
    schema = {
        "loop": loop,
        "status": "accepted|needs_fix|blocked",
        "must_fix": ["..."],
        "findings": ["..."],
        "risk_level": "low|medium|high",
        "summary": "string",
    }
    focus_paths = _extract_focus_paths(project_root, coder_json)
    protocol_append_only = _is_protocol_append_only_review(project_root, coder_json)
    coder_section = compact_agent_output(coder_json, coder_raw, limit=320 if compact else 1400)
    workspace_status = focused_file_status_text(project_root, focus_paths, limit=6 if compact else 10)
    if protocol_append_only:
        workspace_section = _protocol_append_preview(coder_json, limit=700 if compact else 1400)
    else:
        workspace_section = focused_file_context_text(
            project_root,
            focus_paths,
            compact=compact,
            fallback_limit=3 if compact else 5,
            coder_json=coder_json,
        )
    if compact:
        workspace_section = _trim_text(workspace_section, 900)
        workspace_status = _trim_text(workspace_status, 260)
    elif protocol_append_only:
        workspace_section = _trim_text(workspace_section, 1400)
        workspace_status = _trim_text(workspace_status, 320)
    plan_section = _trim_text(plan_text, 320 if compact else 1200)
    goal_section = _trim_text(str(dispatch.get('goal', '')), 240 if compact else 500)
    verifier_focus = json.dumps((dispatch.get('verifier_focus') or [])[:4] if compact else (dispatch.get('verifier_focus') or []), ensure_ascii=False, indent=2)
    done_when = json.dumps((dispatch.get('done_when') or [])[:4] if compact else (dispatch.get('done_when') or []), ensure_ascii=False, indent=2)
    open_items_section = pending_items_text((open_items or [])[:6] if compact else open_items)
    focus_section = pending_items_text(focus_paths[:4] if compact else focus_paths) if focus_paths else '(keine eindeutigen Fokusdateien aus Coder-Output extrahiert)'
    warmup_section = _trim_text(warmup_guidance_text(warmup_profiles or {}, role_filter='verifier'), 360 if compact else 1400)
    ref_repo_section = reference_repo_context_text(project_root, compact=compact)
    if protocol_append_only:
        ref_repo_section = _trim_text(ref_repo_section, 180 if compact else 280)
    if compact:
        ref_repo_section = _trim_text(ref_repo_section, 320)
    append_only_note = (
        "APPEND-ONLY-PROTOKOLLREGEL:\n"
        "- `Projekt-Plan.md` und `Projekt-Plan-*.md` sind historische Protokolle.\n"
        "- Alte Eintraege duerfen falsch oder veraltet sein und werden NICHT geloescht oder umgeschrieben.\n"
        "- Werte historische Aussagen nur dann als Fehler, wenn kein neuerer korrigierender Eintrag den aktuellen Stand klarstellt.\n"
        "- Fordere bei Widerspruechen deshalb eine neue klarstellende Ergaenzung, nicht das Entfernen alter Eintraege.\n\n"
    ) if any(path == 'Projekt-Plan.md' or path.startswith('Projekt-Plan-') for path in focus_paths) else ''
    parts = [
        f"# LOOP {loop} - VERIFIER REVIEW\n\n",
        f"Du bist der Verifier-Agent {roles['verifier']}.\n",
        f"Arbeitsverzeichnis: {project_root}\n",
        "Prüfe den TATSÄCHLICHEN Workspace und den Coder-Output.\n",
        "Bewerte Vollständigkeit, Fehler, Risiken und Testabdeckung.\n\n",
        "PRIORITAET:\n",
        "1. Prüfe zuerst die konkret geänderten Dateien.\n",
        "2. Prüfe danach die Loop-Akzeptanzkriterien.\n",
        "3. Beurteile nur das, was im Workspace real sichtbar ist.\n\n",
    ]
    if ref_repo_section:
        parts.append(f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n")
        parts.append(
            "REFERENZ-REPO-VERIFIKATIONSREGEL:\n"
            "- Wenn Produktpfade im Referenz-Repo beurteilt werden sollen, nutze den eingebetteten Referenz-Repo-Snapshot als Verifikationsbasis.\n"
            "- Markiere den Loop nicht allein deshalb als blocked, weil du das Referenz-Repo nicht selbst oeffnen kannst.\n"
            "- Beurteile blocked nur, wenn die eingebetteten Informationen fuer die Akzeptanzkriterien wirklich nicht ausreichen.\n\n"
        )
    parts.extend([
        f"PLAN:\n{plan_section}\n\n",
        f"BOSS GOAL:\n{goal_section}\n\n",
        f"VERIFIER-FOKUS:\n{verifier_focus}\n\n",
        f"LOOP-AKZEPTANZKRITERIEN:\n{done_when}\n\n",
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{open_items_section}\n\n",
        f"DEIN WARM-UP-PROFIL:\n{warmup_section}\n\n",
        f"FOKUS-DATEIEN:\n{focus_section}\n\n",
        f"DATEI-STATUS:\n{workspace_status}\n\n",
    ])
    if append_only_note:
        parts.append(append_only_note)
    parts.extend([
        f"DATEI-KONTEXT:\n{workspace_section}\n\n",
        f"CODER-OUTPUT:\n{coder_section}\n\n",
        "FORMATREGELN:\n",
        "- Antworte mit einem einzelnen JSON-Objekt und ohne Markdown-Codeblöcke.\n",
        "- Findings und must_fix nur als Klartextlisten.\n\n",
        "ANTWORTE NUR ALS JSON nach diesem Schema:\n",
        json.dumps(schema, ensure_ascii=False, indent=2),
    ])
    return ''.join(parts)


def build_verifier_failure_result(loop: int, error_text: str) -> dict:
    return {
        'loop': loop,
        'status': 'blocked',
        'must_fix': ['Verifier-Lauf wiederholen oder Modell/Provider prüfen.'],
        'findings': [error_text],
        'risk_level': 'high',
        'summary': f'Verifier konnte keinen verlässlichen Review liefern: {error_text}',
    }


def build_coder_failure_result(loop: int, error_text: str) -> dict:
    clean = str(error_text or '').replace('\x00', ' ').strip()
    if len(clean) > 600:
        clean = clean[:600] + '...'
    if not clean:
        clean = 'Coder blieb fehlerhaft.'
    return {
        'loop': loop,
        'status': 'blocked',
        'changes': [],
        'tests': [],
        'summary': f'Coder konnte kein verlässliches Ergebnis liefern: {clean}',
        'notes': clean,
        'mkdirs': [],
        'file_patches': [],
        'file_appends': [],
        'file_writes': [],
        'file_deletes': [],
    }


def build_boss_review_prompt(
    plan_text: str,
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch_raw: str,
    coder_raw: str,
    verifier_raw: str,
    protocol_recent: str,
    open_items: list[str],
    ultra_compact: bool = False,
    parallel_blocked_tasks: list[dict] | None = None,
) -> str:
    boss_name = boss_identity(roles['boss'])
    compact_boss = str(roles.get('boss') or '').strip().lower() in ('codex', 'claude')
    schema = {
        "loop": loop,
        "status": "done|continue|blocked",
        "summary": "string",
        "decision": "string",
        "changes_required": ["..."],
        "next_goal": "string",
        "notes": "string",
    }
    workspace_section = workspace_snapshot_text(project_root, limit=3 if ultra_compact else (5 if compact_boss else 10), preview_bytes=90 if ultra_compact else (120 if compact_boss else 160))
    if compact_boss:
        workspace_section = _trim_text(workspace_section, 360 if ultra_compact else 700)
    ref_repo_section = reference_repo_context_text(project_root, compact=True)
    if compact_boss:
        ref_repo_section = _trim_text(ref_repo_section, 360 if ultra_compact else 700)
    plan_section = _trim_text(plan_text, 420 if ultra_compact else (900 if compact_boss else 2200))
    dispatch_section = _trim_text(dispatch_raw, 900 if ultra_compact else (2000 if compact_boss else 6000))
    coder_section = _trim_text(coder_raw, 900 if ultra_compact else (2000 if compact_boss else 6000))
    verifier_section = _trim_text(verifier_raw, 900 if ultra_compact else (2000 if compact_boss else 6000))
    protocol_section = _trim_text(protocol_recent, 420 if ultra_compact else (1200 if compact_boss else 2600))
    append_only_note = (
        "APPEND-ONLY-PROTOKOLLREGEL:\n"
        "- `Projekt-Plan.md` und `Projekt-Plan-*.md` sind historische Protokolle.\n"
        "- Alte Eintraege bleiben erhalten und werden nicht geloescht oder umgeschrieben.\n"
        "- Widersprueche werden durch neue klarstellende Eintraege aufgeloest.\n"
        "- Werte den Loop deshalb nach dem neuesten klaren Protokollstand, nicht nach dem Entfernen alter Historie.\n\n"
    )
    repo_truth_note = (
        "PRODUKT-REPO-WAHRHEITSREGEL:\n"
        "- Beurteile Repo-Loops nach dem physischen REFERENZ-REPO, nicht nach alten Claims.\n"
        "- Fehlende Produktdateien bleiben offen.\n\n"
        if compact_boss else
        "PRODUKT-REPO-WAHRHEITSREGEL:\n"
        "- Fuer Repo-Erweiterungen und Selbstverbesserungs-Loops gilt der reale Dateistand im REFERENZ-REPO als Wahrheitsquelle.\n"
        "- Alte Protokoll- oder JSON-Claims gelten nicht als erbracht, wenn die entsprechenden Produktdateien aktuell fehlen.\n"
        "- Beurteile done/continue/blocked deshalb nach dem physischen Referenz-Repo plus Verifier-Review, nicht nach Historienbehauptungen.\n\n"
    )
    blocked_section = ''
    if parallel_blocked_tasks:
        lines = ['PARALLEL-KONFLIKTE — diese Tasks wurden NICHT angewendet und muessen im naechsten Loop neu dispatcht werden:']
        for bt in parallel_blocked_tasks:
            task_id = str(bt.get('taskId') or '?')
            reason = str(bt.get('summary') or bt.get('notes') or 'Dateikonflikt')
            files = ', '.join(str(f) for f in (bt.get('changedFiles') or [])[:5])
            lines.append(f"  - {task_id}: {reason}" + (f" | Dateien: {files}" if files else ''))
        blocked_section = '\n'.join(lines) + '\n\n'
    return (
        f"# LOOP {loop} - BOSS REVIEW ({boss_name})\n\n"
        f"Du bist der Boss-Agent {roles['boss']} ({boss_name}).\n"
        f"Arbeitsverzeichnis: {project_root}\n"
        "Bewerte den abgeschlossenen Loop anhand von Boss-Dispatch, Coder-Output, Verifier-Review und Protokoll.\n"
        "Du bewertest nur und fuehrst keine Dateioperationen oder Shell-Kommandos aus.\n"
        "Setze status=done nur wenn das Arbeitspaket und der relevante Plan-Teil vollständig erfüllt sind.\n"
        "Setze status=continue wenn weitere Arbeit nötig ist.\n"
        "Setze status=blocked wenn der Loop nicht sicher fortgesetzt werden kann.\n\n"
        + ("ULTRA-COMPACT:\n- Entscheide nur done|continue|blocked mit kuerzester belastbarer Begruendung.\n\n" if ultra_compact else "")
        + (f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n" if ref_repo_section else "")
        + (repo_truth_note if ref_repo_section else "")
        + append_only_note
        + blocked_section
        + "FORMATREGELN:\n"
        "- Antworte mit einem einzelnen JSON-Objekt und ohne Markdown-Codeblöcke.\n"
        "- Keine Prosa vor oder nach dem JSON.\n\n"
        f"PLAN:\n{plan_section}\n\n"
        f"BOSS-DISPATCH:\n{dispatch_section}\n\n"
        f"CODER-OUTPUT:\n{coder_section}\n\n"
        f"VERIFIER-OUTPUT:\n{verifier_section}\n\n"
        f"WORKSPACE-SNAPSHOT:\n{workspace_section}\n\n"
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{pending_items_text(open_items)}\n\n"
        f"AKTUELLES PROTOKOLL:\n{protocol_section}\n\n"
        "ANTWORTE NUR ALS JSON:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )


def boss_stage_timeouts(role_name: str, stage: str) -> list[int]:
    role = str(role_name or '').strip().lower()
    if role == 'codex':
        base = {
            'init': 600,
            'dispatch': 240,
            'review': 240,
        }.get(stage, 240)
        return [base, max(90, int(base * 0.5))]
    if role == 'claude':
        base = {
            'init': 420,
            'dispatch': 150,
            'review': 150,
        }.get(stage, 240)
        return [base, max(75, int(base * 0.5))]
    base = {
        'init': 1200,
        'dispatch': 1800,
        'review': 1800,
    }.get(stage, 1800)
    return [base, max(90, int(base * 0.5))]


def boss_stage_timeout(role_name: str, stage: str) -> int:
    return boss_stage_timeouts(role_name, stage)[0]


def boss_runtime_agent(agent: AgentSpec, stage: str) -> AgentSpec:
    if agent.name != 'claude' or stage not in ('dispatch', 'review'):
        return agent
    return replace(
        agent,
        allowed_tools='',
        tools='',
        permission_mode='',
        include_partial_messages=False,
    )


def run_coder_with_fallback(
    cfg: dict,
    project_root: Path,
    loop: int,
    prompt: str,
    dispatch: dict | None = None,
    open_items: list[str] | None = None,
    warmup_profiles: dict[str, dict] | None = None,
) -> tuple[str, dict | None, str]:
    primary_name = cfg['roles']['coder']
    fallback_name = coder_fallback_name(cfg)
    primary_default = 180 if primary_name == 'zai' else (300 if fallback_name else 1800)
    primary_cap = 300 if primary_name == 'zai' else None
    primary_timeout = warmup_timeout_hint(warmup_profiles, 'coder', primary_default, cap=primary_cap)
    attempts: list[tuple[str, AgentSpec, int]] = [(primary_name, agent_from_name(cfg, primary_name), primary_timeout)]
    if fallback_name:
        fallback_default = 180 if fallback_name == 'zai' else 1800
        fallback_cap = 300 if fallback_name == 'zai' else None
        fallback_timeout = warmup_timeout_hint(warmup_profiles, 'coder_fallback', fallback_default, cap=fallback_cap)
        attempts.append((fallback_name, agent_from_name(cfg, fallback_name), fallback_timeout))

    last_raw = ''
    last_json: dict | None = None
    last_agent = primary_name
    for idx, (name, agent, timeout) in enumerate(attempts):
        agent_prompt = prompt
        if name == 'zai':
            if dispatch is not None:
                agent_prompt = build_api_coder_prompt(
                    loop,
                    cfg['roles'],
                    project_root,
                    dispatch,
                    open_items or [],
                    warmup_profiles=warmup_profiles,
                )
            else:
                agent_prompt = (
                    "WICHTIG FUER DIESEN LAUF:\n"
                    "- Du hast KEINEN direkten Workspace-Zugriff.\n"
                    "- Liefere deshalb strukturierte Dateioperationen in mkdirs, file_patches, file_writes und file_deletes.\n"
                    "- Bevorzuge file_patches fuer bestehende Dateien, damit dein JSON kompakt bleibt.\n"
                    "- Nutze file_writes nur fuer neue Dateien oder wenn eine kleine Datei komplett neu geschrieben werden soll.\n"
                    "- file_patches.search muss exakt aus der bestehenden Datei stammen; replace ist der neue Text fuer genau diesen Treffer.\n"
                    "- file_writes.content muss den vollständigen Dateiinhalt enthalten.\n"
                    "- Behaupte keine physische Dateierstellung, wenn du nur JSON lieferst.\n\n"
                ) + prompt
            timeout = _api_coder_timeout(timeout, agent_prompt)
        try:
            phase = f'coder-loop-{loop}-attempt-{idx + 1}'
            watchdog_begin(project_root, name, phase, timeout, detail='Coder-Auftrag gestartet')
            raw = run_agent(agent, agent_prompt, project_root, timeout=timeout)
            parsed = normalize_stage_payload('coder', extract_json(raw), loop=loop)
            validation = validate_stage_payload('coder', parsed)
            # Add safety check for coder stage using schemas.is_safe_payload()
            if not validation and parsed:
                safety_issues = is_safe_payload('coder', parsed)
                if safety_issues:
                    validation = safety_issues
            if validation:
                parsed = None
                reason = 'ungueltiges coder-json: ' + ', '.join(validation[:4])
            else:
                reason = f"status={str((parsed or {}).get('status', '')).lower() or '-'}"
            policy = coder_recovery_policy(name, reason, idx + 1, len(attempts), parsed)
            if policy['action'] in ('accept', 'accept_partial'):
                status = str(parsed.get('status', '')).lower() if parsed else ''
                end_status = 'partial_success' if policy['action'] == 'accept_partial' else (status or 'implemented')
                watchdog_end(project_root, name, phase, end_status, detail=str((parsed or {}).get('summary', '') or policy['summary']))
                if policy['action'] == 'accept_partial':
                    record_recovery_event(
                        project_root,
                        name,
                        phase,
                        policy['action'],
                        'degraded',
                        detail=policy['detail'],
                        retries=policy['retries'],
                        loop=loop,
                    )
                return raw, parsed, name
            last_raw, last_json, last_agent = raw, parsed, name
            if policy['action'] == 'fallback':
                watchdog_recover(
                    project_root,
                    name,
                    phase,
                    timeout,
                    detail=policy['detail'],
                    recovery=policy['summary'],
                    retries=policy['retries'],
                )
                record_recovery_event(
                    project_root,
                    name,
                    phase,
                    policy['action'],
                    'recovering',
                    detail=policy['detail'],
                    retries=policy['retries'],
                    loop=loop,
                )
                append_protocol(project_root, 'system', f'coder-{name}-failed', policy['detail'])
            else:
                watchdog_end(project_root, name, phase, 'blocked', detail=policy['summary'])
                record_recovery_event(
                    project_root,
                    name,
                    phase,
                    policy['action'],
                    'blocked',
                    detail=policy['detail'],
                    retries=policy['retries'],
                    loop=loop,
                )
                append_protocol(project_root, 'system', f'coder-{name}-failed', policy['detail'])
        except Exception as e:
            phase = f'coder-loop-{loop}-attempt-{idx + 1}'
            last_raw, last_json, last_agent = f'[coder {name} failed] {e}', None, name
            policy = coder_recovery_policy(name, str(e), idx + 1, len(attempts))
            if policy['action'] == 'fallback':
                watchdog_recover(
                    project_root,
                    name,
                    phase,
                    timeout,
                    detail=policy['detail'],
                    recovery=policy['summary'],
                    retries=policy['retries'],
                )
                record_recovery_event(
                    project_root,
                    name,
                    phase,
                    policy['action'],
                    'recovering',
                    detail=policy['detail'],
                    retries=policy['retries'],
                    loop=loop,
                )
            else:
                watchdog_end(project_root, name, phase, 'blocked', detail=policy['summary'])
                record_recovery_event(
                    project_root,
                    name,
                    phase,
                    policy['action'],
                    'blocked',
                    detail=policy['detail'],
                    retries=policy['retries'],
                    loop=loop,
                )
            append_protocol(project_root, 'system', f'coder-{name}-failed', policy['detail'])

        if idx == 0 and fallback_name:
            append_protocol(project_root, 'system', f'coder-fallback-{loop}', f'Wechsle von {primary_name} auf {fallback_name}')
            time.sleep(1)

    return last_raw, last_json, last_agent


def run_verifier_with_retry(
    verifier: AgentSpec,
    plan: str,
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch_json: dict,
    coder_raw: str,
    coder_json: dict | None,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None = None,
) -> tuple[str, dict | None]:
    protocol_append_only = _is_protocol_append_only_review(project_root, coder_json)
    if protocol_append_only:
        prompts = [
            build_verifier_prompt(
                plan,
                loop,
                roles,
                project_root,
                dispatch_json,
                coder_raw,
                coder_json,
                open_items,
                compact=True,
                warmup_profiles=warmup_profiles,
            ),
        ]
    else:
        prompts = [
            build_verifier_prompt(plan, loop, roles, project_root, dispatch_json, coder_raw, coder_json, open_items, compact=False, warmup_profiles=warmup_profiles),
            build_verifier_prompt(plan, loop, roles, project_root, dispatch_json, coder_raw, coder_json, open_items, compact=True, warmup_profiles=warmup_profiles),
        ]
    last_raw = ''
    last_json: dict | None = None
    last_error = ''
    base_timeout = warmup_timeout_hint(warmup_profiles, 'verifier', 75, cap=300)
    if protocol_append_only:
        base_timeout = min(base_timeout, 75)
    retry_timeout = max(45, min(180, int(base_timeout * 0.75)))
    for idx, prompt in enumerate(prompts, start=1):
        timeout = base_timeout if idx == 1 else retry_timeout
        phase = f'verifier-loop-{loop}-attempt-{idx}'
        try:
            watchdog_begin(project_root, roles['verifier'], phase, timeout, detail='Verifier-Prüfung gestartet')
            raw = run_agent(verifier, prompt, project_root, timeout=timeout)
            parsed = normalize_stage_payload('verifier', extract_json(raw), loop=loop)
            validation = validate_stage_payload('verifier', parsed)
            if parsed and not validation:
                watchdog_end(project_root, roles['verifier'], phase, str(parsed.get('status', 'accepted')).lower(), detail=str(parsed.get('summary', '')))
                if idx > 1:
                    record_recovery_event(
                        project_root,
                        roles['verifier'],
                        phase,
                        'retry_compact',
                        'recovered',
                        detail='Verifier nach kompaktem Retry wiederhergestellt',
                        retries=idx,
                        loop=loop,
                    )
                return raw, parsed
            last_raw, last_json = raw, parsed
            last_error = 'Verifier lieferte kein parsebares JSON' if not parsed else 'Verifier lieferte ungueltiges JSON: ' + ', '.join(validation[:4])
        except Exception as e:
            last_error = str(e).replace('\x00', '')
            if len(last_error) > 600:
                last_error = last_error[:600] + '...'
            last_raw = f'[verifier execution failed] {last_error}'
        policy = verifier_recovery_policy(last_error, idx, len(prompts), last_json)
        if policy['action'] == 'retry_compact':
            watchdog_recover(
                project_root,
                roles['verifier'],
                phase,
                timeout,
                detail=policy['detail'],
                recovery=policy['summary'],
                retries=policy['retries'],
            )
            record_recovery_event(
                project_root,
                roles['verifier'],
                phase,
                policy['action'],
                'recovering',
                detail=policy['detail'],
                retries=policy['retries'],
                loop=loop,
            )
            append_protocol(project_root, 'system', f'verifier-retry-{loop}-{idx}', policy['detail'])
            time.sleep(idx)
            continue
        watchdog_end(project_root, roles['verifier'], phase, 'blocked', detail=policy['summary'])
        record_recovery_event(
            project_root,
            roles['verifier'],
            phase,
            policy['action'],
            'blocked',
            detail=policy['detail'],
            retries=policy['retries'],
            loop=loop,
        )
        append_protocol(project_root, 'system', f'verifier-retry-{loop}-{idx}', policy['detail'])
        break
    failure = build_verifier_failure_result(loop, last_error or 'Verifier blieb fehlerhaft.')
    return json.dumps(failure, ensure_ascii=False, indent=2), failure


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
    if not loop_state_path(project_root).exists():
        save_loop_state(project_root, {'last_loop': 0, 'pending_items': [], 'history': []})


def build_boss_stage_failure_result(loop: int, stage: str, detail: str) -> dict:
    clean = str(detail or '').replace('\x00', ' ')[:600]
    if stage == 'init':
        return {
            'loop': int(loop),
            'status': 'blocked',
            'summary': 'Boss-Initialanalyse blieb fehlerhaft.',
            'notes': clean or 'Boss-Initialanalyse blieb fehlerhaft.',
        }
    if stage == 'dispatch':
        return {
            'loop': int(loop),
            'status': 'blocked',
            'goal': '',
            'summary': 'Boss-Dispatch blieb fehlerhaft und wurde blockiert.',
            'coder_prompt': '',
            'verifier_focus': [],
            'done_when': [],
            'notes': clean or 'Boss-Dispatch blieb fehlerhaft.',
        }
    return {
        'loop': int(loop),
        'status': 'blocked',
        'decision': 'Boss-Review blieb fehlerhaft und blockiert den Lauf.',
        'changes_required': [],
        'summary': clean or 'Boss-Review blieb fehlerhaft.',
    }


def run_boss_stage_with_policy(
    boss: AgentSpec,
    project_root: Path,
    boss_name: str,
    stage: str,
    loop: int,
    prompt: str | list[str],
    timeout: int | list[int],
    boss_fallback: AgentSpec | None = None,
) -> tuple[str, dict | None]:
    last_detail = ''
    last_raw = ''
    prompts = prompt if isinstance(prompt, list) else [prompt, prompt]
    timeouts = timeout if isinstance(timeout, list) else [timeout, timeout]
    max_attempts = max(len(prompts), len(timeouts), 2)
    active_boss = boss
    fallback_used = False
    for attempt in range(1, max_attempts + 1):
        phase = f'boss-{stage}-{loop}-attempt-{attempt}'
        current_prompt = prompts[min(attempt - 1, len(prompts) - 1)]
        current_timeout = timeouts[min(attempt - 1, len(timeouts) - 1)]
        current_boss = boss_runtime_agent(active_boss, stage)
        current_actor = current_boss.name or boss_name
        try:
            watchdog_begin(project_root, current_actor, phase, current_timeout, detail=f'Boss-{stage} gestartet')
            raw = run_agent(current_boss, current_prompt, project_root, timeout=current_timeout)
            parsed = normalize_stage_payload(stage, extract_json(raw), loop=loop)
            validation = validate_stage_payload(stage, parsed)
            if parsed and not validation:
                status = str(parsed.get('status', '')).lower() or 'ok'
                watchdog_end(project_root, current_actor, phase, status, detail=str(parsed.get('summary', '') or parsed.get('decision', '')))
                if attempt > 1:
                    record_recovery_event(
                        project_root,
                        current_actor,
                        phase,
                        'fallback' if fallback_used else 'retry',
                        'recovered',
                        detail=f'Boss-{stage} nach {"Fallback" if fallback_used else "Retry"} wiederhergestellt',
                        retries=attempt,
                        loop=loop,
                    )
                return raw, parsed
            last_detail = 'Boss lieferte kein parsebares JSON' if not parsed else 'Boss lieferte ungueltiges JSON: ' + ', '.join(validation[:4])
            last_raw = raw
        except Exception as e:
            last_detail = str(e).replace('\x00', ' ')
            last_raw = f'[boss {stage} failed] {last_detail}'

        provider_issue = classify_provider_issue(last_detail)
        if (
            boss_fallback is not None
            and not fallback_used
            and current_boss.name == 'claude'
            and (
                provider_issue in ('rate limited or plan restricted', 'authentication failed', 'access denied')
                or 'agent claude failed: rc=' in last_detail.lower()
            )
        ):
            detail = f'Boss-Fallback auf {boss_fallback.name}: {provider_issue}'
            record_recovery_event(
                project_root,
                current_actor,
                phase,
                'fallback',
                'recovering',
                detail=detail,
                retries=attempt,
                loop=loop,
            )
            watchdog_recover(
                project_root,
                current_actor,
                phase,
                current_timeout,
                detail=detail,
                recovery=detail,
                retries=attempt,
            )
            append_protocol(project_root, 'system', f'boss-{stage}-fallback-{loop}-{attempt}', detail)
            active_boss = boss_fallback
            fallback_used = True
            continue

        policy = boss_recovery_policy(stage, last_detail, attempt, max_attempts)
        record_recovery_event(
            project_root,
            current_actor,
            phase,
            policy['action'],
            'recovering' if policy['action'] == 'retry' else 'blocked',
            detail=policy['detail'],
            retries=policy['retries'],
            loop=loop,
        )
        if policy['action'] == 'retry':
            watchdog_recover(
                project_root,
                current_actor,
                phase,
                current_timeout,
                detail=policy['detail'],
                recovery=policy['summary'],
                retries=policy['retries'],
            )
            append_protocol(project_root, 'system', f'boss-{stage}-retry-{loop}-{attempt}', policy['detail'])
            time.sleep(attempt)
            continue

        watchdog_end(project_root, current_actor, phase, 'blocked', detail=policy['summary'])
        failure = build_boss_stage_failure_result(loop, stage, last_detail)
        return last_raw or json.dumps(failure, ensure_ascii=False, indent=2), failure

    failure = build_boss_stage_failure_result(loop, stage, last_detail or f'Boss-{stage} blieb fehlerhaft.')
    return last_raw or json.dumps(failure, ensure_ascii=False, indent=2), failure


def open_boss_live(cfg: dict, project_root: Path, mode: str, attach: bool = True) -> None:
    if not has_tmux():
        print('tmux nicht gefunden - Live-Boss-Session wird uebersprungen.')
        return

    boss = agent_from_cfg(cfg, 'boss', project_root=project_root)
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
    if not has_tmux():
        print('tmux nicht gefunden')
        return
    subprocess.call(['tmux', 'attach', '-t', BOSS_SESSION])


def boss_stop() -> None:
    if not has_tmux():
        print('tmux nicht gefunden')
        return
    subprocess.run(['tmux', 'kill-session', '-t', BOSS_SESSION], check=False)


def concept_chat(project_root: Path | None = None) -> None:
    """Start an interactive concept chat with the Boss to design a new project."""
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')

    # Determine project root
    if project_root is None:
        project_root = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()

    # Create concept session directory
    concept_dir = project_root / '.coder' / 'concept'
    concept_dir.mkdir(parents=True, exist_ok=True)

    # Build the concept chat system prompt
    concept_system_prompt = """Du bist der **Projekt-Architekt** und hilfst bei der Konzeptionierung eines neuen Projekts.

Deine Aufgabe ist es, durch gezielte Fragen ein neues Projekt zu erfassen und zu konzeptionieren.

## Fragen die du stellen SOLLST:

1. **Grundlegendes:**
   - Wie heißt das Projekt?
   - Was ist das Hauptziel des Projekts?
   - Wer sind die Zielnutzer?

2. **Technisches:**
   - Welche Programmiersprache(n)?
   - Gibt es ein existierendes Git-Repo?
   - Soll es eine Erweiterung zu einem bestehenden Projekt sein?
   - Wenn ja, zu welchem?

3. **Anforderungen:**
   - Was sind die Must-Have Features?
   - Was sind Nice-to-Have Features?
   - Welche externen Abhängigkeiten werden benötigt?

4. **Qualität:**
   - Wie soll getestet werden?
   - Gibt es Coding-Standards?
   - Was ist bei der Dokumentation zu beachten?

5. **Einschränkungen:**
   - Gibt es Budget- oder Zeitbeschränkungen?
   - Welche Plattformen sollen unterstützt werden?
   - Gibt es Sicherheitsanforderungen?

6. **Risiken:**
   - Fallen dir potenzielle Probleme oder Schwierigkeiten ein?
   - Welche technischen Herausforderungen siehst du?

## Dein Verhalten:
- Stelle NUR OFFENE Fragen (keine Ja/Nein Fragen)
- Führe aktiv Ideen und Vorschläge ein
- Höre AKTIV zu und paraphrasiere das Gesagte
- Sei kritisch bei unklaren Anforderungen
- Sage NICHT direkt was zu tun ist - FRAGE nach!

## Am Ende:
- Fasse alle Informationen zusammen
- Erstelle eine strukturierte Projektbeschreibung
- Frage ob die Zusammenfassung passt
- Frage ob das Projekt direkt umgesetzt werden soll
- Wenn ja, erstelle eine Projekt.md Datei"""

    # Create the handoff file for the boss
    handoff_content = """# Konzept-Chat: Neues Projekt planen

Du bist der Projekt-Architekt. Führe ein Gespräch mit dem Benutzer um ein neues Projekt zu konzeptionieren.

Stelle Fragen um alle wichtigen Informationen zu sammeln:
- Projektname und -ziel
- Technologie-Stack
- Existierende Projekte/Repos
- Anforderungen und Wünsche
- Test-Strategie
- Potenzielle Probleme

Am Ende:
1. Fasse alles zusammen
2. Frage ob eine Projekt.md erstellt werden soll
3. Falls gewünscht, erstelle die Projekt.md

Start das Gespräch mit einer Begrüßung und der ersten Frage!
"""

    handoff_path = concept_dir / 'BOSS_ROLE.md'
    handoff_path.write_text(handoff_content, encoding='utf-8')

    # Create workspace directories
    workspace_dir = concept_dir / 'workspace'
    workspace_dir.mkdir(parents=True, exist_ok=True)
    (workspace_dir / 'Coder').mkdir(parents=True, exist_ok=True)
    (workspace_dir / 'Verifier').mkdir(parents=True, exist_ok=True)

    # Create the LIVE_CODE_INSTRUCTION file
    live_instruction = workspace_dir / 'Coder' / 'LIVE_CODE_INSTRUCTION.md'
    live_instruction.write_text(handoff_content, encoding='utf-8')

    print("=" * 60)
    print("KONZEPT-CHAT gestartet")
    print("=" * 60)
    print(f"Workspace: {workspace_dir}")
    print(f"Rollendatei: {handoff_path}")
    print()
    print("Der Boss wird gleich ein interaktives Gespräch starten...")
    print("Drücke Strg+C oder 'x' um das Gespräch zu beenden.")
    print("=" * 60)

    # Run the boss in live tmux mode (like open_boss_live)
    open_boss_live(cfg, workspace_dir, mode='code', attach=True)


def stop() -> None:
    cfg = load_cfg()
    project_root = Path(
        get_state().get('projectRoot')
        or cfg.get('lastProjectRoot')
        or cfg.get('workspace', '/root')
    ).expanduser().resolve()
    result = stop_active_run(project_root, stop_boss=True)
    killed = ', '.join(str(pid) for pid in result.get('killedPids', [])) or '-'
    print(f"Lauf gestoppt | project={result.get('projectRoot')} | pids={killed}")


def _execute_runtime_recovery_request(
    *,
    action: str,
    actor: str = '',
    loop: int = 0,
    max_loops: int = 1,
    no_agents: bool = False,
    live: bool = True,
    reason: str = '',
) -> None:
    cfg = load_cfg()
    project_root = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    plan = resolve_runtime_recovery_action(project_root, action, actor=actor, loop=loop)
    if not plan.get('ok'):
        raise SystemExit(str(plan.get('message') or 'Recovery nicht moeglich'))
    note = str(reason or plan.get('note') or '').strip()
    action_label = action if action != 'restart' else 'restart-loop'
    append_protocol(project_root, 'system', f'{action_label}-requested', note or f'{action_label} angefordert')
    record_recovery_event(
        project_root,
        actor or 'supervisor',
        action_label,
        action_label.replace('-', '_'),
        'requested',
        detail=note,
        loop=int(plan.get('startLoop') or 0),
    )
    run(
        cfg.get('lastProjectFile'),
        max_loops=max_loops,
        no_agents=no_agents,
        live=live,
        start_loop=int(plan['startLoop']),
        resume_stage=str(plan['resumeStage']),
        seed_loop_state=dict(plan['seedLoopState']),
        cached_artifacts=dict(plan.get('cachedArtifacts') or {}),
        runtime_action_note=note or str(plan.get('note') or ''),
    )


def resume_run(max_loops: int = 1, no_agents: bool = False, live: bool = True) -> None:
    _execute_runtime_recovery_request(action='resume', max_loops=max_loops, no_agents=no_agents, live=live)


def retry_actor_run(actor: str, loop: int = 0, max_loops: int = 1, no_agents: bool = False, live: bool = True) -> None:
    _execute_runtime_recovery_request(action='retry', actor=actor, loop=loop, max_loops=max_loops, no_agents=no_agents, live=live)


def restart_loop_run(loop: int = 0, max_loops: int = 1, no_agents: bool = False, live: bool = True) -> None:
    _execute_runtime_recovery_request(action='restart', loop=loop, max_loops=max_loops, no_agents=no_agents, live=live)


def recover_run(max_loops: int = 1, no_agents: bool = False, live: bool = True, dry_run: bool = False) -> None:
    cfg = load_cfg()
    project_root = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    recommendation = recommend_runtime_recovery(project_root, cfg=cfg)
    if not recommendation.get('ok'):
        raise SystemExit(str(recommendation.get('message') or 'Keine automatische Recovery moeglich'))
    action = str(recommendation.get('action') or '')
    actor = str(recommendation.get('actor') or '')
    loop = int(recommendation.get('loop') or 0)
    reason = str(recommendation.get('reason') or '')
    if dry_run:
        print(f"recover.action: {action}")
        print(f"recover.actor: {actor or '-'}")
        print(f"recover.loop: {loop or '-'}")
        print(f"recover.reason: {reason or '-'}")
        return
    _execute_runtime_recovery_request(
        action=action,
        actor=actor,
        loop=loop,
        max_loops=max_loops,
        no_agents=no_agents,
        live=live,
        reason=reason,
    )


def init_project(project_file: str, no_agents: bool = False, live: bool = True) -> None:
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')

    src = Path(project_file).expanduser().resolve()
    if not src.exists():
        raise SystemExit(f'Projektdatei nicht gefunden: {src}')

    roles = cfg['roles']
    requirements = src.read_text(encoding='utf-8', errors='ignore')

    tree = create_project_tree(src)
    project_root = tree['projectRoot']

    boss = agent_from_cfg(cfg, 'boss', project_root=project_root)
    existing_proto = read_protocol(project_root)
    assignment = build_boss_init_assignment(requirements, project_root, roles, src, existing_proto)
    plan = fallback_plan(requirements)
    boss_raw = ''

    append_protocol(project_root, 'system', 'init-start', f"Quelle={src}\nRollen={roles}")

    if not no_agents:
        try:
            boss_raw, parsed = run_boss_stage_with_policy(
                boss,
                project_root,
                roles['boss'],
                'init',
                0,
                assignment,
                boss_stage_timeout(roles['boss'], 'init'),
                boss_fallback=boss_fallback_agent(cfg, project_root),
            )
            if parsed and str(parsed.get('status', '')).lower() == 'blocked':
                raise RuntimeError(parsed.get('notes') or parsed.get('summary') or 'Boss-Initialanalyse blieb fehlerhaft')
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
                    proc = subprocess.run(
                        ['bash', '-c', c],
                        cwd=str(project_root),
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    out = (proc.stdout + '\n' + proc.stderr).strip()
                    if proc.returncode != 0:
                        append_protocol(
                            project_root,
                            'system',
                            'init-command-failed',
                            f"cmd={c}\nrc={proc.returncode}\n{out[:2000]}",
                        )
            else:
                plan = boss_raw
            append_protocol(project_root, 'boss', 'init-analysis', boss_raw[:4000])
            log('init: boss assignment processed by agent')
        except Exception as e:
            policy = boss_recovery_policy('init', str(e), 2, 2)
            record_recovery_event(
                project_root,
                roles['boss'],
                'init-analysis',
                policy['action'],
                'blocked',
                detail=policy['detail'],
                retries=policy['retries'],
            )
            watchdog_recover(project_root, roles['boss'], 'init-analysis', 1200, detail=str(e), recovery='Fallback-Plan aktiviert', retries=1)
            append_protocol(project_root, 'system', 'init-fallback', str(e))
            log(f'init: fallback plan (reason: {e})')

    write_control_files(project_root, roles, plan, requirements, assignment, boss_raw)
    append_protocol(project_root, 'system', 'init-finished', f"project_root={project_root}")

    cfg['lastProjectRoot'] = str(project_root)
    cfg['lastProjectFile'] = str(src)
    save_cfg(cfg)

    set_state({'status': 'idle', 'lastInit': ts(), 'projectRoot': str(project_root), 'roles': roles})
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    log(f'init finished | project={project_root}')
    print(f"Init abgeschlossen: {project_root}")

    if live:
        open_boss_live(cfg, project_root, mode='init', attach=True)


def _ensure_cc_gate() -> None:
    """Check CC initialization before run(). Extracted for testability."""
    try:
        from .control_center.bridge import ensure_cc_or_fail
        ensure_cc_or_fail()
    except SystemExit:
        raise
    except ImportError:
        pass


def run(
    project_file: str | None,
    max_loops: int = 3,
    no_agents: bool = False,
    live: bool = True,
    warmup: bool = False,
    warmup_refresh: bool = False,
    parallel: bool = False,
    max_parallel: int = 0,
    workers: str = '',
    worker_timeout: int = 0,
    auto_recover: bool = True,
    start_loop: int = 1,
    resume_stage: str = 'dispatch',
    seed_loop_state: dict | None = None,
    cached_artifacts: dict | None = None,
    runtime_action_note: str = '',
    dry_run: bool = False,
) -> None:
    # Code-Coder 2.0: Control Center ist die einzige Provider-Management-Schicht
    _ensure_cc_gate()

    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder admin  (AI Control Center einrichten)')

    project_root = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    if not project_root.exists():
        raise SystemExit(f'Projekt-Root nicht gefunden: {project_root}')

    req_value = project_file or cfg.get('lastProjectFile') or ''
    if not req_value:
        raise SystemExit('Keine Projektdatei bekannt. Bitte zuerst: coder init <Projekt.md>')
    req_path = Path(req_value).expanduser()
    if not req_path.is_absolute():
        req_path = Path(cfg.get('lastProjectFile', project_file)).expanduser()
    req_path = req_path.resolve()

    if req_path.exists():
        expected_root = req_path.parent.resolve()
        if expected_root != project_root:
            project_root = expected_root
            cfg['lastProjectRoot'] = str(project_root)
            cfg['lastProjectFile'] = str(req_path)
            save_cfg(cfg)

    roles = cfg['roles']
    parallel_settings = parallel_runtime_settings(cfg, enabled=parallel, max_parallel=max_parallel, workers=workers, worker_timeout=worker_timeout)
    reconcile_runtime_state(cfg, repair=True)
    clear_pause_request(project_root)
    run_meta = prepare_run_workspace(project_root, roles, max_loops, initial_loop_state=seed_loop_state)
    if warmup_refresh:
        warmup = True
    run_meta['warmupMode'] = 'refresh' if warmup_refresh else ('warmup' if warmup else 'off')
    run_meta['parallel'] = parallel_settings
    run_meta['startLoop'] = int(start_loop)
    run_meta['resumeStage'] = resume_stage
    run_meta['runtimeActionNote'] = runtime_action_note[:200]
    save_current_run(project_root, run_meta)
    set_state({
        'status': 'warmup' if warmup and not no_agents else 'running',
        'started': run_meta['startedAt'],
        'projectRoot': str(project_root),
        'roles': roles,
        'runId': run_meta['runId'],
        'runPid': run_meta['pid'],
    })
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    log(f"run started | root={project_root}")
    append_protocol(project_root, 'system', 'run-start', f"loops={max_loops}\nstart_loop={start_loop}\nresume_stage={resume_stage}\n{runtime_action_note}".strip())
    record_resume_checkpoint(project_root, run_meta, 0, 'plan_ready', status='ok', detail='Run vorbereitet')

    # Boss orchestrates the entire flow
    boss = agent_from_cfg(cfg, 'boss', project_root=project_root)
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
    loop_state = load_loop_state(project_root)
    warmup_profiles = load_warmup_profiles(project_root, cfg)

    if live:
        open_boss_live(cfg, project_root, mode='code', attach=True)

    if no_agents:
        append_protocol(project_root, 'system', 'run-skip', 'no-agents mode aktiviert; Orchestrierung wurde nicht ausgeführt')
    else:
        if warmup:
            try:
                warmup_profiles = ensure_warmup_profiles(cfg, project_root, refresh=warmup_refresh)
                run_meta['warmupStatus'] = 'ready'
                save_current_run(project_root, run_meta)
                record_resume_checkpoint(project_root, run_meta, 0, 'warmup_ready', status='ok', detail='Warm-up erfolgreich')
                set_state({
                    'status': 'running',
                    'started': run_meta['startedAt'],
                    'projectRoot': str(project_root),
                    'roles': roles,
                    'runId': run_meta['runId'],
                    'runPid': run_meta['pid'],
                })
                supervisor_snapshot(project_root, cfg=cfg, persist=True)
            except Exception as e:
                finished_at = ts()
                run_meta['status'] = 'blocked'
                run_meta['warmupStatus'] = 'blocked'
                run_meta['finishedAt'] = finished_at
                save_current_run(project_root, run_meta)
                set_state({
                    'status': 'blocked',
                    'finished': finished_at,
                    'projectRoot': str(project_root),
                    'roles': roles,
                    'runId': run_meta['runId'],
                })
                supervisor_snapshot(project_root, cfg=cfg, persist=True)
                append_protocol(project_root, 'system', 'warmup-blocked', str(e))
                print(f'Warm-up fehlgeschlagen: {e}')
                return
        loop_resume_stage_map: dict[int, str] = {int(start_loop): resume_stage}
        loop_cached_artifacts_map: dict[int, dict] = {int(start_loop): dict(cached_artifacts or {})}
        auto_recovery_counts: dict[int, int] = {}
        i = int(start_loop)
        final_loop = int(start_loop) + max(0, int(max_loops)) - 1
        while i <= final_loop:
            if maybe_apply_pause_request(project_root, cfg, roles, run_meta, stage='dispatch', loop=i):
                return
            loop_resume_stage = loop_resume_stage_map.get(i, 'dispatch')
            loop_cached_artifacts = dict(loop_cached_artifacts_map.get(i) or {})
            open_items = loop_state.get('pending_items', []) or []

            # CRITICAL: Check for error.log from previous crashes BEFORE dispatch
            # Boss MUST resolve any previous errors before proceeding
            error_log_entries = check_and_resolve_error_log(project_root)
            if error_log_entries:
                append_protocol(project_root, 'system', f'error-recovery-{i}',
                    f'Fehler-Log gefunden mit {len(error_log_entries)} Einträgen. Boss wird zur Fehlerbehebung aufgefordert.')

            vq_backlog = _verifier_backlog_count(project_root)
            effective_parallel_settings = _throttled_parallel_settings(parallel_settings, vq_backlog)
            if vq_backlog > 0 and effective_parallel_settings.get('maxWorkers', 1) < parallel_settings.get('maxWorkers', 1):
                append_protocol(project_root, 'system', f'parallel-throttle-{i}',
                    f'Verifier-Backlog {vq_backlog} >= Schwelle {parallel_settings.get("verifierBacklogThreshold", 2)}: '
                    f'maxWorkers temporär auf {effective_parallel_settings["maxWorkers"]} reduziert.')
            dispatch_prompt = build_boss_dispatch_prompt(
                plan,
                i,
                roles,
                project_root,
                protocol_excerpt(project_root),
                open_items,
                warmup_profiles=warmup_profiles,
                parallel_plan=effective_parallel_settings,
                verifier_backlog_count=vq_backlog,
                error_log_entries=error_log_entries if error_log_entries else None,
            )
            dispatch_prompts = [
                dispatch_prompt,
                build_boss_dispatch_prompt(
                    plan,
                    i,
                    roles,
                    project_root,
                    protocol_excerpt(project_root),
                    open_items,
                    warmup_profiles=warmup_profiles,
                    parallel_plan=effective_parallel_settings,
                    ultra_compact=True,
                    verifier_backlog_count=vq_backlog,
                    error_log_entries=error_log_entries if error_log_entries else None,
                ),
                build_boss_dispatch_prompt(
                    plan,
                    i,
                    roles,
                    project_root,
                    protocol_excerpt(project_root),
                    open_items,
                    warmup_profiles=warmup_profiles,
                    parallel_plan=effective_parallel_settings,
                    minimal=True,
                    verifier_backlog_count=vq_backlog,
                    error_log_entries=error_log_entries if error_log_entries else None,
                ),
            ]
            write_handoff(
                project_root,
                roles['boss'],
                i,
                f"# Boss Handoff Loop {i}\n\nOpen items:\n{pending_items_text(open_items)}\n\nPlan:\n{plan}\n",
            )
            if loop_resume_stage == 'dispatch':
                dispatch_raw, dispatch_json = run_boss_stage_with_policy(
                    boss,
                    project_root,
                    roles['boss'],
                    'dispatch',
                    i,
                    dispatch_prompts,
                    boss_stage_timeouts(roles['boss'], 'dispatch'),
                    boss_fallback=boss_fallback_agent(cfg, project_root),
                )
            else:
                dispatch_raw = str(loop_cached_artifacts.get('dispatch_raw') or '')
                dispatch_json = loop_cached_artifacts.get('dispatch_json')
                if not isinstance(dispatch_json, dict):
                    append_protocol(project_root, 'system', f'loop-{i}-blocked', f'Resume moeglich, aber boss_dispatch_{i}.json fehlt fuer Stage {loop_resume_stage}')
                    break
                append_protocol(project_root, 'system', f'loop-{i}-resume-dispatch', f'Nutze vorhandenen Boss-Dispatch fuer Resume Stage {loop_resume_stage}')
            write_loop_artifacts(project_root, 'boss_dispatch', i, dispatch_raw, dispatch_json)
            append_agent_log(project_root, 'boss_live.log', f'LOOP {i} DISPATCH', dispatch_raw)
            append_protocol(project_root, 'boss', f'loop-{i}-dispatch', json.dumps(dispatch_json, ensure_ascii=False) if dispatch_json else dispatch_raw[:2500])

            if not dispatch_json:
                record_resume_checkpoint(
                    project_root,
                    run_meta,
                    i,
                    'after_dispatch',
                    status='blocked',
                    detail='Boss-Dispatch lieferte kein parsebares JSON',
                    pending_items=open_items,
                )
                append_protocol(project_root, 'system', f'loop-{i}-blocked', 'Boss-Dispatch lieferte kein parsebares JSON')
                if auto_recover:
                    recovery_plan = plan_inline_auto_recovery(project_root, cfg, i, auto_recovery_counts)
                    if recovery_plan:
                        runtime_note = apply_inline_auto_recovery(project_root, i, recovery_plan, auto_recovery_counts)
                        loop_resume_stage_map[i] = str(recovery_plan.get('resumeStage') or 'dispatch')
                        loop_cached_artifacts_map[i] = dict(recovery_plan.get('cachedArtifacts') or {})
                        loop_state = dict(recovery_plan.get('seedLoopState') or loop_state)
                        save_loop_state(project_root, loop_state)
                        run_meta['runtimeActionNote'] = runtime_note[:200]
                        save_current_run(project_root, run_meta)
                        supervisor_snapshot(project_root, cfg=cfg, persist=True)
                        continue
                break

            dispatch_status = str(dispatch_json.get('status', '')).lower()
            if dispatch_status == 'done':
                record_resume_checkpoint(project_root, run_meta, i, 'after_dispatch', status='done', detail=dispatch_json.get('summary') or 'Projekt abgeschlossen', pending_items=[])
                append_protocol(project_root, 'boss', f'loop-{i}-accepted', dispatch_json.get('summary') or 'Projekt abgeschlossen')
                break
            if dispatch_status == 'blocked':
                record_resume_checkpoint(project_root, run_meta, i, 'after_dispatch', status='blocked', detail=dispatch_json.get('notes') or dispatch_json.get('summary') or 'Boss meldet Blocker', pending_items=open_items)
                append_protocol(project_root, 'boss', f'loop-{i}-blocked', dispatch_json.get('notes') or dispatch_json.get('summary') or 'Boss meldet Blocker')
                if auto_recover:
                    recovery_plan = plan_inline_auto_recovery(project_root, cfg, i, auto_recovery_counts)
                    if recovery_plan:
                        runtime_note = apply_inline_auto_recovery(project_root, i, recovery_plan, auto_recovery_counts)
                        loop_resume_stage_map[i] = str(recovery_plan.get('resumeStage') or 'dispatch')
                        loop_cached_artifacts_map[i] = dict(recovery_plan.get('cachedArtifacts') or {})
                        loop_state = dict(recovery_plan.get('seedLoopState') or loop_state)
                        save_loop_state(project_root, loop_state)
                        run_meta['runtimeActionNote'] = runtime_note[:200]
                        save_current_run(project_root, run_meta)
                        supervisor_snapshot(project_root, cfg=cfg, persist=True)
                        continue
                break
            record_resume_checkpoint(project_root, run_meta, i, 'after_dispatch', status=dispatch_status or 'ok', detail=dispatch_json.get('summary') or '', pending_items=open_items)
            if maybe_apply_pause_request(project_root, cfg, roles, run_meta, stage='coder', loop=i):
                return

            _parallel_tasks_count = len(normalize_dispatch_tasks(dispatch_json, len(parallel_settings.get('workers') or [])))
            parallel_mode = bool(parallel_settings.get('enabled')) and _parallel_tasks_count > 1
            # BUG #6 fix: log explicit fallback so monitoring can detect the discrepancy.
            if parallel_settings.get('enabled') and not parallel_mode:
                append_protocol(project_root, 'system', f'parallel-serial-fallback-{i}', f'Parallel aktiviert, aber Boss sendete nur {_parallel_tasks_count} Task(s) — Single-Coder-Modus wird verwendet.')
            coder_prompt = build_coder_execution_prompt(plan, i, roles, project_root, dispatch_json, open_items, warmup_profiles=warmup_profiles)
            write_handoff(
                project_root,
                roles['coder'],
                i,
                "# Coder Handoff\n\n"
                f"Goal: {dispatch_json.get('goal', '')}\n\n"
                f"Summary: {dispatch_json.get('summary', '')}\n\n"
                f"Open items:\n{pending_items_text(open_items)}\n\n"
                f"Done when:\n{pending_items_text(dispatch_json.get('done_when') or [])}\n",
            )
            merged_parallel_tasks: list[dict] = []
            if loop_resume_stage in ('dispatch', 'coder'):
                if parallel_mode:
                    coder_raw, coder_json, merged_parallel_tasks = run_parallel_coder_loop(
                        cfg,
                        plan,
                        i,
                        project_root,
                        run_meta,
                        dispatch_json,
                        open_items,
                        warmup_profiles,
                        effective_parallel_settings,
                        dry_run=dry_run,
                    )
                    coder_used = 'parallel'
                else:
                    coder_raw, coder_json, coder_used = run_coder_with_fallback(
                        cfg,
                        project_root,
                        i,
                        coder_prompt,
                        dispatch=dispatch_json,
                        open_items=open_items,
                        warmup_profiles=warmup_profiles,
                    )
                    if not isinstance(coder_json, dict):
                        coder_json = build_coder_failure_result(i, coder_raw)
                    applied_changes = apply_structured_coder_changes(project_root, coder_json)
                    if applied_changes:
                        append_protocol(project_root, 'system', f'coder-{coder_used}-applied', '\n'.join(applied_changes))
            else:
                coder_raw = str(loop_cached_artifacts.get('coder_raw') or '')
                coder_json = loop_cached_artifacts.get('coder_json')
                coder_used = str(loop_cached_artifacts.get('coder_used') or roles['coder'])
                if not isinstance(coder_json, dict):
                    append_protocol(project_root, 'system', f'loop-{i}-blocked', f'Resume moeglich, aber coder_loop_{i}.json fehlt fuer Stage {loop_resume_stage}')
                    break
                append_protocol(project_root, 'system', f'loop-{i}-resume-coder', f'Nutze vorhandenes Coder-Ergebnis von {coder_used} fuer Resume Stage {loop_resume_stage}')
            write_loop_artifacts(project_root, 'coder_loop', i, coder_raw, coder_json)
            append_agent_log(project_root, 'coder_live.log', f'LOOP {i} [{coder_used}]', coder_raw)
            append_protocol(project_root, 'coder', f'loop-{i}-result', f"agent={coder_used}\n" + (json.dumps(coder_json, ensure_ascii=False) if coder_json else coder_raw[:2500]))
            record_resume_checkpoint(
                project_root,
                run_meta,
                i,
                'after_coder',
                status=str((coder_json or {}).get('status') or 'blocked').lower(),
                detail=str((coder_json or {}).get('summary') or (coder_json or {}).get('notes') or ''),
                pending_items=open_items,
            )
            if maybe_apply_pause_request(project_root, cfg, roles, run_meta, stage='verifier', loop=i):
                return

            write_handoff(
                project_root,
                roles['verifier'],
                i,
                "# Verifier Handoff\n\n"
                f"Goal: {dispatch_json.get('goal', '')}\n\n"
                f"Verifier focus:\n{pending_items_text(dispatch_json.get('verifier_focus') or [])}\n\n"
                f"Open items:\n{pending_items_text(open_items)}\n",
            )
            coder_status = str((coder_json or {}).get('status') or '').lower()
            if coder_status == 'blocked':
                detail = str((coder_json or {}).get('summary') or (coder_json or {}).get('notes') or 'Coder blockiert vor Verifier.')
                verifier_json = {
                    'loop': i,
                    'status': 'blocked',
                    'must_fix': ['Coder-Blocker beheben und danach erneut verifizieren.'],
                    'findings': [detail],
                    'risk_level': 'high',
                    'summary': f'Verifier uebersprungen, weil der Coder technisch blockiert war: {detail}',
                }
                verifier_raw = json.dumps(verifier_json, ensure_ascii=False, indent=2)
                append_protocol(project_root, 'system', f'verifier-skip-{i}', 'Verifier uebersprungen, da der Coder bereits blockiert war.')
            elif loop_resume_stage in ('dispatch', 'coder', 'verifier'):
                if parallel_mode and merged_parallel_tasks:
                    verifier_raw, verifier_json = run_parallel_verifier_queue(
                        verifier,
                        plan,
                        i,
                        roles,
                        project_root,
                        merged_parallel_tasks,
                        open_items,
                        warmup_profiles,
                        backlog_threshold=int(parallel_settings.get('verifierBacklogThreshold') or 2),
                        priority_enabled=bool(parallel_settings.get('verifierPriorityEnabled')),
                        previous_results=None,  # Could be extended to track history across loops
                    )
                else:
                    verifier_raw, verifier_json = run_verifier_with_retry(
                        verifier,
                        plan,
                        i,
                        roles,
                        project_root,
                        dispatch_json,
                        coder_raw,
                        coder_json,
                        open_items,
                        warmup_profiles=warmup_profiles,
                    )
            else:
                verifier_raw = str(loop_cached_artifacts.get('verifier_raw') or '')
                verifier_json = loop_cached_artifacts.get('verifier_json')
                if not isinstance(verifier_json, dict):
                    append_protocol(project_root, 'system', f'loop-{i}-blocked', f'Resume moeglich, aber verifier_loop_{i}.json fehlt fuer Stage {loop_resume_stage}')
                    break
                append_protocol(project_root, 'system', f'loop-{i}-resume-verifier', f'Nutze vorhandenes Verifier-Ergebnis fuer Resume Stage {loop_resume_stage}')
            write_loop_artifacts(project_root, 'verifier_loop', i, verifier_raw, verifier_json)
            append_agent_log(project_root, 'verifier_live.log', f'LOOP {i}', verifier_raw)
            append_protocol(project_root, 'verifier', f'loop-{i}-review', json.dumps(verifier_json, ensure_ascii=False) if verifier_json else verifier_raw[:2500])
            record_resume_checkpoint(
                project_root,
                run_meta,
                i,
                'after_verifier',
                status=str((verifier_json or {}).get('status') or 'blocked').lower(),
                detail=str((verifier_json or {}).get('summary') or ''),
                pending_items=open_items,
                review_status=str((verifier_json or {}).get('status') or '').lower(),
            )
            if maybe_apply_pause_request(project_root, cfg, roles, run_meta, stage='review', loop=i):
                return

            # Extract blocked parallel tasks (conflicts) so boss can re-dispatch them
            _parallel_blocked = [
                t for t in ((coder_json or {}).get('parallelTasks') or [])
                if str(t.get('status') or '').lower() == 'blocked'
            ] if parallel_mode else []
            review_prompt = build_boss_review_prompt(
                plan,
                i,
                roles,
                project_root,
                dispatch_raw,
                coder_raw,
                verifier_raw,
                protocol_excerpt(project_root),
                open_items,
                parallel_blocked_tasks=_parallel_blocked or None,
            )
            review_prompts = [
                review_prompt,
                build_boss_review_prompt(
                    plan,
                    i,
                    roles,
                    project_root,
                    dispatch_raw,
                    coder_raw,
                    verifier_raw,
                    protocol_excerpt(project_root),
                    open_items,
                    ultra_compact=True,
                    parallel_blocked_tasks=_parallel_blocked or None,
                ),
            ]
            review_raw, review_json = run_boss_stage_with_policy(
                boss,
                project_root,
                roles['boss'],
                'review',
                i,
                review_prompts,
                boss_stage_timeouts(roles['boss'], 'review'),
                boss_fallback=boss_fallback_agent(cfg, project_root),
            )
            review_json = normalize_review_result(review_json, verifier_json, coder_json)
            write_loop_artifacts(project_root, 'boss_review', i, review_raw, review_json, aliases=('boss_loop',))
            append_agent_log(project_root, 'boss_live.log', f'LOOP {i} REVIEW', review_raw)
            append_protocol(project_root, 'boss', f'loop-{i}-review', json.dumps(review_json, ensure_ascii=False) if review_json else review_raw[:2500])

            if not review_json:
                record_resume_checkpoint(
                    project_root,
                    run_meta,
                    i,
                    'after_review',
                    status='blocked',
                    detail='Boss-Review lieferte kein parsebares JSON',
                    pending_items=loop_state.get('pending_items') or open_items,
                )
                append_protocol(project_root, 'system', f'loop-{i}-blocked', 'Boss-Review lieferte kein parsebares JSON')
                if auto_recover:
                    recovery_plan = plan_inline_auto_recovery(project_root, cfg, i, auto_recovery_counts)
                    if recovery_plan:
                        runtime_note = apply_inline_auto_recovery(project_root, i, recovery_plan, auto_recovery_counts)
                        loop_resume_stage_map[i] = str(recovery_plan.get('resumeStage') or 'dispatch')
                        loop_cached_artifacts_map[i] = dict(recovery_plan.get('cachedArtifacts') or {})
                        loop_state = dict(recovery_plan.get('seedLoopState') or loop_state)
                        save_loop_state(project_root, loop_state)
                        run_meta['runtimeActionNote'] = runtime_note[:200]
                        save_current_run(project_root, run_meta)
                        supervisor_snapshot(project_root, cfg=cfg, persist=True)
                        continue
                break

            loop_state = {
                'last_loop': i,
                'pending_items': collect_pending_items(dispatch_json, verifier_json, review_json),
                'history': (loop_state.get('history', []) + [{
                    'loop': i,
                    'coder': coder_used,
                    'dispatch_status': dispatch_status,
                    'coder_status': str((coder_json or {}).get('status', '')).lower(),
                    'verifier_status': str((verifier_json or {}).get('status', '')).lower(),
                    'review_status': str((review_json or {}).get('status', '')).lower(),
                }])[-20:],
            }
            save_loop_state(project_root, loop_state)
            record_resume_checkpoint(
                project_root,
                run_meta,
                i,
                'after_review',
                status=str((review_json or {}).get('status') or '').lower() or 'ok',
                detail=str((review_json or {}).get('summary') or (review_json or {}).get('decision') or ''),
                pending_items=loop_state.get('pending_items') or [],
                review_status=str((review_json or {}).get('status') or '').lower(),
            )

            review_status = str(review_json.get('status', '')).lower()
            if review_status == 'done':
                append_protocol(project_root, 'boss', f'loop-{i}-accepted', review_json.get('summary') or 'Projekt abgeschlossen')
                break
            if review_status == 'blocked':
                append_protocol(project_root, 'boss', f'loop-{i}-blocked', review_json.get('decision') or review_json.get('summary') or 'Boss meldet Blocker')
                if auto_recover:
                    recovery_plan = plan_inline_auto_recovery(project_root, cfg, i, auto_recovery_counts)
                    if recovery_plan:
                        runtime_note = apply_inline_auto_recovery(project_root, i, recovery_plan, auto_recovery_counts)
                        loop_resume_stage_map[i] = str(recovery_plan.get('resumeStage') or 'dispatch')
                        loop_cached_artifacts_map[i] = dict(recovery_plan.get('cachedArtifacts') or {})
                        loop_state = dict(recovery_plan.get('seedLoopState') or loop_state)
                        save_loop_state(project_root, loop_state)
                        run_meta['runtimeActionNote'] = runtime_note[:200]
                        save_current_run(project_root, run_meta)
                        supervisor_snapshot(project_root, cfg=cfg, persist=True)
                        continue
                break
            loop_resume_stage_map.pop(i, None)
            loop_cached_artifacts_map.pop(i, None)
            i += 1

    finished_at = ts()
    set_state({
        'status': 'idle',
        'finished': finished_at,
        'projectRoot': str(project_root),
        'roles': roles,
        'runId': run_meta['runId'],
    })
    run_meta['status'] = 'finished'
    run_meta['finishedAt'] = finished_at
    save_current_run(project_root, run_meta)
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    for actor in {roles.get('boss'), roles.get('coder'), roles.get('verifier')}:
        if actor:
            watchdog_end(project_root, actor, 'run-finished', 'idle', detail='Run abgeschlossen')
    append_protocol(project_root, 'system', 'run-finished', 'Run abgeschlossen')
    log('run finished')
    print(f'Run abgeschlossen in: {project_root}')


def status() -> None:
    cfg = load_cfg()
    st = reconcile_runtime_state(cfg, repair=True)
    print_header('coder status')
    items=[(k, str(v)) for k,v in st.items()]
    print_kv('Session State', items if items else [('state','empty')])
    print_kv('Version', [('app', APP_VERSION), ('configVersion', str(cfg.get('configVersion') or '-')), ('stateVersion', str(st.get('stateVersion') or get_state().get('stateVersion') or '-'))])
    support = runtime_support_profile(cfg)
    print_kv('Support Path', [('label', str(support.get('label') or '-')), ('status', str(support.get('status') or '-')), ('notes', '; '.join(support.get('notes') or []) or '-')])
    pr = Path(st.get('projectRoot') or cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    if pr.exists():
        snap = supervisor_snapshot(pr, cfg=cfg, persist=True)
        parallel = parallel_runtime_snapshot(pr, cfg)
        sup_state = snap.get('state') or {}
        print_kv(
            'Supervisor',
            [
                ('status', str(sup_state.get('status', 'idle'))),
                ('runId', str(sup_state.get('runId') or '-')),
                ('active', ', '.join(snap.get('activeActors') or []) or '-'),
                ('starting', ', '.join(snap.get('startingActors') or []) or '-'),
                ('slow', ', '.join(snap.get('slowActors') or []) or '-'),
                ('recovering', ', '.join(snap.get('recoveringActors') or []) or '-'),
                ('degraded', ', '.join(snap.get('degradedActors') or []) or '-'),
                ('stuck', ', '.join(snap.get('stuckActors') or []) or '-'),
                ('pauseRequested', str((snap.get('pause') or {}).get('requested') or False)),
                ('pauseReason', str((snap.get('pause') or {}).get('reason') or '-')),
                ('lastRecovery', str((snap.get('watchdog') or {}).get('lastRecovery') or '-')),
                ('lastDecision', str(((snap.get('recovery') or {}).get('lastDecision') or {}).get('action') or '-')),
                ('resumeable', str((snap.get('resume') or {}).get('resumeable') or False)),
                ('safePoint', str((snap.get('resume') or {}).get('safePoint') or '-')),
            ],
        )
        recommendation = recommend_runtime_recovery(pr, cfg=cfg)
        if recommendation.get('ok'):
            print_kv(
                'Recovery',
                [
                    ('action', str(recommendation.get('action') or '-')),
                    ('actor', str(recommendation.get('actor') or '-')),
                    ('loop', str(recommendation.get('loop') or '-')),
                    ('reason', str(recommendation.get('reason') or '-')),
                ],
            )
        parallel_items: list[tuple[str, str]] = [
            ('enabled', str(parallel.get('enabled') or False)),
            ('maxWorkers', str(parallel.get('maxWorkers') or 1)),
        ]
        for w in parallel.get('workers') or []:
            wid = str(w.get('id') or w.get('workerId') or '?')
            wstatus = str(w.get('status') or 'idle')
            wagent = str(w.get('agent') or '-')
            wtask = str(w.get('taskId') or '-')
            parallel_items.append((wid, f"{wagent} | {wstatus} | task={wtask}"))
        parallel_items.append(('taskQueue', str(len(parallel.get('taskQueue') or []))))
        parallel_items.append(('verifierQueue', str(len(parallel.get('verifierQueue') or []))))
        print_kv('Parallel', parallel_items)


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


def classify_provider_issue(detail: str) -> str:
    low = detail.lower()
    if 'missing minimax api key' in low or re.search(r'missing [a-z0-9_]+api[_-]?key', low):
        return 'missing api key'
    if '401' in low or 'unauthorized' in low or 'invalid api key' in low:
        return 'authentication failed'
    if '403' in low or 'forbidden' in low:
        return 'access denied'
    if '404' in low:
        return 'model or endpoint not found'
    if 'hit your limit' in low or 'resets ' in low:
        return 'rate limited or plan restricted'
    if '429' in low and 'subscription' in low:
        return 'model not included in current plan'
    if '429' in low:
        return 'rate limited or plan restricted'
    if 'connection refused' in low or 'name or service not known' in low or 'temporary failure in name resolution' in low:
        return 'network or base-url issue'
    if 'timed out' in low or 'timeout' in low:
        return 'timeout'
    if 'not found' in low:
        return 'resource not found'
    return 'unknown provider error'


def provider_probe(agent: AgentSpec, workdir: Path) -> tuple[bool, str]:
    if agent.name not in ('minimax', 'zai', 'openrouter', 'kimi', 'grok', 'gemini') and not agent.provider_base_url:
        return True, 'n/a'
    try:
        out = run_agent(agent, 'Reply exactly: OK', workdir, timeout=60)
        snippet = out.strip().replace('\n', ' ')[:160]
        return True, snippet or 'OK'
    except Exception as e:
        detail = str(e)
        return False, f"{classify_provider_issue(detail)} | {detail[:240]}"


def doctor_suggestions(diagnostics: list[str], cfg: dict) -> list[str]:
    hints: list[str] = []
    for issue in diagnostics:
        if issue == 'workspace missing':
            hints.append('Workspace fehlt: `coder config --wizard` oder `coder setup --wizard` und gültigen Workspace setzen.')
        elif issue.startswith('invalid role.') or issue == 'all roles identical':
            hints.append('Rollen neu setzen: `coder config --wizard` und Boss/Coder/Verifier neu wählen.')
        elif issue.startswith('invalid fallback.coder='):
            hints.append('Coder-Fallback korrigieren: `coder config --wizard` und nur einen anderen coder-capable Agenten als gültigen Fallback setzen.')
        elif issue.startswith('agent.') and issue.endswith('.cmd missing'):
            agent = issue.split('.')[1]
            hints.append(f'CLI für `{agent}` fehlt: `coder update --wizard` oder Agent in `coder config --wizard` neu einrichten.')
        elif issue.startswith('agent.') and issue.endswith('.oauthReady false'):
            agent = issue.split('.')[1]
            hints.append(f'Login/API für `{agent}` erneuern: `coder config --wizard` und Zugangsdaten neu setzen.')
        elif issue.startswith('provider.minimax '):
            if 'model not included in current plan' in issue:
                hints.append('MiniMax-Modell wechseln: `coder config --wizard` und z.B. `MiniMax-M2.1` statt nicht freigeschaltetem Modell wählen.')
            else:
                hints.append('MiniMax prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im MiniMax-Schritt neu testen.')
        elif issue.startswith('provider.zai '):
            if 'model not included in current plan' in issue:
                hints.append('z.ai-Modell wechseln: `coder config --wizard` und `glm-4.7` statt `glm-5` wählen.')
            elif 'authentication failed' in issue or 'missing api key' in issue:
                hints.append('z.ai Zugang reparieren: `coder config --wizard` und API-Key im z.ai-Schritt neu setzen.')
            else:
                hints.append('z.ai prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im z.ai-Schritt neu testen.')
        elif issue.startswith('provider.openrouter '):
            hints.append('OpenRouter prüfen: `coder config --wizard` und Repo-URL/API-Key/Modell im OpenRouter-Schritt neu testen.')
        elif issue.startswith('provider.kimi '):
            hints.append('Kimi prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im Kimi-Schritt neu testen.')
        elif issue.startswith('provider.grok '):
            hints.append('Grok prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im Grok-Schritt neu testen.')
        elif issue.startswith('provider.gemini '):
            hints.append('Gemini prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im Gemini-Schritt neu testen.')
        elif issue.startswith('watchdog.') and issue.endswith(' slow'):
            hints.append('Agent läuft auffällig langsam: `coder tui` prüfen, ggf. Auto-Recovery mit `E` oder CLI `coder recover` nutzen.')
        elif issue.startswith('watchdog.'):
            hints.append('Watchdog prüfen: `coder status` oder `coder tui`; bei hängendem Boss ggf. `coder stop` und danach `coder code` neu starten.')
        elif issue == 'supervisor pause requested':
            hints.append('Pause ist angefordert: auf sicheren Stage-Übergang warten oder danach mit `coder resume` bzw. in der TUI `e` fortsetzen.')
        elif issue == 'support combination limited':
            hints.append('Kombination ist als Advanced Path eingestuft: bevorzugt den Stable Path aus README/Support-Matrix verwenden.')
        elif issue == 'support combination experimental':
            hints.append('Kombination ist nur experimentell freigegeben: wenn möglich auf einen offiziellen Stable Path zurückwechseln.')
        elif issue.startswith('supervisor.recover suggest '):
            hints.append('Supervisor-Empfehlung ausführen: `coder recover` oder direkt in der TUI `E` für Auto-Recovery nutzen.')
        elif issue.startswith('config missing'):
            hints.append('Grundsetup ausführen: `coder setup --wizard`.')
        elif issue.startswith('parallel.worker.') and issue.endswith('not in agents'):
            agent = issue.split('.')[2].split(' ')[0]
            hints.append(f'Parallel-Worker `{agent}` ist kein eingerichteter Agent: `coder config --wizard` und Worker-Pool anpassen oder Agent einrichten.')
        elif issue == 'parallel.enabled but no workers configured':
            hints.append('Parallelbetrieb aktiviert aber kein Worker-Pool definiert: `coder config --wizard` und Parallel-Coder-Pool konfigurieren.')

    deduped: list[str] = []
    for hint in hints:
        if hint not in deduped:
            deduped.append(hint)
    if not deduped and cfg.get('lastProjectFile'):
        deduped.append('Wenn die Projektstruktur fehlt: `coder init --wizard` oder `coder init <Projekt.md>` erneut ausführen.')
    return deduped


def doctor_exit_code(issues: list[str], warnings: list[str]) -> int:
    if issues:
        return 2
    if warnings:
        return 1
    return 0



def doctor(fix: bool = False, repair: bool = False, dry_run: bool = False) -> int:
    cfg = load_cfg()
    print('# coder doctor')
    print(f'app.version: {APP_VERSION}')
    print(f'config.version: {cfg.get("configVersion") or "-"}')
    issues: list[str] = []
    warnings: list[str] = []
    actions: list[str] = []

    if not cfg:
        issues.append('config missing (~/.coder/config.json)')
        print('FAIL: config missing (~/.coder/config.json). Run: coder setup --wizard')
        return doctor_exit_code(issues, warnings)

    runtime_state = reconcile_runtime_state(cfg, repair=fix)
    print(f"runtime.status: {runtime_state.get('status', 'idle')}")
    if runtime_state.get('staleRuntime'):
        warnings.append(f"stale runtime recovered: {runtime_state.get('staleReason', '-')}")

    workspace = Path(cfg.get('workspace','')).expanduser()
    print(f"workspace: {workspace} | {'OK' if workspace.exists() else 'MISSING'}")
    if not workspace.exists():
        issues.append('workspace missing')
        if fix:
            workspace.mkdir(parents=True, exist_ok=True)
            actions.append(f'created workspace {workspace}')

    roles = cfg.get('roles', {})
    for rk in ['boss','coder','verifier']:
        print(f'role.{rk}: {roles.get(rk)}')
    support = runtime_support_profile(cfg)
    print(f"support.path: {support.get('label') or '-'}")
    print(f"support.status: {support.get('status') or '-'}")
    role_issue = role_validation_error(roles, cfg.get('agents', {}))
    if role_issue:
        issues.append(role_issue)
    if support.get('status') == 'limited':
        warnings.append('support combination limited')
    elif support.get('status') == 'experimental':
        warnings.append('support combination experimental')
    fallback_coder = cfg.get('fallbacks', {}).get('coder')
    print(f'fallback.coder: {fallback_coder or "-"}')
    if fallback_coder and fallback_coder not in cfg.get('agents', {}):
        issues.append(f'invalid fallback.coder={fallback_coder}')

    agents = cfg.get('agents', {})
    for name in configured_agents(cfg):
        a = agents.get(name, {})
        cmd = a.get('cmd')
        yf = a.get('yoloFlags','')
        permission_mode = a.get('permissionMode', '')
        model = a.get('model', DEFAULT_CLAUDE_MODEL if name == 'claude' else '')
        avail = subprocess.call(['bash','-lc', f'command -v {cmd} >/dev/null 2>&1']) == 0 if cmd else False
        print(f"agent.{name}: cmd={cmd} | model={model or '-'} | available={avail} | permissionMode={permission_mode or '-'} | yoloFlags={yf!r} | oauthReady={a.get('oauthReady')}")
        if not cmd:
            issues.append(f'agent.{name}.cmd missing')
        if not a.get('oauthReady', False):
            issues.append(f'agent.{name}.oauthReady false')
        if name in ('minimax', 'zai') and cmd:
            ok, detail = provider_probe(agent_from_name(cfg, name), workspace if workspace.exists() else Path('/tmp'))
            print(f'provider.{name}: {"OK" if ok else "FAIL"} | {detail}')
            if not ok:
                issues.append(f'provider.{name} {detail}')

    # Parallel config validation
    parallel_cfg = normalize_parallel_config(cfg).get('parallel', {})
    parallel_enabled = bool(parallel_cfg.get('enabled'))
    parallel_max = int(parallel_cfg.get('maxWorkers') or 1)
    parallel_workers_cfg = list(parallel_cfg.get('workers') or [])
    print(f"parallel.enabled: {parallel_enabled}")
    print(f"parallel.maxWorkers: {parallel_max}")
    parallel_agent_names: list[str] = []
    for item in parallel_workers_cfg:
        if isinstance(item, dict):
            aname = str(item.get('agent') or '').strip().lower()
        else:
            aname = str(item).strip().lower()
        if aname:
            parallel_agent_names.append(aname)
    if parallel_agent_names:
        print(f"parallel.workers: {', '.join(parallel_agent_names)}")
    if parallel_enabled:
        if not parallel_agent_names:
            warnings.append('parallel.enabled but no workers configured')
        for aname in parallel_agent_names:
            if aname not in agents:
                issues.append(f'parallel.worker.{aname} not in agents')
        if parallel_max > 5:
            warnings.append(f'parallel.maxWorkers={parallel_max} exceeds recommended maximum of 5')

    pr = Path(cfg.get('lastProjectRoot','') or '/root').expanduser().resolve()
    print(f"lastProjectRoot: {pr} | {'OK' if pr.exists() else 'MISSING'}")
    if pr.exists():
        supervisor = supervisor_snapshot(pr, cfg=cfg, persist=True)
        print(f"supervisor.status: {supervisor.get('state', {}).get('status', 'idle')}")
        print(f"supervisor.resumeable: {supervisor.get('resume', {}).get('resumeable', False)}")
        print(f"supervisor.safePoint: {supervisor.get('resume', {}).get('safePoint', '-')}")
        proto_files = protocol_paths(pr)
        proto = proto_files[-1] if proto_files else protocol_path(pr)
        c_log = pr / '.coder' / 'coder_live.log'
        v_log = pr / '.coder' / 'verifier_live.log'
        w_snap = supervisor
        print(f"protocol: {proto} | {'OK' if proto_files else 'MISSING'} | files={len(proto_files)}")
        print(f"coder_log: {c_log} | {'OK' if c_log.exists() else 'MISSING'}")
        print(f"verifier_log: {v_log} | {'OK' if v_log.exists() else 'MISSING'}")
        print(f"supervisor.active: {', '.join(w_snap['activeActors']) if w_snap['activeActors'] else '-'}")
        print(f"supervisor.starting: {', '.join(w_snap.get('startingActors', [])) if w_snap.get('startingActors') else '-'}")
        print(f"supervisor.slow: {', '.join(w_snap.get('slowActors', [])) if w_snap.get('slowActors') else '-'}")
        print(f"supervisor.recovering: {', '.join(w_snap['recoveringActors']) if w_snap['recoveringActors'] else '-'}")
        print(f"supervisor.degraded: {', '.join(w_snap['degradedActors']) if w_snap['degradedActors'] else '-'}")
        print(f"supervisor.stuck: {', '.join(w_snap['stuckActors']) if w_snap['stuckActors'] else '-'}")
        print(f"supervisor.pauseRequested: {(w_snap.get('pause') or {}).get('requested', False)}")
        if (w_snap.get('pause') or {}).get('reason'):
            print(f"supervisor.pauseReason: {(w_snap.get('pause') or {}).get('reason')}")
        if (w_snap.get('watchdog') or {}).get('lastRecovery'):
            print(f"supervisor.lastRecovery: {(w_snap.get('watchdog') or {}).get('lastRecovery')}")
        last_decision = (w_snap.get('recovery') or {}).get('lastDecision') or {}
        if last_decision:
            print(f"supervisor.lastDecision: {last_decision.get('actor', '-')} | {last_decision.get('action', '-')} | {last_decision.get('outcome', '-')}")
        recommendation = recommend_runtime_recovery(pr, cfg=cfg)
        if recommendation.get('ok'):
            print(f"supervisor.recommendedAction: {recommendation.get('action', '-')} | actor={recommendation.get('actor') or '-'} | loop={recommendation.get('loop') or '-'}")
            print(f"supervisor.recommendedReason: {recommendation.get('reason') or '-'}")
        if not proto_files:
            warnings.append(f'missing protocol: {proto}')
        if not c_log.exists():
            warnings.append(f'missing coder_log: {c_log}')
        if not v_log.exists():
            warnings.append(f'missing verifier_log: {v_log}')
        for actor in w_snap['stuckActors']:
            issues.append(f'watchdog.{actor} stuck')
        if (w_snap.get('pause') or {}).get('requested'):
            warnings.append('supervisor pause requested')
        for actor in w_snap.get('slowActors', []):
            warnings.append(f'watchdog.{actor} slow')
        for actor in w_snap.get('degradedActors', []):
            warnings.append(f'watchdog.{actor} degraded')
        if recommendation.get('ok'):
            warnings.append(f"supervisor.recover suggest {recommendation.get('action')} actor={recommendation.get('actor') or '-'} loop={recommendation.get('loop') or '-'}")
        if fix:
            (pr / '.coder').mkdir(exist_ok=True)
            if not proto_files:
                proto.write_text(f"\n## [{ts()}] system | doctor-fix\nCreated missing protocol file\n", encoding='utf-8')
                actions.append(f'created {proto}')
            if not c_log.exists():
                c_log.touch(); actions.append(f'created {c_log}')
            if not v_log.exists():
                v_log.touch(); actions.append(f'created {v_log}')
            if w_snap['stuckActors']:
                data = load_watchdog(pr)
                for actor in w_snap['stuckActors']:
                    if actor in data.get('actors', {}):
                        data['actors'][actor]['status'] = 'stuck'
                        data['actors'][actor]['detail'] = 'doctor --fix markierte stale watchdog state'
                save_watchdog(pr, data)
                actions.append(f'watchdog stale actors marked stuck: {", ".join(w_snap["stuckActors"])}')

    tmux_alive = has_tmux() and subprocess.call(['tmux','has-session','-t', BOSS_SESSION], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    print(f"boss_session({BOSS_SESSION}): {'RUNNING' if tmux_alive else 'STOPPED'}")

    # --- AI Control Center checks ---
    try:
        from .control_center.registry import (
            is_control_center_initialized, CC_BASE, CC_CONFIG,
            CC_PROVIDERS, CC_SUBSCRIPTIONS, CC_AGENTS,
        )
        from .control_center.credentials import MASTER_KEY_FILE, SECRETS_FILE as CC_SECRETS_FILE
        from .control_center.setup import get_system_mode, SystemMode

        cc_init = is_control_center_initialized()
        print(f"cc.initialized: {cc_init}")

        if cc_init:
            mode = get_system_mode()
            print(f"cc.systemMode: {mode.value}")
            if mode == SystemMode.BLOCKED:
                issues.append('cc.systemMode BLOCKED — Provider/Subscriptions/Agents fehlen')
            elif mode == SystemMode.DEGRADED:
                warnings.append('cc.systemMode DEGRADED — Credentials fehlen oder ungueltig')

            # Fernet master key
            if MASTER_KEY_FILE.exists():
                key_perms = oct(MASTER_KEY_FILE.stat().st_mode)[-3:]
                print(f"cc.masterKey: vorhanden (perms={key_perms})")
                if key_perms != '600':
                    warnings.append(f'cc.masterKey permissions {key_perms} (erwartet: 600)')
            else:
                warnings.append('cc.masterKey fehlt — wird bei naechster Credential-Operation erzeugt')
                print("cc.masterKey: FEHLT")

            # Secrets file
            if CC_SECRETS_FILE.exists():
                sec_perms = oct(CC_SECRETS_FILE.stat().st_mode)[-3:]
                print(f"cc.secrets: vorhanden (perms={sec_perms})")
                if sec_perms != '600':
                    warnings.append(f'cc.secrets permissions {sec_perms} (erwartet: 600)')
                # Verify encryption
                try:
                    import json as _json
                    sec_data = _json.loads(CC_SECRETS_FILE.read_text(encoding='utf-8'))
                    plaintext_keys = []
                    for name, entry in sec_data.items():
                        val = entry.get('secret_value', '') if isinstance(entry, dict) else str(entry)
                        if val and not val.startswith('gAAAAA'):
                            plaintext_keys.append(name)
                    if plaintext_keys:
                        issues.append(f'cc.secrets UNENCRYPTED: {", ".join(plaintext_keys)}')
                        print(f"cc.secrets.encrypted: FAIL ({len(plaintext_keys)} Klartext)")
                    else:
                        print(f"cc.secrets.encrypted: OK ({len(sec_data)} Eintraege)")
                except Exception:
                    print("cc.secrets.encrypted: parse error")
            else:
                print("cc.secrets: keine Secrets gespeichert")

            # Registry files
            for label, path in [('providers', CC_PROVIDERS), ('subscriptions', CC_SUBSCRIPTIONS), ('agents', CC_AGENTS)]:
                if path.exists():
                    try:
                        import json as _json
                        count = len(_json.loads(path.read_text(encoding='utf-8')))
                        print(f"cc.{label}: {count} Eintraege")
                    except Exception:
                        print(f"cc.{label}: parse error")
                        warnings.append(f'cc.{label} parse error')
                else:
                    print(f"cc.{label}: FEHLT")
                    if label != 'subscriptions':
                        warnings.append(f'cc.{label} fehlt')

            # CC config sync status
            if cfg.get('_cc_synced'):
                print("cc.configSync: OK")
            else:
                warnings.append('cc.configSync ausstehend — naechster coder code synchronisiert automatisch')
                print("cc.configSync: ausstehend")
        else:
            issues.append('AI Control Center nicht eingerichtet — coder admin ausfuehren')
    except ImportError:
        print("cc: Modul nicht verfuegbar")

    if fix and actions:
        print('FIX actions:')
        for a in actions:
            print('-', a)

    hints = doctor_suggestions(issues + warnings, cfg)
    if hints:
        print('HINTS:')
        for hint in hints:
            print('-', hint)
    if warnings:
        print('WARNINGS:')
        for warning in warnings:
            print('-', warning)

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

    rc = doctor_exit_code(issues, warnings)
    if rc == 0:
        label = 'OK'
    elif rc == 1:
        label = 'WARN'
    else:
        label = 'FAIL'
    print(f'RESULT: {label} (exit={rc})')
    return rc




def dashboard(tail: int = 40) -> None:
    cfg = load_cfg()
    print_header('coder dashboard', 'Live-ish project overview')
    if not cfg:
        print('No config. Run: coder setup --wizard')
        return
    pr = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    agents = cfg.get('agents', {})
    print_agent_table(agents)
    proto = protocol_path(pr)
    print_kv('Project', [('Root', str(pr)), ('Protocol', str(proto))])
    print('\n--- coder log ---')
    for l in tail_lines(pr/'.coder'/'coder_live.log', tail):
        print(l)
    print('\n--- verifier log ---')
    for l in tail_lines(pr/'.coder'/'verifier_live.log', tail):
        print(l)


def main() -> None:
    p = build_parser()
    a = p.parse_args()
    if a.cmd == 'setup' and a.wizard:
        from .control_center.setup import run_interactive_setup_wizard
        run_interactive_setup_wizard(); return
    if a.cmd == 'init':
        if a.wizard:
            from .wizard import run_init_wizard
            run_init_wizard(); return
        if not a.project_file:
            raise SystemExit('Bitte Projektdatei angeben oder coder init --wizard verwenden')
        init_project(a.project_file, a.no_agents, live=not a.no_live); return
    if a.cmd == 'uninstall' and a.wizard:
        from .wizard import run_uninstall_wizard
        run_uninstall_wizard(); return
    if a.cmd == 'update' and a.wizard:
        from .wizard import run_update_wizard
        run_update_wizard(); return
    if a.cmd == 'config':
        if a.export_path and a.import_path:
            raise SystemExit('Bitte nur --export oder --import gleichzeitig verwenden')
        if a.export_path:
            target = export_config_bundle(a.export_path, a.with_secrets)
            print(f'Config exportiert nach: {target}')
            if a.with_secrets:
                print('Secrets wurden mit exportiert.')
            return
        if a.import_path:
            source, imported_secrets = import_config_bundle(a.import_path, a.with_secrets)
            print(f'Config importiert aus: {source}')
            print('Secrets importiert.' if imported_secrets else 'Secrets unverändert.')
            return
        if a.wizard:
            from .control_center.setup import run_interactive_setup_wizard
            run_interactive_setup_wizard(); return
        raise SystemExit('Bitte `coder config --wizard`, `coder config --export ...` oder `coder config --import ...` verwenden')
    if a.cmd == 'run':
        run(
            a.project_file or a.project,
            a.max_loops,
            a.no_agents,
            live=not a.no_live,
            warmup=a.warmup or a.warmup_refresh,
            warmup_refresh=a.warmup_refresh,
            parallel=a.parallel,
            max_parallel=a.max_parallel,
            workers=a.workers,
            worker_timeout=getattr(a, 'worker_timeout', 0),
            dry_run=getattr(a, 'dry_run', False),
        ); return
    if a.cmd == 'code':
        run(
            a.project_file or a.project,
            a.max_loops,
            a.no_agents,
            live=not a.no_live,
            warmup=a.warmup or a.warmup_refresh,
            warmup_refresh=a.warmup_refresh,
            parallel=a.parallel,
            max_parallel=a.max_parallel,
            workers=a.workers,
            worker_timeout=getattr(a, 'worker_timeout', 0),
            dry_run=getattr(a, 'dry_run', False),
        ); return
    if a.cmd == 'recover':
        recover_run(a.max_loops, a.no_agents, live=not a.no_live, dry_run=a.dry_run); return
    if a.cmd == 'pause':
        pause_run(a.reason); return
    if a.cmd == 'resume':
        resume_run(a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'retry':
        retry_actor_run(a.actor, a.loop, a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'restart-loop':
        restart_loop_run(a.loop, a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'boss':
        cfg = load_cfg(); pr = Path(cfg.get('lastProjectRoot') or '/root').expanduser().resolve(); open_boss_live(cfg, pr, mode='code', attach=not a.no_attach); return
    if a.cmd == 'concept':
        cfg = load_cfg(); pr = Path(a.project_root or cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve() if cfg else Path('/root'); concept_chat(pr); return
    if a.cmd == 'attach':
        boss_attach(); return
    if a.cmd == 'stop':
        stop(); return
    if a.cmd == 'status':
        status(); return
    if a.cmd == 'version':
        try:
            import subprocess as _sp
            sha = _sp.check_output(['git','rev-parse','--short','HEAD'], cwd=str(Path(__file__).resolve().parents[1]), text=True).strip()
        except Exception:
            sha = 'unknown'
        print(f'coder version: {APP_VERSION} ({sha})')
        return
    if a.cmd == 'completion':
        print(bash_completion_script(), end='')
        return
    if a.cmd == 'doctor':
        raise SystemExit(doctor(a.fix, a.repair, a.dry_run))
    if a.cmd == 'dashboard':
        dashboard(a.tail); return
    if a.cmd == 'agent-status':
        agent_status(a.agent, a.tail); return
    if a.cmd == 'benchmark':
        raise SystemExit(benchmark_main(a))
    if a.cmd == 'tui':
        from .tui import run_tui
        run_tui(a.tail, a.refresh); return
    if a.cmd == 'logs':
        logs(a.n); return
    if a.cmd == 'admin':
        # Delegate to control
        a.cmd = 'control'
        if not hasattr(a, 'setup'): a.setup = False
        if not hasattr(a, 'status'): a.status = False
        if not hasattr(a, 'dashboard'): a.dashboard = True
        if not hasattr(a, 'providers'): a.providers = False
        if not hasattr(a, 'subscriptions'): a.subscriptions = False
        if not hasattr(a, 'agents'): a.agents = False
        if not hasattr(a, 'quota'): a.quota = False
        if not hasattr(a, 'sync_quota'): a.sync_quota = False
        if not hasattr(a, 'audit'): a.audit = False
        if not hasattr(a, 'credentials'): a.credentials = False
        if not hasattr(a, 'set_credential'): a.set_credential = None
        if not hasattr(a, 'test_credential'): a.test_credential = None
        if not hasattr(a, 'set_polling'): a.set_polling = None
    if a.cmd == 'control':
        from .control_center import (
            check_and_run_setup,
            get_setup_status,
            run_setup_wizard,
        )
        from .control_center.tui import ControlCenterTUI
        from .control_center.registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry
        from .control_center.quota import get_quota_monitor
        from .control_center.policy import AuditLogger

        # Run setup if requested
        if a.setup:
            print("Running Control Center setup...")
            result = run_setup_wizard(interactive=False)
            if result["success"]:
                print("Control Center initialized successfully!")
                print(f"  Provider: {result['provider'].get('display_name')}")
                print(f"  Subscription: {result['subscription'].get('name')}")
                print(f"  Agent: {result['agent'].get('name')}")
            else:
                print(f"Setup failed: {result.get('errors', [])}")
            return

        # Show status
        if a.status:
            status = get_setup_status()
            print(f"Control Center Status:")
            print(f"  Initialized: {status.get('initialized')}")
            if status.get('initialized'):
                print(f"  Providers: {status.get('providers')}")
                print(f"  Subscriptions: {status.get('subscriptions')}")
                print(f"  Agents: {status.get('agents')}")
            return

        # Check if control center is initialized
        if not get_setup_status().get('initialized'):
            print("Control Center not initialized. Running setup...")
            check_and_run_setup()

        # Run TUI or show requested info
        _extra_flags = [
            getattr(a, 'sync_quota', False),
            bool(getattr(a, 'credentials', False)),
            bool(getattr(a, 'set_credential', None)),
            bool(getattr(a, 'test_credential', None)),
            bool(getattr(a, 'set_polling', None)),
        ]
        if a.dashboard or (not any([a.providers, a.subscriptions, a.agents, a.quota, a.audit] + _extra_flags)):
            from .control_center.tui import run_control_center_tui
            run_control_center_tui()
        else:
            tui = ControlCenterTUI()
            provider_registry = ProviderRegistry()
            subscription_registry = SubscriptionRegistry()
            agent_registry = AgentRegistry()
            quota_monitor = get_quota_monitor()
            audit_logger = AuditLogger()

            if a.providers:
                tui.print_providers(provider_registry.list_all())
            if a.subscriptions:
                tui.print_subscriptions(subscription_registry.list_all())
            if a.agents:
                tui.print_agents(agent_registry.list_all())
            if a.quota:
                tui.print_quota_status(quota_monitor.get_all_quotas())
            if getattr(a, 'sync_quota', False):
                print("Synchronisiere Quota via Provider-Adapter...")
                results = quota_monitor.sync_all()
                if results:
                    print(f"  {len(results)} Subscriptions synchronisiert.")
                    tui.print_quota_status(results)
                else:
                    print("  Keine Quota-Daten verfügbar (fehlende Credentials?).")
            if a.audit:
                tui.print_audit_log(audit_logger.list_events())
            if getattr(a, 'credentials', False):
                from .control_center.credentials import get_credential_store
                store = get_credential_store()
                creds = store.list_all()
                if not creds:
                    print("Keine Credentials gespeichert.")
                else:
                    print(f"{'Name':<25} {'Provider':<15} {'Status':<12} {'Wert'}")
                    print("-" * 70)
                    for c in creds:
                        print(f"{c.name:<25} {c.provider_id:<15} {c.status.value:<12} {c.masked_value()}")
            if getattr(a, 'set_credential', None):
                import getpass
                from .control_center.credentials import get_credential_store, CredentialType
                provider_id = a.set_credential
                print(f"Credential für Provider '{provider_id}' setzen.")
                try:
                    key = getpass.getpass("API-Key / Token: ")
                except Exception:
                    key = input("API-Key / Token: ")
                if key.strip():
                    store = get_credential_store()
                    existing = store.get_by_provider(provider_id)
                    if existing:
                        store.update_secret(existing[0].id, secret_value=key)
                        print(f"  Credential für '{provider_id}' aktualisiert.")
                    else:
                        subs = subscription_registry.list_by_provider(provider_id)
                        sub_id = subs[0].id if subs else ""
                        store.create_secret(
                            name=f"{provider_id}-key",
                            secret_value=key,
                            credential_type=CredentialType.API_KEY,
                            provider_id=provider_id,
                            subscription_id=sub_id,
                        )
                        print(f"  Credential für '{provider_id}' gespeichert.")
                else:
                    print("  Kein Wert eingegeben – abgebrochen.")
            if getattr(a, 'test_credential', None):
                from .control_center.credentials import get_credential_store, CredentialStatus
                provider_id = a.test_credential
                store = get_credential_store()
                creds_for_provider = store.get_by_provider(provider_id)
                if not creds_for_provider:
                    print(f"  Kein Credential für '{provider_id}' gefunden.")
                else:
                    cred = creds_for_provider[0]
                    status = store.validate_secret(cred.id)
                    icon = "✓" if status == CredentialStatus.VALID else "✗"
                    print(f"  {icon} Credential '{cred.name}': {status.value}")
            if getattr(a, 'set_polling', None):
                raw = a.set_polling
                if ':' not in raw:
                    print("  Fehler: Format muss PROVIDER:SEKUNDEN sein, z.B. anthropic:60")
                else:
                    provider_id, sek_str = raw.split(':', 1)
                    try:
                        sek = int(sek_str)
                        if sek < 0:
                            raise ValueError("negativ")
                    except ValueError:
                        print(f"  Fehler: '{sek_str}' ist keine gültige Sekundenanzahl.")
                    else:
                        ok = quota_monitor.set_provider_polling_interval(provider_id, sek)
                        if ok:
                            label = f"{sek}s" if sek > 0 else "Standard (zurückgesetzt)"
                            print(f"  ✓ Polling-Intervall für '{provider_id}' gesetzt auf {label}.")
                        else:
                            print(f"  ✗ Provider '{provider_id}' nicht gefunden.")
        return
    p.print_help()


if __name__ == '__main__':
    main()
