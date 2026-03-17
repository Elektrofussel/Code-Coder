# Benutzerhandbuch: Wizard-Kommandos

Code-Coder hat mehrere gefuehrte Wizards.
Sie helfen bei Setup, Projektstart, Anpassung und Wartung.

## Uebersicht

- `coder admin` / `coder control --setup` – AI Control Center Setup-Wizard (2.0 – Pflicht beim ersten Start)
- `coder setup --wizard`
- `coder init --wizard`
- `coder config --wizard`
- `coder update --wizard`
- `coder uninstall --wizard`

## AI Control Center Setup-Wizard (2.0)

```bash
coder admin       # interaktive Control Center TUI (startet Wizard wenn nötig)
coder control --setup    # Setup direkt starten
```

Der Control Center Setup-Wizard ist der **erste Pflicht-Schritt** in Code-Coder 2.0.
Er wird automatisch ausgelöst, wenn `coder code` oder `coder run` gestartet wird und kein Control Center initialisiert ist.

Der Wizard erstellt mindestens:

**Schritt 1 – Provider wählen:**
Auswahl aus der eingebauten Provider-Registry (Anthropic/Claude, OpenAI, MiniMax, z.ai/GLM, Kimi, Gemini, Grok).

**Schritt 2 – Subscription anlegen:**
Name der Subscription (Standard: `default`). Verknüpft mit dem gewählten Provider.

**Schritt 3 – Agent konfigurieren:**
Name, Rolle (boss/coder/verifier/fallback) und Modell.

**Schritt 4 – Bestätigung:**
Zusammenfassung aller Einstellungen mit expliziter Bestätigung vor dem Speichern.

Nach erfolgreichem Abschluss wird das Control Center als initialisiert markiert und alle Default-Policies werden angelegt.

## setup --wizard

Zweck:
- Erstinstallation oder Pflege der globalen Coder-Konfiguration

Der Setup-Wizard kann:
- Basis-Tools pruefen
- Agent-CLIs pruefen oder installieren
- Logins und API-Keys einsammeln
- Modelle waehlen
- Rollen und Fallback setzen
- bestehende Setups erkennen und gezielt editieren

Bei bestehender Konfiguration:
- fragt der Wizard, ob bestehende Einstellungen bearbeitet werden sollen
- du markierst per Pfeiltasten, Leertaste und Enter nur die Bereiche, die angepasst werden sollen

Typische Bereiche:
- Workspace
- Claude
- Codex
- MiniMax
- z.ai
- OpenRouter / Kimi / Grok / Gemini
- Rollen und Fallback

## init --wizard

Zweck:
- gefuehrte Projektinitialisierung

Der Wizard hilft bei:
- Auswahl der `Projekt.md`
- Wahl von Live- oder `--no-live`
- Initialisierung des echten Workspaces

Wichtig:
- Das Verzeichnis deiner `Projekt.md` ist der Workspace.
- `init` baut also direkt in deinem Projektordner auf.

## config --wizard

Zweck:
- vorhandene Agenten und Rollen spaeter aendern

Moeglich:
- Agent aktivieren oder deaktivieren
- Login erneuern
- API-Key neu setzen
- Modelle wechseln
- Rollen aendern
- Fallback aendern
- Support-Pfad bewusst zwischen `Stable Path`, `Advanced Path` und `Experimental Path` bewerten

Beispiele:
- `z.ai` nachtraeglich einrichten
- `MiniMax-M2.1` auf `MiniMax-M2.5` wechseln
- `glm-5` auf `glm-4.7` aendern
- `openrouter` als experimentellen Verifier einrichten

## update --wizard

Zweck:
- Repo, Workspace oder Agent-CLIs aktualisieren

Typische Modi:
- `workspace`
- `coder`
- `agents`
- `all`

Nutze diesen Wizard, wenn:
- du neue Repo-Aenderungen ziehen willst
- Agent-CLIs aktualisiert werden muessen
- du einen gefuehrten Update-Lauf willst

## uninstall --wizard

Zweck:
- kontrollierte Deinstallation oder Rueckbau

Moeglich:
- einzelne Agenten entfernen
- Config entfernen
- Secrets entfernen
- State/Logs entfernen
- Workspace entfernen
- globale CLIs entfernen

Wichtig:
- der Wizard zeigt vor destruktiven Schritten eine Vorschau
- kritische Pfade wie `/`, `/root`, Home und Repo-Root sind geschuetzt

## Modellauswahl

Fuer `MiniMax` und `z.ai` gibt es einen Modellpicker.
Die Auswahl erfolgt ueber:
- Pfeiltasten
- Leertaste bei Mehrfachauswahl, falls angeboten
- Enter zum Bestaetigen

Modelltests:
- `MiniMax` kann direkt getestet werden
- `z.ai` kann direkt getestet werden
- bei `glm-5` und fehlender Providerfreigabe wird `glm-4.7` vorgeschlagen

## Rollenregeln

Die Wizard-Validierung ist capability-basiert.
Fuer `v2.0.0` gilt:
- Boss-capable: aktuell `claude`, `codex`
- Coder-capable: `codex`, `claude`, `z.ai`, `openrouter`, `kimi`, `grok`, `gemini`
- Verifier-capable: `minimax`, `claude`, `openrouter`, `kimi`, `grok`, `gemini`

Zusätzlich:
- die Support-Matrix stuft Kombinationen als `Stable Path`, `Advanced Path` oder `Experimental Path` ein
- die Preview zeigt diese Einstufung vor dem Speichern
- alle drei Rollen duerfen nicht identisch sein

## Wann welcher Wizard?

- erstes Setup: `setup --wizard`
- neues Projekt anlegen: `init --wizard`
- spaetere Anpassungen: `config --wizard`
- Wartung und Aktualisierung: `update --wizard`
- Rueckbau oder Aufraeumen: `uninstall --wizard`

## Verwandte Doku

- [Erste Schritte](GETTING_STARTED.md)
- [Betrieb und Alltag](OPERATIONS.md)
- [CLI-Referenz](../reference/CLI.md)
