# Komplettanleitung: Code-Coder auf einem frischen Debian-Server einrichten

Diese Anleitung fuehrt dich Schritt fuer Schritt von einem leeren Debian-Server bis zu einem voll funktionsfaehigen Code-Coder-System. Nach den wenigen Shell-Kommandos fuer die Grundinstallation wird alles Weitere aus der TUI heraus erledigt — Setup, Konfiguration, Projekterstellung, Coding-Laeufe, Parallelmodus und Git-Integration.

Ausgangslage: Ein frisch aufgesetzter Debian-Server (Debian 12 Bookworm oder neuer). Kein `curl`, kein `git`, kein `python3-pip` installiert.

---

## Teil 1: Grundinstallation (Shell)

Dieser Teil ist der einzige, der zwingend in der Shell stattfindet. Danach wechselst du in die TUI und bleibst dort.

### 1.1 System aktualisieren

Melde dich als `root` an (oder verwende `sudo`):

```bash
apt-get update && apt-get upgrade -y
```

### 1.2 Grundpakete installieren

```bash
apt-get install -y \
  curl \
  git \
  python3 \
  python3-rich \
  python3-cryptography \
  tmux \
  bash-completion \
  jq \
  ca-certificates
```

Was diese Pakete tun:

| Paket                  | Zweck                                                   |
|------------------------|---------------------------------------------------------|
| `curl`                 | Download des Installers und von Claude Code             |
| `git`                  | Repo-Clone, Updates und Workspace-Verwaltung            |
| `python3`              | Laufzeitumgebung fuer Code-Coder                        |
| `python3-rich`         | TUI-Rendering (Panels, Tabellen, Farben)                |
| `python3-cryptography` | Fernet-Verschluesselung fuer Secrets (AES-128)          |
| `tmux`                 | Boss-Session-Management und Live-Monitoring             |
| `bash-completion`      | Tab-Completion fuer `coder`-Befehle                     |
| `jq`                   | JSON-Verarbeitung (optional, aber nuetzlich)            |
| `ca-certificates`      | TLS-Zertifikate fuer HTTPS-Verbindungen                 |

### 1.3 Benutzer anlegen (empfohlen)

Arbeite nicht dauerhaft als root:

```bash
adduser coder
usermod -aG sudo coder
su - coder
```

### 1.4 Code-Coder installieren

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash
```

Mit Terminal startet dieser Aufruf den interaktiven Installer-Wizard.
Die Profil-Auswahl nutzt Pfeiltasten plus Enter; Rueckfragen laufen direkt im Terminal.

Der Installer:
- klont das Repository nach `/opt/code-coder/`
- erstellt `/usr/local/bin/coder` und `/usr/local/bin/code-coder-control`
- installiert fehlende Runtime-Dependencies
- installiert Claude Code (`claude` CLI)
- installiert auf Wunsch auch die Codex CLI (`--with-codex`)
- richtet Bash-Completion ein

Hilfe und sichere Vorschau:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --help
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --interactive
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --non-interactive
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --dry-run --with-codex
```

Nuetzliche Installer-Modi:
- `--interactive`: Wizard explizit starten
- `--non-interactive`: Rueckfragen deaktivieren
- `--with-codex`: installiert/aktualisiert auch `@openai/codex`
- `--agents-only`: aktualisiert nur Agent-CLIs
- `--code-coder-only`: aktualisiert nur Code-Coder
- `--no-hard-reset`: bricht bei lokalen Aenderungen im Install-Checkout ab

Neue Shell starten damit `coder` im PATH ist:

```bash
exec bash
```

Pruefe:

```bash
coder version
```

### 1.5 Agent-CLIs installieren

Code-Coder orchestriert externe Agent-CLIs. Die CLIs muessen installiert sein — den **Login machst du spaeter bequem aus der TUI heraus** (der Setup-Wizard startet den OAuth-Flow automatisch).

**Claude CLI** (wird vom Installer bereits installiert — pruefe):

```bash
claude --version
```

Falls nicht vorhanden:

```bash
curl -fsSL https://claude.ai/install.sh | bash
exec bash
```

**Codex CLI** (optional, nur wenn du Codex/OpenAI als Coder nutzen willst):

```bash
codex --version
```

Falls nicht vorhanden:

```bash
sudo apt-get install -y nodejs npm
sudo npm install -g @openai/codex
```

Oder direkt ueber den Installer:

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | sudo bash -s -- --with-codex
```

Du brauchst hier noch **keinen Login und keinen API-Key** einzugeben. Das passiert alles spaeter im Setup-Wizard der TUI oder Admin-TUI — dort startet der OAuth-Flow automatisch, und du meldest dich einfach mit deinem bestehenden Claude Pro- oder ChatGPT Plus-Abo an.

**Alternativen:** Wenn du Codex nicht nutzen willst, kannst du im Wizard auch `claude` oder `zai` als Coder waehlen.

### 1.6 Projektordner vorbereiten

Lege das Verzeichnis fuer dein erstes Projekt an und erstelle eine `Projekt.md`:

```bash
mkdir -p ~/projekte/mein-projekt
cd ~/projekte/mein-projekt
```

```bash
cat > Projekt.md << 'EOF'
# Mein Projekt

Baue eine einfache REST-API mit Python und Flask.

## Ziel

Eine API die Notizen speichern, abrufen und loeschen kann.

## Anforderungen

- Startbar mit `python3 app.py`
- Daten in SQLite speichern
- Endpunkte: GET /notes, POST /notes, DELETE /notes/<id>
- JSON Ein- und Ausgabe
- requirements.txt mit allen Abhaengigkeiten

## Struktur

- app.py
- requirements.txt
- README.md

## Definition of Done

- Alle drei Endpunkte funktionieren
- Daten bleiben nach Neustart erhalten
- `python3 -m pytest` laeuft ohne Fehler
EOF
```

Die `Projekt.md` ist die zentrale Vorgabe fuer den Boss. Je klarer diese Datei, desto besser funktioniert der gesamte Loop.

---

## Teil 2: Alles aus der TUI heraus

Ab jetzt arbeitest du in der TUI. Starte sie:

```bash
coder tui
```

Du landest auf der **Summary-Seite**. Die TUI hat drei Hauptseiten (wechseln mit `p` oder `Tab`):

| Seite     | Inhalt                                               |
|-----------|------------------------------------------------------|
| Summary   | Projektstatus, Rollen, Agent-Ampel, Parallel-Status  |
| Live      | Echtzeit-Logs von Boss, Coder und Verifier           |
| Review    | Geaenderte Dateien, Git-Diff, Artefakte              |

Druecke `h` fuer die integrierte Hilfe mit allen Tastenkuerzeln.

---

### 2.1 Setup-Wizard starten

Druecke **`g`** in der TUI.

Der Setup-Wizard fuehrt dich durch:

1. **Agenten einrichten** — Welche Agent-CLIs sind vorhanden?
   - `claude` (Orchestrierung und Code-Generierung)
   - `codex` (OpenAI Codex fuer Coding-Aufgaben)
   - `minimax` (Verifikation und Code-Review)
   - `zai` (Zhipu AI als Coder oder Fallback)
   - experimentelle Provider: `kimi`, `grok`, `gemini`, `openrouter`

2. **API-Keys und Logins** — Pro Agent
   - OAuth-Logins werden direkt durchgefuehrt
   - API-Keys eingeben (werden mit Fernet AES-128 verschluesselt in `~/.coder/control_center/secrets.json` gespeichert)

3. **Modelle waehlen** — Pro Agent das bevorzugte Modell
   - Claude: `claude-opus-4-6`
   - Codex: `codex-mini`
   - MiniMax: `MiniMax-M2`
   - z.ai: `glm-4.5`

4. **Rollen zuweisen** — Wer macht was?
   - Boss (plant und koordiniert): `claude`
   - Coder (schreibt Code): `codex` oder `zai`
   - Verifier (prueft Ergebnisse): `minimax`

5. **Fallback setzen** — Optionaler Ersatz-Coder
   - z.B. `zai` als Fallback wenn Codex Rate-Limits erreicht

Empfohlener Stable Path:

| Rolle     | Agent    | Modell          |
|-----------|----------|-----------------|
| Boss      | claude   | claude-opus-4-6 |
| Coder     | codex    | codex-mini      |
| Verifier  | minimax  | MiniMax-M2      |
| Fallback  | zai      | glm-4.5         |

Nach dem Wizard landest du zurueck in der TUI. Die Summary-Seite zeigt jetzt die eingerichteten Rollen und den Support-Pfad.

---

### 2.2 Doctor-Check

Druecke **`d`** in der TUI.

Der Doctor prueft:
- Konfiguration vorhanden und gueltig
- Workspace gesetzt
- Rollen korrekt vergeben
- Agent-CLIs erreichbar
- OAuth-/API-Logins aktiv
- Provider-Health (API-Erreichbarkeit)
- Parallel-Konfiguration konsistent

Erwartete Ausgabe bei korrektem Setup:

```
# coder doctor
app.version: 2.4.0
config.version: 2
workspace: ~/projekte/mein-projekt | OK
roles: boss=claude coder=codex verifier=minimax | OK
agent.claude: cmd=claude oauthReady=true | OK
agent.codex: cmd=codex oauthReady=true | OK
agent.minimax: api health OK | OK
```

Falls Probleme auftauchen, gibt der Doctor konkrete Reparaturhinweise. Du kannst diese direkt umsetzen, indem du mit `g` (Setup) oder `c` (Config) den jeweiligen Wizard oeffnest.

Druecke `Enter`, dann bist du zurueck in der TUI.

---

### 2.3 Projekt initialisieren

Druecke **`i`** in der TUI.

Der Init-Wizard:
- fragt nach der `Projekt.md` (oder findet sie automatisch im Workspace)
- liest die Anforderungen
- verwendet das Verzeichnis als Workspace
- erzeugt die interne Steuerstruktur:
  - `.coder/` (Steuerdateien, Loop-State, Artefakte)
  - `Coder/` (Boss-Assignment, Coder-Kontext)
  - `Verifier/` (Verifier-Kontext)
  - `Projekt-Plan.md` (append-only Projektprotokoll)

Nach dem Init zeigt die Summary-Seite den Projektstatus, den aktiven Plan und die Rollen.

---

### 2.4 Ersten Coding-Lauf starten

Druecke **`w`** in der TUI.

Die TUI fragt:
1. **Max Loops** — Wie viele Boss-Coder-Verifier-Zyklen? Fuer den Erstlauf empfohlen: `2`
2. **Parallelmodus** — Aktivieren? Fuer den Erstlauf: `n` (nein)

Was in jedem Loop passiert:
1. **Boss** analysiert den Projekt-Plan und waehlt das naechste Arbeitspaket
2. **Coder** setzt das Arbeitspaket im Workspace um
3. **Verifier** prueft die Umsetzung auf Korrektheit und Vollstaendigkeit
4. **Boss** reviewt das Ergebnis und entscheidet: `continue`, `blocked` oder `done`

Waehrend der Lauf im Hintergrund arbeitet:
- wechsle mit **`p`** auf die **Live-Seite** und beobachte Boss, Coder und Verifier in Echtzeit
- auf der Live-Seite fokussierst du mit `1` (Boss), `2` (Coder), `3` (Verifier) oder `0` (alle)
- scrolle mit `k`/`j` (hoch/runter) oder `[`/`]` (seitenweise) durch die Logs
- suche mit `/` nach bestimmten Begriffen im Live-Log

Wenn der Lauf fertig ist, wechsle mit **`p`** auf die **Review-Seite**:
- `1` zeigt geaenderte Dateien
- `2` zeigt den Git-Diff
- `3` zeigt die Artefakte des Runs

---

### 2.5 Ergebnis pruefen und weiterlaufen

Auf der Summary-Seite siehst du:
- **Projektstatus**: `idle`, `running`, `blocked` oder `done`
- **Aktiver Loop**: welcher Zyklus gerade laeuft oder zuletzt lief
- **Offene Punkte**: was der Boss als naechstes plant

Moegliche naechste Aktionen in der TUI:

| Taste | Aktion                                              |
|-------|-----------------------------------------------------|
| `w`   | Neuen Code-Lauf starten (fragt Loops und Parallel)  |
| `d`   | Doctor-Check ausfuehren                              |
| `s`   | Detailstatus anzeigen                                |
| `v`   | Zwischen `human` (lesbar) und `raw` (JSON) wechseln |

Falls der Boss `blocked` meldet:
- `E` fuer Auto-Recovery (Supervisor entscheidet automatisch)
- `e` fuer Resume vom letzten sicheren Punkt
- `y` fuer gezielten Retry eines Actors (boss, coder oder verifier)
- `l` fuer kompletten Loop-Neustart

---

### 2.6 Konfiguration aendern

Druecke **`c`** in der TUI.

Der Config-Wizard erlaubt:
- Agenten aktivieren, deaktivieren oder wechseln
- Modelle aendern
- Rollen neu zuweisen
- API-Keys aktualisieren
- Fallback-Coder setzen oder aendern
- **Parallelmodus konfigurieren:**
  - Parallelbetrieb aktivieren/deaktivieren
  - Worker-Pool definieren (z.B. `2xcodex,zai`)
  - Max parallele Coder setzen (1-5)
  - Verifier Backlog Schwellwert

---

### 2.7 Parallelmodus nutzen

Fuer groessere Projekte mit mehreren unabhaengigen Arbeitspaketen. Zwei Wege:

**Weg A: Beim Code-Lauf direkt**

Druecke **`w`** — die TUI fragt nach dem Parallelmodus:
- Parallel aktivieren? `y`
- Max Worker: z.B. `3`
- Worker-Pool: z.B. `2xcodex,zai`
- Dry-Run? `n`

Oder druecke **`O`** fuer einen dedizierten Parallel-Run.

**Weg B: Ueber die Command Palette**

Druecke **`:`** und tippe:

```
code 3 parallel max-parallel=3 workers=2xcodex,zai
```

Das startet 3 Loops mit 3 parallelen Workern (2x Codex + 1x z.ai).

**Weg C: Dauerhaft in der Config**

Druecke **`c`** und konfiguriere den Parallelmodus im Config-Wizard.

Empfohlene Konfigurationen:

| Konfiguration     | Worker-Spec        | Empfehlung                        |
|-------------------|--------------------|-----------------------------------|
| Standard (Single) | `codex`            | Stabil, fuer die meisten Projekte |
| 2 Worker          | `2xcodex`          | Stabil, schneller                 |
| 2 Worker gemischt | `codex,zai`        | Gut bei Codex-Rate-Limits         |
| 3 Worker          | `2xcodex,zai`      | Maximum empfohlen fuer Codex      |
| 5 Worker          | `3xcodex,2xzai`    | Nur fuer sehr grosse Projekte     |

Alle Worker teilen sich die eingerichteten Zugangsdaten. Kein Mehrfach-Login noetig.

Waehrend eines Parallel-Laufs zeigt die Summary-Seite:
- Anzahl aktiver Worker
- Status pro Worker (`coder-1=codex:running`, `coder-2=zai:idle`)
- Verifier-Queue-Laenge (VQ)
- Verifier-Backlog-Warnung bei Rueckstau

Der Verifier laeuft immer sequenziell — auch im Parallelmodus. Der `verifierBacklogThreshold` kontrolliert, wann das System die Zahl paralleler Coder automatisch drosselt.

---

### 2.8 Git-Integration

Druecke **`G`** in der TUI. Das Git-Menue oeffnet sich:

```
== Git / Gitea Menu ==

1. Repo URL + Token einrichten
2. Git Status
3. Pull
4. Commit
5. Push
6. Branch wechseln / anlegen
7. History
```

**Ersteinrichtung (Menue 1):**
- Repo-URL eingeben (z.B. `https://dein-gitea.de/user/repo.git`)
- Branch waehlen (Standard: `main`)
- Auth-Token eingeben (wird verschluesselt gespeichert)
- Falls kein Git-Repo existiert, wird `git init` angeboten

**Typischer Workflow nach einem Coding-Lauf:**
1. `G` -> `2` (Status pruefen — welche Dateien haben sich geaendert?)
2. `G` -> `4` (Commit — Commit-Message eingeben)
3. `G` -> `5` (Push — auf Remote hochladen)

**Branch-Verwaltung (Menue 6):**
- Zeigt alle lokalen und Remote-Branches
- Wechselt zu einem bestehenden Branch
- Oder legt einen neuen Branch an
- Warnt bei dirty working tree

---

### 2.9 AI Control Center (Admin-TUI)

Das Control Center verwaltet Provider, Subscriptions, Quota und Policies auf einer tieferen Ebene. Du erreichst es auf zwei Wegen:

**Aus der Shell:**

```bash
coder admin
# oder:
code-coder-control
```

**Oder als eigenstaendige TUI** neben der Haupt-TUI.

Die Admin-TUI hat sieben Seiten:

| Taste | Seite         | Inhalt                                        |
|-------|---------------|-----------------------------------------------|
| `1`   | Dashboard     | Systemstatus, SystemMode (READY/DEGRADED/BLOCKED) |
| `2`   | Provider      | Registrierte AI-Provider und Integrations-Klassen  |
| `3`   | Subscriptions | Zugangsdaten, Health-Status, Validierung      |
| `4`   | Agenten       | Rollen, Modelle, Zustaende, Prioritaeten      |
| `5`   | Quota         | Verbrauch, Reset-Zeiten, Trust-Level          |
| `6`   | Policies      | Routing-Regeln und Trigger                     |
| `7`   | Audit Log     | Letzte 50 Ereignisse (Login, Quota, Fehler)   |

Tasten in der Admin-TUI:
- `1`-`7`: Seite direkt anspringen
- `Tab` / `p`: naechste Seite
- `r`: Daten manuell neu laden (Auto-Refresh alle 30s)
- `s`: Setup-Wizard starten (Provider + Subscription + Agent)
- `h` / `?`: Hilfe
- `q`: beenden

**Setup-Wizard in der Admin-TUI (Taste `s`):**

Der Wizard erkennt automatisch, welche Authentifizierung der gewahlte Provider braucht:

| Provider                | Auth-Methode      | Was passiert                                   |
|-------------------------|-------------------|------------------------------------------------|
| Anthropic / Claude      | OAuth / CLI-Login | Startet `claude` — du loggst dich mit deinem **Pro-/Team-/Enterprise-Abo** ein. Kein API-Key noetig. |
| OpenAI / ChatGPT        | OAuth / API-Key   | Wahlweise: CLI-Login via `codex login --device-auth` mit **Plus-/Pro-/Team-Abo** oder API-Key eingeben. |
| MiniMax                 | API-Key           | API-Key eingeben (wird verschluesselt gespeichert) |
| z.ai / GLM              | API-Key           | API-Key eingeben                                |
| Kimi, Gemini, Grok      | API-Key           | API-Key eingeben                                |

Fuer OAuth-Provider:
1. Der Wizard startet die CLI (z.B. `claude` oder `codex login --device-auth`)
2. Du authentifizierst dich ueber den Browser mit deinem bestehenden Abo
3. Der Wizard prueft danach automatisch, ob der Login erfolgreich war
4. Bei Erfolg: Provider ist sofort einsatzbereit — kein API-Key noetig

Am Ende fragt der Wizard, ob du einen weiteren Provider einrichten willst. So kannst du z.B. erst Claude als Boss und dann Codex als Coder in einem Durchgang einrichten.

Das Dashboard zeigt den **SystemMode**:
- **READY** — Alles funktioniert, Agent-Ausfuehrung erlaubt
- **DEGRADED** — Initialisiert, aber Credentials fehlen oder ungueltig. Agent-Laeufe sind weiter moeglich, aber nur mit Warnung und hoeherem Fehlerrisiko
- **BLOCKED** — Nicht initialisiert. Setup-Wizard noetig

---

### 2.10 Warm-up und Benchmark

Vor einem grossen Lauf kannst du die Agent-Kette testen:

**Warm-up (Taste `W`):**
- Fuehrt einen strukturierten Handshake mit Coder, Verifier und Fallback durch
- Prueft ob alle Agenten erreichbar und funktionsfaehig sind
- Startet danach automatisch den Code-Lauf

**Warm-up Refresh (Taste `R`):**
- Erzwingt einen frischen Handshake (auch wenn ein vorheriger noch gueltig ist)
- Nuetzlich nach Konfigurationsaenderungen

**Benchmark Quick (Taste `B`):**
- Schneller Gesundheits- und Konfigurations-Check
- Ergebnis im Benchmark-Panel auf der Summary-Seite

**Benchmark Full (Taste `F`):**
- Erweiterter Benchmark-Lauf mit Provider-Probes
- Detailliertes Ergebnis unter `~/.coder/benchmarks/`

---

### 2.11 Weitere Wizards und Steuerung

Alle wichtigen Aktionen erreichbar per Tastendruck:

| Taste | Aktion                                                  |
|-------|---------------------------------------------------------|
| `g`   | Setup-Wizard (Agenten, Logins, Rollen)                  |
| `i`   | Init-Wizard (Projekt initialisieren)                    |
| `c`   | Config-Wizard (Konfiguration aendern, Parallel-Setup)   |
| `u`   | Update-Wizard (Code-Coder und Agenten aktualisieren)    |
| `n`   | Uninstall-Wizard (saubere Deinstallation)               |
| `w`   | Code-Lauf starten (fragt Loops, Parallel, Dry-Run)      |
| `O`   | Parallel-Run starten                                    |
| `W`   | Warm-up + Code-Lauf                                     |
| `R`   | Warm-up Refresh + Code-Lauf                             |
| `B`   | Benchmark Quick                                         |
| `F`   | Benchmark Full                                          |
| `K`   | Concept-Chat (interaktive Projektplanung mit dem Boss)  |
| `P`   | Pause anfordern (greift am naechsten sicheren Punkt)    |
| `E`   | Auto-Recovery (Supervisor entscheidet)                  |
| `e`   | Resume vom letzten sicheren Punkt                       |
| `y`   | Retry eines bestimmten Actors (boss/coder/verifier)     |
| `l`   | Loop komplett neu starten                               |
| `b`   | Nur Boss-Session starten                                |
| `a`   | An laufende Boss-Session anhaengen (tmux attach)        |
| `x`   | Laufenden Run und Boss-Session stoppen                  |
| `d`   | Doctor-Check                                            |
| `s`   | Detailstatus                                            |
| `z`   | Agent-Status (boss/coder/verifier einzeln)              |
| `Z`   | Dashboard                                               |
| `V`   | Versionsinformation                                     |
| `G`   | Git-Menue (Repo, Status, Commit, Push, Pull, Branch)    |
| `v`   | Human/Raw-Ansicht umschalten                            |
| `t`   | Theme wechseln (dark/light)                             |
| `h`   | Hilfe anzeigen/ausblenden                               |
| `:`   | Command Palette (freie Eingabe)                         |
| `q`   | TUI beenden                                             |

---

### 2.12 Command Palette

Druecke **`:`** fuer die Command Palette. Hier kannst du beliebige Befehle als Text eingeben:

```
code 3                                  # 3 Loops starten
code 2 parallel workers=codex,zai       # Parallel-Lauf
code 1 warmup                           # Warm-up + Lauf
code 1 dry-run                          # Dry-Run (keine Aenderungen)
benchmark quick                         # Benchmark
benchmark full                          # Voller Benchmark
pause Warte auf Review                  # Pause mit Grund
recover 1                               # Recovery mit 1 Loop
resume 1                                # Resume mit 1 Loop
retry verifier 2                        # Verifier in Loop 2 wiederholen
restart-loop 2                          # Loop 2 komplett neu
git status                              # Git-Status
git commit                              # Git-Commit
git push                                # Git-Push
git branch                              # Branch wechseln
git history                             # Git-History
page summary                            # Auf Summary wechseln
page live                               # Auf Live wechseln
page review                             # Auf Review wechseln
focus boss                              # Boss-Panel fokussieren
focus coder                             # Coder-Panel fokussieren
focus verifier                          # Verifier-Panel fokussieren
```

---

## Teil 3: Typische Workflows

### Erster Lauf auf einem neuen Server

```
Shell:
  apt-get install ... (Grundpakete)
  curl ... | sudo bash (Installer)
  mkdir ~/projekte/app && cd ~/projekte/app
  (Projekt.md erstellen)
  coder tui

TUI:
  g     -> Setup-Wizard: Claude als Boss einrichten (OAuth-Login startet automatisch)
  g     -> Setup-Wizard: Codex als Coder einrichten (Device-Auth startet automatisch)
  d     -> Doctor-Check (alles gruen?)
  i     -> Projekt initialisieren
  w     -> Code-Lauf starten (2 Loops)
  p     -> Live-Seite beobachten
  p     -> Review-Seite pruefen
  G->4  -> Git Commit
  G->5  -> Git Push

Alternativ ueber Admin-TUI:
  coder admin
  s     -> Setup-Wizard (macht dasselbe wie 'g' in der Haupt-TUI)
```

### Paralleler Lauf fuer ein grosses Projekt

```
TUI:
  c     -> Config-Wizard: Parallel aktivieren, Pool=2xcodex,zai
  w     -> Code-Lauf: 3 Loops, Parallel=y
  p     -> Live-Seite: Worker beobachten
          1/2/3 -> einzelne Worker fokussieren
  p     -> Review-Seite: Aenderungen pruefen
  d     -> Doctor-Check
```

### Recovery nach einem Problem

```
TUI:
  s     -> Status lesen (was ist passiert?)
  d     -> Doctor-Check (wo liegt das Problem?)
  E     -> Auto-Recovery (Supervisor entscheidet)
          oder:
  y     -> Retry: z.B. "verifier 2" (Verifier in Loop 2 wiederholen)
  l     -> Restart-Loop: ganzen Loop neu aufbauen
  e     -> Resume: vom letzten sicheren Punkt weitermachen
```

### Konfiguration aendern waehrend eines Projekts

```
TUI:
  c     -> Config-Wizard
          - Modell wechseln
          - Coder austauschen
          - Parallel-Pool anpassen
          - API-Key erneuern
  d     -> Doctor-Check (neue Config gueltig?)
  W     -> Warm-up + neuer Lauf (testet neue Config)
```

---

## Haeufige Probleme

### `coder: command not found`

```bash
exec bash
# oder
export PATH="/usr/local/bin:$PATH"
```

### `claude: command not found`

```bash
curl -fsSL https://claude.ai/install.sh | bash
exec bash
```

### `codex: command not found`

```bash
sudo apt-get install -y nodejs npm
sudo npm install -g @openai/codex
```

### TUI startet nicht (`Rich TUI unavailable`)

```bash
sudo apt-get install -y python3-rich
```

### Doctor meldet `oauthReady false`

Agent-Login ist abgelaufen oder wurde nie durchgefuehrt. In der TUI **`g`** druecken — der Setup-Wizard startet den OAuth-Flow automatisch (Claude Pro, ChatGPT Plus usw.). Alternativ in der Admin-TUI (`coder admin`) **`s`** druecken.

### Doctor meldet `config missing`

Setup wurde noch nie durchgefuehrt. In der TUI **`g`** druecken fuer den Setup-Wizard.

### Doctor meldet `workspace missing`

Projekt wurde noch nicht initialisiert. In der TUI **`i`** druecken fuer den Init-Wizard.

### SystemMode ist DEGRADED (Admin-TUI)

Credentials fehlen oder sind ungueltig. In der Admin-TUI (`coder admin`) **`s`** druecken und Provider-Zugangsdaten einrichten oder erneuern.

### Parallel-Worker blockiert (Rate-Limit)

Der betroffene Worker-Result wird als `blocked` markiert. Der Boss erkennt das im naechsten Loop und dispatcht die nicht umgesetzten Tasks erneut. Empfehlung: weniger parallele Worker oder gemischten Pool verwenden (z.B. `codex,zai` statt `3xcodex`).

### Secrets-Verschluesselung: Master Key

Code-Coder verschluesselt API-Keys mit Fernet (AES-128). Der Master Key wird automatisch in `~/.coder/control_center/master.key` erzeugt. Optional per Umgebungsvariable:

```bash
export CODE_CODER_SECRET_KEY="dein-base64-fernet-key"
```

---

## Naechste Schritte

- [TUI-Handbuch](TUI.md) — Panels, Tasten und Workflows im Detail
- [Wizard-Kommandos](WIZARDS.md) — Setup, Init, Config, Update, Uninstall
- [Betrieb und Alltag](OPERATIONS.md) — Status, Stop, Recovery, Updates
- [Parallel-Sessions](../parallel-session-sharing.md) — Session-Sharing und Provider-Limits
- [CLI-Referenz](../reference/CLI.md) — Alle Befehle fuer die Shell
- [Support-Matrix](../reference/SUPPORT_MATRIX.md) — Offizielle Agenten-Kombinationen
- [Troubleshooting](TROUBLESHOOTING.md) — Weitere Problemloesungen
