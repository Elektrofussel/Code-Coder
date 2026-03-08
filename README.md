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
./coder.sh init hello.md --name hello-world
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


## Optionaler Projektname
Mit `--name` kannst du den Zielordner explizit setzen, z. B. `/root/hello-world`.
