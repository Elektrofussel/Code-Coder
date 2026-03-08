# Code-Coder

Vibe-Coding Orchestrator mit Rollen:
- Boss / Planner
- Coder
- Verifier

## Setup
```bash
./coder.sh setup --wizard
```

## Init (Boss-getrieben)
```bash
./coder.sh init Projekt.md
./coder.sh init hello.md --name hello-world
```

`coder init` gibt dem Boss explizit einen Arbeitsauftrag (Assignment), inkl.:
- welche Datei die Anforderungen enthält
- dass Coder im Projekt-Root arbeitet
- dass `/Coder` nur Steuerdateien enthält
- dass `/Verifier` Verifier-Kontext enthält

Artefakte:
- `Coder/BOSS_ASSIGNMENT.md`
- `Coder/BOSS_PLAN.md`
- `Coder/BOSS_RAW_OUTPUT.md`
- `.coder/PLAN.md`

Wenn der Boss einen `bash`-Codeblock liefert, kann der Init-Prozess diesen zur Initialstruktur ausführen.

## Run
```bash
./coder.sh run --max-loops 4
./coder.sh run --no-agents
```
