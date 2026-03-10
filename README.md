# Code-Coder

**Code-Coder** ist ein rollenbasierter Vibe-Coding-Orchestrator für lokale Agent-CLIs (Boss/Coder/Verifier), mit Live-Session, append-only Projektprotokoll und wiederaufnehmbaren Workflows.

---

## Features

- Rollenmodell: **Boss / Coder / Verifier**
- `coder init <datei.md>`: Boss-getriebene Initialisierung im Verzeichnis der Projektdatei
- `coder code` / `coder run`: Boss→Coder→Verifier→Boss-Loops
- Optionaler z.ai-Coder/Fallback mit wählbarem GLM-Modell
- Persistente Live-Boss-Session via tmux (`boss`, `attach`, `stop`)
- JSON-orientierte Agent-Ausgaben (deterministischer)
- Append-only Journal: `Projekt-Plan.md`
- Installer mit Upgrade-Funktion (erneuter Run = Update)
- `coder doctor` für System-/Setup-Checks
- Bash-Completion für `coder<TAB><TAB>` plus eingebaute CLI-Kurzerklärungen via `--help`

---

## Installation

### One-liner (Install + Update)

```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash
```

Was passiert:
- clone/update nach `/opt/code-coder`
- symlink `/usr/local/bin/coder`

Danach:
```bash
coder --help
coder completion bash
```

---

## Quickstart

```bash
coder setup --wizard
# optional: partial setup erlauben
coder setup --wizard --no-strict
coder init --wizard
coder update --wizard
coder config --wizard
coder uninstall --wizard
coder completion bash
coder init Projekt.md
coder code
```

Optional ohne Live-Einstieg:
```bash
coder init Projekt.md --no-live
coder code --no-live
```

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
- optional Codex-Modell
- YOLO-Flags je Agent
- Rollenverteilung mit Validierung
- Modellwahl per Pfeiltasten für `MiniMax` und `z.ai`
- Optional: Modelltest für `MiniMax` und `z.ai`
- Optional: `z.ai` als Coder oder Fallback-Coder per API-Key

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
```
- `workspace`: Projekt-Workspace neu initialisieren
- `coder`: Repo auf `origin/main` aktualisieren
- `agents`: globale Agent-CLIs per `npm -g` aktualisieren
- `all`: kombiniert alle Schritte

### Config
```bash
coder config --wizard
coder config --wizard --no-strict
```
- Agents nachträglich aktivieren/deaktivieren
- Logins und API-Keys neu eintragen
- Modelle für `claude`, `codex`, `MiniMax` und `z.ai` ändern
- Rollen und Fallback neu setzen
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

### Code / Run
```bash
coder code [--max-loops 3] [--no-agents] [--no-live]
coder run  [--max-loops 3] [--no-agents] [--no-live]
```
- führt pro Loop den Ablauf Boss Dispatch → Coder → Verifier → Boss Review aus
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

### Status
```bash
coder status
coder logs -n 120
coder agent-status coder --tail 200
coder agent-status verifier --tail 200
coder doctor
coder completion bash
```

`coder completion bash` gibt das Bash-Completion-Skript aus, damit nach `coder` per Doppeltab passende Unterbefehle und Standardoptionen vorgeschlagen werden.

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
- `1` = Coder log focus
- `2` = Verifier log focus
- `3` = Protokoll focus
- `0` = alle Panels


### Command Palette
In der TUI mit `:` öffnen. Beispiele:
- `doctor`
- `status`
- `attach`
- `boss`
- `stop`
- `focus coder|verifier|protocol|all`


### TUI Persistente Settings
Die TUI speichert letzte Werte in `~/.coder/ui.json`:
- `tail`
- `refresh`
- `focus`

In der Command Palette (`:`) zusätzlich:
- `tail 80`
- `refresh 0.5`


Palette extras:
- `theme dark|light`
- `tail <n>`
- `refresh <seconds>`

Direkte Taste: `t` toggelt Theme.


## Setup Wizard Notes (latest)
- Codex login default: `codex login --device-auth` (headless-safe)
- MiniMax läuft im Wizard als **Claude-Provider-Modus** (kein eigener CLI-Login)
- MiniMax Base URL Standard: `https://api.minimax.io/anthropic`
- z.ai läuft im Wizard als **OpenAI-kompatibler HTTP-Provider** mit wählbarem GLM-Modell
- API-Key wird lokal in `~/.coder/secrets.env` gespeichert (chmod 600)
- Für `MiniMax` und `z.ai` gibt es einen Terminal-Modellpicker mit Pfeiltasten/Enter
- Der Wizard kann das gewählte z.ai-Modell direkt testen
- Bei `glm-5` und Provider-Fehler `404/429` wird `glm-4.7` als Wechsel vorgeschlagen
