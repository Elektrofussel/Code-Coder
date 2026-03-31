# Migrationen

`Code-Coder` fuehrt seit v1.0.0 eine formalisierte Versions- und Migrationslogik fuer Config und Runtime-State ein. Ab v2.0.0 kommen zusaetzlich die Control Center Daten unter `~/.coder/control_center/` hinzu. Ab v2.5.0 kommen Boss-Chat-State-Dateien unter `{project_root}/.coder/` hinzu.

## Versionsfelder

- `configVersion`
  Version des strukturierten Inhalts in `~/.coder/config.json`
- `stateVersion`
  Version des strukturierten Inhalts in `~/.coder/state.json`
- `appVersion`
  Code-Coder-Version, mit der Config oder State zuletzt geschrieben wurden

## Was automatisch migriert wird

Beim Laden von Config und State werden aeltere Stände automatisch nachgezogen:

- fehlende `agents`, `roles` oder `fallbacks`
- fehlende Default-Kommandos fuer bekannte Agenten
- fehlende Default-Modelle fuer bekannte Agenten
- ungueltige Rollenbelegungen nach Capability-Regeln
- ungueltige `fallbacks.coder`
- fehlende `configVersion`, `stateVersion`, `appVersion`

Die Migration schreibt den aktualisierten Stand automatisch zurueck.

## Empfohlener Upgrade-Pfad

### Normales Update

```bash
cd /opt/code-coder
git fetch origin
git merge --ff-only origin/main
coder version
coder doctor
```

### Mit Wizard

```bash
coder update --wizard
coder admin --setup
```

### Vorher sichern

```bash
coder config --export ~/coder-config.json
coder config --export ~/coder-config.json --with-secrets
```

## Import / Export

Export und Import folgen jetzt demselben Bundle-Format:

```bash
coder config --export ~/coder-config.json
coder config --export ~/coder-config.json --with-secrets
coder config --import ~/coder-config.json
coder config --import ~/coder-config.json --with-secrets
```

Das Bundle enthaelt:

- `version`
- `appVersion`
- `exportedAt`
- `config`
- `state`
- optional `secretsEnv`

## Workspace-Migrationen

Workspace-Dateien bleiben bewusst konservativ:

- `Projekt-Plan.md` ist append-only
- bei Rotation entstehen `Projekt-Plan-2.md`, `Projekt-Plan-3.md` usw.
- `.coder/runs/<runId>/` archiviert Run-Artefakte
- der aktuelle Lauf bleibt im Top-Level gespiegelt, damit TUI und CLI schnell bleiben

## Wann man manuell eingreifen sollte

Ein manueller Eingriff ist sinnvoll, wenn:

- `coder doctor` weiterhin `invalid role.*` meldet
- ein alter Provider-Block veraltete Base URLs oder Modelle traegt
- du bewusst von einem experimentellen Pfad auf den `Stable Path` zurueckwechseln willst

Dann:

```bash
coder admin --setup
```
