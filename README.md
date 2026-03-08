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


## Installer (Install + Update)

Einzeiler:
```bash
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash
```

Oder manuell:
```bash
git clone https://git.ezzmor.cloud/ezzmor/Code-Coder.git
cd Code-Coder
./install-coder.sh
```

- installiert nach `/opt/code-coder`
- verlinkt `coder` nach `/usr/local/bin/coder`
- erneuter Run = Update auf neueste `main`

## Agent Live Status
```bash
coder agent-status coder --tail 200
coder agent-status verifier --tail 200
```
