# Code-Coder

**Code-Coder** ist ein rollenbasierter Vibe-Coding-Orchestrator für lokale Agent-CLIs (Boss/Coder/Verifier), mit Live-Session, append-only Projektprotokoll und wiederaufnehmbaren Workflows.

---

## Features

- Rollenmodell: **Boss / Coder / Verifier**
- `coder init <datei.md>`: Boss-getriebene Initialisierung im Verzeichnis der Projektdatei
- `coder code` / `coder run`: Boss→Coder→Verifier→Boss-Loops
- Optionaler Fallback-Coder via `z.ai` / `GLM-5` über die Codex-CLI
- Persistente Live-Boss-Session via tmux (`boss`, `attach`, `stop`)
- JSON-orientierte Agent-Ausgaben (deterministischer)
- Append-only Journal: `Projekt-Plan.md`
- Installer mit Upgrade-Funktion (erneuter Run = Update)
- `coder doctor` für System-/Setup-Checks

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
```

---

## Quickstart

```bash
coder setup --wizard
# optional: partial setup erlauben
coder setup --wizard --no-strict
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

### Setup
```bash
coder setup --wizard
# optional: partial setup erlauben
coder setup --wizard --no-strict
```
Konfiguriert:
- Workspace
- Agent-Kommandos (Claude/Codex/MiniMax)
- Claude-Modell (Standard: `claude-opus-4-6`)
- YOLO-Flags je Agent
- Rollenverteilung (boss/coder/verifier)
- Optional: `z.ai`-Fallback-Coder über Codex-Profil + API-Key

Empfohlene Rollen:
- Boss: `claude` (Claude Code mit Modell `claude-opus-4-6`)
- Coder: `codex`
- Verifier: `minimax`
- Fallback-Coder: `zai` (`glm-5`) wenn eingerichtet

### Init
```bash
coder init <anforderung.md> [--no-agents] [--no-live]
```
- liest Anforderungen
- nutzt das Verzeichnis der angegebenen Datei als Projekt-Workspace
- erzeugt Steuerstruktur:
  - `Coder/AGENTS.md`
  - `Coder/BOSS_ASSIGNMENT.md`
  - `Coder/BOSS_PLAN.md`
  - `Coder/BOSS_RAW_OUTPUT.md`
  - `Verifier/MiniMax.md`
  - `.coder/*`

### Code / Run
```bash
coder code [--max-loops 3] [--no-agents] [--no-live]
coder run  [--max-loops 3] [--no-agents] [--no-live]
```
- führt pro Loop den Ablauf Boss Dispatch → Coder → Verifier → Boss Review aus
- nutzt bei Coder-Fehlern optional den konfigurierten Fallback-Coder `zai`
- schreibt alle Outputs nach `.coder/`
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
```

`coder doctor` prüft u.a.:
- Config vorhanden
- Agent-Commands verfügbar
- Rollen gültig
- lastProjectRoot vorhanden
- Protokoll/Logs vorhanden
- Boss-tmux-Session Status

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
   - Boss: Planung/Steuerung, empfohlen `claude` mit `claude-opus-4-6`
   - Coder: Umsetzung
   - Verifier: Qualitätssicherung
   - Optional: `z.ai` als Fallback-Coder für Codex-Ausfälle
4. Für reproduzierbare Läufe `Projekt-Plan.md` im Projekt behalten.
5. Nach Updates immer `coder doctor` laufen lassen.

---

## Update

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
- optional `z.ai` / `GLM-5` als Codex-Provider-Fallback einrichten
- Rollen + YOLO-Flags speichern
- Boss-Rollenbrief erzeugen: `<workspace>/.coder/BOSS_ROLE.md`

Standard-Empfehlung im Wizard:
- Boss = `claude`
- Claude model = `claude-opus-4-6`
- Coder = `codex`
- Verifier = `minimax`
- Optional: Fallback-Coder = `zai` mit Modell `glm-5`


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
- z.ai läuft im Wizard als **Codex-Provider-Profil** mit Modell `glm-5`
- API-Key wird lokal in `~/.coder/secrets.env` gespeichert (chmod 600)
- Das z.ai-Codex-Profil wird in `~/.codex/config.toml` als verwalteter Block hinterlegt
- Wizard nutzt nach Möglichkeit `whiptail` (Pfeiltasten/Enter UI)
