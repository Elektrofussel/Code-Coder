# Wiki / Doku-Start

Diese Dokumentation ist die zentrale Einstiegsstelle fuer Code-Coder.
Die [README](../README.md) bleibt die Startseite des Repos, waehrend dieses Wiki die Themen in gezielte Handbuecher aufteilt.

## Schnellstart nach Ziel

Wenn du neu bist:
- [Erste Schritte](manuals/GETTING_STARTED.md)
- [Wizard-Kommandos](manuals/WIZARDS.md)
- [Concept-Chat](manuals/CONCEPT.md) – Interaktive Projektplanung
- [CLI-Referenz](reference/CLI.md)

Wenn du den Alltag und Betrieb verstehen willst:
- [Betrieb und Alltag](manuals/OPERATIONS.md)
- [TUI-Handbuch](manuals/TUI.md)
- [Troubleshooting](manuals/TROUBLESHOOTING.md)

Wenn du gezielt Kommandos nachschlagen willst:
- [CLI-Referenz](reference/CLI.md)
- [Support-Matrix](reference/SUPPORT_MATRIX.md)
- [Migrationen](reference/MIGRATIONS.md)
- [Release / E2E-Matrix](reference/RELEASE.md)

## Dokumentationskarte

### Einstieg

- [Komplettanleitung: Frischer Debian-Server](manuals/COMPLETE_SETUP.md)
  Schritt-fuer-Schritt von einem leeren Server bis zum fertigen Code-Coder-System.
- [Erste Schritte](manuals/GETTING_STARTED.md)
  Fuehrt von Installation und Setup bis zum ersten `coder code`-Lauf.

### Bedienung

- [TUI-Handbuch](manuals/TUI.md)
  Erklaert die Seiten, Panels, Tasten und den typischen TUI-Workflow.
- [Wizard-Kommandos](manuals/WIZARDS.md)
  Erklaert `setup`, `init`, `config`, `update` und `uninstall --wizard`.

### Betrieb

- [Betrieb und Alltag](manuals/OPERATIONS.md)
  Erklaert Status, Stop, Attach, Doctor, Run-Archive, Export/Import und Updates.
- [Parallel-Session-Sharing](parallel-session-sharing.md)
  Worker-Isolation, Session-Sharing und Konfliktbehandlung im Parallelmodus.

### Hilfe bei Problemen

- [Troubleshooting](manuals/TROUBLESHOOTING.md)
  Sammelstelle fuer typische Fehlerbilder, Diagnosen und Gegenmassnahmen.
- [API-Referenz und Troubleshooting](API_TROUBLESHOOTING.md)
  JSON-Schemata (Boss-Dispatch, Verifier-Report) und API-spezifische Fehlerbilder.

### Roadmap

- [Phase 1 M1 Supervisor](roadmap/PHASE_1_M1_SUPERVISOR.md)
  Supervisor-Architektur und Recover/Resume/Retry-Design.
- [Multi-Root Contexts](roadmap/FUTURE_MULTIROOT_CONTEXTS.md)
  Geplante Multi-Workspace-Unterstuetzung.

### Referenz

- [CLI-Referenz](reference/CLI.md)
  Knappes Nachschlagewerk fuer alle wichtigen CLI-Kommandos.
- [Support-Matrix](reference/SUPPORT_MATRIX.md)
  Offizielle Stable-, Advanced- und Experimental-Pfade.
- [Migrationen](reference/MIGRATIONS.md)
  Upgrade- und Migrationspfade fuer bestehende Installationen.
- [Release / E2E-Matrix](reference/RELEASE.md)
  Release-Smoke, E2E-Matrix und Ergebnisartefakte.

## Empfohlene Lesereihenfolge

1. [Komplettanleitung: Frischer Debian-Server](manuals/COMPLETE_SETUP.md) (wenn du bei Null startest)
1. [Erste Schritte](manuals/GETTING_STARTED.md)
2. [Wizard-Kommandos](manuals/WIZARDS.md)
3. [TUI-Handbuch](manuals/TUI.md)
4. [Betrieb und Alltag](manuals/OPERATIONS.md)
5. [Troubleshooting](manuals/TROUBLESHOOTING.md)
6. [CLI-Referenz](reference/CLI.md)
7. [Support-Matrix](reference/SUPPORT_MATRIX.md)

## Wichtige Begriffe

- `Workspace`: der echte Projektordner, in dem Code entsteht.
- `Projekt.md`: deine Anforderungs- oder Konzeptdatei.
- `Boss`: plant Arbeit, verteilt Aufgaben und bewertet Ergebnisse.
- `Coder`: setzt konkrete Arbeitspakete im Workspace um.
- `Verifier`: prueft, ob die Umsetzung korrekt und vollstaendig ist.
- `Loop`: ein kompletter Arbeitszyklus aus Boss, Coder, Verifier und Boss-Review.
- `Run`: ein konkreter `coder code`-Lauf mit eigenen Artefakten unter `.coder/runs/<runId>/`.
- `Projekt-Plan.md`: append-only Projektprotokoll. Es wird nie geloescht oder zurueckgesetzt.

## Ruecksprung

- [Zur README](../README.md)
