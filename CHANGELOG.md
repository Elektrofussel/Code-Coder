# Changelog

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

# Changelog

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
- Test-Suite von 241 Tests (alle bestanden)

## v1.15.1
- **Parallel Structured Changes Fix:** `apply_structured_coder_changes` unterstützt jetzt `is_workspace` und `real_project_root` Parameter um absolute Pfade von API-basierten Codern (MiniMax, z.ai) korrekt in Worker-Workspaces aufzulösen; `_resolve_for_workspace` Hilfsfunktion konvertiert absolute Pfade wie `/root/e2e-parallel-test/mathlib.py` zu workspace-relativen Pfaden; `project_root` Parameter zu `_run_parallel_worker_task` hinzugefuegt; Bug behoben wo Dateien nicht im Worker-Workspace erstellt wurden
- Test-Suite von 242 Tests (unveraendert, alle gruen)

## v1.15.0
- **TUI erweiterte Tastenbelegung:** [z] Agent-Status, [Z] Dashboard, [V] Version; alle Hauptfunktionen als Tastenkuerzel verfuegbar
- Test-Suite von 242 Tests (unveraendert, alle gruen)

## v1.14.0
- **TUI Parallel Coder Taste:** Neue [O] Taste fuer Parallel Code Run mit interaktivem Worker-Dialog; aktualisierte Help und Footer mit allen Tastenkuerzeln
- Test-Suite von 242 Tests (unveraendert, alle gruen)

## v1.13.0
- **TUI Tastenbelegung:** Neue [K] Taste fuer Konzept-Chat; uebersichtliche Help-Anzeige mit allen Tastenkuerzeln; kompakterer Footer mit Tastenbelegung; Tasten: g=setup, i=init, c=config, u=update, n=uninstall, K=concept, w=code, W=warmup, R=warmup-refresh, B/F=benchmark, P=pause, E/e=recover/resume, y=retry, l=restart-loop, a=attach, b=boss-start, x=stop, d=doctor, s=status, G=git, t=theme, v=view, p/Tab=page, q=quit
- Test-Suite von 242 Tests (unveraendert, alle gruen)

## v1.12.0
- **Konzept-Plugin:** `coder concept` Kommando startet interaktiven Konzept-Chat mit dem Boss; TUI-Unterstuetzung via `concept` Palette-Kommando; Boss fragt Projektname, Ziel, Technologie-Stack, existierende Repos, Anforderungen, Tests, potenzielle Probleme; am Ende kann Projekt.md erstellt werden; optional kann das Projekt direkt umgesetzt werden
- Test-Suite von 242 Tests (unveraendert, alle gruen)

## v1.11.0
- **Parallel Structured Changes Fix:** `apply_structured_changes_to_workspace()` wendet strukturierte JSON-Aenderungen (file_writes, file_deletes) im Worker-Workspace an, bevor Aenderungen gesammelt werden; behebt Problem wo API-basierte Coder (MiniMax, z.ai) keine Dateien im Workspace erstellt haben
- Test-Suite von 242 Tests (unveraendert, alle gruen)

## v1.10.0
- **Erweiterte Agent-Rollen:** MiniMax kann jetzt als Coder und Verifier eingesetzt werden; z.ai kann jetzt als Coder und Verifier eingesetzt werden; Wizard zeigt beide Agenten fuer beide Rollen an
- Test-Suite von 242 Tests (unveraendert, alle gruen)

## v1.9.0
- **Intelligente Verifier-Queue mit Priorisierung:** `compute_verifier_priority()` berechnet Prioritaet basierend auf fehlgeschlagenen Versuchen, Task-Prioritaet und kritischen Dateien; `prioritize_verifier_tasks()` sortiert Tasks nach Prioritaet (high > medium > low); `detect_verifier_conflicts()` erkennt ueberschneidende Datei-Aenderungen zwischen Verifier-Tasks; Konfiguration via `parallel.verifierPriorityEnabled`, `parallel.verifierMaxRetries`, `parallel.verifierRetryBackoff`; Queue-Ergebnisse enthalten `priority`-Feld
- Test-Suite von 242 Tests (unverändert, alle grün)

## v1.8.0
- **Dry-Run Modus fuer Parallelmodus:** `--dry-run` CLI-Flag fuer `code` und `run` Befehle; TUI-Integration mit interaktivem Dry-Run-Prompt; Command-Palette Unterstuetzung (`code 2 parallel dry-run`); bei Dry-Run werden Datei-Aenderungen nicht tatsaechlich uebernommen, nur simuliert und als `[DRY-RUN] would create/would delete` in den Ergebnissen vermerkt; `coder_json` enthaelt `dryRun: true` Flag
- Test-Suite von 241 → 242 Tests (1 neuer Test fuer Dry-Run-Parsing)

## v1.7.0
- **Structured-Logging:** `append_log` unterstützt jetzt JSON-Format mit `structuredLogging` oder `jsonLogs` Config-Flag; Logs enthalten timestamp, level, message und optional context (loop, worker, task); `_get_cfg_cached()` mit Cache für Performance
- **Metrics-Export:** Neues `coder/metrics.py` Modul mit `collect_metrics`, `export_metrics_json()` und `export_metrics_prometheus()`; exportiert Runtime-Status, Loop-Zähler, Parallel-Statistiken, Verifier-Queue; Prometheus/OpenMetrics Format mit Gauge-Metriken
- **Security-Validierung:** `parse_worker_spec` validiert jetzt Eingaben mit sicherem Regex `^[a-z0-9_-]+$`; Path-Traversal und Shell-Injection-Versuche werden gefiltert; 3 neue Security-Tests
- **Doku:** `docs/troubleshooting.md` mit JSON-Schemata für Boss Dispatch/Review, Coder Output, Verifier Output; Troubleshooting-Guide für häufige Probleme, Recovery-Schritte, Performance-Tipps
- Test-Suite von 238 → 241 Tests (3 neue Security-Tests, alle grün)

## v1.6.0
- **Boss + Verifier Crash-Recovery:** Error.log-System implementiert mit `write_error_log`, `read_error_log`, `clear_error_log`, `check_and_resolve_error_log`; Boss prüft beim Start IMMER auf error.log und muss Fehler zuerst lösen bevor neuer Dispatch; Error.log wird nach dem Lesen automatisch gelöscht; Boss-Dispatch-Prompt zeigt "FEHLER-LOG VORHERIGER LOOPS" mit Details zu vorherigen Fehlern und letzten Aktionen; 8 neue Tests für Error.log-Handling
- **TUI Themes:** Theme-System erweitert mit 5 Farbschemata (dark, light, monochrome, matrix, solarized); `get_current_theme()` liefert aktuelle Farben; `THEMES` Dict mit allen verfügbaren Themes; Worker-Logs Panel `_worker_logs_panel()` zeigt Live-Logs aller Worker aus dem letzten Run
- Test-Suite von 238 → 246 Tests (8 neue Tests für Error.log)

## v1.5.0
- **Verifier-Backlog Throttling:** `_verifier_backlog_count` liest ausstehende Verifier-Tasks; `_throttled_parallel_settings` reduziert `maxWorkers` automatisch (Halbierung bei Threshold, vollständig seriell bei 2×Threshold); Boss-Dispatch-Prompt informiert Boss explizit über laufenden Backlog
- **Konflikt-Tasks Re-Dispatch:** `build_boss_review_prompt` erhält `parallel_blocked_tasks`-Parameter; blockierte Tasks (Dateikonflikte) werden dem Boss im Review-Prompt explizit als "müssen neu dispatcht werden" gemeldet; kein stiller Verlust von Parallel-Ergebnissen
- **Parallel-Prompt in `coder init --wizard`:** Init-Wizard fragt optional nach Parallel-Einstellungen und speichert diese direkt in der Config
- **Session-Sharing Dokumentation:** `docs/parallel-session-sharing.md` erklärt Provider-Limits, empfohlene Worker-Pools und Verhalten bei Rate-Limits pro Provider
- **E2E Integration Tests für Parallel-Loop:** Vollständiger Test von `run_parallel_coder_loop` mit 2 Tasks + 2 Workers, Verifier-Queue-Schreib, Backlog-Count, Throttling-Logik und Conflict-Blocking; `build_boss_dispatch_prompt` und `build_boss_review_prompt` mit Parallel-Parametern getestet
- **README: Parallel-Modus Sektion:** Komplette Dokumentation mit Schnellstart, Worker-Pool-Beispielen, Ablaufbeschreibung, persistierten Artefakten und Abwärtskompatibilität
- Test-Suite von 220 → 230 Tests (10 neue Tests, alle grün)

## v1.4.0
- **3 Bugfixes (failing tests):** `agent_from_name` setzt `allowed_tools` für Claude jetzt auch ohne root-Rechte; `_watchdog_snapshot` fängt Fehler in `recommend_runtime_recovery` separat ab statt den gesamten try-Block scheitern zu lassen; `_guarded_delete_path` blockiert jetzt auch Löschversuche von Elternverzeichnissen geschützter Pfade
- **Doctor: Parallel-Konfiguration validieren:** `doctor()` prüft jetzt ob `parallel.enabled` gesetzt ist aber kein Worker-Pool konfiguriert ist, ob Worker-Agent-Namen gültige Agents sind, und ob `maxWorkers > 5`; neue Hints in `doctor_suggestions` für Parallel-Konfigurationsfehler
- **TUI: Per-Worker Status-Panel:** `_project_status_panel` zeigt jetzt jeden Worker mit Status (running/blocked/idle) und Task-ID einzeln an; Verifier-Queue wird gelb hervorgehoben wenn Backlog > 2; `_meta_table` zeigt Worker-Zusammenfassung und VQ-Count
- **Status: Per-Worker Details:** `coder status` zeigt jetzt für jeden parallelen Worker Agent, Status und aktuellen Task einzeln an
- **5 neue Tests:** Doctor-Hints für Parallel-Worker-Konfigurationsfehler, TUI per-Worker Panel in `_meta_table` und `_project_status_panel`
- Test-Suite von 215 → 220 Tests (alle grün)

## v1.3.0
- **Workspace-Cleanup:** `cleanup_parallel_runs(project_root, keep=N)` löscht alte `.coder/parallel/runs/`-Verzeichnisse automatisch nach jedem Parallel-Loop; konfigurierbar via `parallel.keepRuns` (Default: 5)
- **Konfigurierbarer Worker-Timeout:** `parallel.workerTimeoutSecs` in Config und `--worker-timeout` CLI-Flag; `normalize_parallel_config` setzt sinnvollen Default (600s); `resolve_worker_pool` exponiert den Wert im Settings-Dict
- **`skipped_missing`-Filter:** Übersprungene Deletionen landen nicht mehr in `coder_json['changes']` und stören Boss/Verifier-Prompts nicht; sie bleiben im `appliedChanges`-Audit-Trail des jeweiligen Task-Artifacts
- **Worker-Status-Tracking:** `coder_workers.json` wird jetzt per **Task-ID** indexiert (nicht per Worker-ID) sodass Round-Robin-Zuweisung (coder-1 → task-1 + task-3) keine Status-Überschreibung mehr verursacht; Format: `{tasks: [{taskId, workerId, agent, status}]}`
- Test-Suite von 203 → 215 Tests (12 neue Tests für Cleanup, Timeout-Config, skipped_missing-Filter, Worker-Status-Tracking)

## v1.2.0
- **BUG #1 (critical):** Workspace-Kollision bei mehr Tasks als Workers behoben — Workspaces werden nun nach Task-ID benannt statt nach Worker-ID, sodass Round-Robin-Zuweisung nie einen aktiven Workspace überschreibt
- **BUG #2 (critical):** Boss-Kontext (goal, notes, constraints) wird jetzt vollständig an Worker-Tasks weitergegeben — zuvor erhielten Worker-Prompts kein `dispatch_json` als Basis
- **BUG #3 (major):** Worker-Status-Tracking implementiert — `coder_workers.json` wird per `on_worker_start`-Callback auf `running` gesetzt bevor ein Thread startet
- **BUG #4 (critical):** `.git`-Verzeichnis wird nicht mehr in Worker-Workspaces kopiert — `continue`-Fehler in `ignore`-Funktion behoben (`.git` wird jetzt korrekt ignoriert)
- **BUG #5 (critical):** Thread-Timeouts für Worker hinzugefügt — hängende Provider blockieren nicht mehr unbegrenzt den ThreadPoolExecutor
- **BUG #6 (minor):** Protokolleintrag wenn Parallel-Modus auf Serial zurückfällt (Boss dispatcht nur 1 Task bei aktiviertem Parallel-Modus)
- **BUG #7 (major):** `apply_parallel_changes` meldet neue Dateien korrekt als `created` statt `modified` — `dst.exists()`-Check wird jetzt vor `copy2()` ausgeführt
- **BUG #8 (major):** Übersprungene Deletionen werden als `skipped_missing` im Audit-Trail sichtbar
- **BUG #10 (minor):** Path-Traversal-Validierung für `slot_id` in `ensure_worker_workspace` hinzugefügt
- Test-Suite von 203 Tests (alle grün), 12 neue Parallel-Tests die alle Bugfixes abdecken

## v1.1.0
- Complete parallel coder implementation with full test coverage
- Fix missing `parallel_dir` import in orchestrator (bug: NameError at runtime when parallel mode writes coder/verifier task artifacts)
- Add comprehensive tests for workspace isolation: `ensure_worker_workspace`, `collect_workspace_changes`, `apply_parallel_changes`
- Add tests for `run_parallel_tasks` including worker exception handling and empty-task edge case
- Add orchestrator-level parallel tests: `parallel_runtime_settings`, `_parallel_task_dispatch`, `_parallel_state_payload`, `run_parallel_coder_loop`, `run_parallel_verifier_queue`
- Test suite expanded from 159 to 191 tests (32 new parallel tests, all passing)

## v1.0.0
- Formal first release with semantic versioning and release checklist
- Setup, init, code, config, update, uninstall, doctor and TUI are aligned on the same supervisor and support-path model
- Wizard can configure `z.ai` / `GLM` models as optional coder or fallback
- Capability-based role validation and support matrix now distinguish `Stable Path`, `Advanced Path` and `Experimental Path`
- Experimental OpenAI-compatible providers `openrouter`, `kimi`, `grok` and `gemini` are integrated via wizard, doctor and TUI
- Config and runtime state migrate automatically via `configVersion`, `stateVersion` and `appVersion`
- `coder init` uses the directory of `Projekt.md` as workspace root
- `coder run` / `coder code` execute a real Boss Dispatch -> Coder -> Verifier -> Boss Review loop with warm-up, retry and recovery
- Loop artifacts are persisted per role, per loop and per run
- MiniMax provider env/model settings are injected when the verifier runs
- Claude remains the recommended Boss and is pinned to `claude-opus-4-6`
- `coder --help`, completion and TUI help now cover the full control surface
- Release E2E matrix is standardized via `scripts/e2e_matrix.sh`

## v0.1.0
- Initial release of Code-Coder
- Role-based orchestration (Boss/Coder/Verifier)
- Setup wizard with per-agent OAuth/device flow and probe checks
- Strict mode by default (`--no-strict` override)
- Doctor suite (`doctor`, `--fix`, `--repair`, `--repair --dry-run`)
- Installer/updater (`install-coder.sh`) and `coder` command symlink support
- Rich terminal UI and interactive TUI (`coder tui`)
- Live boss session control (`boss`, `attach`, `stop`)
- Append-only project protocol (`Projekt-Plan.md`)
