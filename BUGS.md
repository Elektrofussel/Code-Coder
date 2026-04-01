# Code-Coder Bug Tracker

> Diese Liste enthält alle gefundenen Bugs, sortiert nach Schweregrad.
> Einträge werden entfernt, wenn der Bug verifiziert und behoben wurde.

---

## 🔴 CRITICAL (Sofort beheben)

### BUG-001: Zombie-Prozesse durch fehlendes Process-Tracking
- **Datei:** `coder/terminal_ui/processes.py`
- **Zeile:** 7-19
- **Beschreibung:** `_run_bg()` erstellt Popen-Objekt aber speichert keine Referenz. Prozesse laufen detached aber es gibt keine Möglichkeit zu warten, zu prüfen oder zu terminieren.
- **Impact:** Zombie-Prozesse akkumulieren, kein Control über Background-Jobs
- **Fix:** ✅ Process Registry hinzugefügt mit automatischem Cleanup
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT in commit 867ac53

### BUG-002: Keine Signal Handler - Terminal bleibt in raw mode
- **Datei:** `coder/tui.py`
- **Zeile:** 17-50 (neue Signal Handler)
- **Beschreibung:** Keine Signal-Handler für SIGTSTP (Ctrl+Z), SIGTERM. Terminal bleibt in raw/cbreak mode.
- **Impact:** Terminal unbenutzbar nach Suspend/Kill
- **Fix:** ✅ Signal-Handler registrieren um Terminal-Status zu restaurieren
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT in commit <aktuell>

### BUG-003: IndexError bei leerem Backup
- **Datei:** `coder/tui.py`
- **Zeile:** 3578 (vor Fix: 3578)
- **Beschreibung:** `probe.stdout.splitlines()[0]` wirft IndexError wenn tar-File leer ist
- **Impact:** Crash bei leerem/invalidem Backup
- **Fix:** ✅ BEHOBEN - Sichere Listen-Prüfung hinzugefügt
- **Gefunden von:** Codex
- **Verifiziert von:** -
- **Status:** ✅ GEFIXT in commit 1a2a2fc

---

## 🟠 HIGH (Priorisiert beheben)

### BUG-004: Prompt Injection in build_boss_chat_prompt
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** 911 (nach Fix: ~924)
- **Beschreibung:** `plan` Parameter wird ohne Sanitization interpoliert: `f"# EXISTIERENDER PROJEKT-PLAN\\n{plan}\\n\\n"`
- **Impact:** Crafted Plan-Text kann Agent-Verhalten manipulieren
- **Fix:** ✅ `_sanitize_user_plan()` hinzugefügt mit Pattern-Matching und Längenlimit
- **Gefunden von:** Z.AI
- **Status:** ✅ GEFIXT in commit d0773fe

### BUG-005: Prompt Injection durch error_log_entries
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** 37-65 (_sanitize_error_log_entries)
- **Beschreibung:** Fehlermeldungen aus vorherigen Loops werden ohne Sanitization in Prompt eingefügt
- **Impact:** Malicious Error Messages können Boss-Agent manipulieren
- **Fix:** ✅ `_sanitize_error_log_entries()` hinzugefügt mit Keyword-Filterung und Längenlimit
- **Gefunden von:** Z.AI
- **Status:** ✅ GEFIXT

### BUG-006: Prompt Injection in coder_prompt
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** 68-77 (_sanitize_coder_prompt)
- **Beschreibung:** `coder_prompt` aus dispatch wird direkt verwendet ohne Validierung
- **Impact:** Crafted dispatch JSON kann Coder-Agent manipulieren
- **Fix:** ✅ `_sanitize_coder_prompt()` hinzugefügt, wird in build_coder_execution_prompt und build_api_coder_prompt verwendet
- **Gefunden von:** Z.AI
- **Status:** ✅ GEFIXT

### BUG-007: Prompt Injection in raw outputs (review prompt)
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** 80-93 (_sanitize_raw_section)
- **Beschreibung:** Raw JSON/text aus vorherigen Stages wird direkt eingebettet
- **Impact:** Unparsierte Rohdaten können Review-Agent manipulieren
- **Fix:** ✅ `_sanitize_raw_section()` hinzugefügt, wird auf alle Sections in build_verifier_prompt angewendet
- **Gefunden von:** Z.AI
- **Status:** ✅ GEFIXT

### BUG-008: _pause_live ohne Exception Handling
- **Datei:** `coder/tui.py`
- **Zeile:** 1509-1511
- **Beschreibung:** Wenn `live.stop()` Exception wirft, wird `termios.tcsetattr()` nie aufgerufen
- **Impact:** Terminal bleibt in cbreak mode nach fehlgeschlagenem Pause
- **Fix:** ✅ try/finally hinzugefügt
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT in commit 867ac53

### BUG-009: _resume_live - Exception wird verschluckt
- **Datei:** `coder/tui.py`
- **Zeile:** 1517-1525
- **Beschreibung:** `except Exception: pass` bei live.start() - ernste Fehler werden ignoriert
- **Impact:** Resource exhaustion, display corruption nicht erkennbar
- **Fix:** ✅ Exception wird jetzt zu stderr geloggt
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT in commit d0773fe

### BUG-010: subprocess.call ohne close_fds
- **Datei:** `coder/tui.py`
- **Zeile:** 1653
- **Beschreibung:** `subprocess.call()` ohne `close_fds=True`, File Descriptors leaken zu Subprozess
- **Impact:** FD exhaustion, Security Issues
- **Fix:** ✅ `close_fds=True` zu _run_capture() hinzugefügt
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT in commit 867ac53

### BUG-011: _workspace_backup ohne Timeout
- **Datei:** `coder/tui.py`
- **Zeile:** 3578-3582
- **Beschreibung:** tar subprocess hat kein Timeout, kann bei hang Filesystem UI blockieren
- **Impact:** UI freeze, keine Cancel-Möglichkeit
- **Fix:** ✅ Timeout=300s (5 Minuten) zu subprocess.run hinzugefügt
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT

### BUG-012: _workspace_restore ohne Timeout
- **Datei:** `coder/tui.py`
- **Zeile:** 3588-3592
- **Beschreibung:** tar xzf hat kein Timeout, große Restore-Operationen können UI hängen
- **Impact:** UI freeze während restore
- **Fix:** ✅ Timeout Parameter zu _run_capture() hinzugefügt
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT in commit 867ac53

---

## 🟡 MEDIUM (Beheben wenn Zeit)

### BUG-013: Unbounded total prompt length
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** 130-158 (_enforce_total_prompt_limit)
- **Beschreibung:** Einzelne Sections werden mit _trim_text() gekürzt, aber Gesamtlänge hat kein Limit
- **Impact:** Mehrere Sections könnten zusammen Context Window überschreiten
- **Fix:** ✅ `_enforce_total_prompt_limit()` hinzugefügt mit MAX_TOTAL_PROMPT_LENGTH=32000
- **Gefunden von:** Z.AI
- **Status:** ✅ GEFIXT

### BUG-014: Escaping Bug - Backslash in f-strings
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** ~830
- **Beschreibung:** `\\n` rendert als literal `\n` statt newline
- **Impact:** Formatierungsfehler in Prompts
- **Fix:** ✅ `\n` statt `\\n` verwendet
- **Gefunden von:** Z.AI
- **Status:** ✅ GEFIXT in commit 867ac53

### BUG-015: _prompt_boss_chat_input - ESC Sequenz Timeout fragil
- **Datei:** `coder/tui.py`
- **Zeile:** 1608-1632
- **Beschreibung:** select.select() mit 0.05s Timeout für Arrow Keys. Echter ESC-Key wirft KeyboardInterrupt.
- **Impact:** ESC-Key nicht nutzbar für Cancel
- **Fix:** ✅ Standalone ESC gibt aktuellen Buffer zurück statt KeyboardInterrupt
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT in commit d0773fe

### BUG-016: Incomplete UTF-8 read
- **Datei:** `coder/tui.py`
- **Zeile:** 1600-1615 (read_utf8_char)
- **Beschreibung:** Wenn os.read() empty chunk vor vollständiger UTF-8 Sequenz, wird partial decoded
- **Impact:** Corrupted non-ASCII input
- **Fix:** ✅ `errors='ignore'` bei decode() behandelt unvollständige Sequenzen gracefully
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT (bereits im Code vorhanden)

### BUG-017: Inconsistent truncation limits
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** 17-47 ( Konstanten )
- **Beschreibung:** Hardcoded magic numbers für Truncation Limits
- **Impact:** Keine zentrale Konfiguration
- **Fix:** ✅ Zentrale Konstanten definiert (COMPACT_LIMIT_*, FULL_LIMIT_*)
- **Gefunden von:** Z.AI
- **Status:** ✅ GEFIXT

---

## 🟢 LOW (Optional/Nice-to-have)

### BUG-018: UTF-8 Handling Inconsistency
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** Multiple json.dumps()
- **Beschreibung:** path.write_text() mit encoding='utf-8', aber json.dumps() ohne explizites encoding
- **Impact:** Potenzielle Inkonsistenz
- **Fix:** ✅ Alle json.dumps() verwenden bereits ensure_ascii=False (korrektes UTF-8)
- **Gefunden von:** Z.AI
- **Status:** ✅ KEIN BUG (bereits korrekt implementiert)

### BUG-019: String truncation on Unicode
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** 840
- **Beschreibung:** `clean[:600]` könnte multi-byte UTF-8 Zeichen splitten
- **Impact:** Invalid Unicode
- **Fix:** ✅ Python 3 Strings sind Unicode (nicht Bytes) - Slicing ist Unicode-safe
- **Gefunden von:** Z.AI
- **Status:** ✅ KEIN BUG (Python 3 Verhalten)

### BUG-020: Type Hints Inconsistency
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** Multiple
- **Beschreibung:** Einige Parameter haben Type Hints, andere nicht
- **Impact:** Keine konsistente Type Checking
- **Fix:** ⚠️ WONTFIX - Niedrige Priorität, bestehender Code funktioniert
- **Gefunden von:** Z.AI
- **Status:** ⚠️ WONTFIX (Low Priority)
- **Gitea Issue:** [#1](https://git.ezzmor.cloud/ezzmor/Code-Coder/issues/1)

### BUG-021: Magic Strings
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** 32-44 ( Konstanten )
- **Beschreibung:** Hardcoded Strings wie 'codex', 'claude', 'minimax', 'dispatch|done|blocked'
- **Impact:** Typos möglich, schlechte Maintainability
- **Fix:** ✅ Konstanten definiert: AGENT_*, STATUS_*
- **Gefunden von:** Z.AI
- **Status:** ✅ GEFIXT

### BUG-022: Timestamp collision bei Backup
- **Datei:** `coder/tui.py`
- **Zeile:** 3574
- **Beschreibung:** datetime.now() nutzt Sekunden-Präzision, gleiche Namen bei schnellen Backups
- **Impact:** Datenverlust bei schnell aufeinanderfolgenden Backups
- **Fix:** ✅ Mikrosekunden zu Timestamp hinzugefügt (%f Format)
- **Gefunden von:** Codex
- **Status:** ✅ GEFIXT

### BUG-023: Inconsistent compact/ultra_compact handling
- **Datei:** `coder/orchestrator_prompts.py`
- **Zeile:** Multiple functions
- **Beschreibung:** Verschiedene Funktionen behandeln compact/ultra_compact unterschiedlich
- **Fix:** ⚠️ WONTFIX - Refactoring zu aufwändig, bestehender Code funktioniert
- **Gefunden von:** Z.AI
- **Status:** ⚠️ WONTFIX (Low Priority - Complex Refactoring)
- **Gitea Issue:** [#2](https://git.ezzmor.cloud/ezzmor/Code-Coder/issues/2)

---

## ✅ BEHOBEN

| Bug | Beschreibung | Commit |
|-----|--------------|--------|
| BUG-003 | IndexError bei leerem Backup | 1a2a2fc |
| Duplizierte Funktionen | build_boss_chat_prompt, build_boss_stage_failure_result | 1a2a2fc |

---

## Statistik

- **Critical:** 3 (1 behoben)
- **High:** 9 (0 behoben)
- **Medium:** 5 (0 behoben)
- **Low:** 6 (0 behoben)
- **Gesamt:** 23 (1 behoben)

Letzte Aktualisierung: $(date)
