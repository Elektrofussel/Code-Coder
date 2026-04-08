# WebUI Sandbox Deployment

## Empfehlung

Für Produktivumgebungen wie `Lab1` und `Lab2` ist ein containerisiertes Deployment sinnvoll.

Der Hauptgrund ist nicht Sicherheit allein, sondern Betriebsdisziplin:
- `code-coder` und die WebUI lassen sich in einem klar abgegrenzten Root-Filesystem halten
- Python-, Node- und Wrapper-Abhängigkeiten verteilen sich nicht über das ganze Host-System
- Updates, Rollbacks und Cleanup werden reproduzierbarer
- Datenpfade wie `~/.coder/webui` lassen sich als eigenes Volume verwalten
- Altlasten wie Stashes, temporäre Artefakte oder alte virtuelle Umgebungen bleiben im Container-Kontext

## Sinnvolle Trennung

Pragmatischer Aufbau:
- Container-Image für die Anwendung und ihre Runtime
- eigenes persistentes Volume für:
  - `~/.coder/webui`
  - Projekt-Registry
  - Chat-/State-Dateien
- optional separates Workspace-Volume für die bearbeiteten Projekte

Damit bleiben Anwendung und Workspace getrennt verwaltbar:
- Container neu bauen oder ersetzen
- Workspace-Volume erhalten
- WebUI-Daten gezielt sichern oder bereinigen

## Workspace Im Container

Das Workspace kann mit in die Sandbox, aber nur wenn die Anforderungen klar sind.

Sinnvoll:
- bei dedizierten Single-Tenant-Systemen
- wenn die WebUI nur definierte Projektpfade bearbeiten soll
- wenn Snapshot/Rollback und Cleanup wichtiger sind als direkter Host-Zugriff

Weniger sinnvoll:
- wenn viele bestehende Host-Projekte direkt weiterverwendet werden müssen
- wenn Host-Tools, SSH-Keys oder lokale Build-Toolchains breit verfügbar sein sollen

Praktischer Mittelweg:
- `code-coder` selbst im Container
- Workspace als gemountetes Host-Volume unter z. B. `/workspace`
- explizit nur dieses Volume freigeben, nicht das ganze Host-Dateisystem

## Wirkung Auf Die Offenen Probleme

Eine Sandbox löst oder verbessert:
- sauberere Updates
- einfachere Bereinigung von Altlasten
- konsistentere Abhängigkeiten
- weniger Host-Verschmutzung

Eine Sandbox löst nicht automatisch:
- prozesslokale In-Memory-States
- fehlende transaktionale Update-Logik im laufenden Checkout
- Git-/Stash-UX-Probleme in der WebUI

## Empfehlung Fuer Dieses Projekt

Ja, grundsätzlich sinnvoll.

Für `Lab1`/`Lab2` würde ich mittelfristig auf dieses Modell gehen:
1. Container-Image für `code-coder` + WebUI bauen
2. `/workspace` als einziges Projekt-Volume mounten
3. `~/.coder/webui` als separates Daten-Volume mounten
4. systemd auf dem Host nur noch zum Starten des Containers verwenden
5. Updates über neues Image/Release statt `git pull` im Live-Checkout

Das wäre der sauberste Weg, um Wartung, Cleanup und Wiederherstellung deutlich einfacher zu machen.
