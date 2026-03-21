# Code-Coder Optimierungsnotizen

Stand: 2026-03-21

Diese Notiz basiert auf dem aktuellen Workspace-Zustand waehrend laufender Aenderungen.
Im Arbeitsbaum liegen bereits uncommittete Anpassungen in `coder/control_center/setup.py`, `coder/control_center/registry.py`, `coder/control_center/credentials.py` sowie ein neues `pyproject.toml`.

## Aktueller Kurzstatus

- `python3 -m pytest tests/test_config.py tests/test_control_center.py tests/test_benchmark.py tests/benchmark/test_snapshot.py tests/test_tui.py -q` ist gruen.
- `python3 -m pytest tests/test_orchestrator.py tests/test_adapters.py tests/test_parallel.py tests/test_wizard.py -q` ist gruen.
- `python3 -m pytest tests/test_e2e_flow.py -q` hat aktuell noch genau 1 Fail:
  - `tests/test_e2e_flow.py:503` (`test_run_applies_pause_request_on_safe_stage_boundary`)
  - Ursache: `coder/orchestrator.py:5576` ruft `_ensure_cc_gate()` auf, das im Test nicht gemockt wird und hart an `ensure_cc_or_fail()` haengt.
- `pytest -q` scheitert weiterhin bereits bei der Collection mit `ModuleNotFoundError: No module named 'coder'`.

## Bereits sichtbar behobene oder angegangene Punkte

- `coder/control_center/setup.py`
  - `access_type` wird jetzt korrekt mit `AccessType.OAUTH if AccessType.OAUTH in provider.auth_types else AccessType.API_KEY` gesetzt.
  - bestehende Agenten werden beim erneuten Setup aktualisiert statt starr wiederverwendet.
  - bestehende Subscription wird wiederverwendet, wenn `subscription_name` und `provider_id` identisch sind.
- `coder/control_center/setup.py:636`
  - fuer erfolgreichen OAuth-Login wird inzwischen ein persistierter OAUTH-Credential-Eintrag angelegt und auf `VALID` gesetzt.
- `coder/control_center/registry.py` und `coder/control_center/credentials.py`
  - kaputte JSON-Dateien werden nicht mehr komplett still verschluckt, sondern zumindest geloggt.
- `pyproject.toml`
  - Packaging/Test-Metadaten werden gerade eingefuehrt.

Diese Punkte muessen also wahrscheinlich nicht noch einmal von vorne gedacht werden, sondern nur sauber abgeschlossen werden.

## Offener funktionaler Restpunkt

### 1. CC-Gate und E2E-Pause-Test

Dateien:
- `coder/orchestrator.py:5545`
- `coder/orchestrator.py:5576`
- `tests/test_e2e_flow.py:495`

Beobachtung:
- Die Extraktion nach `_ensure_cc_gate()` ist sinnvoll.
- Ein Testpfad ist aber noch nicht auf den neuen Gate-Mechanismus angepasst.
- Dadurch faellt aktuell noch genau ein E2E-Test, obwohl der Rest schon deutlich sauberer aussieht.

Sinnvolle Optionen:
- im Test `_ensure_cc_gate` oder `ensure_cc_or_fail` patchen
- oder eine kontrollierte Test-/No-CC-Bypass-Strategie definieren, falls das explizit gewollt ist

## Weitere Low-prio / Nice-to-have Punkte

### 2. `pytest -q` ist trotz `pyproject.toml` noch nicht benutzbar

Dateien:
- `pyproject.toml`
- gesamtes Test-Setup

Beobachtung:
- `python3 -m pytest ...` funktioniert.
- `pytest -q` funktioniert weiterhin nicht.
- Das neue `pyproject.toml` allein reicht also aktuell noch nicht, um den Standardaufruf robust zu machen.

Moegliche Ursachen / Richtungen:
- `pythonpath` fehlt in den Pytest-Optionen
- editable install wird lokal nicht vorausgesetzt
- das verwendete `pytest`-Binary hat andere Importpfade als `python3 -m pytest`

Nice-to-have Ziel:
- ein Standardaufruf `pytest` sollte im Repo-Root ohne Zusatzschritte funktionieren

### 3. Subscription-Namen sind provideruebergreifend nicht eindeutig

Dateien:
- `coder/control_center/setup.py:161`
- `coder/control_center/registry.py:167`

Beobachtung:
- Gleichnamige Subscription wird nur wiederverwendet, wenn auch `provider_id` gleich ist.
- Bei Wechsel des Providers mit gleichem `subscription_name` entstehen mehrere Subscriptions mit identischem Namen.
- `SubscriptionRegistry.get_by_name()` liefert aber nur den ersten Treffer.

Reproduktion:
- `anthropic/default` anlegen
- danach `openai/default` anlegen
- Ergebnis: zwei aktive Subscriptions mit demselben Namen, aber unterschiedlichem Provider

Das ist nicht sofort kaputt, aber spaeter leicht verwirrend fuer:
- Setup-Wizard-Logik
- TUI-Anzeigen
- jede weitere Funktion, die nur nach Name sucht

Vorschlag:
- entweder Name global eindeutig machen
- oder `get_by_name()` auf `(name, provider_id)` erweitern bzw. einen separaten Lookup einfuehren

### 4. `admin` und `control` sind doppelt im Parser definiert

Datei:
- `coder/orchestrator.py:445`

Beobachtung:
- `control` und `admin` haben nahezu identische `argparse`-Definitionen.
- spaeter wird `admin` ohnehin auf `control` umgebogen (`coder/orchestrator.py:6741`).

Risiko:
- kleine Help-/Option-Aenderungen koennen auseinanderlaufen
- duplizierte Parser-Definitionen sind laestig zu pflegen

Nice-to-have:
- einen gemeinsamen Helper fuer beide Parser

### 5. CLI-Hilfe zu `--with-secrets` ist veraltet

Dateien:
- `coder/orchestrator.py:359`
- `coder/orchestrator.py:3085`
- `coder/orchestrator.py:3137`

Beobachtung:
- der Help-Text sagt nur `~/.coder/secrets.env`.
- tatsaechlich werden inzwischen bei `--with-secrets` auch Control-Center-Secrets und `master.key` exportiert/importiert.

Empfehlung:
- Help-Text auf den realen Umfang anheben
- optional beim Export eine deutliche Warnung ausgeben, dass damit auch der Control-Center-Master-Key uebertragen wird

### 6. JSON-Schreibpfade sind fast ueberall nicht atomisch

Dateien:
- `coder/config.py`
- `coder/control_center/registry.py`
- `coder/control_center/credentials.py`
- `coder/control_center/policy.py`
- `coder/control_center/quota.py`
- `coder/orchestrator.py`
- `coder/parallel.py`

Beobachtung:
- fast alle State-/Registry-Dateien werden per direktem `write_text(...)` geschrieben.
- Bei Abbruch, Stromverlust oder parallelem Schreiben kann so leicht inkonsistenter oder leerer JSON-State entstehen.

Nice-to-have:
- zentraler Helper fuer atomisches Schreiben via Temp-Datei + `replace()`

### 7. Fehlerbehandlung ist noch sehr uneinheitlich

Dateien:
- viele Stellen in `coder/orchestrator.py`
- viele Stellen in `coder/tui.py`
- einzelne Stellen in `coder/control_center/setup.py`
- `coder/config.py`

Beobachtung:
- es gibt weiterhin sehr viele breite `except Exception`-Faelle.
- manche loggen, manche fallen still zurueck, manche crashen hart.

Das fuehrt zu drei verschiedenen Fehlerbildern:
- sichtbarer Fehler
- stilles Fallback
- halb-kaputter Zustand ohne Erklaerung

Nice-to-have:
- konsistentere Strategie, z.B.:
  - IO/Parsing: warn + safe fallback
  - Datenkorruption: warn sichtbar in TUI/doctor
  - Programmierfehler: nicht still schlucken

### 8. Die TUI verschweigt unvollstaendige Daten an mehreren Stellen

Datei:
- `coder/control_center/tui.py`

Beobachtung:
- wenn Credentials, Parallel-Settings oder andere Quellen nicht ladbar sind, wird oft einfach nichts angezeigt.
- das ist fuer Endnutzer schwer von "es gibt keine Daten" zu unterscheiden.

Nice-to-have:
- kleine Statushinweise wie:
  - `Credential-Daten unvollstaendig`
  - `Parallel-Config konnte nicht gelesen werden`

### 9. Globale Caches/Singletons koennen stale werden

Dateien:
- `coder/config.py:124`
- `coder/control_center/credentials.py:536`

Beobachtung:
- `_CFG_CACHE` und `_credential_store` sind praktisch Prozess-Singletons.
- in langen Sessions oder bei extern veraenderten Dateien koennen die Daten alt werden.

Nicht kritisch, aber langfristig besser:
- explizite Reload-/Invalidate-Pfade
- klarer trennen zwischen "read-through cache" und "authoritative disk state"

### 10. Export/Import schluckt defekte CC-Teilbloecke still

Dateien:
- `coder/orchestrator.py:3085`
- `coder/orchestrator.py:3140`

Beobachtung:
- beim Export werden unlesbare Control-Center-Dateien still ausgelassen.
- beim Import werden Teilsegmente ebenfalls ohne starke Rueckmeldung geschrieben bzw. uebergangen.

Folge:
- ein Bundle kann formal gueltig wirken, aber unvollstaendig sein.

Nice-to-have:
- Export-/Import-Zusammenfassung mit Liste:
  - exportiert
  - uebersprungen
  - defekt/unlesbar

### 11. Installer-Verhalten koennte weiter modularisiert werden

Datei:
- `install-coder.sh`

Beobachtung:
- Installer macht sehr viel in einem Durchgang:
  - Repo-Update mit hartem Reset
  - Systempakete
  - `claude.ai/install.sh`
  - Shell-Hook in `.bashrc`

Fuer Homelab okay, fuer verwaltete Hosts aber grob.

Nice-to-have Flags:
- `--no-system-deps`
- `--no-shell-hook`
- `--no-claude-install`
- `--no-hard-reset`

### 12. Modulgroesse / Schnittgrenzen

Dateien:
- `coder/orchestrator.py` ca. 6900 Zeilen
- `coder/tui.py` ca. 2800 Zeilen
- `coder/wizard.py` ca. 1600 Zeilen

Beobachtung:
- das Projekt ist funktional stark, aber die Hauptmodule sind gross genug, dass kleine Aenderungen schnell Seiteneffekte bekommen.

Langfristige Refactor-Kandidaten:
- `orchestrator.runtime`
- `orchestrator.state_io`
- `orchestrator.recovery`
- `orchestrator.cc_gate`
- `cli.control_center`
- `cli.config_bundle`

## Kleine Cleanup-Punkte

- `coder/control_center/setup.py`
  - waehrend der Analyse war dort zeitweise ungenutzter Ballast wie `has_credential` oder ungenutzte Imports sichtbar; kurz vor Merge noch einmal auf tote Variablen pruefen
- `coder/orchestrator.py`
  - viele Help-/Hint-Texte sind historisch gewachsen; ein Doku-/CLI-Textabgleich waere sinnvoll
- `README.md` / `docs/reference/CLI.md`
  - nach Abschluss der laufenden CC-Refactors einmal gegen echtes CLI-Verhalten pruefen

## Sinnvolle Reihenfolge fuer weitere Optimierungen

1. Letzten roten E2E-Test am CC-Gate beseitigen.
2. `pytest -q` im Repo-Root wirklich funktionsfaehig machen.
3. Subscription-Namensmodell oder Lookup-API schaerfen.
4. CLI-Hilfen und `--with-secrets`-Texte an den Ist-Zustand angleichen.
5. Zentralen atomic-write-Helper einfuehren.
6. Exception-/Fallback-Strategie vereinheitlichen.

