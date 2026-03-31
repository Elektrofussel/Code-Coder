# Benutzerhandbuch: TUI

Code-Coder 2.0 besitzt zwei vollständig getrennte Terminal-Oberflächen.

---

## AI Control Center TUI (2.0 – Admin-Oberfläche)

Die Control Center TUI ist die Administrations- und Überwachungsschicht für alle AI-Provider, Subscriptions und Agenten.

Start:

```bash
coder admin
# oder
coder control
# oder nach Installation:
code-coder-control
```

### Seiten

| Taste | Seite       | Inhalt                                           |
|-------|-------------|--------------------------------------------------|
| `1`   | Dashboard   | Systemstatus, Übersicht aller Entitäten          |
| `2`   | Provider    | Registry mit Integrations-Klassen und Modellen   |
| `3`   | Subscriptions | Zustandsmaschine, Health, letzte Synchronisation |
| `4`   | Agenten     | Rollen, Modelle, Zustände, Prioritäten           |
| `5`   | Quota       | Verbrauch, Reset-Zeiten in Europe/Berlin         |
| `6`   | Policies    | Routing-Regeln und Trigger                       |
| `7`   | Audit Log   | Ereignishistorie (letzte 50 Ereignisse)          |

### Tastenkürzel

- `1`–`7`: Seite direkt anspringen
- `Tab` / `p`: nächste Seite
- `r`: Daten neu laden (manuell; Auto-Refresh alle 30 s)
- `s`: Setup-Wizard starten
- `h` / `?`: Hilfe ein-/ausblenden
- `q`: beenden

---

## Code-Coder TUI (Arbeitsumgebung)

Die klassische TUI ist die zentrale Schaltflaeche fuer Bedienung, Beobachtung und Git-Integration.

Start:

```bash
coder tui
```

Optional:

```bash
coder tui --tail 80 --refresh 0.5
```

## Grundidee

Die TUI ist kein reiner Log-Viewer.
Sie ist ein Control Center fuer:
- Wizards
- Projektstatus
- Live-Monitoring
- Review und Diff
- Git / Gitea
- Boss-Session und Code-Runs

## Die drei Hauptseiten

### Summary

Die Summary-Seite zeigt:
- Projektstatus
- Rollen
- Support-Pfad (`Stable Path`, `Advanced Path`, `Experimental Path`)
- aktuelle Aktivitaet
- Boss-Status
- Git-Status
- Agent-Ampel im Control Panel
- Parallel-Status mit Worker-Zahl sowie Task-/Verifier-Queue
- lesbare Zusammenfassungen fuer Coder, Verifier und Protokoll

Diese Seite ist die beste Startseite fuer den Alltag.

Die Agent-Ampel bedeutet:
- gruen: Agent arbeitet gerade aktiv
- gelb: Agent ist eingerichtet und wartet, ist pausiert oder in Recovery
- rot: Agent ist aktuell nicht im Einsatz oder defekt/offline

### Live Monitor

Die Live-Seite zeigt:
- Boss-Live-Log
- Coder-Live-Log
- Verifier-Live-Log

Sie ist fuer die laufende Beobachtung gedacht, wenn ein Run aktiv ist.

### Review / Diff

Die Review-Seite zeigt:
- geaenderte Dateien
- Git-Diff
- History
- relevante Artefakte des aktuellen Runs

Sie ist fuer die Nachkontrolle eines Laufs gedacht.

## Wichtige Tasten

- `q`: TUI beenden
- `r`: manuell aktualisieren
- `p` oder `Tab`: Seite wechseln
- `1`, `2`, `3`: Panel-Fokus je nach Seite
- `0`: alle Panels zeigen
- `h`: Hilfe-Seite oeffnen
- `v`: zwischen `human` und `raw` wechseln
- `:`: Command Palette oeffnen
- `t`: Theme wechseln (dark/light)

## Projektsteuerung aus der TUI

- `g`: AI Control Center Setup (Provider einrichten)
- `i`: `coder init --wizard`
- `w`: startet den kompletten `coder code`-Lauf im Hintergrund
- `W`: startet `coder code --warmup`
- `R`: startet `coder code --warmup-refresh`
- `B`: startet `coder benchmark --quick`
- `F`: startet `coder benchmark --full`
- `P`: fordert `coder pause` an
- `E`: startet `coder recover`
- `e`: startet `coder resume`
- `y`: startet gezielt `coder retry boss|coder|verifier`
- `l`: startet `coder restart-loop`
- `c`: `coder admin --setup` (Config aendern)
- `u`: `coder update --wizard`
- `n`: `coder uninstall --wizard`

## Boss-Session und Chat

- `b`: startet nur die Boss-tmux-Session, ohne Coding-Loop
- `o`: **Boss-Chat** – interaktives Chat-Interface mit dem Boss-Agent für projektbasierte Dialoge
- `a`: an die laufende Boss-tmux-Session anhängen
- `x`: stoppt den aktuellen Code-Lauf und beendet die Boss-tmux-Session
- `K`: **Concept-Chat** – interaktiver Konzept-Chat mit dem Boss

### Boss-Chat (Taste `o`)

Der Boss-Chat ist ein interaktiver Dialog-Modus, in dem du mit dem Boss-Agent kommunizieren kannst. Dies ist besonders nützlich:

- **Ohne Projekt.md**: Der Boss stellt dir systematisch Rückfragen, um alle Anforderungen zu klären
- **Mit Projekt.md**: Der Boss analysiert deinen Plan und macht Verbesserungsvorschläge
- **Während der Entwicklung**: Du kannst jederzeit Fragen stellen oder Anweisungen geben

**Wie es funktioniert:**

1. Drücke `o` in der TUI
2. Der Boss begrüßt dich und analysiert dein Projekt
3. Du beschreibst dein Vorhaben oder beantwortest Rückfragen
4. Der Boss schlägt eine Projektstruktur und Arbeitspakete vor
5. Nach deiner Zustimmung startet die automatische Umsetzung

**Beispiel-Dialog (neues Projekt):**
```
Boss: Hallo! Ich bin dein Projekt-Copilot. Lass uns starten!
      Beschreibe mir kurz: Was möchtest du bauen?

User: Ich will eine Todo-Web-App

Boss: Gerne! Damit ich das richtig plane, habe ich Rückfragen:
      1. Welches Backend? (Python/Flask, Node.js/Express, ...)
      2. Daten speichern? (SQLite, Dateien, ...)
      3. Was ist das wichtigste Feature?

User: Python mit Flask, SQLite, und Tasks sollen Prioritäten haben

Boss: Verstanden! Ich schlage diese Struktur vor:
      - app.py (Flask-App)
      - templates/ (HTML)
      - static/ (CSS/JS)
      - models.py (Datenbank)
      Soll ich mit der Umsetzung beginnen?

User: Ja, starte!

Boss: [Startet automatisch coder code --max-loops 3]
```

**Vorteile:**
- Du musst keine vollständige Projekt.md schreiben
- Der Boss stellt gezielte Rückfragen, um Missverständnisse zu vermeiden
- Struktur und Arbeitspakete werden interaktiv abgestimmt
- Nahtloser Übergang vom Planen zur automatischen Umsetzung

## Workspace-Management

- `D`: **Workspace Cleanup** – Loescht Coder/, Verifier/, .coder/ Verzeichnisse sowie optional Projekt-Plan.md und Projekt.md
- `Y`: **Workspace Backup** – Erstellt ein tar.gz Backup des gesamten Workspaces
- `T`: **Workspace Restore** – Stellt einen Workspace aus einem tar.gz Backup wieder her

## Tools und Status

- `d`: `coder doctor` – Systemdiagnose
- `s`: `coder status` – Projektstatus anzeigen
- `z`: Agent-Status anzeigen (einzelne Agenten)
- `Z`: Dashboard anzeigen
- `V`: Version anzeigen
- `O`: **Parallel-Code** – startet Parallelmodus mit Worker-Dialog
- `C`: Control Center Admin TUI (7-seitige Verwaltungsoberflaeche)

Wichtig:
- `w` startet den kompletten Orchestrierungs-Lauf
- `w`, `W` und `R` fragen bei Bedarf direkt nach Parallelmodus, Worker-Pool und Max-Parallelität
- `W` startet zuerst den Warm-up-Handshake und danach den Lauf
- `R` erzwingt einen frischen Warm-up-Handshake und startet danach den Lauf
- `B` startet einen schnellen Gesundheits- und Konfigurations-Benchmark
- `F` startet den erweiterten Benchmark-Lauf
- `P` fordert eine kontrollierte Pause an, die am naechsten sicheren Stage-Uebergang greift
- `E` laesst den Supervisor automatisch zwischen `resume`, `retry` und `restart-loop` entscheiden
- `e` setzt vom letzten sicheren Punkt fort
- `y` startet gezielt Boss, Coder oder Verifier eines Loops erneut
- `l` startet den gewaehlten Loop komplett neu ab Boss-Dispatch
- `b` startet nur die Boss-Session
- `a` haengt sich an die Boss-Session
- `x` stoppt den aktuellen Run und die Boss-Session

## Human View und Raw View

Standard ist `human`.
Dabei werden JSON-Artefakte lesbar uebersetzt:
- Boss-Entscheidungen
- Coder-Zusammenfassungen
- Verifier-Findings
- Protokollereignisse

Mit `v` wechselst du in `raw`, wenn du die Originaldaten sehen willst.

## Hilfe in der TUI

Mit `h` oeffnest du die integrierte Hilfe.
Dort findest du:
- Tastenbelegung
- Bedeutung der Panels
- typische Arbeitsablaeufe
- Hinweise zu `w`, `b`, `a` und `x`
- Erklaerung der Support-Pfade und Recovery-Zustaende

## Git / Gitea in der TUI

Mit `G` oeffnest du das Git-Menue.

Moegliche Aktionen:
- Repo-URL hinterlegen
- Token speichern
- Status anzeigen
- `pull`
- `commit`
- `push`
- Branch wechseln oder neu anlegen
- History anzeigen

Wichtig:
- Tokens werden in `~/.coder/control_center/secrets.json` gespeichert
- vor `pull` warnt die TUI bei dirty tree

## Worker-Logs Panel (Parallelmodus)

Im Parallelmodus zeigt die TUI ein zusaetzliches **Worker Logs** Panel.
Es sammelt die Live-Logs aller aktiven Worker aus dem letzten Run und stellt sie zusammen dar.

Anzeige:
- Worker-ID als Praefix (`[task-001]`)
- Fehlerzeilen farbig hervorgehoben
- Maximal 30 Zeilen (aktuellste zuerst)

Das Panel erscheint nur, wenn ein paralleler Run existiert und Logs vorhanden sind.
Logs liegen unter `<workspace>/.coder/parallel/runs/<run>/<loop>/*/workspace/.coder/coder_live.log`.

## Benchmark in der TUI

Die Summary-Seite zeigt ein eigenes Benchmark-Panel.

Dort siehst du:
- letzten Benchmark-Modus
- Score
- Zeitstempel
- Kurzfazit

Typische Nutzung:
1. `B` fuer einen schnellen Vorabcheck
2. `F` fuer einen groesseren Vollcheck
3. Ergebnis im Benchmark-Panel oder als JSON/Markdown unter `~/.coder/benchmarks/` nachlesen

Der Benchmark ist sinnvoll, wenn du:
- nach einem Wizard-/Config-Wechsel den Stand kurz pruefen willst
- vor einem groesseren Projektlauf die Agent-Kette sanity-checken willst
- einen reproduzierbaren Report fuer spaetere `doctor`- oder Release-Pruefungen brauchst

## Typischer TUI-Workflow

1. `coder tui`
2. `i` fuer `init --wizard` oder `w` fuer einen Code-Lauf
3. Summary beobachten
4. bei Bedarf mit `p` auf Live Monitor oder Review wechseln
5. mit `G` Git-Status, Commit und Push erledigen
6. mit `x` einen laufenden Run kontrolliert stoppen

Bei Recovery-Faellen:

1. `coder tui`
2. Project-Panel lesen: `safe point`, `Recovery`, `last decision`
3. `E` fuer automatische Supervisor-Entscheidung
4. `e` fuer normales Fortsetzen
5. `y` wenn nur ein bestimmter Actor erneut laufen soll
6. `l` wenn der komplette Loop neu aufgebaut werden soll

## Projektstatus lesen

Wichtige Statuswerte:
- `idle`: aktuell kein aktiver Lauf
- `running`: ein Run arbeitet
- `paused`: der Run wurde kontrolliert an einem sicheren Punkt angehalten
- `blocked`: der Boss oder Verifier hat einen Blocker erkannt
- `done`: das Projekt oder aktuelle Ziel ist abgeschlossen
- `stale`: alter Laufstatus ohne aktiven Prozess, wurde durch Recovery erkannt

Die TUI zeigt zusaetzlich:
- aktiven Loop
- aktive Rolle
- offene Punkte
- Watchdog-Status
- letzte Recovery-Entscheidung
- empfohlene Auto-Recovery-Aktion
- Resume-Hinweis, wenn ein sicherer Wiederaufnahmepunkt existiert

## Wenn etwas komisch aussieht

Sofort hilfreich:

```bash
coder status
coder doctor
coder logs -n 120
```

Danach:
- TUI neu starten
- mit `v` zwischen `human` und `raw` wechseln
- Review-Seite pruefen

## Verwandte Doku

- [Betrieb und Alltag](OPERATIONS.md)
- [Troubleshooting](TROUBLESHOOTING.md)
- [CLI-Referenz](../reference/CLI.md)
