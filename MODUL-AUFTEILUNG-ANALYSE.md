# Modul-Aufteilung fuer grosse Dateien

Datum: 2026-03-22

## Ziel

Diese Notiz beschreibt, wie die grossen Module im Repository in mehrere Dateien aufgeteilt werden koennten, ohne dabei bestehende Funktionen, CLI-Einstiegspunkte oder Tests unnoetig zu brechen.

Wichtig:
- Diese Analyse beschreibt nur eine sichere Zielstruktur.
- Es wurden dabei bewusst keine Code-Aenderungen vorgeschlagen, die Verhalten veraendern.
- Bestehende Einstiegspunkte wie `python -m coder.orchestrator`, `coder`, `coder admin`, `coder tui` und `coder setup` sollten waehrend einer spaeteren Migration stabil bleiben.

## Ausgangslage

Die groessten Dateien sind aktuell:

- `coder/orchestrator.py` mit ca. 6826 Zeilen
- `coder/tui.py` mit ca. 2810 Zeilen
- `coder/wizard.py` mit ca. 1685 Zeilen
- `tests/test_orchestrator.py` mit ca. 2124 Zeilen
- `tests/test_control_center.py` mit ca. 1687 Zeilen

Das Hauptproblem ist nicht nur die Dateigroesse, sondern die Vermischung vieler Verantwortlichkeiten in einzelnen Modulen.

## Grundprinzip fuer eine sichere Aufteilung

Die wichtigste Architekturentscheidung ist:

- `coder/orchestrator.py` sollte vorerst als oeffentliche Fassade bestehen bleiben
- neue interne Module sollten in ein eigenes Paket wie `coder/orchestration/` wandern
- gleiches gilt fuer `coder/tui.py` und `coder/wizard.py`

Warum:

- Viele Tests und andere Module importieren heute direkt aus `coder.orchestrator`
- ein Wechsel von `coder/orchestrator.py` auf ein Paket `coder/orchestrator/` kann Import-Konflikte oder harte Kompatibilitaetsprobleme erzeugen
- mit einer Fassade bleibt das alte Importziel stabil, waehrend die interne Struktur verbessert wird

## Vorschlag fuer `coder/orchestrator.py`

### Aktuelles Problem

`orchestrator.py` enthaelt zu viele verschiedene Bereiche gleichzeitig:

- CLI und Argument-Parsing
- Agent- und Rollenaufloesung
- Prompt-Bau fuer Boss, Coder und Verifier
- Warmup-Profile
- Runtime-State-Dateien
- Watchdog und Prozess-Cleanup
- Recovery und Resume-Logik
- Parallel-Coder-Steuerung
- Provider-Probing und Doctor
- eigentliche High-Level-Kommandos wie `run`, `status`, `recover`, `init_project`

Das fuehrt dazu, dass fast jede Aenderung dieselbe Datei, dieselben Imports und einen sehr grossen Testbereich beruehrt.

### Empfohlene Zielstruktur

`coder/orchestration/cli.py`
- `COMMAND_OPTIONS`
- Completion-nahe Hilfen
- Parser-Bau
- CLI-Dispatch-Helfer

`coder/orchestration/agents.py`
- `agent_from_name`
- `agent_from_cfg`
- Rollenvalidierung
- Support-Profil
- Fallback-Agent-Auswahl

`coder/orchestration/context.py`
- Protocol-Dateien
- Requirements-Auswertung
- Focus-Path-Logik
- Workspace-Snapshot
- Datei-Kontext und Preview-Helfer

`coder/orchestration/warmup.py`
- Warmup-Record-Handling
- Handshake-Normalisierung
- Warmup-Prompts
- Warmup-Profil-Laden und Schreiben

`coder/orchestration/runtime_state.py`
- `current_run`
- `loop_state`
- `resume_points`
- `pause_request`
- Archivierung und Runtime-Dateien

`coder/orchestration/watchdog.py`
- Watchdog-Datei lesen/schreiben
- Status-Markierungen
- Snapshot-Berechnung
- Prozess-Cleanup
- Runtime-Reconcile

`coder/orchestration/recovery.py`
- Recovery-History
- Recovery-Policies
- Resume/Retry/Restart
- Inline-Auto-Recovery
- Recovery-Empfehlungen

`coder/orchestration/prompts.py`
- Boss-Prompts
- Coder-Prompts
- Verifier-Prompts
- Stage-Payload-Normalisierung
- kleine Text- und Format-Helfer

`coder/orchestration/execution.py`
- Boss-Stage-Ausfuehrung
- Coder mit Fallback
- Verifier-Retry
- Provider-Probe
- Timeout-Logik

`coder/orchestration/parallel_flow.py`
- orchestrator-spezifische Parallel-Steuerung
- Parallel-Coder-Loop
- Verifier-Queue-Flows

`coder/orchestration/commands.py`
- `run`
- `init_project`
- `recover_run`
- `status`
- `doctor`
- `dashboard`
- `logs`
- `agent_status`

### Was in `coder/orchestrator.py` bleiben sollte

Die Datei sollte danach nur noch:

- stabile Re-Exports bereitstellen
- `main()` als CLI-Einstiegspunkt enthalten
- bei Bedarf sehr duennen Top-Level-Dispatch enthalten

Damit bleiben bestehende Imports und das CLI kompatibel.

## Vorschlag fuer `coder/tui.py`

### Aktuelles Problem

`tui.py` mischt:

- UI-Config
- Git-Helfer
- Artifact-Humanizer
- Snapshot-Aufbereitung
- Rich-Panel-Erzeugung
- Interaktive Aktionen
- Event-Loop und Keyboard-Verarbeitung

### Empfohlene Zielstruktur

`coder/terminal_ui/state.py`
- UI-Config
- Runtime- und Snapshot-Lader
- kleine Status-Helfer

`coder/terminal_ui/git_view.py`
- Git-Status
- Branch
- History
- Diff-Aufbereitung

`coder/terminal_ui/artifacts.py`
- Protocol-Parsing
- JSON-Artefakte
- Humanizer fuer Coder/Verifier/Protocol

`coder/terminal_ui/panels.py`
- Rich-Panel-Bau
- Tabellen
- Footer
- Help

`coder/terminal_ui/actions.py`
- Subprocess-Aufrufe
- Pause/Resume
- interaktive Shell-Aktionen

`coder/terminal_ui/app.py`
- Eingabe-Loop
- Fokus-Wechsel
- Navigation
- `run_tui`

### Fassade

`coder/tui.py` sollte zunaechst nur:

- `run_tui`
- eventuell einige kompatible Re-Exports

bereitstellen.

## Vorschlag fuer `coder/wizard.py`

### Aktuelles Problem

`wizard.py` kombiniert:

- Terminal-Prompts
- Whiptail-Interaktion
- Installer-Aufrufe
- Provider-Konfiguration
- Rollenwahl
- Secrets-Handling
- Workspace-Pfade
- Init-/Update-/Uninstall-Flows

### Empfohlene Zielstruktur

`coder/setupflow/prompts.py`
- `ask`
- `ask_yes_no`
- `choose`
- Arrow-Key-Auswahl
- Secret-Input

`coder/setupflow/installer.py`
- CLI-Erkennung
- Installer-Skript-Aufruf
- Agent-Install/Update
- Probe-Helfer

`coder/setupflow/providers.py`
- Claude/Codex-Setup
- MiniMax/z.ai/OpenAI-Konfiguration
- Secret-Persistenz
- Provider-spezifische Probes

`coder/setupflow/roles.py`
- Rollenwahl
- Fallback-Wahl
- Support-Profil
- Parallel-Worker-Auswahl

`coder/setupflow/workspace.py`
- Completion-Installation
- Pfad-Validierung
- Workspace-Auswahl
- geschuetzte Pfade

`coder/setupflow/flows.py`
- `run_init_wizard`
- Update-Flow
- Uninstall-Flow

## Tests ebenfalls aufteilen

Eine reine Produktions-Code-Aufteilung reicht nicht. Sonst bleibt der Wartungsdruck in den Tests bestehen.

Empfohlene Test-Aufteilung:

`tests/test_orchestrator_cli.py`
- Parser
- Completion
- CLI-Optionen

`tests/test_orchestrator_runtime.py`
- Runtime-State
- Supervisor
- Pause/Resume
- Recovery-History

`tests/test_orchestrator_prompts.py`
- Boss-/Coder-/Verifier-Prompts
- JSON-/Payload-Normalisierung

`tests/test_orchestrator_execution.py`
- Boss/Coder/Verifier-Ausfuehrung
- Retry/Fallback
- Timeout-Logik

`tests/test_orchestrator_parallel.py`
- Parallel-Coder-Loop
- Verifier-Queue
- Parallel-Runtime-Settings

Fuer das Control Center analog:

- `tests/test_control_center_credentials.py`
- `tests/test_control_center_registry.py`
- `tests/test_control_center_routing.py`
- `tests/test_control_center_setup.py`
- `tests/test_control_center_bridge.py`
- `tests/test_control_center_providers.py`

## Sichere Migrationsreihenfolge

Die Reihenfolge ist entscheidend. Eine schlechte Reihenfolge macht die Aufteilung unnnoetig riskant.

### Phase 1: reine Hilfsfunktionen

Zuerst nur Funktionen verschieben, die:

- wenig Seiteneffekte haben
- keine CLI-Entry-Points sind
- leicht testbar sind

Beispiele:

- Text-Trimmer
- Protocol-/Path-Helfer
- Focus-Context-Helfer
- kleine Formatierungsfunktionen

### Phase 2: Runtime-State und Watchdog

Danach:

- Laufzeitdateien
- Watchdog
- Reconcile
- Resume/Recovery-Dateien

Das bringt bereits grossen Wartungsgewinn, ohne sofort die eigentliche Run-Engine umzubauen.

### Phase 3: Prompt-Bau

Dann:

- Boss-/Coder-/Verifier-Promptbuilder
- Stage-Payload-Helfer

Diese Funktionen sind logisch gut abgrenzbar und stark unit-testbar.

### Phase 4: Execution-Flows

Erst danach:

- `run_boss_stage_with_policy`
- `run_coder_with_fallback`
- `run_verifier_with_retry`
- Parallel-Flow-Funktionen

### Phase 5: CLI und oeffentliche Fassade

Ganz zum Schluss:

- Parser
- `main()`
- Re-Exports
- finale Entlastung der Altdateien

## Regeln, um nichts kaputtzumachen

1. Keine Verhaltensaenderung waehrend des Zuschnitts.
2. Immer erst verschieben, dann Tests gruen halten, erst danach intern weiter entkoppeln.
3. `coder.orchestrator`, `coder.tui` und `coder.wizard` als stabile Fassaden behalten.
4. Oeffentliche Funktionsnamen zunaechst weiter re-exportieren.
5. Keine Gross-Refactors zusammen mit Feature-Arbeit mischen.
6. Modulzielgroesse grob zwischen 300 und 900 Zeilen halten.
7. Lieber 8 sinnvolle Module als 25 Mini-Dateien.

## Groesster Hebel

Die groesste Wirkung haette:

1. `coder/orchestrator.py` aufteilen
2. danach `coder/tui.py`
3. danach `coder/wizard.py`
4. anschliessend die grossen Tests spiegelbildlich aufteilen

## Kurzfazit

Ja, eine Modul-Aufteilung ist fuer dieses Repository sinnvoll.

Der beste Weg ist nicht, die grossen Dateien abrupt zu zerschneiden, sondern:

- oeffentliche Altmodule als Fassaden beizubehalten
- interne Pakete daneben aufzubauen
- zuerst reine Hilfs- und State-Bereiche auszulagern
- Ausfuehrungslogik und CLI erst spaeter zu verschieben

So verbessert sich Wartbarkeit, Lesbarkeit, Debugbarkeit und Skalierbarkeit, ohne dass bestehende CLI-Aufrufe, Tests oder Imports unnnoetig brechen.
