# Code-Coder

Vibe-Coding Orchestrator mit Rollen:
- Boss / Planner
- Coder
- Verifier

## Setup
```bash
./coder.sh setup --wizard
```

Wizard enthält YOLO-Flags je Agent (Boss kann mit z. B. `--yolo` laufen).

## Init / Code (default: Live Boss CLI)
```bash
./coder.sh init Projekt.md
./coder.sh code
```

## Persistente Boss-Session
```bash
./coder.sh boss      # startet/öffnet Boss Session
./coder.sh attach    # an laufende Boss Session anhängen
./coder.sh stop      # Boss Session beenden
```

## Protokoll (append-only)
Jedes Projekt enthält `Projekt-Plan.md` als append-only Journal mit Zeitstempeln.
Es werden keine Einträge geändert/gelöscht, nur ergänzt.

## Live-Statusquellen für Boss
- `.coder/coder_live.log`
- `.coder/verifier_live.log`
- `Projekt-Plan.md`

Damit kann der Boss im CLI Statusfragen beantworten.
