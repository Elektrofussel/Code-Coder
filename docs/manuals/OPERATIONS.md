# Benutzerhandbuch: Betrieb und Alltag

Dieses Handbuch beschreibt den taeglichen Betrieb von Code-Coder.

## Der normale Arbeitsablauf

Typischer Alltag:

1. `coder status`
2. `coder tui` oder `coder code`
3. Ergebnis pruefen
4. Git-Commit und Push
5. bei Bedarf `coder doctor`

## Die wichtigsten Kommandos

```bash
coder status
coder code
coder stop
coder attach
coder doctor
coder logs -n 120
```

## Status verstehen

`coder status` zeigt:
- Rollen
- Projekt-Root
- aktuellen Zustand
- Support Path
- Boss-Session
- Watchdog-Hinweise

Typische Zustaende:
- `idle`
- `running`
- `blocked`
- `done`
- `stale`

## Laufende Runs

Jeder `coder code`-Lauf bekommt einen eigenen Run-Ordner:

```text
.coder/runs/<runId>/
```

Dort liegen je Run:
- Live-Logs
- JSON-Artefakte
- Handoffs
- Statusdaten

Das hilft bei:
- Nachvollziehbarkeit
- Debugging
- spaeterer Analyse alter Laeufe

## Projektprotokoll

Das Projektprotokoll ist append-only:
- `Projekt-Plan.md`
- `Projekt-Plan-2.md`
- `Projekt-Plan-3.md`

Wichtig:
- nichts wird geloescht oder zurueckgesetzt
- bei Groesse wird in die naechste Datei weitergeschrieben
- die Historie bleibt erhalten

## Boss-Session

Kommandos:

```bash
coder boss
coder attach
coder stop
```

Bedeutung:
- `boss`: startet die Boss-Session
- `attach`: haengt dich an die laufende Session
- `stop`: beendet Boss und aktuellen Run kontrolliert

## Watchdog und Recovery

Code-Coder ueberwacht Boss, Coder und Verifier.
Er erkennt:
- haengende Agenten
- verwaiste Prozesse
- stale Laufstatus

Recovery:
- markiert `stale`
- bereinigt verwaiste Prozesse
- stoppt haengende Laeufe kontrolliert

## Doctor im Betrieb

`coder doctor` ist der wichtigste Schnellcheck.

Er prueft unter anderem:
- Config
- Agent-Kommandos
- Rollen
- Provider-Modelle
- Boss-Session
- Logs
- letzten Projektpfad

Exit-Codes:
- `0` alles ok
- `1` Warnungen
- `2` harte Fehler

Zusätzlich zeigt `doctor`, ob die aktuelle Rollenkombination als `Stable Path`, `Advanced Path` oder `Experimental Path` eingestuft ist.

## Config exportieren und importieren

Fuer mehrere Systeme:

```bash
coder config --export ~/coder-config.json
coder config --export ~/coder-config.json --with-secrets
coder config --import ~/coder-config.json
coder config --import ~/coder-config.json --with-secrets
```

Wichtig:
- Export mit Secrets wie Zugangsdaten behandeln
- ohne `--with-secrets` bleiben Ziel-Secrets unveraendert
- mit `--with-secrets` werden auch `~/.coder/control_center/secrets.json` und `~/.coder/control_center/master.key` uebertragen

## Release-Smoketest

Fuer einen reproduzierbaren Release-Check:

```bash
bash scripts/e2e_matrix.sh
```

Artefakte landen unter:

```text
.artifacts/e2e-matrix/latest/
```

## Git / Gitea im Alltag

Nutzbar in der TUI oder direkt per Git.

Wichtige Punkte:
- Repo-URL und Token sauber pflegen
- vor `pull` auf dirty tree achten
- Commits mit klaren Messages machen

## Updates

Repo-Update:

```bash
cd /opt/code-coder
git fetch origin
git merge --ff-only origin/main
coder version
```

Oder gefuehrt:

```bash
coder update --wizard
```

## Wenn ein Lauf haengt

Sinnvolle Reihenfolge:

1. `coder status`
2. `coder doctor`
3. `coder stop`
4. `coder logs -n 120`
5. TUI oder `coder code` neu starten

## Verwandte Doku

- [TUI-Handbuch](TUI.md)
- [Troubleshooting](TROUBLESHOOTING.md)
- [CLI-Referenz](../reference/CLI.md)
