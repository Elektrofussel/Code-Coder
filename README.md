# Code-Coder

Vibe-Coding Orchestrator mit 3 Rollen:
- Boss / Planner
- Coder
- Verifier

## Quickstart
```bash
./coder.sh setup --wizard
./coder.sh run --project Projekt.md
./coder.sh status
./coder.sh logs -n 120
```

## Setup Wizard
`coder setup --wizard` speichert:
- Workspace
- CLI-Kommandos für Claude/Codex/MiniMax
- Rollenzuordnung Boss/Coder/Verifier

Konfig-Datei: `~/.coder/config.json`

## Run
- Liest `Projekt.md`
- Erstellt Plan (`.coder/PLAN.md`)
- Fährt Loops Boss→Coder→Verifier
- Speichert Etappen in `.coder/`

### Optionen
```bash
./coder.sh run --project Projekt.md --max-loops 4
./coder.sh run --project Projekt.md --no-agents   # Fallback ohne echte KI-CLIs
```

## Hinweise
- Agent-CLI-Aufrufe sind als Adapter gekapselt (`coder/adapters.py`).
- Damit kannst du je Provider später feinere Befehle/Flags ergänzen.
