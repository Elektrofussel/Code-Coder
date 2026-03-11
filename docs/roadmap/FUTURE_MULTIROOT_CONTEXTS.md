# Future Project: Multi-Root Contexts

## Ziel

Code-Coder soll Projekte sauber bearbeiten koennen, bei denen das Arbeits-Workspace nicht identisch mit der eigentlichen Produkt-Codebasis ist.

Beispiel:
- Test-Workspace: `/root/Coding-Projekte/coder-benchmark-tool`
- Produkt-Repo: `/opt/code-coder`

Heute kann der Orchestrator diesen Fall bereits teilweise ueber Referenz-Repo-Kontext in den Prompts behandeln.
Das ist aber noch kein vollwertiges Modell.

## Warum das sinnvoll ist

Self-Improvement-Projekte und Migrationsprojekte brauchen oft:
- ein frisches, isoliertes Arbeits-Workspace
- aber gleichzeitig Zugriff auf eine bestehende Codebasis als Produktziel

Ohne ein echtes Multi-Root-Modell passieren leicht diese Fehler:
- Agenten analysieren nur das frische Workspace statt des Produkt-Repos
- Orchestrierungsartefakte (`.coder/`, `Coder/`, `Verifier/`) werden mit Produktcode verwechselt
- Verifier beurteilen das falsche Dateisystem
- Agent-Prompts werden zu lang, weil der fehlende Kontext nur ueber Freitext kompensiert wird

## Gewuenschte Erweiterung

### 1. Target Repo / Source Repo Modell

Ein Projekt soll explizit unterscheiden koennen zwischen:
- `workspace_root`
- `product_repo_root`
- optional `reference_repo_roots`

### 2. CLI-Unterstuetzung

Moegliche Erweiterungen:
- `coder init Projekt.md --target-repo /opt/code-coder`
- `coder code --target-repo /opt/code-coder`
- `coder config --wizard` fuer gespeicherte Target-Repos

### 3. Persistenz

Im Workspace sollen diese Informationen sauber gespeichert werden:
- `.coder/project_context.json`
- aktive Workspace-Roots
- Produkt-Repo-Pfad
- welche Pfade Produktcode sind
- welche Pfade Orchestrierungsartefakte sind

### 4. Prompting

Boss, Coder und Verifier sollen dann nicht nur Freitext bekommen, sondern ein formales Kontextmodell:
- Produktcodebasis
- Arbeits-Workspace
- ausgeschlossene Artefaktpfade
- Fokusdateien pro Root

### 5. TUI

Die TUI sollte spaeter sichtbar machen:
- Workspace Root
- Product Repo Root
- welche Dateien aus welchem Root stammen

## Definition of Done

Dieses Folgeprojekt ist fertig, wenn mindestens Folgendes erreicht ist:

1. Ein Projekt kann ein separates Produkt-Repo explizit konfigurieren.
2. Boss, Coder und Verifier arbeiten mit diesem Target-Repo konsistent.
3. Orchestrierungsartefakte werden nicht mehr mit Produktcode verwechselt.
4. TUI und Status/Doctor zeigen den aktiven Multi-Root-Kontext an.
5. Tests decken Self-Improvement- und Referenz-Repo-Szenarien ab.
