# Code-Coder v2.7.0-alpha - Alpha Release

> **Status:** Alpha ⚠️  
> **Datum:** 2026-04-10  
> **Version:** 2.7.0-alpha  

---

## 🎉 Release Notes

Code-Coder v2.7.0-alpha ist der aktuelle Alpha-Stand vor dem Beta-Release. Der Fokus liegt auf WebUI-Stabilisierung, Update-Pfad, Orchestrator-Härtung und Browser-/Host-Verifikation.

---

## ✅ Was ist neu?

### WebUI stabilisiert

- Reload-/Initialisierungsfehler im Dashboard und Update-Tab behoben
- Sprachumschaltung robust gegen blockiertes Storage gemacht
- Große Teile der WebUI auf DE/EN/FR-i18n umgestellt
- Appearance-Settings wired: Theme, Sidebar-Collapse, Animationen, Compact Mode
- Auto-Refresh- und Auto-Save-Settings funktional angebunden

### Update-Pfad gehärtet

- WebUI- und Code-Coder-Version auf gemeinsame Release-Quelle gezogen
- Update-SSE-Parsing im Frontend robuster gemacht
- Versionsdrift im Update-Tab behoben
- Install-/Restart-Flow im WebUI-Updatepfad stabilisiert

### Alpha-Funktionalität ausgebaut

- Boss-Chat Async-/Cancel-Pfad
- Orchestrator-Statusmodell und UI-Härtung
- Agents-/Health-Optimierungen
- Erweiterte Update-/Rollback-/Maintenance-Endpunkte

---

## 📊 Verifikation

| Test Typ | Ergebnis |
|----------|----------|
| JS Syntax Checks | ✅ |
| Lokale API-Checks | ✅ |
| Lab1 Deploy + Service | ✅ |
| WebUI Update-Versionen konsistent | ✅ |

---

## 📦 Installation

```bash
# Frische Installation
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash

# Oder update
code-coder update
```

---

## 📝 Alpha-Status

- Dieser Stand ist absichtlich als `alpha` markiert.
- Browser-E2E und vollständige Host-Abnahme sind weit fortgeschritten, aber noch nicht als Beta abgeschlossen.
- Release-, Versions- und WebUI-Updatepfade sind jetzt repo-intern konsistent.

---

## 🙏 Credits

- **Bug Reports:** Codex, Z.AI (MiniMax)
- **Fixes:** Kimi Code Agent
- **Testing:** Automated + Manual

---

**Code-Coder v2.7.0-alpha ist der aktuelle verifizierte Alpha-Stand.**
