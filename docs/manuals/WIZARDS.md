# Benutzerhandbuch: Wizard-Kommandos

Code-Coder hat mehrere gefuehrte Wizards.
Sie helfen bei Setup, Projektstart, Anpassung und Wartung.

## Uebersicht

| Befehl | Zweck |
|--------|-------|
| `coder admin` | AI Control Center — Provider, Credentials, Rollen (Pflicht) |
| `coder setup --wizard` | Alias fuer CC-Setup (leitet auf `coder admin` weiter) |
| `coder config --wizard` | Alias fuer CC-Setup (leitet auf `coder admin` weiter) |
| `coder init --wizard` | Gefuehrte Projektinitialisierung |
| `coder update --wizard` | Repo, Workspace oder Agent-CLIs aktualisieren |
| `coder uninstall --wizard` | Kontrollierte Deinstallation |

## AI Control Center Setup (Pflicht)

```bash
coder admin          # CC TUI oeffnen (startet Wizard wenn noetig)
coder admin --setup  # Setup-Wizard direkt starten
coder setup --wizard # leitet auf CC-Setup weiter
```

Das Control Center ist die **einzige** Schicht fuer Provider-Verwaltung.
Ohne eingerichtetes CC koennen `coder code` und `coder run` nicht starten.

Der Wizard fuehrt durch:

1. **Provider waehlen** — Anthropic/Claude, OpenAI/ChatGPT, MiniMax, z.ai, Kimi, Gemini, Grok
2. **Authentifizierung** — OAuth-Login (Claude Pro, ChatGPT Plus) oder API-Key
3. **Subscription anlegen** — Name der Subscription (Standard: `default`)
4. **Agent konfigurieren** — Name, Rolle (boss/coder/verifier/fallback), Modell
5. **Parallel-Coder** — Optional: Worker-Anzahl und Backlog-Schwellwert
6. **Bestaetigung** — Zusammenfassung mit expliziter Bestaetigung

Nach Abschluss:
- Control Center wird als initialisiert markiert
- Default-Policies werden angelegt
- Config wird automatisch synchronisiert (`sync_cc_to_config`)
- Weitere Provider koennen sofort hinzugefuegt werden

## init --wizard

```bash
coder init --wizard
```

Gefuehrte Projektinitialisierung:
- Auswahl der `Projekt.md`
- Wahl von Live- oder `--no-live`
- Parallel-Coder-Konfiguration
- Initialisierung des Workspaces

Das Verzeichnis der `Projekt.md` wird zum Workspace.

## update --wizard

```bash
coder update --wizard
```

Aktualisiert wahlweise:
- `workspace` — Projektdateien auffrischen
- `coder` — Repo-Update (git fetch + merge)
- `agents` — Agent-CLIs aktualisieren (npm install)
- `all` — alles zusammen

## uninstall --wizard

```bash
coder uninstall --wizard
```

Kontrollierte Deinstallation:
- Einzelne Agenten entfernen
- Config, Secrets, State/Logs entfernen
- Workspace entfernen
- Bash-Completion entfernen
- Globale CLIs entfernen

Schutz:
- Vorschau vor destruktiven Schritten
- Geschuetzte Pfade: `/`, `/root`, Home, Repo-Root

## Wann welcher Wizard?

| Situation | Befehl |
|-----------|--------|
| Ersteinrichtung | `coder admin` |
| Provider hinzufuegen/aendern | `coder admin --setup` |
| Neues Projekt anlegen | `coder init --wizard` |
| Repo/CLIs aktualisieren | `coder update --wizard` |
| Deinstallation/Aufraumen | `coder uninstall --wizard` |

## Verwandte Doku

- [Erste Schritte](GETTING_STARTED.md)
- [TUI-Handbuch](TUI.md)
- [Betrieb und Alltag](OPERATIONS.md)
- [CLI-Referenz](../reference/CLI.md)
