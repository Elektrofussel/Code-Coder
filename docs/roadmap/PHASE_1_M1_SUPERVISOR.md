# Phase 1 / Milestone 1.1

## Thema

Echte Supervisor-/Recovery-Logik für alle Agent-Läufe.

## Ziel

Der aktuelle Watchdog soll von einem passiven Statusspeicher zu einer aktiven Laufaufsicht werden.
Ein Run muss klar erkennen und behandeln können:

- laufende Agents
- langsame Agents
- hängende Agents
- fehlerhafte Agents
- wiederaufnehmbare Agents
- endgültig blockierte Agents

## Problem des aktuellen Stands

Der aktuelle Stand kann bereits:

- Agent-Phasen protokollieren
- Laufzeiten und Watchdog-Status anzeigen
- einzelne Recovery-Ereignisse markieren
- stale Zustände erkennen

Aber er kann noch nicht ausreichend:

- harte Recovery-Entscheidungen pro Rolle standardisieren
- zwischen `recoverable` und `fatal` sauber unterscheiden
- pro Rolle systemische Retry-Policies erzwingen
- einen Run kontrolliert pausieren, wiederaufnehmen oder partiell neu starten
- einen klaren Supervisor-Zustand als führende Quelle für TUI und CLI bereitstellen

## Technische Zielarchitektur

### 1. Supervisor als eigener Zustandsführer

Neue Leitidee:

- `agent_watchdog.json` bleibt nicht nur Logdatei
- es wird ein echter `supervisor_state.json`
- dieser State ist die führende Quelle für:
  - aktueller Run-Zustand
  - Rollenstatus
  - Recovery-Entscheidungen
  - Resume-Fähigkeit

Empfohlene Dateien:

- `.coder/supervisor_state.json`
- `.coder/recovery_history.json`
- `.coder/resume_points.json`

### 2. Klare Zustandsmaschine pro Actor

Jeder Actor (`boss`, `coder`, `verifier`, optional `fallback`) bekommt einen definierten Zustand:

- `idle`
- `starting`
- `running`
- `slow`
- `recovering`
- `retrying`
- `degraded`
- `stuck`
- `failed`
- `blocked`
- `finished`

### 3. Klare Zustandsmaschine pro Run

Der Gesamt-Run bekommt einen eigenen Zustand:

- `idle`
- `warmup`
- `running`
- `recovering`
- `degraded`
- `paused`
- `resumeable`
- `blocked`
- `finished`
- `stopped`

### 4. Recovery-Strategie je Rolle

#### Boss

- Retry bei parsebarem Technikfehler oder Timeout
- Blockieren bei wiederholt unbrauchbarem Dispatch/Review
- Resume möglich vor Dispatch oder vor Review

#### Coder

- Retry bei Timeout oder unbrauchbarem Output
- Fallback auf alternativen Coder wenn vorhanden
- `partial_success` wenn Änderungen real im Workspace ankamen
- Blockieren nur wenn weder Retry noch Fallback sinnvoll ist

#### Verifier

- Retry mit kompakterem Kontext
- `degraded` wenn nur eingeschränkter Review möglich
- `blocked` wenn kein verlässlicher Review erzeugt werden kann
- Boss darf `done` nicht setzen, wenn Verifier `blocked` oder `needs_fix` signalisiert

## Konkrete technische Arbeitspakete

### Task 1: Supervisor-State-Dateien einführen

#### Dateien

- [coder/orchestrator.py](/root/Code-Coder/coder/orchestrator.py)

#### Umsetzung

- neue Hilfsfunktionen:
  - `supervisor_state_path(project_root)`
  - `load_supervisor_state(project_root)`
  - `save_supervisor_state(project_root, data)`
  - `supervisor_mark_run(...)`
  - `supervisor_mark_actor(...)`
- vorhandene Watchdog-Infos in das neue Schema überführen

#### Done

- Supervisor-State existiert pro Projekt
- State ist JSON-stabil und rückwärtskompatibel lesbar

### Task 2: Actor- und Run-Zustandsmodell implementieren

#### Dateien

- [coder/orchestrator.py](/root/Code-Coder/coder/orchestrator.py)
- [coder/tui.py](/root/Code-Coder/coder/tui.py)

#### Umsetzung

- neue Normalisierungslogik für Run- und Actor-States
- TUI und `coder status` lesen nicht mehr nur `state.json`, sondern den Supervisor-State
- klare Mapping-Regeln:
  - wann `slow`
  - wann `stuck`
  - wann `degraded`
  - wann `resumeable`

#### Done

- TUI zeigt echte Supervisor-Zustände
- Status-Kommandos geben keine widersprüchlichen States mehr aus

### Task 3: Recovery-Policies pro Rolle kodifizieren

#### Dateien

- [coder/orchestrator.py](/root/Code-Coder/coder/orchestrator.py)

#### Umsetzung

- neue Policy-Helfer:
  - `boss_recovery_policy(...)`
  - `coder_recovery_policy(...)`
  - `verifier_recovery_policy(...)`
- Rückgabe jeweils als strukturierte Entscheidung:
  - `retry`
  - `retry_compact`
  - `fallback`
  - `resume_later`
  - `block`
  - `accept_partial`

#### Done

- Recovery-Entscheidungen sind zentral und testbar
- Sonderfälle liegen nicht mehr verstreut im Hauptloop

### Task 4: Resume-Punkte definieren

#### Dateien

- [coder/orchestrator.py](/root/Code-Coder/coder/orchestrator.py)
- optional neue CLI-Einstiege später

#### Umsetzung

- pro Loop speichern:
  - `dispatch_complete`
  - `coder_complete`
  - `verifier_complete`
  - `review_complete`
- Resume-Punkte in `.coder/resume_points.json`
- zuerst intern für Recovery nutzen, CLI-Resume erst im nächsten Milestone

#### Done

- Der Orchestrator weiß nach Abbruch, bis wohin ein Loop konsistent war
- Recovery kann auf den letzten sicheren Punkt zurücksetzen

### Task 5: Recovery-History und Diagnose ausbauen

#### Dateien

- [coder/orchestrator.py](/root/Code-Coder/coder/orchestrator.py)
- [coder/tui.py](/root/Code-Coder/coder/tui.py)

#### Umsetzung

- Recovery-Ereignisse separat speichern
- TUI-Panel für:
  - letzter Recovery-Fall
  - Retry-Zähler
  - Degraded-Zustände
- `doctor` soll Supervisor-Probleme gezielt benennen

#### Done

- Recovery ist für Nutzer nachvollziehbar
- `doctor` und TUI können konkrete Supervisor-Probleme erklären

## Testplan

### Unit-Tests

- Actor-State-Übergänge
- Run-State-Übergänge
- Policy-Entscheidungen je Rolle
- stale -> stuck
- retry -> recovered
- failed -> blocked

### Integrations-Tests

- Boss-Timeout mit Retry
- Coder-Timeout mit Partial Success
- Verifier-Timeout mit Compact Retry
- Fallback-Coder wird korrekt aktiviert
- stale Run wird als `resumeable` oder `blocked` markiert

### Live-E2E-Tests auf LXC

- `claude + codex + minimax`
- `claude + zai + minimax`
- Abbruch während:
  - Boss-Dispatch
  - Coder-Lauf
  - Verifier-Lauf
- danach Status- und Recovery-Prüfung

## Risiken

### Risiko 1

Zu viel neue Zustandslogik macht den Code unübersichtlich.

#### Gegenmaßnahme

- Zustandslogik in klar benannte Helfer verschieben
- keine zusätzliche ungeordnete Inline-Logik im Hauptloop

### Risiko 2

Resume wird zu früh als „voll gelöst“ betrachtet.

#### Gegenmaßnahme

- in Milestone 1.1 nur sichere Resume-Punkte vorbereiten
- echtes Nutzer-Resume erst nach sauberer interner Recovery-Basis

### Risiko 3

TUI und CLI zeigen unterschiedliche Wahrheiten.

#### Gegenmaßnahme

- Supervisor-State als einzige führende Quelle verwenden

## Definition of Done für Milestone 1.1

Milestone 1.1 ist abgeschlossen, wenn:

1. ein zentraler Supervisor-State existiert
2. Actor- und Run-Zustände klar modelliert sind
3. Recovery-Policies zentral und testbar implementiert sind
4. TUI, `status` und `doctor` dieselben Supervisor-Daten lesen
5. Boss-, Coder- und Verifier-Hänger reproduzierbar klassifiziert werden
6. mindestens die beiden realen Pfade `claude+codex+minimax` und `claude+zai+minimax` gegen die neue Recovery-Logik getestet sind

## Nächster direkter Implementierungsschritt

Direkt als erstes umsetzen:

1. `supervisor_state.json` einführen
2. Actor-/Run-State-Schema festlegen
3. vorhandenen Watchdog in dieses Schema mappen
4. TUI und `coder status` auf Supervisor-State umstellen
