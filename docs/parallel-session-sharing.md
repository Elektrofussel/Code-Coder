# Parallel-Modus: Session-Sharing und Provider-Limits

## Konzept

Wenn mehrere Coder-Worker parallel laufen, nutzen sie **denselben eingerichteten Login** des jeweiligen Providers.
Es ist keine Mehrfach-Anmeldung nötig. Das System startet für jeden Worker einen eigenen Prozess, aber alle
Worker greifen auf dieselben Zugangsdaten zu.

## Wie Session-Sharing funktioniert

### Codex (OpenAI Codex CLI)

- Login erfolgt einmalig via `codex login` (OAuth)
- Die Session wird in `~/.codex/` gespeichert und ist prozessübergreifend nutzbar
- Mehrere parallele Codex-Worker teilen sich dieselbe OAuth-Session
- **Bekannte Limits:** OpenAI enforced Rate-Limits pro Account (Requests/Minute, Tokens/Minute)
  - Bei vielen parallelen Workern können Rate-Limit-Fehler auftreten
  - Empfehlung: max 2–3 parallele Codex-Worker

### Claude (Claude Code CLI)

- Login via `claude login` (OAuth/API-Key)
- Session in `~/.claude/` — prozessübergreifend nutzbar
- Parallele Claude-Worker möglich, aber:
  - Claude hat strikte Token-Rate-Limits pro Minute (abhängig vom Plan)
  - Bei mehreren Workern erhöht sich die parallele Token-Nutzung stark
  - **Empfehlung:** Claude als Boss verwenden, nicht als parallelen Coder-Worker

### z.ai / GLM (Zhipu AI)

- API-Key in `~/.coder/control_center/secrets.json` als `ZAI_API_KEY`
- Kein OAuth-State — rein API-Key-basiert
- Mehrere parallele z.ai-Worker ohne Login-Konflikte möglich
- **Bekannte Limits:** Zhipu AI hat Concurrency-Limits pro API-Key (typisch 5–10 simultane Requests)
- **Empfehlung:** bis zu 3 parallele z.ai-Worker getestet und stabil

### MiniMax

- API-Key in `~/.coder/control_center/secrets.json` als `MINIMAX_API_KEY`
- Rein API-Key-basiert — kein OAuth-State
- Parallele Sessions ohne Login-Konflikte möglich
- **Empfehlung:** MiniMax als Verifier verwenden (sequenziell), nicht als parallelen Coder-Worker
  (MiniMax ist für Verifier-Aufgaben optimiert)

## Empfohlene Worker-Pools

| Konfiguration         | Beispiel                         | Empfehlung |
|-----------------------|----------------------------------|------------|
| 1 Worker (Single)     | `1x codex`                       | Stabil, Standardbetrieb |
| 2 Worker              | `2x codex`                       | Stabil für die meisten Projekte |
| 2 Worker gemischt     | `1x codex + 1x zai`              | Gut wenn Codex Rate-Limits erreicht werden |
| 3 Worker              | `2x codex + 1x zai`              | Max empfohlen für Codex |
| 5 Worker              | `3x codex + 2x zai`              | Nur für sehr große Projekte, Rate-Limits beachten |

## Was passiert bei Provider Rate-Limits

1. Der betroffene Worker gibt einen Fehler zurück
2. `run_parallel_tasks` markiert den Worker-Result als `status: blocked`
3. `detect_parallel_conflicts` schließt blocked Tasks von der Merge-Phase aus
4. Der Boss erhält im Review-Prompt den Hinweis über blocked Tasks
5. Im nächsten Loop dispatcht der Boss die nicht umgesetzten Tasks erneut

## Verifier-Queue und Session-Sharing

Der Verifier läuft **immer sequenziell** — auch im Parallelmodus. Es gibt also immer nur eine Verifier-Session
gleichzeitig, unabhängig von der Worker-Anzahl.

Der `verifierBacklogThreshold` kontrolliert, wann das System den nächsten Coder-Loop drosselt:
- Wenn mehr als N Verifier-Aufgaben ausstehen, wird `maxWorkers` temporär reduziert
- Standard-Threshold: 2

## Konfiguration prüfen

```bash
# Aktuellen Parallel-Status anzeigen
coder status

# Doctor-Check für Parallel-Konfiguration
coder doctor

# Parallel-Pool interaktiv konfigurieren
coder config --wizard
```

## Sicherheitshinweise

- Parallele Worker arbeiten in **isolierten Workspaces** (`.coder/parallel/runs/`)
- Änderungen werden erst nach Abschluss aller Worker zusammengeführt
- Dateikonflikte werden erkannt — der zuerst fertige Worker "gewinnt"
- Konflikte werden dem Boss explizit gemeldet für Re-Dispatch im nächsten Loop
