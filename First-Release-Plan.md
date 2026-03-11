# First Release Plan

## Ziel

Code-Coder soll vom aktuellen funktionsfähigen, aber noch beta-artigen Zustand auf einen belastbaren `v1.0`-Stand gebracht werden.
Der Fokus liegt zuerst auf Stabilität und sauberem Betrieb, danach auf UX/TUI, danach auf Release-Reife und erst zum Schluss auf Öffnung für weitere Agenten und freie Rollenwahl.

## Grundsatz für den First Release

Für `v1.0` gilt:

- stabiler Kern ist wichtiger als maximale Flexibilität
- offiziell unterstützte Kombinationen sind wichtiger als theoretisch mögliche Kombinationen
- Recovery und Diagnose sind wichtiger als neue Provider
- TUI soll die primäre Bedienoberfläche werden, aber nicht auf Kosten der Laufstabilität

## Release-Kriterien für v1.0

Der First Release ist erreicht, wenn alle folgenden Punkte erfüllt sind:

1. `setup`, `init`, `code`, `config`, `update`, `uninstall`, `doctor` und `tui` laufen reproduzierbar auf frischen LXCs/VMs.
2. Die offiziell unterstützten Agent-Kombinationen sind definiert und getestet.
3. Hänger, Provider-Fehler, Retry-Fälle und Recovery-Zustände sind systemseitig sauber behandelbar.
4. Die TUI kann einen gesamten normalen Projektlauf sinnvoll steuern und erklären.
5. Config- und Workspace-Migrationen für ältere Stände funktionieren.
6. Versionierung, Release-Prozess und Dokumentation sind auf `v1.0`-Niveau.

## Priorisierte Reihenfolge

Diese Reihenfolge gilt als technische Umsetzungsreihenfolge:

1. Laufstabilität hart machen
2. TUI und Bedienbarkeit als Primäroberfläche stärken
3. Produktreife und Betrieb absichern
4. Architektur für freie Rollenwahl vorbereiten
5. Weitere Agenten und Provider integrieren

## Phase 1: Laufstabilität hart machen

### Ziel

Der Orchestrator muss unter realen Bedingungen stabil laufen, auch wenn einzelne Agents hängen, falsche Ausgaben liefern oder Provider sich schlecht verhalten.

### Milestone 1.1: Echte Supervisor-/Recovery-Logik

#### Umfang

- Watchdog von reinem Status-Tracking auf echte Recovery-Logik erweitern
- getrennte Zustände für `running`, `recovering`, `stuck`, `degraded`, `blocked`, `finished`
- definierte Retry-Policies pro Rolle:
  - Boss
  - Coder
  - Verifier
- definierte Recovery-Aktionen:
  - Retry gleicher Agent
  - Wechsel auf Fallback-Agent
  - Loop blockieren
  - Run sauber stoppen
- Laufzeit-Metadaten und Recovery-Ereignisse persistieren

#### Definition of Done

- Jeder Agent-Lauf hat eine definierte Zustandsmaschine.
- Recovery ist nicht nur im Log sichtbar, sondern systemisch wirksam.
- Ein hängender Agent führt nicht zu unklarem Gesamtzustand.
- `coder status`, `coder doctor` und TUI zeigen Recovery-Status korrekt.

### Milestone 1.2: Harte Validierung von Boss-, Coder- und Verifier-Outputs

#### Umfang

- JSON-Schema-Validierung für alle Hauptrollen
- strukturierte Fehlerklassifikation:
  - invalid output
  - timeout
  - provider error
  - partial success
  - unsafe result
- klare Regeln, wann ein Output akzeptiert, normalisiert oder verworfen wird
- Verhinderung stiller Success-Fälle bei fehlerhaften Outputs

#### Definition of Done

- Kein Boss-, Coder- oder Verifier-Output kann ungeprüft durchrutschen.
- `done` ist nur noch möglich, wenn die Systemlogik das Ergebnis als konsistent akzeptiert.
- Invalides JSON oder semantisch falsches JSON führt zu klaren Recovery- oder Blocking-Pfaden.

### Milestone 1.3: Weniger providerabhängige Sonderfälle im Hauptpfad

#### Umfang

- gemeinsame Agent-Abstraktion mit klaren Capabilities
- saubere Trennung:
  - CLI-Agent mit Workspace-Zugriff
  - API-Agent mit strukturierter Änderungsrückgabe
  - Review-Agent
- Sonderlogik für Provider aus dem Hauptpfad in klar benannte Adapter verschieben

#### Definition of Done

- Der Orchestrator kennt keine unkontrollierten Provider-Sonderpfade mehr.
- Unterschiede zwischen `claude`, `codex`, `minimax`, `z.ai` liegen überwiegend in Adapter- und Capability-Schichten.
- Neue Provider sind architektonisch vorbereiteter als heute.

### Milestone 1.4: Resume-Fähigkeit nach Abbruch oder Disconnect

#### Umfang

- Run-State so speichern, dass ein unterbrochener Lauf wieder aufgenommen werden kann
- Resume-Punkte definieren:
  - vor Boss-Dispatch
  - nach Coder
  - nach Verifier
  - vor Boss-Review
- Erkennung von stale Runs und Orphan-Prozessen
- `coder resume` oder gleichwertige Resume-Funktion für TUI/CLI vorbereiten

#### Definition of Done

- SSH-Abbruch oder TUI-Abbruch zerstört keinen laufenden Projektzustand.
- Ein Run kann sauber als `resumeable`, `stale` oder `dead` markiert werden.
- Manuelle Recovery ist nur noch Ausnahme, nicht Normalfall.

## Phase 2: TUI als Primäroberfläche stärken

### Ziel

Die TUI soll nicht nur ein Monitor, sondern die zentrale Steueroberfläche sein.

### Milestone 2.1: Run-Steuerung pro Rolle und pro Loop

#### Umfang

- Run stoppen, pausieren, fortsetzen, neu starten
- Retry einzelner Schritte:
  - Boss-Dispatch
  - Coder
  - Verifier
  - Boss-Review
- pro Loop sichtbare Statusanzeige
- pro Rolle sichtbare letzte Aktion und letzter Fehler

#### Definition of Done

- Der Nutzer kann einen hängenden oder fehlerhaften Run vollständig aus der TUI bedienen.
- TUI und CLI zeigen denselben echten Laufzustand.
- Einzelne Loop-Schritte können gezielt wiederholt werden.

### Milestone 2.2: Review- und Diff-Sicht ausbauen

#### Umfang

- lesbare Darstellung geänderter Dateien
- Diff-Ansicht für aktuelle Änderungen
- History/Artefakte pro Run und pro Loop
- bessere Human-Übersetzung von JSON-Artefakten
- Fokus auf:
  - was wurde geändert
  - was wurde verifiziert
  - was ist noch offen

#### Definition of Done

- Der Nutzer kann in der TUI nachvollziehen, was der Coder real verändert hat.
- Der Verifier-Output ist lesbar und technisch brauchbar.
- Die TUI reicht für normale Review-Zyklen aus, ohne ständig in Rohdateien wechseln zu müssen.

### Milestone 2.3: Präzisere Hilfe und Fehlermeldungen

#### Umfang

- kontextsensitive Hilfe in der TUI
- bessere Erklärung der Status- und Watchdog-Zustände
- konkrete Handlungsempfehlungen bei Fehlern
- klare Trennung zwischen:
  - stable path
  - advanced path
  - experimental path

#### Definition of Done

- Ein Nutzer versteht aus der TUI heraus, was gerade passiert und was als Nächstes zu tun ist.
- Häufige Fehlerbilder können ohne Repo-Inspektion verstanden werden.

## Phase 3: Produktreife und Betrieb

### Ziel

Der Coder soll nicht nur lokal „irgendwie laufen“, sondern release-fähig und reproduzierbar betreibbar sein.

### Milestone 3.1: Reproduzierbare E2E-Testmatrix

#### Umfang

- frische LXC-/VM-Testpfade definieren
- stabile Test-Szenarien für unterstützte Kombinationen
- dokumentierte Smoke- und Full-E2E-Pfade
- Testartefakte und Ergebnisprotokolle standardisieren

#### Definition of Done

- Ein frisches System kann wiederholbar geprüft werden.
- Unterstützte Setups sind durch echte E2E-Läufe abgesichert.

### Milestone 3.2: Support-Matrix definieren

#### Umfang

- offizielle stabile Kombinationen definieren
- experimentelle Kombinationen markieren
- klare Einschränkungen pro Agent/Provider dokumentieren

#### Definition of Done

- Für jede unterstützte Kombination ist klar:
  - stabil
  - eingeschränkt
  - experimentell
- Wizard, Doctor, README und TUI spiegeln diese Einstufung.

### Milestone 3.3: Versionierung, Release-Prozess, Migrationen

#### Umfang

- semantische Versionierung festlegen
- Release-Checkliste formal machen
- Migrationspfade für ältere Configs/Werkspaces
- Upgrade-Hinweise für bestehende Installationen

#### Definition of Done

- `v1.0.0` kann sauber bezeichnet und ausgeliefert werden.
- Alte Installationen lassen sich kontrolliert auf den neuen Stand bringen.

### Milestone 3.4: Secrets- und Credential-Strategie härten

#### Umfang

- Secrets klar von Config trennen
- Token/API-Key-Handling vereinheitlichen
- weniger ad-hoc Auth-Sonderbehandlung
- saubere Export-/Import-Regeln mit und ohne Secrets

#### Definition of Done

- Secrets liegen nur an den vorgesehenen Orten.
- Export/Import und Wizard verhalten sich konsistent.
- Credentials werden nicht unnötig dupliziert oder versehentlich offengelegt.

## Phase 4: Architektur für freie Rollenwahl vorbereiten

### Ziel

Freie Rollenwahl soll möglich werden, aber nur auf Basis einer belastbaren Capability-Architektur.

### Milestone 4.1: Rollen von Agent-Namen entkoppeln

#### Umfang

- Rollenvalidierung auf Capability-Basis umbauen
- Agenten deklarieren:
  - boss-capable
  - coder-capable
  - verifier-capable
- Wizard, Doctor und TUI auf Capabilities statt Hartcodierung umstellen

#### Definition of Done

- Rollenregeln hängen nicht mehr an festen Agent-Namen.
- Neue Agenten können technisch sauber für Rollen freigeschaltet werden.

### Milestone 4.2: Freie Rollenwahl kontrolliert öffnen

#### Umfang

- Rollenwahl im Wizard erweitern
- Kombinationen validieren
- instabile Kombinationen klar markieren
- Support-Matrix als harte Leitplanke nutzen

#### Definition of Done

- Freie Rollenwahl ist technisch möglich.
- Nicht unterstützte oder riskante Kombinationen werden nicht stillschweigend als stabil verkauft.

## Phase 5: Weitere Agenten und Provider

### Ziel

Nach dem stabilen First Release soll die Plattform kontrolliert erweitert werden.

### Milestone 5.1: Neue Agenten integrieren

#### Kandidaten

- `kimi`
- `grok`
- `gemini`
- `openrouter`
- weitere OpenAI-kompatible Provider

#### Umfang

- einheitliche Provider-/Agent-Definition
- Modellwahl
- Auth-Wizard
- Health-Probe
- Rolle-Capabilities
- Doku und Support-Status

#### Definition of Done

- Neue Agenten können ohne Architekturbruch ergänzt werden.
- Jeder neue Agent hat:
  - Setup-Pfad
  - Probe-Pfad
  - TUI-/Doctor-Sicht
  - klare Support-Einstufung

## Vom User gewünschte Priorisierung, technisch eingeordnet

Die gewünschte Reihenfolge wird so umgesetzt:

1. echte Supervisor-/Recovery-Logik für alle Agent-Läufe
2. klare Behandlung für `stuck`, `retry`, `provider degraded`, `partial success`
3. strengere Validierung von Boss-, Coder- und Verifier-Outputs
4. weniger providerabhängige Sonderfälle im Hauptpfad
5. echte Resume-Fähigkeit nach SSH-Abbruch oder Prozesskill
6. TUI noch klarer als Primäroberfläche ausbauen
7. Run-Stop/Resume/Retry/Restart pro Loop und pro Rolle
8. bessere Diff-/Datei-Review direkt in der TUI
9. präzisere Fehlermeldungen mit konkreter Handlungsempfehlung
10. klare Doku: `stable path` vs. `advanced path`
11. definierte Support-Matrix
12. saubere Versionierung und Releases
13. Migrationslogik für alte Configs/Werkspaces
14. bessere Secrets-/Credential-Strategie
15. freie Rollenwahl für Agents
16. nachträgliche Integration weiterer Agents/Provider

## Empfohlene Release-Aufteilung

### v0.9.x Stabilisierung

- Phase 1 vollständig
- Phase 2 weitgehend
- Phase 3.1 und 3.2 mindestens begonnen

### v1.0.0 First Release

- Phase 1 vollständig
- Phase 2 vollständig
- Phase 3 vollständig
- Phase 4 und 5 bewusst noch nicht vollständig nötig

### v1.1+

- freie Rollenwahl
- neue Agenten
- größere Capability-Öffnung

## Nicht-Ziele für v1.0

Diese Punkte sind bewusst nicht zwingend Teil des First Release:

- beliebige Agenten für jede Rolle ohne Support-Matrix
- breite Provider-Expansion vor Stabilisierung des Kerns
- maximale Funktionsmenge auf Kosten reproduzierbarer Laufstabilität

## Nächster operativer Schritt

Der nächste sinnvolle Schritt ist:

1. Phase 1 in konkrete technische Arbeitspakete zerlegen
2. Supervisor-/Recovery-Zustandsmodell definieren
3. danach direkt Milestone 1.1 implementieren

## Konkrete Folgeplanung

Für den direkten Einstieg in die Umsetzung von Phase 1 / Milestone 1.1 siehe:

- [docs/roadmap/PHASE_1_M1_SUPERVISOR.md](/root/Code-Coder/docs/roadmap/PHASE_1_M1_SUPERVISOR.md)
