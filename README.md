# Code-Coder

**Code-Coder 2.7.0-alpha** ist eine zentrale AI-Control- und Agent-Orchestrierungsplattform.

Sie vereint einen rollenbasierten Vibe-Coding-Orchestrator (Boss/Coder/Verifier) mit einem vollständigen **AI Control Center** zur Verwaltung und Überwachung aller AI-Provider, Subscriptions und Agenten.

---

## Dokumentation / Wiki

Startseiten und Handbücher:
- [Wiki / Doku-Start](docs/README.md)
- [Benutzerhandbuch: Erste Schritte](docs/manuals/GETTING_STARTED.md)
- [Benutzerhandbuch: TUI](docs/manuals/TUI.md)
- [Benutzerhandbuch: Wizard-Kommandos](docs/manuals/WIZARDS.md)
- [Benutzerhandbuch: Betrieb und Alltag](docs/manuals/OPERATIONS.md)
- [Benutzerhandbuch: Troubleshooting](docs/manuals/TROUBLESHOOTING.md)
- [CLI-Referenz](docs/reference/CLI.md)
- [Support-Matrix](docs/reference/SUPPORT_MATRIX.md)
- [Migrationen](docs/reference/MIGRATIONS.md)
- [Release / E2E-Matrix](docs/reference/RELEASE.md)

**2.0 – AI Control Center:**
- `coder admin` / `coder control` – Control Center starten
- `code-coder-control` – eigenständiger Befehl nach Installation

Empfohlene Lesereihenfolge:
1. Installation und globales Setup: [GETTING_STARTED.md](docs/manuals/GETTING_STARTED.md)
2. Projekt aus einer `Projekt.md` starten: [GETTING_STARTED.md#vom-konzept-zum-workspace](docs/manuals/GETTING_STARTED.md#vom-konzept-zum-workspace)
3. TUI bedienen: [TUI.md](docs/manuals/TUI.md)
4. Laufenden Betrieb, Stop, Status, Attach, Export/Import: [OPERATIONS.md](docs/manuals/OPERATIONS.md)
5. Fehler suchen und reparieren: [TROUBLESHOOTING.md](docs/manuals/TROUBLESHOOTING.md)
6. Support- und Release-Status verstehen: [SUPPORT_MATRIX.md](docs/reference/SUPPORT_MATRIX.md), [RELEASE.md](docs/reference/RELEASE.md)

---

## Schnellnavigation

- AI Control Center: [AI Control Center](#ai-control-center)
- Installation: [Installation](#installation)
- Schnellstart: [Quickstart](#quickstart)
- Konzept zu Code: [Von Konzept zu Code](#von-konzept-zu-code)
- CLI-Kommandos: [CLI Commands](#cli-commands)
- Setup-Wizard: [Setup Wizard (voll)](#setup-wizard-voll)
- TUI: [Interaktive TUI](#interaktive-tui)
- Export / Import: [Config Export / Import](#config-export--import)
- Troubleshooting: [Troubleshooting](#troubleshooting)
- Support-Pfade: [Support-Matrix](docs/reference/SUPPORT_MATRIX.md)
- Migrationen: [Migrationen](docs/reference/MIGRATIONS.md)
- Release-E2E: [Release / E2E-Matrix](docs/reference/RELEASE.md)

---

## Features

### AI Control Center (2.0)
- **AI Control Center** als zentrale Verwaltungsschicht für alle AI-Ressourcen
- **Provider-Registry**: Anthropic, OpenAI, MiniMax, z.ai, Kimi, Gemini, Grok mit Integrations-Klassen (fully/partially/managed)
- **Subscription-Registry**: Zustandsmaschine (Unconfigured → Ready → Active → ...) mit Health-Monitoring
- **Agent-Registry**: Vollständige Agenten-Profile mit Rolle, Priorität, Fallback-Kette und Fehlerstrategie
- **Quota-Monitoring**: Adaptives Polling (aktiv: 20–30 s, passiv: 2–5 min), Reset-Zeiten in Europe/Berlin
- **Policy-System**: Regelbasiertes Routing bei Quota-Warnung, Auth-Fehlern und Agent-Fehlern
- **Audit-Historie**: Vollständige Ereignisprotokollierung
- **Interaktive Control Center TUI** (`coder admin` / `code-coder-control`): 7-seitige Rich-Oberfläche
- **Setup-Pflicht**: Beim ersten Start wird automatisch ein Setup-Wizard gestartet

### Coding-Orchestrator
- Rollenmodell: **Boss / Coder / Verifier**
- `coder init <datei.md>`: Boss-getriebene Initialisierung im Verzeichnis der Projektdatei
- `coder code` / `coder run`: Boss→Coder→Verifier→Boss-Loops
- Optionaler z.ai-Coder/Fallback mit wählbarem GLM-Modell
- Persistente Live-Boss-Session via tmux (`boss`, `attach`, `stop`)
- Watchdog fuer Boss/Coder/Verifier mit Stuck-Erkennung und Recovery-Hinweisen
- JSON-orientierte Agent-Ausgaben (deterministischer)
- Append-only Journal: `Projekt-Plan.md`
- Installer mit Upgrade-Funktion (erneuter Run = Update)
- `coder doctor` für System-/Setup-Checks
- Config-Export/Import fuer Mehrfach-Setups ueber mehrere LXCs oder VMs
- Capability-basierte Rollenwahl mit Stable-, Advanced- und Experimental-Pfaden
- Formale Config-/State-Migrationen mit Versionsfeldern
- Experimentelle OpenAI-kompatible Zusatzprovider: `openrouter`, `kimi`, `grok`, `gemini`
- Bash-Completion für `coder<TAB><TAB>` plus eingebaute CLI-Kurzerklärungen via `--help`

### Workspace-Management (TUI)
- **Workspace Cleanup** (`D`): Loescht Coder/, Verifier/, .coder/ Verzeichnisse sowie optional Projekt-Plan.md und Projekt.md
- **Workspace Backup** (`Y`): Erstellt ein tar.gz Backup des gesamten Workspaces
- **Workspace Restore** (`T`): Stellt einen Workspace aus einem tar.gz Backup wieder her

---

## Was Zuerst Lesen?

Wenn du neu einsteigst:
- nur installieren und loslegen: [Quickstart](#quickstart)
- verstehen, wie aus einer `Projekt.md` echter Code wird: [Von Konzept zu Code](#von-konzept-zu-code)
- direkt die ausführlichen Handbücher lesen: [docs/README.md](docs/README.md)

Wenn du bereits eingerichtet bist:
- täglicher Betrieb: [OPERATIONS.md](docs/manuals/OPERATIONS.md)
- TUI-Nutzung: [TUI.md](docs/manuals/TUI.md)
- Fehleranalyse: [TROUBLESHOOTING.md](docs/manuals/TROUBLESHOOTING.md)

---

## Installation

### One-liner (Install + Update)

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash
```

Wenn ein Terminal verfuegbar ist und du keine Flags uebergibst, startet dabei jetzt automatisch der interaktive Installer-Wizard.
Die Profil-Auswahl laeuft per Pfeiltasten plus Enter.

Was passiert:
- clone/update nach `/opt/code-coder`
- symlink `/usr/local/bin/coder`
- symlink `/usr/local/bin/code-coder-control`
- installiert System-Abhaengigkeiten automatisch ueber `apt-get`, `dnf` oder `pacman`, wenn einer davon verfuegbar ist
- installiert/aktualisiert standardmäßig Claude Code fuer einen dedizierten Runner-User `claude-code`
- richtet einen globalen Wrapper `/usr/local/bin/claude` ein, damit `claude` fuer alle Benutzer aufrufbar bleibt
- hinterlegt fuer den Runner-User ein sudoers-Fragment, damit `claude` auch mit `--dangerously-skip-permissions` sauber nutzbar ist
- kann optional auch die Codex CLI aktualisieren
- schreibt bei Agent-Installationen auf Wunsch auch einen PATH-Hook fuer `~/.local/bin` in die `.bashrc`
- prueft am Ende verbindlich `git`, `python3`, `coder` sowie optional `claude` und `codex`
- bricht bei fehlgeschlagenen Agent-Installationen jetzt hart ab statt halb installiert weiterzulaufen

Danach:
```bash
coder --help
coder completion bash
```

Installer-Hilfe und Beispiele:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash -s -- --help
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash -s -- --interactive
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash -s -- --non-interactive
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash -s -- --dry-run --with-codex
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --with-codex
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --agents-only --with-codex
```

Wichtige Flags:
- `--help`: zeigt die Installer-Optionen ohne Ausführung
- `--interactive`: interaktiven Wizard erzwingen
- `--non-interactive`: Rueckfragen deaktivieren und den gewaehlten Plan direkt ausfuehren
- `--dry-run`: zeigt alle geplanten Schritte ohne Änderungen
- `--with-codex`: installiert/aktualisiert zusätzlich `@openai/codex`
- `--agents-only`: aktualisiert nur Agent-CLIs
- `--code-coder-only`: aktualisiert nur das Code-Coder-Repo
- `--skip-system-deps`: ueberspringt automatische Paketinstallation; fehlende Kern-Commands fuehren dann spaeter zum Abbruch
- `--no-hard-reset`: bricht bei lokalen Änderungen im Install-Checkout ab statt sie zu überschreiben

Wichtig fuer Claude:
- Claude wird nicht per `npm` verwaltet
- `coder admin`, `coder update --wizard` und der Installer nutzen denselben globalen `claude`-Wrapper
- der eigentliche Claude-Login und die CLI-Dateien leben beim dedizierten Runner-User, nicht zwingend im Home des aufrufenden Users

---

## Quickstart

```bash
# AI Control Center (2.0 – Pflicht beim ersten Start)
coder admin                      # interaktive Control Center TUI
code-coder-control               # eigenständiger Befehl (nach Installation)
coder control --setup            # Setup ohne interaktive TUI
coder control --status           # Status anzeigen

coder setup --wizard
# optional: partial setup erlauben
coder setup --wizard --no-strict
coder init --wizard
coder update --wizard
coder config --wizard
coder config --export ~/coder-config.json
coder config --import ~/coder-config.json
coder uninstall --wizard
coder completion bash
coder init Projekt.md
coder code
coder code --warmup
coder code --warmup-refresh
coder recover
coder pause --reason "kurz anhalten"
coder resume
coder retry verifier --loop 2
coder restart-loop --loop 2
```

Optional ohne Live-Einstieg:
```bash
coder init Projekt.md --no-live
coder code --no-live
coder code --warmup --no-live
```

Config inkl. Secrets exportieren/importieren:
```bash
coder config --export ~/coder-config.json
coder config --export ~/coder-config.json --with-secrets
coder config --import ~/coder-config.json
coder config --import ~/coder-config.json --with-secrets
```

---

## Von Konzept zu Code

Dieser Abschnitt beschreibt den typischen Haupt-Workflow von Code-Coder:
Du schreibst zuerst ein Konzept für dein Projekt, legst es als Datei ab und lässt danach Boss, Coder und Verifier daraus Schritt für Schritt ein funktionales Programm bauen.

### Grundidee

Code-Coder ist kein einzelner "Schreib mir alles sofort"-Prompt, sondern ein Orchestrator.
Das bedeutet:
- ein Agent plant
- ein Agent implementiert
- ein Agent prüft
- der Planer entscheidet danach, ob weitergearbeitet werden muss

Dadurch wird nicht nur Code erzeugt, sondern auch kontrolliert, ob der Code wirklich im Workspace angekommen ist und ob das Arbeitspaket vollständig umgesetzt wurde.

### Die Rollen einfach erklärt

- `Boss`: der Projektmanager. Er liest dein Konzept, zerlegt es in Arbeitspakete und gibt dem Coder klare Aufgaben.
- `Coder`: der Umsetzungs-Agent. Er erstellt oder ändert die eigentlichen Projektdateien.
- `Verifier`: der Prüf-Agent. Er kontrolliert, ob der Code korrekt, vollständig und sinnvoll umgesetzt wurde.
- `Fallback-Coder`: ein Ersatz-Coder. Er springt ein, wenn der primäre Coder ausfällt oder unbrauchbare Ergebnisse liefert.

Empfohlene Standard-Konfiguration:
- Boss = `claude`
- Coder = `codex`
- Verifier = `minimax`
- Optionaler Fallback-Coder = `zai`

### Wichtige Begriffe

- `Workspace`: der echte Projektordner, in dem der Code entsteht.
- `Projekt.md`: deine Konzept- oder Anforderungsdatei. Sie beschreibt, was gebaut werden soll.
- `Loop`: ein kompletter Arbeitszyklus aus Boss → Coder → Verifier → Boss.
- `Live-Session`: eine laufende Boss-Sitzung in `tmux`, an die du dich wieder anhängen kannst.
- `Strict Mode`: Setup-Modus, bei dem Pflicht-Agenten vollständig eingerichtet sein müssen.
- `Provider`: ein externer API-Anbieter wie `MiniMax` oder `z.ai`.
- `Modell`: das konkret verwendete KI-Modell, z.B. `claude-opus-4-6`, `MiniMax-M2.1` oder `glm-4.7`.
- `Artefakte`: gespeicherte Zwischenstände wie JSON-Dateien, Logs oder Handoffs in `.coder/`.

### 1. Das Konzept richtig vorbereiten

Der wichtigste Input für Code-Coder ist deine `Projekt.md`.
Je klarer diese Datei ist, desto besser werden Plan, Umsetzung und Verifikation.

Empfehlung für den Inhalt:
- Ziel des Projekts
- Was das Programm tun soll
- Welche Kernfunktionen unbedingt enthalten sein müssen
- Für wen das Programm gedacht ist
- Welche Technik oder Sprache gewünscht ist
- Welche Dateien oder Module du erwartest
- Was als "fertig" gelten soll
- Was ausdrücklich nicht gebaut werden soll

Ein gutes Minimalbeispiel:

```md
# Projekt

Baue eine kleine lokale ToDo-Web-App mit Python und Flask.

## Ziel
Die App soll Aufgaben anlegen, abhaken und löschen können.

## Anforderungen
- Startbar mit `python app.py`
- Daten lokal in SQLite speichern
- einfache HTML-Oberfläche
- Aufgaben haben Titel und Status

## Struktur
- `app.py`
- `templates/`
- `static/`
- `requirements.txt`

## Definition of Done
- App startet lokal ohne Fehler
- Aufgaben können erstellt, erledigt und gelöscht werden
- Daten bleiben nach Neustart erhalten
```

### 2. Projektordner anlegen

Lege für jedes neue Projekt einen eigenen Ordner an und speichere dort deine `Projekt.md`.

Beispiel:

```bash
mkdir -p ~/projekte/todo-app
cd ~/projekte/todo-app
nano Projekt.md
```

Wichtig:
- Das Verzeichnis deiner `Projekt.md` wird später automatisch der Workspace.
- Du musst also nicht separat einen Projektordner im Coder anlegen.
- Wenn du in einem leeren Ordner startest, arbeitet Code-Coder genau dort.

### 3. Coder einmal global einrichten

Wenn das noch nicht geschehen ist:

```bash
coder setup --wizard
```

Dabei richtest du die Agenten, Modelle, Rollen und optional Fallbacks ein.
Wenn du später etwas ändern willst:

```bash
coder config --wizard
```

Typische Änderungen:
- anderes Modell wählen
- API-Key neu setzen
- `z.ai` als Fallback aktivieren
- Rollen neu verteilen

### 4. Projekt initialisieren

Sobald die `Projekt.md` steht, initialisierst du das Projekt:

```bash
coder init Projekt.md
```

Oder ohne Live-Session:

```bash
coder init Projekt.md --no-live
```

Was dabei passiert:
- der Boss liest dein Konzept
- der Projektordner wird als Workspace verwendet
- ein erster Plan wird erzeugt
- Steuerdateien und Protokolle werden angelegt
- der weitere Ablauf für Coder und Verifier wird vorbereitet

Wichtige erzeugte Dateien:
- `Projekt-Plan.md`
- `Coder/AGENTS.md`
- `Coder/BOSS_ASSIGNMENT.md`
- `Coder/BOSS_PLAN.md`
- `.coder/PLAN.md`
- `.coder/boss_init.json`

`init` ist also der Schritt, in dem aus deiner Idee ein strukturierter Arbeitskontext für die Agenten wird.

### 5. Den eigentlichen Coding-Lauf starten

Danach startet der eigentliche Arbeitsprozess:

```bash
coder code
```

Oder mit begrenzter Loop-Zahl:

```bash
coder code --max-loops 3
```

Ohne Live-Session:

```bash
coder code --no-live
```

Was in einem Loop passiert:
1. Der Boss wählt das nächste konkrete Arbeitspaket.
2. Der Coder setzt dieses Arbeitspaket im Workspace um.
3. Der Verifier prüft die realen Dateien und den Coder-Output.
4. Der Boss entscheidet, ob das Paket akzeptiert ist oder weiter nachgebessert werden muss.

Das wiederholt sich, bis:
- das Projekt fertig ist
- ein Blocker auftritt
- oder die maximale Loop-Zahl erreicht ist

### 6. Was du währenddessen beobachten solltest

Die wichtigste Datei ist:
- `Projekt-Plan.md`

Dort landet das append-only Protokoll des gesamten Ablaufs.

Zusätzlich wichtig:
- `.coder/boss_dispatch_<n>.json`
- `.coder/coder_loop_<n>.json`
- `.coder/verifier_loop_<n>.json`
- `.coder/boss_review_<n>.json`
- `.coder/loop_state.json`

Damit kannst du nachvollziehen:
- welches Arbeitspaket gerade bearbeitet wurde
- was der Coder behauptet umgesetzt zu haben
- was der Verifier daran gut oder fehlerhaft fand
- welche offenen Punkte in den nächsten Loop übernommen wurden

Für die Laufbeobachtung kannst du zusätzlich nutzen:

```bash
coder status
coder dashboard
coder tui
coder logs -n 120
coder agent-status coder --tail 200
coder agent-status verifier --tail 200
```

### 7. Wie du aus einem mittelguten Konzept ein gutes Ergebnis bekommst

Wenn ein KI-Coding-Lauf schlecht ist, liegt das oft nicht am Agenten allein, sondern an unklaren Anforderungen.

Diese Punkte helfen besonders:
- schreibe konkrete Ziele statt vager Wünsche
- nenne Startbefehl und Zielplattform
- nenne gewünschte Sprache oder Frameworks
- beschreibe Muss-Kriterien separat
- trenne optionale Features klar von Pflichtfunktionen
- definiere, wann das Projekt als fertig gilt
- beschreibe bekannte Randbedingungen wie API, Datenbank oder Deployment-Ziel

Schlecht:
- "Baue mir eine coole App"

Besser:
- "Baue eine lokale Flask-Web-App für ToDos mit SQLite, Start über `python app.py`, einfache HTML-Oberfläche, CRUD für Aufgaben, keine Anmeldung"

### 8. Wie du nach dem ersten Lauf weiterarbeitest

Oft ist ein Projekt nach dem ersten `coder code` noch nicht vollständig fertig.
Das ist normal.

Typischer Iterationsablauf:
1. Ergebnisse im Workspace prüfen
2. `Projekt-Plan.md` und `.coder/*.json` anschauen
3. `Projekt.md` schärfen oder ergänzen
4. erneut `coder code` starten

Wenn du Rollen oder Modelle anpassen willst:

```bash
coder config --wizard
```

Wenn du Setup oder Workspace prüfen willst:

```bash
coder doctor
```

### 9. Wann `--no-live` sinnvoll ist

`--no-live` ist nützlich, wenn du:
- auf einem Server ohne aktive Terminal-Session arbeitest
- nur einen sauberen, nicht-interaktiven Lauf willst
- Tests oder kurze Smoke-Runs machen willst
- tmux nicht aktiv nutzen möchtest

Für den normalen Betrieb ist `--no-live` oft der ruhigere und reproduzierbarere Start.

### 10. Empfohlener Minimalablauf

Wenn du einfach nur von der Idee zum Code willst:

```bash
mkdir mein-projekt
cd mein-projekt
nano Projekt.md

coder setup --wizard
coder init Projekt.md --no-live
coder code --max-loops 3 --no-live
coder doctor
```

Danach:
- Dateien im Workspace prüfen
- bei Bedarf `Projekt.md` verbessern
- erneut `coder code` ausführen

### 11. Wenn etwas nicht sauber läuft

Die wichtigsten Gegenmaßnahmen:
- `coder doctor`
- `coder config --wizard`
- Modell oder Provider wechseln
- Fallback-Coder aktivieren
- mit `--no-live` einen sauberen Lauf probieren
- `Projekt.md` präziser machen

Typische Fälle:
- `z.ai` Modell nicht verfügbar: auf `glm-4.7` wechseln
- Agent nicht mehr eingeloggt: Login im Config-Wizard erneuern
- Rollen unpassend gesetzt: Boss/Coder/Verifier neu wählen
- Workspace unklar: `coder init Projekt.md` erneut ausführen

### Kurz zusammengefasst

Der produktive Kernablauf ist:
1. Konzept in `Projekt.md` schreiben
2. `coder setup --wizard`
3. `coder init Projekt.md`
4. `coder code`
5. Ergebnisse prüfen und bei Bedarf erneut loopen

Wenn dein Konzept klar genug ist und deine Agenten sauber eingerichtet sind, kann Code-Coder daraus schrittweise ein funktionales Programm aufbauen, statt nur unkontrolliert Code zu erzeugen.

---

## CLI Commands

CLI-Hilfe:
```bash
coder --help
coder setup --help
coder code --help
```

Bash-Completion:
```bash
coder completion bash
eval "$(coder completion bash)"
```
- der Installer und `coder setup --wizard` schreiben die Completion nach Möglichkeit automatisch ins System
- zusätzlich wird ein verwalteter Hook in `~/.bashrc` gesetzt, damit neue interaktive Bash-Shells die Completion auch wirklich laden
- für die aktuelle Shell kannst du sie sofort mit `eval "$(coder completion bash)"` aktivieren

### Setup
```bash
coder setup --wizard
# optional: partial setup erlauben
coder setup --wizard --no-strict
```
Konfiguriert:
- Workspace
- erkennt bestehende Setups und bietet selektive Bearbeitung per Mehrfachauswahl mit Pfeiltasten, Leertaste und Enter
- zeigt vor dem Speichern eine konkrete Vorschau aller Änderungen, Secrets und Rollenanpassungen
- Agent-Kommandos (Claude/Codex/MiniMax)
- Claude-Modell (Standard: `claude-opus-4-6`)
- Claude-Automationsflags und Permission-Mode
- optional Codex-Modell
- YOLO-Flags je Agent
- Rollenverteilung mit Validierung
- Parallel-Coder-Pool mit Worker-Mix, Max-Parallelität und Verifier-Backlog
- Modellwahl per Pfeiltasten für `MiniMax` und `z.ai`
- Optional: Modelltest für `MiniMax` und `z.ai`
- Optional: `z.ai` als Coder oder Fallback-Coder per API-Key

Claude-Standard:
- Automation Flags: standardmäßig leer
- Permission Mode unter `root`: `acceptEdits`
- Allowed Tools unter `root`: `Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS`
- Setting Sources unter `root`: `user`
- der Boss nutzt zusätzlich eine projektbezogene Claude-System-Prompt-Datei (`.coder/BOSS_ROLE.md`)
- Hinweis: aktuelles Claude Code blockiert `--dangerously-skip-permissions` bzw. `bypassPermissions` unter `root`; Code-Coder nutzt deshalb den maximalen root-kompatiblen Autonomiepfad

Rollenregeln:
- Boss: nur `claude` oder `codex`
- Coder: `codex`, `claude` oder `zai` wenn eingerichtet
- Verifier: `minimax` oder `claude`
- Boss/Coder/Verifier dürfen nicht alle identisch sein

### Init
```bash
coder init <anforderung.md> [--no-agents] [--no-live]
coder init --wizard
```
- liest Anforderungen
- nutzt das Verzeichnis der angegebenen Datei als Projekt-Workspace
- `--wizard` führt durch Projektdatei, Agentenmodus und Live-Option
- erzeugt Steuerstruktur:
  - `Coder/AGENTS.md`
  - `Coder/BOSS_ASSIGNMENT.md`
  - `Coder/BOSS_PLAN.md`
  - `Coder/BOSS_RAW_OUTPUT.md`
  - `Verifier/MiniMax.md`
  - `.coder/*`

### Update
```bash
coder update --wizard
bash install-coder.sh --with-codex
```
- `workspace`: Projekt-Workspace neu initialisieren
- `coder`: Repo auf `origin/main` aktualisieren
- `agents`: Agent-CLIs ueber den zentralen Installer aktualisieren
- Claude bleibt dabei am dedizierten Runner-User haengen, Codex wird weiter per `npm -g` gepflegt
- `all`: kombiniert alle Schritte
- der Installer ist die direkte Alternative fuer Repo-Updates plus Claude-Code-/Codex-CLI-Updates

### Config
```bash
coder config --wizard
coder config --wizard --no-strict
```
- Agents nachträglich aktivieren/deaktivieren
- Logins und API-Keys neu eintragen
- Modelle für `claude`, `codex`, `MiniMax` und `z.ai` ändern
- Rollen und Fallback neu setzen
- Parallelmodus, Worker-Pool und Verifier-Backlog anpassen
- zeigt vor dem Schreiben eine Änderungsübersicht und verlangt Bestätigung
- `z.ai` kann nach Einrichtung auch als Primär-Coder gewählt werden

### Uninstall
```bash
coder uninstall --wizard
```
- entfernt einzelne Agents selektiv aus Config, Secrets, Profilen oder CLI
- kann getrennt Config, Secrets, State/Logs, Workspace und letztes Projekt entfernen
- zeigt vor destruktiven Schritten eine Vorschau und verlangt eine explizite Bestätigung
- schützt kritische Pfade wie `/`, `/root`, Home und Repo-Root vor versehentlichem Löschen
- kann die Coder-Installation komplett zurücksetzen
- weist bei Claude auf Wrapper, sudoers und Runner-User hin statt fälschlich einen `npm`-Pfad zu suggerieren

### Code / Run
```bash
coder code [--max-loops 3] [--no-agents] [--no-live]
coder run  [--max-loops 3] [--no-agents] [--no-live]
coder code --warmup
coder code --warmup-refresh
coder code --parallel --max-parallel 2 --workers codex,zai
```
- führt pro Loop den Ablauf Boss Dispatch → Coder → Verifier → Boss Review aus
- optionaler Warm-up-Handshake: der Boss erfragt vor dem Lauf strukturiert, wie Coder, Verifier und Fallback am besten angesteuert werden
- `--warmup` nutzt vorhandene Handshakes aus Cache und ergänzt fehlende Profile
- `--warmup-refresh` erzwingt neue Handshakes und aktualisiert den Cache global unter `/opt/code-coder/.coder/agent-handshakes/` sowie im Workspace unter `.coder/agent-handshakes/`
- `--parallel` aktiviert einen Worker-Pool fuer mehrere Coder-Tasks pro Loop
- `--max-parallel` begrenzt die Anzahl gleichzeitiger Worker
- `--workers` erlaubt gemischte Pools wie `3xcodex,2xzai` oder `codex,codex,zai`
- nutzt bei Coder-Fehlern optional den konfigurierten Fallback-Coder `zai`
- schreibt alle Outputs nach `.coder/`
- schreibt zusätzlich pro Loop Handoff-Dateien und `loop_state.json` für offene Fixes und Verlauf
- protokolliert append-only in `Projekt-Plan.md`

### Boss Session
```bash
coder boss
coder attach
coder stop
```
- `boss`: startet/öffnet Session
- `attach`: reconnect
- `stop`: beendet Session

### AI Control Center
```bash
coder admin                      # Control Center TUI starten (7 Seiten: Dashboard, Provider, Subscriptions, Agenten, Quota, Policies, Audit)
coder control                    # Alias
code-coder-control               # eigenständiger Befehl
coder control --setup            # Setup-Wizard direkt
coder control --status           # Status anzeigen
coder control --providers        # Provider-Liste
coder control --subscriptions    # Subscriptions-Liste
coder control --agents           # Agenten-Liste
coder control --quota            # Quota-Status
coder control --audit            # Audit-Log
```

Tastenkürzel in der Control Center TUI:
- `1`–`7`: Seite wechseln (Dashboard / Provider / Subscriptions / Agenten / Quota / Policies / Audit Log)
- `Tab` / `p`: nächste Seite
- `r`: Daten aktualisieren
- `s`: Setup-Wizard starten
- `h` / `?`: Hilfe
- `q`: beenden

### Status
```bash
coder status
coder benchmark --quick
coder benchmark --full
coder logs -n 120
coder agent-status coder --tail 200
coder agent-status verifier --tail 200
coder doctor
coder completion bash
```

`coder completion bash` gibt das Bash-Completion-Skript aus, damit nach `coder` per Doppeltab passende Unterbefehle und Standardoptionen vorgeschlagen werden.

`coder benchmark` fuehrt einen Quick- oder Full-Benchmark gegen den aktuellen Coder-Stand aus, speichert Reports unter `~/.coder/benchmarks/` und eignet sich fuer schnelle Sanity-Checks nach Setup-, Update- oder Config-Aenderungen.

`coder doctor` prüft u.a.:
- Config vorhanden
- Agent-Commands verfügbar
- Rollen gültig
- Provider-Modelle für `MiniMax` und `z.ai` erreichbar oder nicht
- klare Provider-Ursachen wie Auth-Fehler, Modell nicht freigeschaltet, Base-URL-/Netzwerkproblem
- konkrete nächste Schritte wie `coder config --wizard` oder Modellwechsel auf freigeschaltete Alternativen
- lastProjectRoot vorhanden
- Protokoll/Logs vorhanden
- Boss-tmux-Session Status

Exit-Codes:
- `0`: alles ok
- `1`: nur Warnungen
- `2`: harte Fehler

### Regressionstests
```bash
python3 -m unittest discover -s tests
bash scripts/e2e_suite.sh
```
- deckt Kern-Regressionen für Rollenregeln, Preview-Logik, Agent-Entfernung und Provider-Diagnose ab
- enthält jetzt auch mockbasierte Wizard-Flows für selektive Setup-Bearbeitung und Delete-Guardrails
- enthält eine stubbasierte End-to-End-Prüfung für `init -> code` inklusive Boss/Coder/Verifier-Handoffs

---

## Parallel-Modus

Code-Coder kann mehrere Coder-Worker gleichzeitig ausführen. Der Boss zerlegt den Plan in unabhängige Tasks,
weist diese parallelen Workern zu, und der Verifier prüft alle Ergebnisse geordnet.

### Schnellstart

```bash
# 2 parallele Codex-Worker
coder code --parallel --max-parallel 2

# Gemischter Pool: 2x Codex + 1x z.ai
coder code --parallel --max-parallel 3 --workers 2xcodex,zai

# Via TUI: `w` → Worker-Dialog
```

### Konfiguration speichern

```bash
# Dauerhaft in Config hinterlegen
coder config --wizard        # → Abschnitt "Parallel-Coder Pool"

# Oder beim Projektstart
coder init --wizard           # → fragt optional nach Parallel-Einstellungen
```

### Worker-Pool Beispiele

| Beispiel                | Beschreibung                                      |
|-------------------------|---------------------------------------------------|
| `1x codex`              | Standard Single-Modus (Default)                   |
| `2x codex`              | Zwei parallele Codex-Worker                       |
| `2xcodex,zai`           | Mix: zwei Codex + ein z.ai                        |
| `3xcodex,2xzai`         | Maximaler Pool (5 Worker)                         |

### Wie es funktioniert

1. **Boss Dispatch:** Der Boss erzeugt ein `coding_tasks`-Array mit unabhängigen Arbeitspaketen
2. **Parallele Coder:** Jeder Worker arbeitet in einem isolierten Workspace (`.coder/parallel/runs/`)
3. **Merge:** Alle Worker-Ergebnisse werden nach dem Abschluss zusammengeführt
4. **Konflikt-Erkennung:** Wenn zwei Worker dieselbe Datei ändern, gewinnt der erste; der zweite Task wird dem Boss als `blocked` gemeldet und im nächsten Loop neu dispatcht
5. **Verifier-Queue:** Der Verifier prüft alle Task-Ergebnisse nacheinander
6. **Verifier-Backlog-Throttling:** Wenn zu viele Verifier-Aufgaben ausstehen, reduziert das System automatisch die Worker-Anzahl im nächsten Loop

### Persistierte Artefakte

```
.coder/parallel/
├── task_queue.json          # Tasks mit Status (queued/running/coder-finished)
├── verifier_queue.json      # Verifier-Queue mit Ergebnis pro Task
├── coder_workers.json       # Worker-Status mit aktueller Task-Zuweisung
├── coder_task_<loop>_<id>.json    # Coder-Ergebnis pro Task
├── verifier_task_<loop>_<id>.json # Verifier-Ergebnis pro Task
└── runs/<run-id>/loop-<n>/<task-id>/workspace/  # Isolierter Worker-Workspace
```

### Session-Sharing

Ein eingerichteter Login (z.B. `codex login`) gilt für alle parallelen Worker desselben Providers.
Keine Mehrfach-Anmeldung nötig.

Empfehlungen nach Provider:
- **Codex:** max 2–3 parallele Worker (Rate-Limits)
- **z.ai:** bis zu 3 Worker (API-Key-basiert, stabil)
- **Claude:** bevorzugt als Boss, nicht als paralleler Coder
- **MiniMax:** immer als Verifier (sequenziell)

→ Details: [`docs/parallel-session-sharing.md`](docs/parallel-session-sharing.md)

### TUI-Anzeige

Im Parallel-Modus zeigt die TUI:
- Jeden Worker mit Agent, Status (`running`/`idle`/`blocked`) und aktuellem Task
- Task-Queue (offen vs. gesamt)
- Verifier-Queue (gelb bei Backlog > Threshold)

### Abwärtskompatibilität

- Kein `--parallel` Flag → Single-Coder-Betrieb wie bisher
- Bestehende Configs funktionieren ohne Änderung
- Der Boss kann auch im Parallel-Modus entscheiden, nur einen Task zu dispatchen

---

## Protokollierung (append-only)

Jedes Projekt führt:
- `Projekt-Plan.md`

Format:
- Zeitstempel
- Agent (`system|boss|coder|verifier`)
- Aktion
- Details

Designziel: **nur anhängen**, nie ändern/löschen.

---

## JSON-Output Modus

Agenten werden auf strukturierte JSON-Antworten gepromptet.
Falls parsebar, werden JSON-Dateien abgelegt:
- `.coder/boss_init.json`
- `.coder/boss_dispatch_<n>.json`
- `.coder/boss_review_<n>.json`
- `.coder/coder_loop_<n>.json`
- `.coder/verifier_loop_<n>.json`

Bei nicht-parsebaren Antworten greift Fallback auf Textartefakte.

---

## Produktionshinweise

1. Agent-CLIs vorher authentifizieren (`coder setup --wizard
# optional: partial setup erlauben
coder setup --wizard --no-strict` zeigt Login-Hints).
2. Für Live-Betrieb tmux installiert halten.
3. Rollen bewusst setzen:
   - Boss: nur `claude` oder `codex`
   - Coder: `codex`, `claude` oder `zai`
   - Verifier: `minimax` oder `claude`
   - Optional: `z.ai` als Coder oder Fallback-Coder
4. Für reproduzierbare Läufe `Projekt-Plan.md` im Projekt behalten.
5. Nach Updates immer `coder doctor` laufen lassen.

---

## Repo Update

Einfach denselben Installer erneut ausführen:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash
```

Das zieht `main` neu und aktualisiert den `coder`-Befehl.

---

## Troubleshooting

- **`coder: command not found`**
  - prüfen: `/usr/local/bin/coder` vorhanden?
  - Installer erneut ausführen.

- **Boss Session nicht erreichbar**
  - `coder attach`
  - ggf. `coder stop` und `coder boss`.

- **Keine Agent-Antworten**
  - `coder doctor`
  - CLI-Login/Token prüfen.

- **Nur Dry/Fallback testen**
  - `--no-agents` verwenden.

---

## Lizenz / Nutzung

Interner Use-Case: orchestration-first workflow für lokale Agent-CLIs.


## Version
```bash
coder version
```

## Doctor Repair
```bash
coder doctor
coder doctor --fix
coder doctor --repair
coder doctor --repair --dry-run
```

- `--fix`: lokale Standard-Reparaturen (fehlende Dateien/Ordner)
- `--repair`: lässt den Boss eine Reparaturanalyse erzeugen und sichere Kommandos ausführen


`--dry-run` zeigt die vorgeschlagenen Reparaturkommandos nur an (ohne Ausführung).


## Setup Wizard (voll)
Der Wizard kann:
- Basis-Tools prüfen/installieren (`git`, `curl`, `node`, `npm`)
- Agent-CLIs prüfen/installieren (Claude/Codex/MiniMax)
- **separate OAuth/Device-Login-Flows pro Agent** starten (kein API-Key-Zwang)
- optional `z.ai` als API-basierten GLM-Coder/Fallback einrichten
- Rollen + YOLO-Flags speichern
- Boss-Rollenbrief erzeugen: `<workspace>/.coder/BOSS_ROLE.md`
- Modellwahl per Pfeiltasten für `MiniMax` und `z.ai`
- optionaler Modelltest für `MiniMax` und `z.ai`

Standard-Empfehlung im Wizard:
- Boss = `claude`
- Claude model = `claude-opus-4-6`
- Coder = `codex`
- Verifier = `minimax`
- Optional: `z.ai` als Coder/Fallback mit Modell `glm-5`, `glm-4.7` oder `glm-4.5`


## OpenClaw-ähnliches Setup-Modell
Der Wizard folgt jetzt einem OpenClaw-ähnlichen Ablauf pro Agent:
1) Runtime/CLI-Prüfung
2) Auth-Flow (OAuth/Device)
3) Post-Login-Probe (hard verification)
4) Persistierter Status (`oauthReady`)


Hinweis: Setup läuft standardmäßig im **strict mode**. Wenn nicht alle Agenten oauthReady sind, bricht der Wizard ab. Mit `--no-strict` ist partielles Setup erlaubt.


## Recovery bei Setup-Fehlern
Wenn ein Agent im Wizard fehlschlägt, wird nicht sofort hart abgebrochen.
Du kannst pro Agent:
- direkt erneut versuchen
- `coder doctor --fix` ausführen
- Hilfe durch einen bereits funktionierenden Agent anfordern (Handover mit Kontext + Terminal-Output)

Im strict mode muss am Ende trotzdem `oauthReady=true` für alle 3 Agenten erreicht sein.


## Terminal UI
Code-Coder nutzt eine Rich-basierte Terminal-UI für Wizard/Status/Dashboard.

```bash
coder status
coder dashboard --tail 80
coder doctor
```

Dashboard zeigt Agent-Health + Coder/Verifier Live-Logs in einer CLI-Ansicht.


## Interaktive TUI
```bash
coder tui
# Optionen
coder tui --tail 50 --refresh 0.5
```

Shortcuts in TUI:
- `q` = quit
- `r` = refresh
- `p` oder `Tab` = zwischen `Summary`, `Live Monitor` und `Review / Diff` wechseln
- `1` / `2` / `3` = Fokus je nach aktueller Seite
- `0` = alle Panels
- `v` = auf der Summary-Seite Human/Raw umschalten
- `G` = Git / Gitea Menü
- `h` = Hilfe-Seite
- `w` = startet den kompletten `coder code`-Lauf im Hintergrund
- `w` fragt jetzt optional direkt nach Parallelmodus, Worker-Pool und Max-Parallelität
- `W` = startet `coder code --warmup`
- `R` = startet `coder code --warmup-refresh`
- `B` = startet `coder benchmark --quick`
- `F` = startet `coder benchmark --full`
- `P` = fordert eine kontrollierte Pause am nächsten sicheren Stage-Übergang an
- `E` = Supervisor waehlt automatisch `resume`, `retry` oder `restart-loop`
- `e` = setzt vom letzten sicheren Punkt fort
- `y` = startet gezielt Boss, Coder oder Verifier eines Loops erneut
- `l` = startet den gewählten Loop komplett neu ab Boss-Dispatch
- `b` = startet nur die Boss-tmux-Session, ohne Coding-Loop
- `a` = an die laufende Boss-tmux-Session anhängen
- `x` = stoppt den aktuellen Code-Lauf und beendet die Boss-tmux-Session
- `D` = **Workspace Cleanup** – loescht Coder/, Verifier/, .coder/ und optional Projekt-Plan.md und Projekt.md
- `Y` = **Workspace Backup** – erstellt tar.gz Backup des Workspaces
- `T` = **Workspace Restore** – stellt Workspace aus tar.gz Backup wieder her
- `t` = Theme wechseln (dark/light)
- `o` = **Boss-Chat** – interaktiver Projekt-Dialog mit dem Boss (Rückfragen, Planung, Umsetzung)
- `K` = **Concept-Chat** – interaktiver Konzept-Chat mit dem Boss
- `O` = **Parallel-Code** – startet Parallelmodus mit Worker-Dialog
- `C` = Control Center Admin TUI
- `z` = Agent-Status anzeigen
- `Z` = Dashboard anzeigen
- `V` = Version anzeigen

Inhalte der drei Seiten:
- `Summary`: lesbare Zusammenfassungen von Coder, Verifier und Protokoll
- `Live Monitor`: Boss-, Coder- und Verifier-Live-Logs mit Scroll- und Suchfunktion
- `Review / Diff`: geänderte Dateien, Git-Diff/History und aktuelle `.coder`-Artefakte

Zusaetzlich zeigt die Summary-Seite ein Benchmark-Panel mit letztem Modus, Score, Zeitstempel und Kurzfazit. Der Benchmark kann direkt aus der TUI per `B` oder `F` gestartet werden.
Im Agent-Panel zeigt eine Ampel pro eingerichtetem Agent:
- gruen = arbeitet aktiv
- gelb = wartet, pausiert oder ist in Recovery
- rot = aktuell ungenutzt oder defekt/offline

### Boss-Chat (Taste `o`)

Der Boss-Chat ist ein interaktiver Dialog-Modus für die projektbasierte Zusammenarbeit mit dem Boss-Agent:

**Ohne Projekt.md:**
- Der Boss stellt dir systematisch Rückfragen (Technologie, Features, Constraints)
- Er schlägt eine Projektstruktur und Arbeitspakete vor
- Nach deiner Zustimmung startet die automatische Umsetzung

**Mit Projekt.md:**
- Der Boss analysiert deinen Plan und macht Verbesserungsvorschläge
- Er klärt Unklarheiten vor der Umsetzung
- Du kannst Anpassungen vornehmen, bevor der Code-Run startet

**Während der Entwicklung:**
- Stelle Fragen zum aktuellen Stand
- Gib Anweisungen für Änderungen
- Der Boss koordiniert die Coder- und Verifier-Agents

Beispiel: Starte `coder tui`, drücke `o`, und sag: "Ich will eine Flask-App für Todo-Listen". Der Boss wird Rückfragen stellen und dann mit der Umsetzung beginnen.

Run-Artefakte:
- jeder neue `coder code`-Lauf schreibt in einen eigenen Run unter `.coder/runs/<runId>/`
- das Projektprotokoll bleibt append-only in `Projekt-Plan.md`, `Projekt-Plan-2.md`, `Projekt-Plan-3.md` usw.; es wird nie zurückgesetzt oder gelöscht
- die Top-Level-Dateien `.coder/*_live.log` zeigen standardmäßig nur den aktuellen Run
- alte Runs bleiben unter `.coder/runs/` archiviert

Watchdog in der TUI:
- zeigt aktive Agenten
- markiert hängende (`stuck`) Läufe
- zeigt letzte Recovery-Aktion wie Retry oder Fallback
- zeigt bei aktiviertem Parallelmodus zusätzlich Worker-Zahl sowie Task- und Verifier-Queue im Project-Panel

Git / Gitea in der TUI:
- Repo-URL + Token einrichten
- `pull`, `commit`, `push`
- Branch wechseln oder neu anlegen
- Commit-Historie ansehen
- Schutz vor `pull` auf dirty tree mit Rückfrage


### Command Palette
In der TUI mit `:` öffnen. Beispiele:
- `doctor`
- `status`
- `attach`
- `boss`
- `stop`
- `git branch`
- `git history`
- `page review`
- `focus coder|verifier|protocol|all`


### TUI Persistente Settings
Die TUI speichert letzte Werte in `~/.coder/ui.json`:
- `tail`
- `refresh`
- `focus`
- `page`
- `view`
- `liveFocus`
- `liveScroll`
- `liveSearch`

In der Command Palette (`:`) zusätzlich:
- `tail 80`
- `refresh 0.5`
- `benchmark quick`
- `benchmark full`


Palette extras:
- `theme dark|light`
- `tail <n>`
- `refresh <seconds>`
- `page summary|live|review`
- `view human|raw`

Direkte Taste: `t` toggelt Theme.


## Config Export / Import

Wenn du denselben Coder-Stand auf mehreren LXCs oder VMs nutzen willst:

```bash
# nur Config + State
coder config --export ~/coder-config.json

# zusaetzlich Secrets wie API-Keys exportieren
coder config --export ~/coder-config.json --with-secrets

# auf einem anderen System importieren
coder config --import ~/coder-config.json
coder config --import ~/coder-config.json --with-secrets
```

Hinweise:
- ohne `--with-secrets` bleiben vorhandene Secrets auf dem Zielsystem unverändert
- mit `--with-secrets` werden auch `~/.coder/control_center/secrets.json` und `~/.coder/control_center/master.key` übertragen
- Export-Dateien mit Secrets solltest du wie Zugangsdaten behandeln


## Setup Wizard Notes (latest)
- Codex login default: `codex login --device-auth` (headless-safe)
- Claude läuft unter `root` standardmäßig mit `--permission-mode acceptEdits`, `--allowedTools Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS` und `--setting-sources user`
- der Boss hängt für Claude automatisch `.coder/BOSS_ROLE.md` als zusätzliche System-Prompt-Datei an
- `--dangerously-skip-permissions` bzw. `bypassPermissions` werden unter `root` bewusst nicht verwendet, weil die aktuelle Claude-CLI sie selbst blockiert
- MiniMax läuft im Wizard als **Claude-Provider-Modus** (kein eigener CLI-Login)
- MiniMax Base URL Standard: `https://api.minimax.io/anthropic`
- z.ai läuft im Wizard als **OpenAI-kompatibler HTTP-Provider** mit wählbarem GLM-Modell
- API-Key wird lokal in `~/.coder/control_center/secrets.json` gespeichert (chmod 600)
- Für `MiniMax` und `z.ai` gibt es einen Terminal-Modellpicker mit Pfeiltasten/Enter
- Der Wizard kann das gewählte z.ai-Modell direkt testen
- Bei `glm-5` und Provider-Fehler `404/429` wird `glm-4.7` als Wechsel vorgeschlagen
