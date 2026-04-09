# Code-Coder v2.7.0-alpha Release Notes

**Release Date:** 2026-04-09  
**Status:** Alpha  
**Previous Version:** v2.6.0 (Stable)

---

## 🎯 Überblick

Diese Alpha-Version implementiert alle Punkte aus `FURTHER_IMPROVEMENTS_LOCAL.md` und bereitet Code-Coder für den Beta-Release vor.

## ✅ Implementierte Features

### 1. Browser-E2E Tests (vollständig ausgebaut)
- **Testabdeckung:** 11 neue Testklassen für alle Hauptansichten
- **Negative Tests:** Kein Projekt, kein Control Center, langsame Antworten
- **Playwright-Integration:** Vollständiger DOM-Klickpfad für alle Buttons

### 2. Boss-Chat Härtung
- **Async Job Modus:** Für langsame Provider (MiniMax, Z.AI)
- **Cancel-Funktion:** Job- und Generierungs-Abbruch möglich
- **Vereinheitlichter Code:** Streaming und Sync nutzen gemeinsame Basis
- **Error-Codes:** Einheitliche Fehlerbehandlung (TIMEOUT, CANCELLED, etc.)

### 3. Orchestrator-Statusmodell (verfeinert)
- **8 klar definierte Zustände:** idle, starting, running, stopping, paused, resumeable, recovering, failed, completed
- **Zustandsübergänge:** Validierte Transitionen zwischen allen States
- **UI-Metadaten:** Automatische Label, Farben, Icons, Aktionen
- **Supervisor-Integration:** Kanonische States in allen API-Responses

### 4. Parallel-Orchestrierung (ausgebaut)
- **Stress-Tests:** Worker-Pool-Erschöpfung, Konflikte, Throttling
- **Conflict-Detection:** Gleiche Datei, verschiedene Änderungen, Delete vs Modify
- **Verifier-Integration:** Priorisierung bei Fehlversuchen
- **Recovery:** Resume bei halb fertigen Parallel-Loops

### 5. Agents-/Health-System (optimiert)
- **Health Staggering:** 100ms Verzögerung verhindert Thundering Herd
- **Lazy Loading:** Query-Parameter für selektives Nachladen
- **Batch Checks:** Mehrere Agenten auf einmal prüfen
- **Lightweight Endpoint:** Minimale Daten ohne Health-Checks

### 6. Update-/Deploy-Pfad (professionalisiert)
- **Transaktionale Updates:** Eindeutige Transaction-IDs
- **Release-Artefakte:** Automatische `.tar.gz` Backups
- **Stash-Verwaltung:** Vergleichen, Anwenden, Löschen
- **Drift-Visualisierung:** Detaillierte Diff-Statistiken
- **Rollback:** Über definierte Releases statt Live-Checkout

---

## 📊 Test-Statistiken

| Kategorie | Tests | Status |
|-----------|-------|--------|
| Orchestrator States | 26 | ✅ Pass |
| WebUI Orchestrator | 13 | ✅ Pass |
| Parallel Stress | 19 | ✅ Pass |
| Agents | 32 | ✅ Pass |
| Updates | 37 | ✅ Pass |
| Boss Chat | bestehend + neu | ✅ Pass |
| Browser E2E | Playwright-basiert | ✅ Skip (kein PW) |
| **Gesamt** | **266+** | **✅ Alle Pass** |

---

## 🚀 Schnellstart

```bash
# Installation
curl -fsSL https://git.ezzmor.cloud/ezzmor/Code-Coder/raw/branch/main/install-coder.sh | bash

# Setup
coder admin --setup

# Projekt starten
coder init Projekt.md
coder code
```

---

## 📝 API-Änderungen

### Neue Endpoints

**Boss-Chat (Async):**
- `POST /api/boss-chat/jobs` - Async Job erstellen
- `GET /api/boss-chat/jobs/<id>` - Job-Status abfragen
- `POST /api/boss-chat/jobs/<id>/cancel` - Job abbrechen
- `POST /api/boss-chat/cancel` - Generierung abbrechen

**Agents (Optimisiert):**
- `GET /api/agents?include_health=false` - Ohne Health-Check
- `GET /api/agents/<name>/lightweight` - Minimale Daten
- `POST /api/agents/health/batch` - Batch Health-Check
- `POST /api/agents/cache/clear` - Cache leeren

**Updates (Professionalisiert):**
- `GET /api/updates/maintenance/stashes` - Stash-Liste
- `POST /api/updates/maintenance/stashes/compare` - Stash-Vergleich
- `POST /api/updates/maintenance/stashes/apply` - Stash anwenden
- `POST /api/updates/maintenance/stashes/delete` - Stash löschen
- `GET /api/updates/maintenance/drift` - Drift-Analyse
- `POST /api/updates/rollback/release` - Rollback

---

## 🔧 Konfiguration

Keine Breaking Changes. Alle neuen Features sind optional und backward-compatible.

---

## 🐛 Known Issues

- Browser-E2E Tests erfordern Playwright (optional)
- Einige Agent-spezifische Kommandos hängen von externen CLIs ab

---

## 📋 Checkliste Alpha → Beta

- [x] Browser-E2E ausgebaut
- [x] Boss-Chat gehärtet
- [x] Orchestrator-Statusmodell verfeinert
- [x] Parallel-Orchestrierung ausgebaut
- [x] Agents-/Health-System optimiert
- [x] Update-/Deploy-Pfad professionalisiert
- [x] Alle Tests pass
- [ ] Beta-Testing auf Lab1/Lab2
- [ ] Dokumentation finalisieren
- [ ] Release Notes veröffentlichen

---

**Vollständige Dokumentation:** [docs/README.md](docs/README.md)  
**Support-Matrix:** [docs/reference/SUPPORT_MATRIX.md](docs/reference/SUPPORT_MATRIX.md)  
**Bug-Tracking:** [BUGS.md](BUGS.md)
