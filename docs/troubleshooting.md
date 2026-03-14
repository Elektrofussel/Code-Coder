# API-Referenz und Troubleshooting

## JSON-Schemata

### Boss Dispatch

Der Boss-Dispatch ist das zentrale JSON das der Boss bei jedem Loop erzeugt.

```json
{
  "loop": 1,
  "status": "dispatch|done|blocked",
  "summary": "Kurze Zusammenfassung",
  "goal": "Das Ziel dieses Loops",
  "coder_prompt": "Expliziter Prompt für den Coder",
  "verifier_focus": ["Prüfpunkt 1", "Prüfpunkt 2"],
  "done_when": ["Kriterium 1", "Kriterium 2"],
  "notes": "Zusätzliche Notizen",
  // Nur bei Parallelmodus:
  "coding_tasks": [
    {
      "id": "task-1",
      "title": "Titel der Aufgabe",
      "goal": "Ziel dieser Teilaufgabe",
      "coder_prompt": "Prompt für diese Teilaufgabe",
      "verifier_focus": [],
      "done_when": [],
      "priority": "high|medium|low",
      "focus_paths": ["relativer/pfad"]
    }
  ]
}
```

### Boss Review

Der Boss-Review wird nach dem Verifier-Aufruf ausgeführt.

```json
{
  "loop": 1,
  "status": "done|continue|blocked",
  "summary": "Zusammenfassung des Loop-Ergebnisses",
  "decision": "Entscheidung des Boss",
  "changes_required": ["Änderung 1", "Änderung 2"],
  "next_goal": "Ziel für den nächsten Loop",
  "notes": "Notizen"
}
```

### Coder Output

```json
{
  "loop": 1,
  "status": "implemented|partial|blocked",
  "changes": [
    "created src/main.py",
    "modified src/utils.py: added helper function",
    "deleted old/deprecated.js"
  ],
  "tests": ["pytest tests/ - OK", "npm test - FAIL"],
  "summary": "Was wurde erreicht",
  "notes": "Zusätzliche Informationen",
  "mkdirs": ["new/directory"],
  "deletions": ["old/file.js"]
}
```

### Verifier Output

```json
{
  "loop": 1,
  "status": "accepted|needs_fix|blocked",
  "findings": [
    "Gut implementiert: Funktion X",
    "Fehlt: Dokumentation für Y"
  ],
  "must_fix": ["Dringend: Bug in Z", " Kleinigkeit: Formatierung"],
  "risk_level": "low|medium|high",
  "summary": "Gesamtbewertung"
}
```

---

## Troubleshooting

### Häufige Probleme

#### Problem: "Boss antwortet nicht mehr"

1. **Prüfe den Status:**
   ```bash
   coder status
   coder tui
   ```

2. **Prüfe Logs:**
   ```bash
   coder logs -n 50
   ```

3. **Stoppe und starte neu:**
   ```bash
   coder stop
   coder code --max-loops 1
   ```

#### Problem: "Worker bleibt hängen"

1. **Timeout erhöhen:**
   ```bash
   coder code --worker-timeout 900
   ```

2. **Parallelmodus temporär deaktivieren:**
   ```bash
   coder code --max-parallel 1
   ```

#### Problem: "Verifier meldet immer Fehler"

1. **Prüfe die Projektstruktur:**
   ```bash
   coder doctor
   ```

2. **Boss-Prompt überprüfen** - Die `done_when` Kriterien müssen messbar sein

#### Problem: "Parallelmodus funktioniert nicht"

1. **Prüfe die Konfiguration:**
   ```bash
   coder config --wizard
   # → Parallel-Coder Pool
   ```

2. **Worker-Pool anzeigen:**
   ```bash
   coder status
   ```

#### Problem: "Config geht verloren"

1. **Backup erstellen:**
   ```bash
   coder config --export ~/coder-backup.json
   ```

2. **Restore:**
   ```bash
   coder config --import ~/coder-backup.json
   ```

### Recovery-Schritte

1. **Bei Absturz:**
   ```bash
   coder recover
   ```

2. **Bei Blockade:**
   ```bash
   coder retry verifier --loop 3
   ```

3. **Bei Datenverlust:**
   - Projekt-Plan.md ist append-only und sollte alle Informationen enthalten
   - Artefakte in `.coder/` können helfen

### Logs analysieren

```bash
# Alle Logs
coder logs

# Nur Fehler
coder logs | grep -i error

# Boss-Logs
tail -f .coder/boss_live.log

# Coder-Logs
tail -f .coder/coder_live.log
```

### Performance-Tuning

- **Weniger Loops:** `coder code --max-loops 1`
- **Ohne Live-Session:** `coder code --no-live`
- **Ohne Agenten:** `coder code --no-agents`
- **Kürzerer Timeout:** `coder code --worker-timeout 300`

### Hilfe

```bash
coder --help
coder tui  # Interaktive Hilfe
coder doctor --fix  # Automatische Reparaturversuche
```
