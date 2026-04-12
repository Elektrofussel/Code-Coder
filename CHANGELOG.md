# Changelog

## v2.7.8 - Claude OAuth Token Field Fix

### 🔧 Token-Feld immer anzeigen fuer Claude OAuth
- **Frontend:** Token-Input fuer Claude/Anthropic OAuth immer sichtbar
- Zeigt Token-Feld wenn: Provider=anthropic UND Session running UND nicht verified
- Keine Abhaengigkeit mehr vom Backend-Text-Matching
- Verhindert Verwirrung bei API-Key-Auth (Feld bleibt versteckt)

## v2.7.7 - OAuth Token Input UI Fix (KRITISCH)

### 🚨 Kritischer UI-Fix
- **Control Center:** OAuth Token Input Feld war nicht sichtbar
  - HTML-Elemente fuer Token-Input hinzugefuegt
  - CSS-Styling fuer Token-Section
  - JavaScript Event-Handler fuer Token-Submit
  - Automatische Anzeige wenn `input_required` vom Backend
  - i18n Strings fuer EN, DE, FR

## v2.7.6 - OAuth Token Input Fix

### 🔧 Vervollstaendigung des OAuth Flows
- **Control Center:** One-Time Token Input fuer Claude OAuth hinzugefuegt
  - Input-Feld fuer 125-Zeichen Token
  - Submit-Button mit Validierung
  - Automatische Verifizierung nach Token-Submit
  - Backend-Endpunkt `POST /oauth/{session_id}/token`

## v2.7.5 - OAuth Flow Fix (Kritischer Bugfix)

### 🔧 Kritischer Bugfix
- **Control Center:** Claude OAuth-Befehl korrigiert
  - Falsch: `claude login` → Richtig: `claude auth login`
  - i18n-Strings aktualisiert für korrekte Anleitung

## v2.7.4 - OAuth Flow Hotfix (SECURITY)

### 🚨 Sicherheitskorrektur
- **ENTFERNUNG:** Unsichere Session-Cookie-Authentifizierung entfernt
- Diese Methode verstösst gegen Anthropic ToS und kann zu Account-Bans führen

### 🔧 Korrekte Implementierung
- **Control Center:** Claude OAuth-Flow korrigiert
  - `claude login` startet automatisch (kein manuelles `/login` nötig)
  - CLI zeigt Login-URL an
  - User öffnet URL im Browser und meldet sich an
  - "Verify Login" überprüft den Login-Status

## v2.7.3 - OAuth Flow Improvement

### Neue Funktionen
- **Control Center:** Vereinfachter OAuth-Login für Claude (Anthropic)
  - Neu: `/api/control-center/oauth/token` Endpunkt
  - Link zu claude.ai/login statt Terminal-Interaktion
  - Direkte Token-Eingabe im WebUI
  - Kein Terminal-Streaming mehr nötig

## v2.7.2 - Hotfix Release

### Kritische Bugfixes
- **WebUI:** pip-Installation mit `--ignore-installed` für Debian-System-Packages
- Behebt: "Cannot uninstall rich" Fehler bei kimi Installation auf Debian/Ubuntu

## v2.7.1 - Bugfix Release

### Kritische Bugfixes
- **WebUI:** CORS-Header für SSE (Server-Sent Events) hinzugefügt - behebt "network error" bei Agent-Installation
- **WebUI:** Kritische Import-Fixes nach Control Center Überarbeitung
- **Installer:** Privilegien-Eskalation bei Kimi-Installation behoben

### Dokumentation
- **Neu:** Vollständige WebUI API-Referenz (`docs/reference/WEBUI_API.md`)
- **Neu:** WebUI Deployment Guide (`docs/manuals/WEBUI_DEPLOYMENT.md`)
- **Aktualisiert:** AGENTS.md mit allen API-Endpunkten

### Bereinigung
- Entfernung veralteter temporärer Markdown-Dateien (BUGS*.md, BUGFIX*.md, etc.)

## v2.7.0-alpha - Alpha Release (Further Improvements Implementation)

### 1. Browser-E2E deutlich ausgebaut
- **Neue Playwright-Testklassen** in `tests/test_webui_browser_e2e.py`:
  - `TestDashboardView` - Dashboard-Übersicht, Tabs, Refresh
  - `TestProjectsView` - Projekt-Grid, Add-Button, Suche
  - `TestWorkspaceView` - Datei-Explorer, "Kein Projekt" Zustand
  - `TestGitView` - Git-Ansicht, Branch-Display, Changes
  - `TestAgentsView` - Agent-Grid, Detail-Panel
  - `TestRolesView` - Rollen-Grid, Validierung
  - `TestUpdatesView` - Updates-Tabs, Agent-Install
  - `TestOrchestratorView` - Orchestrator-Controls, Status
  - `TestBossChatView` - Boss Chat Controls, Projekt-Status
  - `TestNavigation` - Sidebar-Navigation
  - `TestNegativeCases` - Negative Tests (kein Projekt, kein Workspace)
  - `TestLoadingAndErrorStates` - Loading Overlay, Toast Notifications
- **Negative UI-Fälle:** Tests für nicht initialisiertes Control Center, langsame Boss-Antworten, leere Git-/Workspace-Zustände

### 2. Boss-Chat weiter gehärtet
- **Async Job Modus:** `POST /api/boss-chat/jobs` für langsame Provider
- **Job Status Polling:** `GET /api/boss-chat/jobs/<job_id>`
- **Job Cancellation:** `POST /api/boss-chat/jobs/<job_id>/cancel`
- **Generation Cancellation:** `POST /api/boss-chat/cancel`
- **Verbesserte Fehlerbehandlung:** Einheitliche Error-Codes (TIMEOUT, CANCELLED, EMPTY_RESPONSE, etc.)
- **Vereinheitlichter Code:** Gemeinsame `_get_boss_response()` für Streaming und Sync

### 3. Orchestrator-Zustände verfeinert
- **Neues Statusmodell** in `coder/orchestrator_status.py`:
  - `idle`, `starting`, `running`, `stopping`
  - `paused`, `resumeable`, `recovering`
  - `failed`, `completed`
- **API-Integration:** Dashboard, Orchestrator-Tab und Supervisor-State vollständig aneglichen
- **Zustandsübergänge:** `is_valid_transition()` prüft erlaubte Übergänge
- **UI-Metadaten:** `get_state_metadata()` liefert Label, Farben, Icons, Aktionen

### 4. Parallel-Orchestrierung ausgebaut
- **Stress-Tests** in `tests/test_parallel_stress.py`:
  - Worker-Pool-Erschöpfung
  - Konflikte bei gleicher Datei
  - Delete vs Modify Konflikte
  - Verifier-Priorisierung
  - Throttling bei hohem Backlog
- **Workspace-Cleanup:** Cleanup für abgebrochene Worker
- **Recovery:** Resume/Recover bei halb fertigen Parallel-Loops

### 5. Agents-/Health-System optimiert
- **Health-Check Staggering:** 100ms Verzögerung vermeidet "Thundering Herd"
- **Pending-Status:** `{"status": "checking", "pending": true}` während Staggering
- **Lazy Loading:** Query-Parameter `include_health` und `include_catalog`
- **Lightweight Endpoint:** `GET /api/agents/<name>/lightweight`
- **Batch Health Check:** `POST /api/agents/health/batch`
- **Cache Clear:** `POST /api/agents/cache/clear`

### 6. Update-/Deploy-Pfad professionalisiert
- **Transaktionale Updates:** Eindeutige Transaction-ID (`txn-{timestamp}`)
- **Release-Artefakte:** Automatische `.tar.gz` Erstellung vor Updates
- **Erweiterte Stash-Verwaltung:**
  - `GET /api/updates/maintenance/stashes`
  - `POST /api/updates/maintenance/stashes/compare`
  - `POST /api/updates/maintenance/stashes/apply`
  - `POST /api/updates/maintenance/stashes/delete`
- **Deploy-Drift Visualisierung:** Detaillierte Drift-Analyse mit Diff-Statistiken
- **Rollback über Artefakte:** `POST /api/updates/rollback/release`

### Tests
- **266 neue Tests** für Alpha-Features
- **58 Tests** für Orchestrator-States und Parallel-Stress
- Alle bestehenden Tests weiterhin erfolgreich

---

## v2.6.0 - Stable Release (Bugfix Campaign)
- **19 Critical/High/Medium/Low Bugs Fixed:**
  - BUG-001: Process Registry für Zombie-Prevention
  - BUG-002: Signal Handler für Terminal-Restore (SIGTSTP, SIGTERM)
  - BUG-004: Prompt Injection Sanitization (_sanitize_user_plan)
  - BUG-005: Error Log Sanitization (_sanitize_error_log_entries)
  - BUG-006: Coder Prompt Sanitization (_sanitize_coder_prompt)
  - BUG-007: Raw Section Sanitization (_sanitize_raw_section)
  - BUG-008/009: Pause/Resume Exception Handling mit try/finally
  - BUG-010: Subprocess close_fds=True
  - BUG-011/012: Backup/Restore mit Timeouts
  - BUG-013: Total Prompt Length Limit (32k)
  - BUG-014: Escaping Bug Fix (\\n -> \n)
  - BUG-015: ESC Key Handling (Buffer statt KeyboardInterrupt)
  - BUG-017: Truncation Constants zentralisiert
  - BUG-021: Magic Strings zu Konstanten (AGENT_*, STATUS_*)
  - BUG-022: Backup Timestamp mit Mikrosekunden
- **Tests:** 11 neue Unit Tests, alle Bugfixes verifiziert
- **Sicherheit:** Alle Prompt Injection Vektoren geschlossen

## v2.5.0
- **Boss Chat:** Neue `boss-chat`-Architektur mit Subprocess + TUI-Chat-Interface; Boss-Agent kommuniziert ueber `.coder/boss_chat_in/out`; Chat-History in `.coder/boss_chat_history`
- **Boss Chat Shutdown-Fix:** ESC in Boss-Chat-TUI schreibt Shutdown-Signal direkt auf `project_root/.coder/boss_chat_shutdown`, auch bei Subprocess-Betrieb (globals nicht gesetzt im TUI-Prozess)
- **Workspace Restore Aktivierung:** `_workspace_restore()` persistiert `lastProjectRoot` in der Config wenn Nutzer Aktivierung bestaetigt (vorher: nur Print-Meldung, kein Config-Update)
- **_stop_boss_chat_agent Robustheit:** Shutdown-Datei wird immer geschrieben (neu erstellt falls noetig), nicht nur wenn sie bereits existiert

## v2.4.0
- **Final Hardening:** Secret-Verschluesselung mit Fernet (AES), Credential-Validierung gegen Provider APIs, strict Setup-Modus als Default
- **RoutingEngine SystemMode-Gate:** RoutingEngine prueft SystemMode bevor sie Agenten auswaehlt; nur READY Mode erlaubt Routing
- **Test-Isolation:** Tests nutzen temporaere Verzeichnisse statt globaler ~/.coder Pfade
- **Credential-Validierung pro Provider:** validate_anthropic(), validate_openai(), validate_minimax(), validate_zai(), validate_kimi(), validate_gemini(), validate_grok()
- **SystemMode Enforcement:** READY/DEGRADED/BLOCKED Status; is_agent_execution_allowed() prueft Mode
- 361 Tests gesamt

## v2.3.0
- **Quota-Trend-Tracking:** QuotaMonitor speichert bis zu 10 Messwerte pro Subscription und berechnet Trend (↑/→/↓); TUI-Quota-Panel zeigt Trend-Spalte
- **Per-Provider Polling-Intervall:** Provider.polling_interval_seconds Feld; QuotaMonitor.set_provider_polling_interval() speichert Provider-spezifisches Intervall; coder admin --set-polling anthropic:60
- **Erweiterte Default-Policies (7 gesamt):** Zeit-Advisory (SCHEDULE, 30min vor Reset), Fehleranzahl-Switch (>5 Fehler → Provider wechseln)
- **ProviderRegistry.update():** Alias für sauberere API
- 9 neue Tests; 309 gesamt

## v2.2.0
- **Zeitzone-Hilfsfunktionen:** `convert_to_local_time()` und `convert_to_utc()` in quota.py (Punkt 3.2); DST-korrekt via zoneinfo
- **QuotaMonitor-Adapter-Integration:** `QuotaMonitor.sync_subscription()` und `sync_all()` rufen Provider-Adapter auf statt Dummy-Daten (Punkt 2.4); automatisches Audit-Event `QUOTA_SYNCED`
- **Credential-CLI-Befehle:** `coder admin --credentials` (Liste), `--set-credential <provider>` (setzen), `--test-credential <provider>` (testen) (Punkt 1.4)
- **Quota-Sync-CLI:** `coder admin --sync-quota` synchronisiert alle Subscriptions via Adapter
- **Neue Audit-EventTypes:** `QUOTA_SYNCED`, `FALLBACK_TRIGGERED`, `CREDENTIAL_FAILED`, `CREDENTIAL_VALIDATED`, `PROVIDER_DISABLED`, `HEALTH_CHANGED` (Punkt 9.2)
- **Konkrete Default-Policies:** Rate-Limit → Fallback (HARD), Auth-Failure → Disable Agent (HARD) (Punkt 7.1)
- **Trust-Level im Routing:** Agenten mit official/api Quota-Daten werden innerhalb einer Prioritätsstufe bevorzugt (Punkt 6.2)
- **Fallback-Audit:** `RoutingEngine` loggt `FALLBACK_TRIGGERED` Event wenn Fallback aktiviert wird
- **Setup-Warnung:** Interaktiver Setup-Wizard warnt explizit wenn kein Credential gesetzt, mit Hinweis auf `--set-credential` (Punkt 5.2)
- Test-Suite: 300 Tests (15 neue)

## v2.1.0
- **Provider-Adapter Framework:** Neues `providers.py` Modul mit `BaseProviderAdapter` und konkreten Adaptern für alle Provider (Claude, MiniMax, ZAI, Kimi, OpenAI, Gemini, Grok); standardisiertes Interface: `get_quota()`, `get_rate_limits()`, `get_reset_times()`, `get_usage()`; reale API-Calls wo verfügbar (MiniMax, ZAI, Kimi), graceful Fallback auf TrustLevel.DERIVED/ESTIMATED
- **Routing Engine:** Neues `routing.py` Modul mit `RoutingEngine`; IntegrationClass-Enforcement: MANAGED_ONLY wird nie auto-geroutet, PARTIALLY_INTEGRATED erzeugt Warnungen; Health-Filter: FAILED-Agenten ausgeschlossen; HARD-Policy-Blocking; dynamische Fallback-Ketten (PRIMARY → SECONDARY → EMERGENCY) basierend auf Quota-Status; `RoutingDecision` mit Warnungen und Fallback-Flag
- **`sync_quota_for_subscription()`:** Helper-Funktion verbindet CredentialStore + Provider-Adapter + QuotaMonitor für automatischen Quota-Sync
- **ADAPTER_REGISTRY:** Vollständige Registry aller Provider-Adapter; `get_adapter()` Factory-Funktion
- Test-Suite: 285 Tests (19 neue für Provider-Adapter und Routing Engine)

## v2.0.1
- **Credential Store:** Neues `credentials.py` Modul mit `CredentialStore`, `Credential`, `CredentialType`, `CredentialStatus`; sichere Speicherung in `~/.coder/control_center/secrets.json` (chmod 600); `create_secret`, `update_secret`, `delete_secret`, `get_secret`, `validate_secret`; Masking im UI; Integration in Setup-Wizard und Control Center TUI
- **Europe/Berlin Zeitzone fix:** `format_reset_time_berlin()` nutzt jetzt `zoneinfo.ZoneInfo("Europe/Berlin")` statt hartem UTC+1-Offset; korrekte Sommer-/Winterzeit (CET/CEST)
- **Health-System:** Neues `HealthStatus` Enum (healthy/warning/degraded/failed/unknown) in Provider, Subscription und Agent; Basis für späteres Routing-Enforcement
- **Fallback-Prioritäten:** Neues `FallbackPriority` Enum (primary/secondary/emergency) in Agent-Profilen
- **Trust-Level für Quota:** Neues `TrustLevel` Enum (official/api/derived/estimated/unknown) in `QuotaInfo`; Routing und UI berücksichtigen Datenqualität
- **Policy-Typen:** Neues `PolicyRuleType` Enum (hard/soft/advisory); Policies unterscheiden zwischen Pflichtregeln und Empfehlungen
- **Audit-Schweregrade:** Neues `EventSeverity` Enum (info/warning/error/critical) in `AuditEvent`; vollständigere Audit-Protokollierung
- **Setup-Wizard Credential-Schritt:** Interaktiver Wizard fragt jetzt im 3. Schritt nach API-Key; speichert direkt im `CredentialStore`; Maskierung bei der Eingabe
- **Startvalidierung verschärft:** `check_and_run_setup()` prüft jetzt: min. 1 Provider + 1 Subscription + 1 Agent; bei fehlendem Entity wird Setup erneut ausgelöst
- **CC TUI Credential-Status:** Subscriptions-Panel zeigt Credential-Status; Dashboard zeigt Credential-Übersicht; Quota-Panel zeigt Trust-Level
- Test-Suite: 242 + neue Tests für alle neuen Module

## v2.0.0
- **Code-Coder 2.0 - AI Control Center:** Vollständige Einführung des AI Control Centers als zentrale Verwaltungs- und Überwachungsschicht für alle AI-Provider, Subscriptions und Agenten
- **Getrennte TUI-Oberflächen:** Neue interaktive Control Center TUI (`code-coder-control` / `coder admin`) als dedizierte Admin-Oberfläche; klassische Code-Coder TUI bleibt als Arbeitsumgebung erhalten
- **Setup-Pflicht:** Code-Coder 2.0 startet nicht ohne initialisiertes Control Center; automatischer Setup-Wizard beim ersten Start
- **Provider-Registry:** Anthropic/Claude, OpenAI/ChatGPT, MiniMax, z.ai/GLM, Kimi, Gemini, Grok mit vollständigen Metadaten und Integrations-Klassen (fully/partially/managed)
- **Subscription-Registry:** Zustandsmaschine mit 13 Zuständen (Unconfigured → Ready → Active → ...) für alle Nutzerzugänge mit Health-Monitoring
- **Agent-Registry:** Vollständige Agenten-Profile mit Rolle, Priorität, Fallback-Kette, Budget-Verhalten, Fehlerstrategie und 8 Zuständen
- **Quota- und Rate-Limit-Monitoring:** Adaptives Polling (aktiv: 20-30s, passiv: 2-5min, Warnung: 15s), Reset-Zeiten in Europe/Berlin
- **Orchestrierungs-Engine:** Dynamische Routing-Entscheidungen basierend auf Quota-Status, Agent-Zustand und Policy-Regeln
- **Policy-System:** Regelbasiertes Routing mit Triggern (Quota-Warnung, Auth-Fehler, Agent-Fehler) und Aktionen (Fallback, Pause, Switch)
- **Audit-Historie:** Vollständige Ereignisprotokollierung aller relevanten Systemzustände (bis 1000 Ereignisse)
- **Interaktiver Setup-Wizard:** Geführte Einrichtung von Provider, Subscription und Agent beim ersten Start mit Rich-TUI
- **Interaktive Control Center TUI:** 7-seitige Rich-TUI mit Dashboard, Provider-, Subscription-, Agenten-, Quota-, Policy- und Audit-Ansicht; Tastaturnavigation
- **`code-coder-control` / `coder admin`:** Neue dedizierte Befehle für die Control Center Verwaltung
- Test-Suite: 242 Tests (alle grün)

## v1.16.0
- **M1.2 Hard JSON Schema Validation:** Neues `coder/schemas.py` Modul mit strukturierter Output-Validierung; `OutputVerdict` (ACCEPTED/NORMALIZED/REJECTED), `ErrorClass` (INVALID_OUTPUT, TIMEOUT, PROVIDER_ERROR, PARTIAL_SUCCESS, UNSAFE_RESULT, PARSE_FAILURE); zentrale Validierung für alle Rollen; Path-Traversal-Checks für Coder-Outputs; Integration in Orchestrator
- **M1.3 Provider-Abstraktion:** `AgentCapabilities` Dataclass für saubere Capability-Trennung; `capabilities_for_agent()` bestimmt Dispatch basierend auf execution_mode statt Agent-Name; `build_env()` unterstützt minimax via name ODER profile; sauberere Trennung zwischen CLI- und API-Agenten
- **M2.2 TUI Diff-View:** `_git_diff_lines()` mit mode='full' für echte Unified-Diff-Anzeige; `_format_diff_output()` für lesbare Diff-Formatierung; `_artifact_lines()` zeigt jetzt JSON-Inhaltssummen statt nur Dateinamen; `_humanize_artifact()` konvertiert JSON zu menschenlesbaren Text; `_loop_history_lines()` zeigt Timeline pro Loop; `_changed_file_lines()` zeigt letzte 3 Loops
- **M2.3 Kontextsensitive Hilfe:** `WATCHDOG_EXPLANATIONS` Dict mit deutschen Erklärungen für alle Watchdog-States; `_error_recommendations()` gibt konkrete Handlungsempfehlungen basierend auf Fehlertyp; `_context_help_text()` zeigt kontextsensitive Hilfe basierend auf Seite und State; Support-Tier-Indikator ([STABLE]/[ADVANCED]/[EXPERIMENTAL]) im Footer
- **Phase 4 Freie Rollenwahl:** `AgentCatalogEntry` hat jetzt `can_orchestrate`, `can_generate_code`, `can_review_code`, `can_access_workspace`, `max_context_tokens` Felder; `ROLE_REQUIREMENTS` Dict definiert was jede Rolle braucht; `agent_meets_role_requirements()` prüft Capabilities statt statische Listen; `agents_for_role()` nutzt jetzt Capability-basierte Validierung
- **Phase 5 Neue Agenten:** Kimi, Grok, Gemini, OpenRouter sind jetzt als 'limited' (statt 'experimental') eingestuft; komplette `selectable_models` Tupel für alle neuen Agenten; `provider_base_url` und `provider_env_key` konfiguriert; SUPPORT_MATRIX erweitert um neue Kombinationen (claude+kimi+minimax, claude+grok+minimax, etc.)
