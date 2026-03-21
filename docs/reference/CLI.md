# CLI-Referenz

Dieses Dokument ist das kompakte Nachschlagewerk fuer die wichtigsten `coder`-Kommandos.

## Allgemein

```bash
coder --help
coder version
coder completion bash
```

`coder version` zeigt SemVer plus Commit, z.B. `coder version: 2.0.0 (abc1234)`.

## Setup und Konfiguration

### `coder admin` (AI Control Center)

Das Control Center ist die **einzige** Schicht fuer Provider-Verwaltung.
Ohne eingerichtetes CC koennen `coder code` und `coder run` nicht starten.

```bash
coder admin              # CC TUI oeffnen
coder admin --setup      # Setup-Wizard direkt starten
```

Der Setup-Wizard fuehrt durch:
- Provider waehlen und authentifizieren (OAuth oder API-Key)
- Subscription und Agent konfigurieren
- Rollen zuweisen (boss/coder/verifier/fallback)
- Parallel-Coder optional einrichten

`coder setup --wizard` und `coder config --wizard` leiten auf `coder admin --setup` weiter.

### `coder config --export`

```bash
coder config --export ~/coder-config.json
coder config --export ~/coder-config.json --with-secrets
```

Mit `--with-secrets` werden auch `~/.coder/control_center/secrets.json` und
`~/.coder/control_center/master.key` in den Export aufgenommen.

### `coder config --import`

```bash
coder config --import ~/coder-config.json
coder config --import ~/coder-config.json --with-secrets
```

Der Import mit `--with-secrets` stellt diese Dateien ebenfalls wieder her.

## Projektstart

### `coder init`

```bash
coder init Projekt.md
coder init Projekt.md --no-live
coder init --wizard
```

Initialisiert den Workspace im Verzeichnis der `Projekt.md`.

## Ausfuehrung

### `coder code`

```bash
coder code
coder code --max-loops 3
coder code --no-live
coder code --warmup
coder code --warmup-refresh
coder code --parallel --max-parallel 2 --workers codex,zai
```

Startet den Boss-Coder-Verifier-Loop.
Optional startet vorher ein strukturierter Warm-up-Handshake fuer Coder, Verifier und Fallback.

Parallelmodus:
- `--parallel` aktiviert einen Worker-Pool fuer mehrere Coder-Aufgaben innerhalb eines Loops
- `--max-parallel` begrenzt die Zahl gleichzeitig laufender Worker
- `--workers` erlaubt Pools wie `3xcodex,2xzai` oder `codex,codex,zai`
- der Single-Coder-Modus bleibt Standard, wenn `--parallel` nicht gesetzt ist

### `coder run`

Alias fuer `coder code`.

### `coder benchmark`

```bash
coder benchmark --quick
coder benchmark --full
coder benchmark --quick --json
coder benchmark --full --project /pfad/zum/workspace
coder benchmark --full --no-probe
```

Fuehrt einen Konfigurations- und Laufzeit-Benchmark fuer den aktuellen Coder-Stand aus.

Quick-Modus:
- prueft die aktive Rollen-/Agent-Konfiguration
- fuehrt leichte Erreichbarkeits- und Dateisystemchecks aus
- eignet sich fuer schnelle Vorabpruefungen oder TUI-Nutzung

Full-Modus:
- erweitert den Bericht um zusaetzliche Zustands- und Dateisystempruefungen
- schreibt wie der Quick-Modus einen Report nach `~/.coder/benchmarks/`

Wichtige Optionen:
- `--json`: gibt das Ergebnis direkt als JSON aus
- `--project`: fuehrt projektbezogene Checks gegen einen bestimmten Workspace aus
- `--no-probe`: ueberspringt aktive Agent-Probes und bewertet nur vorhandene Konfiguration und lokale Zustandsdateien

Typische Nutzung:
- vor einem neuen Projektlauf
- nach Setup-/Config-Aenderungen
- als Basis fuer kuenftige `coder doctor`-Erweiterungen

### `coder recover`

```bash
coder recover
coder recover --max-loops 2 --no-live
coder recover --dry-run
```

Der Supervisor bewertet automatisch den aktuellen Zustand und waehlt selbst zwischen:
- `resume`
- `retry`
- `restart-loop`

### `coder pause`

```bash
coder pause
coder pause --reason "Bitte kurz anhalten"
```

Fordert eine kontrollierte Pause des aktuellen Runs an.
Die Pause wird am naechsten sicheren Stage-Uebergang angewendet, damit der Lauf konsistent resume-faehig bleibt.

### `coder resume`

```bash
coder resume
coder resume --max-loops 2 --no-live
```

Setzt einen unterbrochenen oder kontrolliert pausierten Lauf vom letzten sicheren Punkt fort.

### `coder retry`

```bash
coder retry boss
coder retry coder --loop 2 --no-live
coder retry verifier --loop 3
```

Startet gezielt einen Actor fuer den relevanten oder expliziten Loop erneut.

### `coder restart-loop`

```bash
coder restart-loop
coder restart-loop --loop 2 --no-live
```

Startet einen Loop erneut ab dem Boss-Dispatch.

## Boss-Session

### `coder boss`

Startet oder oeffnet die Boss-Session.

### `coder attach`

Haengt dich an die laufende Boss-Session.

### `coder stop`

Stoppt den aktuellen Run und die Boss-Session kontrolliert.

## Status und Diagnose

### `coder status`

Zeigt Projektstatus, Rollen und Laufzustand.

### `coder doctor`

```bash
coder doctor
coder doctor --fix
coder doctor --repair
coder doctor --repair --dry-run
```

Prueft Setup, Rollen, Provider, Logs und Laufumgebung.
Die Diagnose zeigt auch den aktuellen `Support Path`.

### `coder logs`

```bash
coder logs -n 120
```

Zeigt aktuelle Live-Logs.

### `coder agent-status`

```bash
coder agent-status coder --tail 200
coder agent-status verifier --tail 200
```

Zeigt Logs und Status einzelner Agenten.

## AI Control Center

### `coder admin` / `coder control`

```bash
coder admin                      # Control Center TUI starten (Alias für coder control)
code-coder-control               # eigenständiger Befehl nach Installation
coder control --setup            # Setup-Wizard direkt aufrufen
coder control --status           # Initialisierungsstatus anzeigen
coder control --providers        # Provider-Liste ausgeben
coder control --subscriptions    # Subscriptions ausgeben
coder control --agents           # Agenten ausgeben
coder control --quota            # Quota-Status ausgeben
coder control --audit            # Audit-Log ausgeben
```

Das AI Control Center ist die zentrale Verwaltungs- und Überwachungsschicht für alle AI-Provider, Subscriptions und Agenten. Es muss beim ersten Start initialisiert werden – Code-Coder 2.0 startet `code`/`run` nicht ohne eingerichtetes Control Center.

**Interaktive TUI** (7 Seiten):
- `1` – Dashboard: Systemstatus, Zusammenfassung
- `2` – Provider: Registry mit Integrations-Klassen
- `3` – Subscriptions: Zustandsmaschine, Health, letzte Sync
- `4` – Agenten: Rollen, Modelle, Zustände, Prioritäten
- `5` – Quota Monitor: Verbrauch, Reset-Zeiten (Europe/Berlin)
- `6` – Policies: Routing-Regeln und Trigger
- `7` – Audit Log: Ereignishistorie

Tastenkürzel: `1`–`7` Seite, `Tab`/`p` nächste Seite, `r` Aktualisieren, `s` Setup, `h`/`?` Hilfe, `q` Beenden.

## TUI und Dashboard

### `coder tui`

```bash
coder tui
coder tui --tail 80 --refresh 0.5
```

Startet die interaktive TUI.

### `coder dashboard`

Zeigt eine kompaktere Dashboard-Ansicht ohne interaktive TUI.

## Wartung

### `coder update --wizard`

Gefuehrtes Update fuer Repo, Workspace und Agenten.

### `coder uninstall --wizard`

Gefuehrte Deinstallation oder selektiver Rueckbau.

## Typische Kurzablauf-Kette

```bash
coder admin --setup                    # CC einrichten (Provider, Rollen, Parallel)
coder init Projekt.md --no-live        # Workspace initialisieren
coder code --max-loops 3 --no-live     # Boss-Coder-Verifier-Loop starten
coder doctor                           # Diagnose
```

## Weitere Handbuecher

- [Erste Schritte](../manuals/GETTING_STARTED.md)
- [Wizard-Kommandos](../manuals/WIZARDS.md)
- [TUI-Handbuch](../manuals/TUI.md)
- [Betrieb und Alltag](../manuals/OPERATIONS.md)
- [Troubleshooting](../manuals/TROUBLESHOOTING.md)
- [Support-Matrix](SUPPORT_MATRIX.md)
- [Migrationen](MIGRATIONS.md)
- [Release / E2E-Matrix](RELEASE.md)
