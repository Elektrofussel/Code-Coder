# Code-Coder

Vibe-Coding Orchestrator mit Rollen:
- Boss / Planner
- Coder
- Verifier

## Setup
```bash
./coder.sh setup --wizard
```

## JSON-Mode (deterministischer)
Boss/Coder/Verifier werden auf JSON-Antworten gepromptet.
Gespeicherte Artefakte:
- `.coder/boss_init.json`
- `.coder/coder_loop_<n>.json`
- `.coder/verifier_loop_<n>.json`

## Live Boss + Session
```bash
./coder.sh init Projekt.md
./coder.sh code
./coder.sh attach
./coder.sh stop
```

## Append-only Protokoll
`Projekt-Plan.md` wird nur erweitert (Zeitstempel + Agent + Aktion).
