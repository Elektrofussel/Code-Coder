# Code-Coder

Vibe-Coding Orchestrator mit Rollen:
- Boss / Planner
- Coder
- Verifier

## Setup
```bash
./coder.sh setup --wizard
```

## Init (neu)
```bash
./coder.sh init Projekt.md
```

Das erstellt z. B. bei `hello.md`:
- `/root/hello/` (Projekt-Root)
- `/root/hello/Coder/AGENTS.md` (+ Plan-Dateien)
- `/root/hello/Verifier/MiniMax.md`

Der Coder arbeitet im Projekt-Root (`/root/<slug>/`).

## Run
```bash
./coder.sh run --max-loops 4
./coder.sh run --no-agents
```
