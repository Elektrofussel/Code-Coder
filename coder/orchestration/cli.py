from __future__ import annotations

import argparse

COMMAND_OPTIONS: dict[str, list[str]] = {
    'setup': ['--wizard', '--no-strict', '-h', '--help'],
    'init': ['--wizard', '--no-agents', '--no-live', '-h', '--help'],
    'run': ['--project', '--max-loops', '--no-agents', '--no-live', '--warmup', '--warmup-refresh', '--parallel', '--max-parallel', '--workers', '--worker-timeout', '--dry-run', '-h', '--help'],
    'code': ['--project', '--max-loops', '--no-agents', '--no-live', '--warmup', '--warmup-refresh', '--parallel', '--max-parallel', '--workers', '--worker-timeout', '--dry-run', '-h', '--help'],
    'recover': ['--max-loops', '--no-agents', '--no-live', '--dry-run', '-h', '--help'],
    'pause': ['--reason', '-h', '--help'],
    'resume': ['--max-loops', '--no-agents', '--no-live', '-h', '--help'],
    'retry': ['boss', 'coder', 'verifier', '--loop', '--max-loops', '--no-agents', '--no-live', '-h', '--help'],
    'restart-loop': ['--loop', '--max-loops', '--no-agents', '--no-live', '-h', '--help'],
    'uninstall': ['--wizard', '-h', '--help'],
    'update': ['--wizard', '-h', '--help'],
    'config': ['--wizard', '--no-strict', '--export', '--import', '--with-secrets', '-h', '--help'],
    'agents': ['--wizard', '--list', '--set-role', '--set-model', '--json', '-h', '--help'],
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
    'control': ['--setup', '--status', '--dashboard', '--providers', '--subscriptions', '--agents', '--quota', '--sync-quota', '--audit', '--credentials', '--set-credential', '--test-credential', '--set-polling', '-h', '--help'],
    'admin': ['--setup', '--status', '--dashboard', '--providers', '--subscriptions', '--agents', '--quota', '--sync-quota', '--audit', '--credentials', '--set-credential', '--test-credential', '--set-polling', '-h', '--help'],
    'boss-chat': ['--project-root', '-h', '--help'],
    'webui': ['--port', '--host', '--no-browser', '--project', '--stop', '--status', '-h', '--help'],
}

WITH_SECRETS_HELP = (
    'Exportiert oder importiert zusaetzlich ~/.coder/secrets.env sowie '
    'Control-Center-Secrets inkl. ~/.coder/control_center/master.key.'
)
CONTROL_CENTER_DESCRIPTION = 'Oeffnet das AI Control Center fuer zentrale AI-Ressourcenverwaltung.'
CONTROL_CENTER_ACTION_HELP = 'Aktion: dashboard, providers, subscriptions, agents, quota, audit, setup, status.'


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


def _add_control_center_parser(
    sub: argparse._SubParsersAction[argparse.ArgumentParser],
    name: str,
    help_text: str,
) -> argparse.ArgumentParser:
    parser = sub.add_parser(
        name,
        help=help_text,
        description=CONTROL_CENTER_DESCRIPTION,
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument('--dashboard', action='store_true', help='Zeige das Control Center Dashboard.')
    parser.add_argument('--providers', action='store_true', help='Liste alle Provider.')
    parser.add_argument('--subscriptions', action='store_true', help='Liste alle Subscriptions.')
    parser.add_argument('--agents', action='store_true', help='Liste alle Agents.')
    parser.add_argument('--quota', action='store_true', help='Zeige Quota-Status.')
    parser.add_argument('--sync-quota', action='store_true', help='Quota via Provider-Adapter synchronisieren.')
    parser.add_argument('--audit', action='store_true', help='Zeige Audit-Log.')
    parser.add_argument('--setup', action='store_true', help='Fuehre das Control Center Setup aus.')
    parser.add_argument('--status', action='store_true', help='Zeige Setup-Status.')
    parser.add_argument('--credentials', action='store_true', help='Liste alle Credentials.')
    parser.add_argument('--set-credential', metavar='PROVIDER', help='Credential fuer einen Provider setzen.')
    parser.add_argument('--test-credential', metavar='PROVIDER', help='Credential fuer einen Provider testen.')
    parser.add_argument('--set-polling', metavar='PROVIDER:SEK', help='Polling-Intervall pro Provider setzen, z.B. anthropic:60.')
    parser.add_argument('action', nargs='?', help=CONTROL_CENTER_ACTION_HELP)
    return parser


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

    def add_run_like_arguments(target: argparse.ArgumentParser) -> None:
        target.add_argument('project_file', nargs='?', metavar='Projekt.md', help='Optionaler Pfad zur Projektdatei.')
        target.add_argument('--project', default='Projekt.md', help='Fallback-Pfad zur Projektdatei, wenn kein Positional uebergeben wird.')
        target.add_argument('--max-loops', type=int, default=3, help='Maximale Anzahl von Boss/Coder/Verifier-Loops.')
        target.add_argument('--no-agents', action='store_true', help='Fuehre keinen echten Agent-Lauf aus.')
        target.add_argument('--no-live', action='store_true', help='Oeffne keine tmux-Live-Session fuer den Boss.')
        target.add_argument('--warmup', action='store_true', help='Fuehre vor dem Coding-Lauf einen Agent-Warm-up-Handshake aus.')
        target.add_argument('--warmup-refresh', action='store_true', help='Erzwinge einen frischen Warm-up-Handshake und aktualisiere den Cache.')
        target.add_argument('--parallel', action='store_true', help='Aktiviere den Parallelmodus fuer mehrere Coder-Worker.')
        target.add_argument('--max-parallel', type=int, default=0, help='Maximale Anzahl paralleler Coder-Worker fuer diesen Lauf.')
        target.add_argument('--workers', default='', help='Worker-Spezifikation, z.B. 3xcodex,2xzai oder codex,codex,zai.')
        target.add_argument('--worker-timeout', type=int, default=0, help='Timeout in Sekunden pro Worker-Thread (0 = Config-Default).')
        target.add_argument('--dry-run', action='store_true', help='Dry-Run: pruefe auf Konflikte ohne Aenderungen zu uebernehmen.')

    def add_run_like_parser(name: str, help_text: str, description: str) -> argparse.ArgumentParser:
        parser_obj = sub.add_parser(
            name,
            help=help_text,
            description=description,
            formatter_class=argparse.RawTextHelpFormatter,
        )
        add_run_like_arguments(parser_obj)
        return parser_obj

    add_run_like_parser(
        'run',
        'Fuehrt den Boss->Coder->Verifier-Orchestrierungsloop aus.',
        'Startet den eigentlichen Arbeitslauf ueber das zuletzt initialisierte Projekt oder eine explizite Projektdatei.',
    )

    add_run_like_parser(
        'code',
        'Alias fuer `coder run`.',
        'Fuehrt denselben Arbeitslauf wie `coder run` aus.',
    )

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
    s_config.add_argument('--with-secrets', action='store_true', help=WITH_SECRETS_HELP)

    s_agents = sub.add_parser(
        'agents',
        help='Verwaltet Agenten, Rollen und Modelle ohne Re-Authentifizierung.',
        description='Zeigt eingerichtete Agents mit ihren Rollen und Modellen an und erlaubt Änderungen.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_agents.add_argument('--wizard', action='store_true', help='Interaktive Agent-/Rollen-/Modell-Verwaltung (kein Auth).')
    s_agents.add_argument('--list', action='store_true', help='Liste alle Agents mit Rollen und Modellen.')
    s_agents.add_argument('--set-role', action='append', dest='set_roles', metavar='ROLE=AGENT',
        help='Setze Rolle auf Agent, z.B. --set-role coder=zai.')
    s_agents.add_argument('--set-model', action='append', dest='set_models', metavar='AGENT=MODEL',
        help='Setze Modell für einen Agent, z.B. --set-model minimax=MiniMax-M2.5.')
    s_agents.add_argument('--json', action='store_true', help='Ausgabe als JSON.')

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

    s_boss_chat = sub.add_parser(
        'boss-chat',
        help='Interaktiver Live-Chat mit dem Boss-Agent als Copilot.',
        description='Interaktiver Chat mit dem Boss-Agent. Der Boss bleibt waehrend der Ausfuehrung verfuegbar. Direktiven: /run N, /parallel N W, /stop, /ask TEXT',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_boss_chat.add_argument('--project-root', default=None, help='Optionaler Pfad zum Projekt-Workspace.')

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

    _add_control_center_parser(
        sub,
        'control',
        'AI Control Center - Verwaltung von Providern, Subscriptions und Agents.',
    )
    _add_control_center_parser(
        sub,
        'admin',
        'AI Control Center Admin - Alias fuer control.',
    )

    s_webui = sub.add_parser(
        'webui',
        help='Starte die WebUI fuer Code-Coder.',
        description='Startet den Webserver fuer die Code-Coder Web-Oberflaeche.',
        formatter_class=argparse.RawTextHelpFormatter,
    )
    s_webui.add_argument('--port', type=int, default=8080, help='Port fuer den Webserver (default: 8080).')
    s_webui.add_argument('--host', default='0.0.0.0', help='Host fuer den Webserver (default: 0.0.0.0).')
    s_webui.add_argument('--no-browser', action='store_true', help='Browser nicht automatisch oeffnen.')
    s_webui.add_argument('--project', help='Pfad zum Projekt mit dem gestartet werden soll.')
    s_webui.add_argument('--stop', action='store_true', help='Laufende WebUI stoppen.')
    s_webui.add_argument('--status', action='store_true', help='Status der WebUI anzeigen.')

    return parser
