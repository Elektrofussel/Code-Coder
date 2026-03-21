# Benutzerhandbuch: Troubleshooting

Dieses Handbuch sammelt typische Fehlerbilder und die schnellsten Gegenmassnahmen.

## Erste Diagnose

Fast immer zuerst:

```bash
coder status
coder doctor
coder logs -n 120
```

Wenn du die TUI nutzt:

```bash
coder tui
```

Dann:
- Summary pruefen
- bei Bedarf auf `raw` umschalten
- Review-Seite ansehen

## `coder: command not found`

Pruefen:

```bash
which coder
ls -l /usr/local/bin/coder
```

Falls noetig:

```bash
cd /opt/code-coder
bash install-coder.sh --help
bash install-coder.sh --interactive
bash install-coder.sh --non-interactive
bash install-coder.sh --dry-run
bash install-coder.sh
```

Wenn auch Agent-CLIs aktualisiert werden sollen:

```bash
bash install-coder.sh --with-codex
```

Hinweise zum Installer:

- automatische Paketinstallation funktioniert derzeit ueber `apt-get`, `dnf` oder `pacman`
- bei Agent-Installationen kann der Installer `~/.local/bin` automatisch in deine `.bashrc` aufnehmen
- mit `--skip-system-deps` ueberspringst du genau diesen Teil; fehlende Kern-Commands fuehren dann spaeter zum harten Abbruch
- fehlgeschlagene `claude`- oder `codex`-Installationen laufen nicht mehr still weiter
- Claude wird ueber einen dedizierten Runner-User plus globalen Wrapper `/usr/local/bin/claude` verwaltet, nicht per `npm`

Hinweise zu `coder admin`:

- im ersten Provider-Prompt genau einen Provider waehlen, nicht mehrere IDs auf einmal
- weitere Provider danach ueber `Weiteren Provider einrichten?` oder spaeter erneut mit `coder admin --setup`

## `coder admin` findet `claude` nicht

Pruefen:

```bash
which claude
getent passwd claude-code
ls -l /usr/local/bin/claude
```

Erwartung:

- `which claude` zeigt auf `/usr/local/bin/claude`
- `claude-code` existiert als dedizierter Runner-User
- der Wrapper ist ausfuehrbar

Wenn etwas davon fehlt:

```bash
bash /opt/code-coder/install-coder.sh --interactive
```

Wichtig:

- Claude nicht mit `npm install -g` nachinstallieren
- der Installer richtet Wrapper, Runner-User und sudoers gemeinsam ein
- `coder update --wizard` nutzt denselben zentralen Installerpfad fuer Agent-Updates

## Agent antwortet nicht

Typische Ursachen:
- Login abgelaufen
- API-Key falsch
- Modell falsch
- Provider nicht erreichbar

Gegenmassnahmen:
- `coder doctor`
- `coder admin --setup` (Provider neu einrichten)
- Login oder API-Key neu setzen
- Modell wechseln
- pruefen, ob du auf einem `Experimental Path` unterwegs bist

## `z.ai` oder `MiniMax` Modelltest scheitert

Moegliche Ursachen:
- Modell ist nicht freigeschaltet
- API-Key falsch
- Base URL falsch
- Provider antwortet, aber dein Konto darf das Modell nicht nutzen

Typischer Fall bei `z.ai`:
- `glm-5` ist tarifseitig nicht freigeschaltet
- auf `glm-4.7` wechseln

Bei experimentellen Providern wie `openrouter`, `kimi`, `grok` oder `gemini` ist die haeufigste Ursache:
- falsche Base URL
- falsches Modell
- leerer oder ungueltiger API-Key

## TUI flackert oder wirkt komisch

Hilfreich:
- TUI neu starten
- alte Shell schliessen und neue oeffnen
- `coder status`
- `coder stop`
- auf der Summary-Seite den `Support Path` und die Recovery-Hinweise pruefen

Wichtig:
- `w` startet den kompletten Code-Lauf
- `b` startet nur die Boss-Session
- `x` stoppt Run und Boss

## Status bleibt auf `running`

Dann:

```bash
coder status
coder stop
coder status
```

Code-Coder versucht stale States selbst zu erkennen.
Wenn der Prozess weg ist, sollte der Zustand auf `idle` oder `stale` gehen.

## Boss-Session nicht erreichbar

```bash
coder attach
coder stop
coder boss
```

Zusatzcheck:

```bash
tmux ls
```

## Verifier kommt nicht hinterher

Pruefen:
- Verifier-Logs
- `loop_state.json`
- Boss-Review

Moegliche Schritte:
- kleineren Lauf mit `--max-loops` testen
- anderes Modell nutzen
- `coder code --no-live`
- `coder stop` und neu starten

## Git Push oder Pull scheitert

Pruefen:
- Repo-URL
- Branch
- Token
- dirty tree

Hilfreich:
- Git-Menue in der TUI
- `git status`
- `git remote -v`

## Wo liegen die wichtigsten Dateien?

- Projektprotokoll: `Projekt-Plan.md`, `Projekt-Plan-2.md`, ...
- Laufartefakte: `.coder/runs/<runId>/`
- aktueller Laufstatus: `.coder/state.json`
- Loop-Status: `.coder/loop_state.json`
- Config: `~/.coder/config.json`
- Secrets: `~/.coder/control_center/secrets.json`

## Wenn gar nichts hilft

Sinnvolle Reihenfolge:

1. `coder doctor`
2. `coder admin --setup`
3. `coder update --wizard`
4. `coder stop`
5. neuer Testlauf mit `coder code --no-live`

## Verwandte Doku

- [Betrieb und Alltag](OPERATIONS.md)
- [TUI-Handbuch](TUI.md)
- [CLI-Referenz](../reference/CLI.md)
