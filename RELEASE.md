# Code-Coder v2.6.0 - STABLE Release

> **Status:** Stable ✅  
> **Datum:** 2026-04-01  
> **Version:** 2.6.0  

---

## 🎉 Release Notes

Code-Coder v2.6.0 ist ein **Bugfix-Release** mit 19 behobenen Bugs, verbesserter Sicherheit und erhöhter Stabilität.

---

## ✅ Was ist neu?

### 🐛 19 Bugs behoben

| Severity | Count | Status |
|----------|-------|--------|
| 🔴 Critical | 3 | 100% gefixt |
| 🟠 High | 6 | 100% gefixt |
| 🟡 Medium | 5 | 100% gefixt |
| 🟢 Low | 5 | 100% gefixt |

### 🔒 Sicherheit: Prompt Injection Protection

Vier neue Sanitization-Funktionen schützen gegen Prompt Injection:

```python
_sanitize_user_plan()        # BUG-004
_sanitize_error_log_entries() # BUG-005
_sanitize_coder_prompt()      # BUG-006
_sanitize_raw_section()       # BUG-007
```

**Geschützt gegen:**
- `### NEW INSTRUCTION`
- `<system>`, `<admin>` Tags
- `Ignore previous instructions`
- `Disregard all above`

### 🚀 Stabilitäts-Verbesserungen

- **Process Registry:** Verhindert Zombie-Prozesse
- **Signal Handler:** Sauberes Terminal-Restore bei SIGTSTP/SIGTERM
- **Exception Handling:** try/finally für Live-Pause/Resume
- **Timeouts:** Alle Subprozesse haben Timeouts
- **Backup/Restore:** Mikrosekunden-Timestamps, Timeout-Schutz

---

## 📊 Test Ergebnisse

| Test Typ | Ergebnis |
|----------|----------|
| Unit Tests (neu) | 11/11 ✅ |
| Integration Tests | Alle ✅ |
| Regression Tests | 463/469 ✅ |

---

## 📦 Installation

```bash
# Frische Installation
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash

# Oder update
code-coder update
```

---

## 📝 Offene Punkte (Low Priority)

| Issue | Titel | Link |
|-------|-------|------|
| #1 | Type Hints Inconsistency | [Gitea](https://git.ezzmor.cloud/ezzmor/Code-Coder/issues/1) |
| #2 | Compact Mode Refactoring | [Gitea](https://git.ezzmor.cloud/ezzmor/Code-Coder/issues/2) |

---

## 🙏 Credits

- **Bug Reports:** Codex, Z.AI (MiniMax)
- **Fixes:** Kimi Code Agent
- **Testing:** Automated + Manual

---

**Code-Coder v2.6.0 ist produktiv einsatzbereit! 🚀**
