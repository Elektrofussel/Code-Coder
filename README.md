# Code-Coder

Vibe-Coding Orchestrator mit Rollen:
- Boss / Planner
- Coder
- Verifier

## Setup
```bash
./coder.sh setup --wizard
```

Setze dort auch **YOLO flags** je Agent (z. B. Codex `--yolo`).

## Init (default: Live Boss CLI)
```bash
./coder.sh init Projekt.md
./coder.sh init hello.md --name hello-world
```

`init` gibt dem Boss einen klaren Assignment-Text und öffnet danach standardmäßig die Boss-CLI live.

## Code / Run (default: Live Boss CLI)
```bash
./coder.sh code
# oder
./coder.sh run
```

Beide Befehle führen dich standardmäßig in die Boss-CLI, damit du live beobachten und chatten kannst.

## Ohne Live-Modus
```bash
./coder.sh init Projekt.md --no-live
./coder.sh code --no-live
```
