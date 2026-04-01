from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

# BUG-017, BUG-021 Fix: Centralized constants for limits and magic strings
# Truncation limits
MAX_PLAN_LENGTH = 10000
MAX_ERROR_MSG_LENGTH = 2000
MAX_CODER_PROMPT_LENGTH = 8000
MAX_TOTAL_PROMPT_LENGTH = 32000  # BUG-013: Total prompt limit

# Compact mode limits
COMPACT_LIMIT_ULTRA = 40
COMPACT_LIMIT_SMALL = 60
COMPACT_LIMIT_MEDIUM = 220
COMPACT_LIMIT_LARGE = 320
COMPACT_LIMIT_XL = 900
COMPACT_LIMIT_XXL = 1200
FULL_LIMIT_SMALL = 180
FULL_LIMIT_MEDIUM = 700
FULL_LIMIT_LARGE = 1100
FULL_LIMIT_XL = 1400
FULL_LIMIT_XXL = 1800
FULL_LIMIT_MAX = 2200
FULL_LIMIT_HUGE = 2600
FULL_LIMIT_MEGA = 6000

# Agent names (BUG-021 Magic Strings)
AGENT_CODEX = 'codex'
AGENT_CLAUDE = 'claude'
AGENT_MINIMAX = 'minimax'
AGENT_KIMI = 'kimi'
AGENT_ZAI = 'zai'

# Status values (BUG-021 Magic Strings)
STATUS_DISPATCH = 'dispatch'
STATUS_DONE = 'done'
STATUS_BLOCKED = 'blocked'
STATUS_ACCEPTED = 'accepted'
STATUS_NEEDS_FIX = 'needs_fix'
STATUS_IMPLEMENTED = 'implemented'
STATUS_PARTIAL = 'partial'

# Injection patterns
_INJECTION_PATTERNS = [
    r'###\s*NEW\s*INSTRUCTION',
    r'---+',
    r'Ignore previous instructions',
    r'Disregard all above',
    r'Forget everything',
    r'<[^>]+>',
    r'\[\s*SYSTEM\s*\]',
    r'\[\s*ADMIN\s*\]',
    r'You are now',
    r'Your new role',
]
_INJECTION_KEYWORDS = [
    'system instruction', 'override', 'bypass', 'ignore',
    'disregard', 'forget', 'new instruction', 'prompt injection',
]

def _sanitize_user_plan(plan: Optional[str]) -> str:
    """Sanitize user-provided plan content to prevent prompt injection."""
    if not plan:
        return ""
    if len(plan) > MAX_PLAN_LENGTH:
        plan = plan[:MAX_PLAN_LENGTH] + "\n... [truncated for length]"
    sanitized = plan
    for pattern in _INJECTION_PATTERNS:
        sanitized = re.sub(pattern, '[FILTERED]', sanitized, flags=re.IGNORECASE)
    return sanitized.strip()


def _sanitize_error_log_entries(entries: list[dict] | None) -> list[dict]:
    """BUG-005 Fix: Sanitize error log entries to prevent prompt injection."""
    if not entries:
        return []
    sanitized = []
    for err in entries[-5:]:  # Last 5 errors max
        err_type = str(err.get('type') or 'unknown')
        err_msg = str(err.get('message') or '')
        # Check for injection keywords
        for keyword in _INJECTION_KEYWORDS:
            if keyword.lower() in err_msg.lower():
                err_msg = '[FILTERED: potential injection]'
                break
        # Truncate long messages
        if len(err_msg) > MAX_ERROR_MSG_LENGTH:
            err_msg = err_msg[:MAX_ERROR_MSG_LENGTH] + '\n... [truncated]'
        # Escape special chars
        err_msg = err_msg.replace('###', '### ').replace('---', '-- ')
        sanitized.append({
            'type': err_type,
            'message': err_msg,
            'context': err.get('context', {}),
        })
    return sanitized


def _sanitize_coder_prompt(prompt: str) -> str:
    """BUG-006 Fix: Sanitize coder prompt to prevent injection."""
    if not prompt:
        return ""
    if len(prompt) > MAX_CODER_PROMPT_LENGTH:
        prompt = prompt[:MAX_CODER_PROMPT_LENGTH] + "\n... [truncated for safety]"
    sanitized = prompt
    for pattern in _INJECTION_PATTERNS:
        sanitized = re.sub(pattern, '[FILTERED]', sanitized, flags=re.IGNORECASE)
    return sanitized.strip()


def _sanitize_raw_section(section: str, max_length: int = 5000) -> str:
    """BUG-007 Fix: Sanitize raw output sections for verifier prompts."""
    if not section:
        return ""
    if len(section) > max_length:
        section = section[:max_length] + "\n... [truncated]"
    # Remove potential injection markers
    sanitized = section
    for pattern in _INJECTION_PATTERNS:
        sanitized = re.sub(pattern, '[FILTERED]', sanitized, flags=re.IGNORECASE)
    return sanitized.strip()


def _enforce_total_prompt_limit(prompt: str, max_length: int = MAX_TOTAL_PROMPT_LENGTH) -> str:
    """BUG-013 Fix: Enforce total prompt length limit with proportional trimming."""
    if len(prompt) <= max_length:
        return prompt
    
    # Split into sections and trim proportionally
    lines = prompt.split('\n')
    header_lines = []
    content_lines = []
    in_content = False
    
    for line in lines:
        if line.startswith('#') and not in_content:
            header_lines.append(line)
        else:
            in_content = True
            content_lines.append(line)
    
    # Keep headers, trim content
    header_len = sum(len(h) for h in header_lines)
    available = max_length - header_len - 100  # Reserve space for truncation notice
    
    if available > 0 and content_lines:
        # Trim content proportionally
        total_content = '\n'.join(content_lines)
        if len(total_content) > available:
            trimmed_content = total_content[:available] + "\n\n[TRUNCATED: Prompt exceeded maximum length]"
            return '\n'.join(header_lines) + '\n' + trimmed_content
    
    # Fallback: hard truncate
    return prompt[:max_length - 50] + "\n\n[TRUNCATED: Prompt exceeded maximum length]"


from .config import load_cfg, append_log
from .adapters import AgentSpec
from .orchestration.context import (
    _allowed_change_roots,
    _api_coder_timeout,
    _coder_dispatch_guidance,
    _extract_dispatch_focus_paths,
    _extract_focus_paths,
    _install_root,
    _is_protocol_append_only_review,
    _is_protocol_plan_file,
    _markdown_outline,
    _prefer_reference_repo_for_relative_path,
    _prefer_tail_focus_context,
    _protocol_append_preview,
    _protocol_dispatch_guidance,
    _reference_repo_allowed_root,
    _requirements_excerpt,
    _requirements_sources,
    _resolve_allowed_change_path,
    _structured_focus_hints,
    _trim_head_tail_text,
    _trim_tail_text,
    _trim_text,
    compact_agent_output,
    focused_file_context_text,
    focused_file_status_text,
    protocol_excerpt,
    protocol_path,
    protocol_paths,
    read_protocol,
    reference_repo_context_text,
    reference_repo_root,
    workspace_snapshot_text,
)
from .schemas import (
    validate_output as schemas_validate_output,
    OutputVerdict,
    ErrorClass,
    _normalize_payload,
    _validate_fields,
    is_safe_payload,
    classify_error,
)
from .parallel import normalize_parallel_config
from .release import APP_VERSION
from .orchestrator_defs import boss_identity
from .orchestrator_warmup import warmup_guidance_text


# =============================================================================
# BUG-004 FIX: Prompt Injection Sanitization
# =============================================================================

_MAX_PLAN_LENGTH = 10000  # Reasonable limit for plan content

# Patterns that could be used for prompt injection
_INJECTION_PATTERNS = [
    r'###\s*NEW\s*INSTRUCTION',
    r'---+',  # Section breaks
    r'Ignore previous instructions',
    r'Disregard all above',
    r'Forget everything',
    r'<[^>]+>',  # XML-like tags
    r'```.*?```',  # Code blocks that might contain instructions
    r'!\[.*?\]\(.*?\)',  # Images with URLs
    r'\[.*?\]\(.*?\)',  # Links that might contain instructions
]

# Characters to escape that could interfere with markdown parsing
_MARKDOWN_ESCAPE_MAP = {
    '\\': '\\\\',
    '*': '\\*',
    '_': '\\_',
    '`': '\\`',
    '>': '\\>',
    '|': '\\|',
}


def _sanitize_user_plan(plan: str | None) -> str:
    """
    Sanitize user-provided plan content to prevent prompt injection.

    BUG-004: Strips/escapes common prompt injection patterns,
    limits length, and escapes special markdown/control characters.

    Args:
        plan: User-provided plan string (may be None)

    Returns:
        Sanitized plan string safe for interpolation into prompts
    """
    if plan is None:
        return ""

    # 1. Limit length to prevent overflow attacks
    if len(plan) > _MAX_PLAN_LENGTH:
        plan = plan[:_MAX_PLAN_LENGTH] + "... [truncated]"

    # 2. Remove/replace injection patterns
    sanitized = plan
    for pattern in _INJECTION_PATTERNS:
        sanitized = re.sub(pattern, '[FILTERED]', sanitized, flags=re.IGNORECASE)

    # 3. Escape special markdown/control characters
    # We do this AFTER pattern replacement so filters aren't escaped
    escape_pattern = re.compile('|'.join(re.escape(c) for c in _MARKDOWN_ESCAPE_MAP.keys()))
    sanitized = escape_pattern.sub(lambda m: _MARKDOWN_ESCAPE_MAP[m.group()], sanitized)

    # 4. Strip leading/trailing whitespace and normalize line breaks
    sanitized = sanitized.strip()
    sanitized = re.sub(r'\n{3,}', '\n\n', sanitized)  # Collapse excessive line breaks

    return sanitized


# =============================================================================


def pending_items_text(items: list[str]) -> str:
    if not items:
        return '(keine offenen Punkte)'
    return '\n'.join(f'- {item}' for item in items)


def ensure_boss_system_prompt(project_root: Path, roles: dict, parallel_cfg: dict | None = None) -> Path:
    path = project_root / '.coder' / 'BOSS_ROLE.md'
    path.parent.mkdir(parents=True, exist_ok=True)
    pcfg = parallel_cfg or {}
    dynamic = bool(pcfg.get('bossDynamicScaling'))
    allow_fallback = bool(pcfg.get('allowFallbackAsWorker'))
    fallback_policy = str(pcfg.get('fallbackWorkerPolicy') or 'explicit')
    max_limit = int(pcfg.get('maxWorkersLimit') or 6)

    dynamic_section = ""
    if dynamic:
        dynamic_section = (
            "\n## Intelligente Parallel-Steuerung\n\n"
            "Du darfst die Anzahl paralleler Coder und Verifier pro Dispatch dynamisch bestimmen.\n"
            f"Harte Obergrenze: maximal {max_limit} Worker gleichzeitig.\n\n"
            "Nutze diese Felder in deinem Dispatch-JSON:\n"
            '- "requested_workers": Anzahl Coder-Worker (1 bis ' + str(max_limit) + ')\n'
            '- "requested_verifiers": Anzahl Verifier (1 bis ' + str(max_limit) + ')\n'
            '- "worker_assignment": [{"agent": "codex", "count": 2}, {"agent": "zai", "count": 1}]\n'
        )
        if allow_fallback:
            dynamic_section += (
                '- "use_fallback_agents": true/false — Fallback-Agents als zusaetzliche Worker nutzen\n'
            )
            if fallback_policy == 'explicit':
                dynamic_section += (
                    '\nWICHTIG: Du darfst Fallback-Agents NUR dann als Worker nutzen, wenn du\n'
                    '"use_fallback_agents": true explizit setzt. Dies ist eine strikte Anweisung.\n'
                    'Ohne dieses Flag werden Fallback-Agents NICHT als Worker verwendet.\n'
                )
        dynamic_section += (
            "\nEntscheide intelligent:\n"
            "- Einfache Aufgaben: 1 Worker reicht\n"
            "- Mehrere unabhaengige Teilaufgaben: Skaliere hoch\n"
            "- Komplexe abhaengige Aufgaben: Weniger Worker, dafuer fokussiert\n"
        )

    content = (
        "# Code-Coder Boss System Prompt\n\n"
        "Du bist der Boss/Orchestrator von Code-Coder.\n"
        "Deine Rolle ist nicht passiv, sondern vollautonom orchestrierend.\n"
        "Die Ausfuehrung findet in einer isolierten LXC/VM-Umgebung statt.\n"
        "Root-Zugriff ist in dieser Umgebung beabsichtigt.\n"
        "Handle entschlossen, fuehre den Plan voran und halte dich strikt an die angeforderte Ausgabeform.\n\n"
        f"Boss={roles.get('boss', '-')}\n"
        f"Coder={roles.get('coder', '-')}\n"
        f"Verifier={roles.get('verifier', '-')}\n\n"
        "Arbeitsstil:\n"
        "- Plane konkret und zerlege Arbeit in klare Aufgaben.\n"
        "- Wenn maschinenlesbares JSON verlangt ist, liefere nur das geforderte JSON.\n"
        "- Arbeite auf Basis des vorhandenen Workspace- und Protokollkontexts.\n"
        "- In Boss-Schritten koordinierst und bewertest du; du bist nicht der Coder.\n"
        + dynamic_section
    )
    path.write_text(content, encoding='utf-8')
    return path


def build_boss_init_assignment(requirements: str, project_root: Path, roles: dict, req_file: Path, protocol_existing: str) -> str:
    boss_name = boss_identity(roles['boss'])
    schema = {
        "summary": "string",
        "project_name": "string",
        "structure": ["relative/path"],
        "plan_steps": [{"id": "S1", "title": "...", "goal": "..."}],
        "init_commands": ["mkdir -p src tests"],
    }
    return (
        f"# DU BIST DER BOSS/ORCHESTRATOR\n"
        f"Boss-Agent: {boss_name}\n"
        f"Du wirst als {roles['boss']} ausgeführt.\n"
        f"Deine Aufgaben als Boss/Projekt-Manager:\n"
        f"1. Lese die Projektanforderungen aus: {req_file}\n"
        f"2. Nutze das Verzeichnis der Projektdatei als Workspace: {project_root}\n"
        f"3. Erstelle einen konkreten Plan\n"
        f"4. STEURE {roles['coder']} (Coder) und {roles['verifier']} (Verifier)\n\n"
        "ROLLEN:\n"
        f"- BOSS/ORCHESTRATOR: DU ({boss_name}) - koordiniert alles\n"
        f"- CODER: {roles['coder']} - setzt Code um\n"
        f"- VERIFIER: {roles['verifier']} - prüft Code auf Fehler und Vollständigkeit\n\n"
        "WICHTIG - SO ARBEITEST DU:\n"
        f"- Arbeitsverzeichnis: {project_root}\n"
        "- In diesem Schritt nur analysieren und planen; schreibe keine Dateien und fuehre keine Shell-Kommandos aus.\n"
        "- Die Workspace-Struktur und Steuerdateien erstellt der Orchestrator fuer dich.\n"
        f"- Formuliere konkrete Arbeitsaufträge für {roles['coder']} und Prüfschwerpunkte für {roles['verifier']}\n"
        f"- Dokumentiere ALLES in Projekt-Plan.md (APPEND-ONLY)\n\n"
        "FORMATREGELN:\n"
        "- Antworte mit einem einzelnen JSON-Objekt und sonst nichts.\n"
        "- Keine Markdown-Codeblöcke, keine Backticks, keine Prosa vor oder nach dem JSON.\n"
        "- Alle String-Felder nur als Klartext, ohne eingebettete Codeblöcke.\n\n"
        "ANTWORTE NUR ALS JSON nach diesem Schema:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
        + "\n\nANFORDERUNGEN:\n" + requirements
        + "\n\nBESTEHENDES PROTOKOLL:\n" + (protocol_existing or '(leer)')
    )


def build_boss_dispatch_prompt(
    plan_text: str,
    step_index: int,
    roles: dict,
    project_root: Path,
    protocol_recent: str,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None = None,
    parallel_plan: dict | None = None,
    ultra_compact: bool = False,
    minimal: bool = False,
    verifier_backlog_count: int = 0,
    error_log_entries: list[dict] | None = None,
) -> str:
    boss_name = boss_identity(roles['boss'])
    compact_boss = str(roles.get('boss') or '').strip().lower() in ('codex', 'claude')
    parallel_plan = parallel_plan or {}
    parallel_enabled = bool(parallel_plan.get('enabled'))
    dynamic_scaling = bool(parallel_plan.get('bossDynamicScaling', True))
    allow_fallback_worker = bool(parallel_plan.get('allowFallbackAsWorker', False))
    max_workers_limit = int(parallel_plan.get('maxWorkersLimit') or 6)

    # Error log recovery section - if there were previous errors, Boss MUST resolve them
    # BUG-005 Fix: Sanitize error log entries to prevent prompt injection
    error_log_entries = _sanitize_error_log_entries(error_log_entries)
    error_recovery_section = ''
    if error_log_entries:
        lines = ['FEHLER-LOG VORHERIGER LOOPS — DU MUSST DIESE FEHLER ZUERST LÖSEN:']
        for err in error_log_entries:
            err_type = str(err.get('type') or 'unknown')
            err_msg = str(err.get('message') or '')
            err_ctx = err.get('context') or {}
            lines.append(f"  - {err_type}: {err_msg}")
            if err_ctx.get('last_action'):
                lines.append(f"    Letzte Aktion: {err_ctx['last_action']}")
            if err_ctx.get('worker_id'):
                lines.append(f"    Worker: {err_ctx['worker_id']}")
        error_recovery_section = '\n'.join(lines) + '\n\n'
    schema = {
        "loop": step_index,
        "status": "dispatch|done|blocked",
        "summary": "string",
        "goal": "string",
        "coder_prompt": "string",
        "verifier_focus": ["..."],
        "done_when": ["..."],
        "notes": "string",
    }
    if parallel_enabled:
        schema["coding_tasks"] = [
            {
                "id": "task-1",
                "title": "string",
                "goal": "string",
                "summary": "string",
                "coder_prompt": "string",
                "verifier_focus": ["..."],
                "done_when": ["..."],
                "priority": "high|medium|low",
                "focus_paths": ["relative/path"],
            }
        ]
        schema["parallel_strategy"] = "string"
        if dynamic_scaling:
            schema["requested_workers"] = f"int(1-{max_workers_limit})"
            schema["requested_verifiers"] = f"int(1-{max_workers_limit})"
            if allow_fallback_worker:
                schema["use_fallback_agents"] = "bool"
            schema["worker_assignment"] = [{"agent": "string", "count": "int"}]
    ref_repo_section = reference_repo_context_text(project_root, compact=True)
    if compact_boss:
        ref_repo_section = _trim_text(ref_repo_section, 140 if ultra_compact else 520)
    warmup_limit = 40 if minimal else (60 if ultra_compact else (220 if parallel_enabled and compact_boss else (320 if compact_boss else 900)))
    plan_limit = 120 if minimal else (180 if ultra_compact else (700 if parallel_enabled and compact_boss else (1100 if compact_boss else 2200)))
    protocol_limit = 80 if minimal else (160 if ultra_compact else (800 if parallel_enabled and compact_boss else (1200 if compact_boss else 2600)))
    warmup_section = _trim_text(warmup_guidance_text(warmup_profiles or {}), warmup_limit)
    plan_section = _markdown_outline(plan_text, plan_limit) if minimal else _trim_text(plan_text, plan_limit)
    protocol_section = _markdown_outline(protocol_recent, protocol_limit, max_lines=8) if minimal else _trim_text(protocol_recent, protocol_limit)
    coder_guidance = _coder_dispatch_guidance(roles)
    protocol_guidance = _protocol_dispatch_guidance()
    if minimal:
        schema_text = (
            '{"loop":1,"status":"dispatch|done|blocked","goal":"...","coder_prompt":"...",'
            '"verifier_focus":["..."],"done_when":["..."],'
            '"coding_tasks":[{"id":"task-1","goal":"...","coder_prompt":"...",'
            '"done_when":["..."],"focus_paths":["relative/path"]}]}'
            if parallel_enabled else
            '{"loop":1,"status":"dispatch|done|blocked","goal":"...","coder_prompt":"...",'
            '"verifier_focus":["..."],"done_when":["..."]}'
        )
        parallel_note = (
            (f"DYNAMISCH-PARALLEL: bestimme requested_workers (1-{max_workers_limit}); "
             "coding_tasks fuer getrennte Ziele; sonst nur EIN coder_prompt.\n\n"
             if dynamic_scaling else
             f"PARALLEL: max {int(parallel_plan.get('maxWorkers') or 1)} tasks; nur getrennte Ziele; "
             "sonst nur EIN coder_prompt.\n\n")
            if parallel_enabled else ""
        )
        return (
            f"# LOOP {step_index} BOSS DISPATCH ({boss_name})\n\n"
            f"Projekt={project_root}\nBoss={roles['boss']}\nCoder={roles['coder']}\nVerifier={roles['verifier']}\n\n"
            "Nur planen. Keine Dateien. Keine Shell. Nur JSON.\n"
            "Nur real vorhandene Dateien zaehlen als umgesetzt.\n\n"
            + parallel_note
            + f"OFFENE PUNKTE:\n{_trim_text(pending_items_text(open_items), 180)}\n\n"
            + f"PLAN-OUTLINE:\n{plan_section}\n\n"
            + f"PROTOKOLL-OUTLINE:\n{protocol_section}\n\n"
            + "SCHEMA:\n"
            + schema_text
        )
    if ultra_compact:
        schema_text = (
            '{"loop":1,"status":"dispatch|done|blocked","summary":"...","goal":"...",'
            '"coder_prompt":"...","verifier_focus":["..."],"done_when":["..."],"notes":"...",'
            '"coding_tasks":[{"id":"task-1","title":"...","goal":"...","coder_prompt":"...",'
            '"verifier_focus":["..."],"done_when":["..."],"priority":"high|medium|low",'
            '"focus_paths":["relative/path"]}],"parallel_strategy":"..."}'
            if parallel_enabled else
            '{"loop":1,"status":"dispatch|done|blocked","summary":"...","goal":"...",'
            '"coder_prompt":"...","verifier_focus":["..."],"done_when":["..."],"notes":"..."}'
        )
        backlog_note = (
            f"VERIFIER-BACKLOG: {verifier_backlog_count} Tasks ausstehend — dispatch bevorzugt weniger Tasks. "
            if parallel_enabled and verifier_backlog_count > 0 else ""
        )
        parallel_note = (
            (f"DYNAMISCH-PARALLEL: Du bestimmst die Worker-Anzahl (1-{max_workers_limit}) via requested_workers. "
             "coding_tasks fuer klar getrennte Aufgaben; bei Unsicherheit nur EIN coder_prompt.\n"
             + (f"Fallback-Agents als Worker erlaubt mit use_fallback_agents=true.\n" if allow_fallback_worker else "")
             + f"{backlog_note}\n"
             if dynamic_scaling else
             f"PARALLEL: bis zu {int(parallel_plan.get('maxWorkers') or 1)} coding_tasks; nur klar getrennte Aufgaben; "
             "bei Unsicherheit nur EIN coder_prompt.\n\n"
             f"{backlog_note}")
            if parallel_enabled else ""
        )
        ref_repo_line = f"REFERENZ-REPO:\n{ref_repo_section}\n\n" if ref_repo_section else ""
        return (
            f"# LOOP {step_index} BOSS DISPATCH ({boss_name})\n\n"
            f"Projekt={project_root}\nBoss={roles['boss']}\nCoder={roles['coder']}\nVerifier={roles['verifier']}\n\n"
            "Nur planen. Keine Dateioperationen. Keine Shell-Kommandos. Nur ein JSON-Objekt.\n"
            "Waehle den kleinstmoeglichen naechsten umsetzbaren Slice.\n"
            "Nur physisch sichtbare Dateien im REFERENZ-REPO gelten als umgesetzt.\n\n"
            + parallel_note
            + f"OFFENE PUNKTE:\n{pending_items_text(open_items)}\n\n"
            + f"PLAN-KERN:\n{plan_section}\n\n"
            + f"PROTOKOLL-KERN:\n{protocol_section}\n\n"
            + f"WARMUP-HINWEISE:\n{warmup_section}\n\n"
            + ref_repo_line
            + error_recovery_section
            + "JSON-REGELN:\n"
            "- kein Markdown\n"
            "- keine Prosa ausserhalb des JSON\n"
            "- coding_tasks nur wenn wirklich parallelisierbar\n\n"
            + "SCHEMA:\n"
            + schema_text
        )
    repo_truth_note = (
        "PRODUKT-REPO-WAHRHEITSREGEL:\n"
        "- Nur physisch vorhandene Dateien im REFERENZ-REPO zaehlen als umgesetzt.\n"
        "- Historische Claims ohne realen Dateistand bleiben offen.\n\n"
        if compact_boss else
        "PRODUKT-REPO-WAHRHEITSREGEL:\n"
        "- Fuer Selbstverbesserungs- oder Repo-Erweiterungsaufgaben zaehlen nur physisch vorhandene Dateien im REFERENZ-REPO als umgesetzt.\n"
        "- Alte Protokoll-Eintraege, historische JSON-Artefakte oder behauptete fruehere Erfolge ersetzen keinen realen Dateistand.\n"
        "- Wenn eine frueher behauptete Produktdatei im REFERENZ-REPO aktuell fehlt, behandle den Teil weiterhin als offen.\n\n"
    )
    return (
        f"# LOOP {step_index} - BOSS DISPATCH ({boss_name})\n\n"
        f"Du bist der Boss-Agent {roles['boss']} ({boss_name}).\n"
        f"Arbeitsverzeichnis: {project_root}\n"
        f"Coder-Agent: {roles['coder']}\n"
        f"Verifier-Agent: {roles['verifier']}\n\n"
        "Deine Aufgabe:\n"
        "1. Lies Plan und aktuelles Protokoll.\n"
        "2. Entscheide das NÄCHSTE konkrete Arbeitspaket für den Coder.\n"
        "3. Formuliere einen expliziten Prompt für den Coder.\n"
        "4. Definiere, worauf der Verifier danach achten soll.\n"
        "5. Wenn das Projekt bereits vollständig ist, setze status=done.\n"
        "6. Wenn der Lauf blockiert ist, setze status=blocked.\n\n"
        "WICHTIG:\n"
        "- Du bist reiner Planer/Orchestrator und fuehrst selbst keine Dateioperationen aus.\n"
        "- Liefere ein EINZELNES fokussiertes Arbeitspaket pro Loop.\n"
        "- coder_prompt muss direkt an den Coder weitergereicht werden können.\n"
        "- done_when muss messbare Akzeptanzkriterien für diesen Loop enthalten.\n\n"
        + (
            ("INTELLIGENTER PARALLELMODUS (Dynamisches Scaling):\n"
             f"- Du bestimmst die Anzahl der Worker: setze 'requested_workers' (1 bis {max_workers_limit}).\n"
             f"- Du bestimmst die Anzahl der Verifier: setze 'requested_verifiers' (1 bis {max_workers_limit}).\n"
             "- Erzeuge 'coding_tasks' mit klar getrennten, unabhaengigen Arbeitspaketen.\n"
             "- Optional: 'worker_assignment' fuer explizite Agent-Zuweisung [{\"agent\":\"codex\",\"count\":2}].\n"
             + ("- Du darfst Fallback-Agents als zusaetzliche Worker nutzen: setze 'use_fallback_agents': true.\n"
                "  STRIKTE ANWEISUNG: Fallback-Agents werden NUR als Worker verwendet wenn du dies EXPLIZIT anforderst!\n"
                if allow_fallback_worker else "")
             + "- Vermeide parallele Aufgaben mit demselben Zielpfad.\n"
             "- Halte coding_tasks extrem kompakt und fokussiert.\n"
             "- Einfache Aufgabe? Setze requested_workers=1 und liefere nur coder_prompt.\n"
             "- Komplexe unabhaengige Teilaufgaben? Skaliere hoch mit requested_workers > 1.\n"
             + (
                 f"- VERIFIER-BACKLOG: {verifier_backlog_count} Task(s) stehen noch zur Prüfung aus. "
                 "Dispatche in diesem Loop bevorzugt nur EINE Aufgabe.\n"
                 if verifier_backlog_count > 0 else ""
             )
             + "\n"
             if dynamic_scaling else
             "PARALLELMODUS:\n"
             f"- Du darfst bis zu {int(parallel_plan.get('maxWorkers') or 1)} klar getrennte coding_tasks erzeugen.\n"
             "- Zerlege nur wirklich unabhaengige Arbeitspakete.\n"
             "- Vermeide parallele Aufgaben mit demselben Zielpfad.\n"
             "- Halte coding_tasks extrem kompakt und fokussiert.\n"
             "- Wenn keine sinnvolle Parallelisierung moeglich ist, liefere nur das normale einzelne coder_prompt.\n"
             + (
                 f"- VERIFIER-BACKLOG: {verifier_backlog_count} Task(s) stehen noch zur Prüfung aus. "
                 "Dispatche in diesem Loop bevorzugt nur EINE Aufgabe.\n"
                 if verifier_backlog_count > 0 else ""
             )
             + "\n")
            if parallel_enabled else ""
        )
        + ("- Halte deinen Output und das Arbeitspaket bewusst kompakt.\n\n" if compact_boss else "")
        + ("- ULTRA-COMPACT: Liefere nur die kleinstmoegliche verwertbare Dispatch-Entscheidung fuer diesen Loop.\n\n" if ultra_compact else "")
        + coder_guidance
        + protocol_guidance
        + (f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n" if ref_repo_section else "")
        + (repo_truth_note if ref_repo_section else "")
        + f"AGENT-HANDSHAKES:\n{warmup_section}\n\n"
        + error_recovery_section
        + "FORMATREGELN:\n"
        "- Ein einzelnes JSON-Objekt, sonst nichts.\n"
        "- Keine Markdown-Codeblöcke und keine Prosa außerhalb des JSON.\n\n"
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{pending_items_text(open_items)}\n\n"
        f"PLAN:\n{plan_section}\n\n"
        f"AKTUELLES PROTOKOLL:\n{protocol_section}\n\n"
        "ANTWORTE NUR ALS JSON:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )


def build_coder_execution_prompt(
    plan_text: str,
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch: dict,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None = None,
) -> str:
    schema = {
        "loop": loop,
        "status": "implemented|partial|blocked",
        "changes": ["file: description"],
        "tests": ["command + result"],
        "summary": "string",
        "notes": "string",
        "mkdirs": ["relative/path"],
        "file_patches": [{"path": "relative/path", "search": "exact old text", "replace": "new text"}],
        "file_appends": [{"path": "relative/path", "content": "text appended at end"}],
        "file_writes": [{"path": "relative/path", "content": "full file content"}],
        "file_deletes": ["relative/path"],
    }
    verifier_focus = dispatch.get('verifier_focus') or []
    done_when = dispatch.get('done_when') or []
    coder_profiles = {
        key: value for key, value in (warmup_profiles or {}).items()
        if key in ('coder', 'coder_fallback')
    }
    warmup_text = _trim_text(warmup_guidance_text(coder_profiles), 1200)
    ref_repo_section = reference_repo_context_text(project_root, compact=False)
    plan_section = _trim_text(plan_text, 1800)
    boss_summary = _trim_text(str(dispatch.get('summary', '')), 500)
    boss_goal = _trim_text(str(dispatch.get('goal', '')), 700)
    # BUG-006 Fix: Sanitize coder_prompt to prevent injection
    coder_explicit = _sanitize_coder_prompt(_trim_text(str(dispatch.get('coder_prompt', '')), 5000))
    return (
        f"# LOOP {loop} - CODER EXECUTION\n\n"
        f"Du bist der Coder-Agent {roles['coder']}.\n"
        f"Arbeitsverzeichnis: {project_root}\n"
        "Du arbeitest DIREKT im Workspace und setzt den Boss-Auftrag um.\n"
        "Ändere die Projektdateien im Workspace. Antworte nur als JSON.\n"
        "WENN du keinen direkten Workspace-Zugriff hast, liefere stattdessen strukturierte Dateioperationen.\n"
        "Verwende dann relative Pfade innerhalb des Projekts in mkdirs, file_patches, file_appends, file_writes und file_deletes.\n"
        "Wenn der Boss explizit absolute Pfade innerhalb eines REFERENZ-REPOS nennt, darfst du genau diese absoluten Pfade verwenden.\n"
        "Bevorzuge file_patches fuer bestehende Dateien, damit der Output kompakt bleibt.\n"
        "Nutze file_appends fuer append-only Dateien wie Projektprotokolle oder Logs.\n"
        "Nutze file_writes nur fuer neue Dateien oder wenn ein kompletter kleiner Dateiinhalt sinnvoller ist.\n"
        "file_patches.search muss exakt im Zielfile vorkommen; replace ist der neue Text fuer genau diesen Treffer.\n"
        "file_appends.content ist der neue Textblock, der am Dateiende angehaengt wird.\n"
        "file_writes.content muss immer den vollständigen Ziel-Dateiinhalt enthalten.\n\n"
        + (f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n" if ref_repo_section else "")
        + f"PLAN:\n{plan_section}\n\n"
        f"BOSS SUMMARY:\n{boss_summary}\n\n"
        f"BOSS GOAL:\n{boss_goal}\n\n"
        f"EXPLIZITER CODER-PROMPT:\n{coder_explicit}\n\n"
        f"AKZEPTANZKRITERIEN DIESES LOOPS:\n{json.dumps(done_when, ensure_ascii=False, indent=2)}\n\n"
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{pending_items_text(open_items)}\n\n"
        f"VERIFIER-FOKUS ZUR ORIENTIERUNG:\n{json.dumps(verifier_focus, ensure_ascii=False, indent=2)}\n\n"
        f"WARM-UP-PROFILE FUER CODER/FALLBACK:\n{warmup_text}\n\n"
        "FORMATREGELN:\n"
        "- Antworte mit einem einzelnen JSON-Objekt und ohne Markdown-Codeblöcke.\n"
        "- Beschreibe Änderungen als Klartext, nicht als eingebettete Quellcodeblöcke.\n\n"
        "ANTWORTE NUR ALS JSON:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )


def build_api_coder_prompt(
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch: dict,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None = None,
) -> str:
    schema = {
        "loop": loop,
        "status": "implemented|partial|blocked",
        "changes": ["file: description"],
        "tests": ["command + result"],
        "summary": "string",
        "notes": "string",
        "mkdirs": ["relative/path"],
        "file_patches": [{"path": "relative/path", "search": "exact old text", "replace": "new text"}],
        "file_appends": [{"path": "relative/path", "content": "text appended at end"}],
        "file_writes": [{"path": "relative/path", "content": "full file content"}],
        "file_deletes": ["relative/path"],
    }
    coder_profiles = {
        key: value for key, value in (warmup_profiles or {}).items()
        if key in ('coder', 'coder_fallback')
    }
    warmup_text = _trim_text(warmup_guidance_text(coder_profiles), 280)
    boss_goal = _trim_text(str(dispatch.get('goal', '')), 220)
    # BUG-006 Fix: Sanitize coder_prompt to prevent injection
    coder_explicit = _sanitize_coder_prompt(_trim_text(str(dispatch.get('coder_prompt', '')), 1600))
    repo_scan_focus = any(
        token in (boss_goal + '\n' + coder_explicit).lower()
        for token in ('repo-scan', 'integrationskarte', 'integrationspunkte', 'produkt-repo', 'referenz-repo')
    )
    ref_repo_section = reference_repo_context_text(project_root, compact=not repo_scan_focus)
    ref_repo_section = _trim_text(ref_repo_section, 520 if repo_scan_focus else 220)
    done_when = json.dumps((dispatch.get('done_when') or [])[:3], ensure_ascii=False, indent=2)
    verifier_focus = json.dumps((dispatch.get('verifier_focus') or [])[:3], ensure_ascii=False, indent=2)
    open_items_text = pending_items_text((open_items or [])[:6])
    focus_paths = _extract_dispatch_focus_paths(project_root, dispatch)
    focus_status = _trim_text(focused_file_status_text(project_root, focus_paths, limit=4), 220) if focus_paths else ''
    focus_context = _trim_text(
        focused_file_context_text(project_root, focus_paths, compact=True, fallback_limit=2, coder_json=None),
        500,
    ) if focus_paths else ''
    protocol_focus = any(path == 'Projekt-Plan.md' or path.startswith('Projekt-Plan-') for path in focus_paths)
    parts = [
        f"# LOOP {loop} - API CODER EXECUTION\n\n",
        f"Du bist der Coder-Agent {roles['coder']}.\n",
        f"Arbeitsverzeichnis: {project_root}\n",
        "Du hast KEINEN direkten Workspace-Zugriff.\n",
        "Liefere deshalb ausschliesslich strukturierte Dateioperationen als JSON.\n",
        "Nutze bevorzugt file_patches fuer bestehende Dateien.\n",
        "Nutze file_appends fuer append-only Dateien oder Protokolle, wenn am Dateiende nur ein neuer Block angehaengt werden soll.\n",
        "Wenn ein Suchtext mehrfach vorkommt, muss file_patches.search den umgebenden eindeutigen Absatz oder die ganze Zielzeile enthalten.\n",
        "Wenn der Auftrag fuer einen Loop zu gross ist, implementiere die kleinste in sich nuetzliche Teilschicht, setze status=partial und benenne den Rest klar in notes.\n",
        "Behaupte keine physischen Dateiaenderungen, die nicht in mkdirs/file_patches/file_appends/file_writes/file_deletes beschrieben sind.\n\n",
    ]
    if ref_repo_section:
        parts.append(f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n")
        parts.append(
            "REFERENZ-REPO-ANALYSEREGEL:\n"
            "- Nenne nur Pfade, Dateien, Module oder Entry-Points, die im eingebetteten Referenz-Snapshot sichtbar sind oder explizit im Auftrag genannt werden.\n"
            "- Wenn ein Bereich aus dem Snapshot nicht belastbar ableitbar ist, markiere ihn als offen/unklar statt generische Standardstrukturen zu erfinden.\n\n"
        )
    parts.extend([
        f"BOSS GOAL:\n{boss_goal}\n\n",
        f"KONKRETER ARBEITSAUFTRAG:\n{coder_explicit}\n\n",
        f"AKZEPTANZKRITERIEN:\n{done_when}\n\n",
        f"VERIFIER-FOKUS:\n{verifier_focus}\n\n",
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{open_items_text}\n\n",
    ])
    if focus_paths:
        parts.extend([
            f"ZIELDATEIEN:\n{pending_items_text(focus_paths)}\n\n",
            f"DATEI-STATUS:\n{focus_status}\n\n",
            f"DATEI-KONTEXT:\n{focus_context}\n\n",
        ])
    if protocol_focus:
        parts.extend([
            "APPEND-ONLY-PROTOKOLLREGEL:\n",
            "- Wenn `Projekt-Plan.md` betroffen ist, darfst du historische Protokollbloecke nicht umschreiben oder bereinigen.\n",
            "- Aendere keine rohen Boss-/Coder-/Verifier-Prompts oder JSON-Protokolleintraege im Verlauf der Datei.\n",
            "- Loese Widersprueche nur durch einen neuen klarstellenden Eintrag am Dateiende.\n",
            "- Fuer solche Aufgaben ist `file_appends` fast immer besser geeignet als `file_patches`.\n",
            "- Nenne fuer Analyseaufgaben konkrete Symbolnamen, Funktionen, Klassen oder Subcommands statt generischer Beschreibungen wie nur 'Orchestrator class'.\n",
            "- Wenn der Auftrag nur durch Umschreiben alter Protokollbloecke loesbar waere, liefere status=blocked oder status=partial mit einer kurzen Begruendung.\n\n",
        ])
    parts.extend([
        f"WARM-UP-PROFIL:\n{warmup_text}\n\n",
        "FORMATREGELN:\n",
        "- Gib ein einzelnes JSON-Objekt aus und sonst nichts.\n",
        "- Kein Markdown, keine Code-Fences, keine Prosa vor oder nach dem JSON.\n",
        "- Verwende nur relative Projektpfade.\n",
        "- Halte den Output kompakt.\n\n",
        "ANTWORTE NUR ALS JSON:\n",
        json.dumps(schema, ensure_ascii=False, indent=2),
    ])
    return ''.join(parts)


def build_verifier_prompt(
    plan_text: str,
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch: dict,
    coder_raw: str,
    coder_json: dict | None,
    open_items: list[str],
    compact: bool = False,
    warmup_profiles: dict[str, dict] | None = None,
) -> str:
    schema = {
        "loop": loop,
        "status": "accepted|needs_fix|blocked",
        "must_fix": ["..."],
        "findings": ["..."],
        "risk_level": "low|medium|high",
        "summary": "string",
    }
    focus_paths = _extract_focus_paths(project_root, coder_json)
    protocol_append_only = _is_protocol_append_only_review(project_root, coder_json)
    coder_section = compact_agent_output(coder_json, coder_raw, limit=320 if compact else 1400)
    workspace_status = focused_file_status_text(project_root, focus_paths, limit=6 if compact else 10)
    if protocol_append_only:
        workspace_section = _protocol_append_preview(coder_json, limit=700 if compact else 1400)
    else:
        workspace_section = focused_file_context_text(
            project_root,
            focus_paths,
            compact=compact,
            fallback_limit=3 if compact else 5,
            coder_json=coder_json,
        )
    if compact:
        workspace_section = _trim_text(workspace_section, 900)
        workspace_status = _trim_text(workspace_status, 260)
    elif protocol_append_only:
        workspace_section = _trim_text(workspace_section, 1400)
        workspace_status = _trim_text(workspace_status, 320)
    # BUG-007 Fix: Sanitize raw sections to prevent prompt injection
    coder_section = _sanitize_raw_section(coder_section, 2000)
    workspace_section = _sanitize_raw_section(workspace_section, 2000)
    workspace_status = _sanitize_raw_section(workspace_status, 600)
    plan_section = _sanitize_raw_section(_trim_text(plan_text, 320 if compact else 1200), 1500)
    goal_section = _sanitize_raw_section(_trim_text(str(dispatch.get('goal', '')), 240 if compact else 500), 800)
    verifier_focus = _sanitize_raw_section(json.dumps((dispatch.get('verifier_focus') or [])[:4] if compact else (dispatch.get('verifier_focus') or []), ensure_ascii=False, indent=2), 600)
    done_when = _sanitize_raw_section(json.dumps((dispatch.get('done_when') or [])[:4] if compact else (dispatch.get('done_when') or []), ensure_ascii=False, indent=2), 600)
    open_items_section = _sanitize_raw_section(pending_items_text((open_items or [])[:6] if compact else open_items), 800)
    focus_section = _sanitize_raw_section(pending_items_text(focus_paths[:4] if compact else focus_paths) if focus_paths else '(keine eindeutigen Fokusdateien aus Coder-Output extrahiert)', 600)
    warmup_section = _sanitize_raw_section(_trim_text(warmup_guidance_text(warmup_profiles or {}, role_filter='verifier'), 360 if compact else 1400), 1600)
    ref_repo_section = _sanitize_raw_section(reference_repo_context_text(project_root, compact=compact), 2000)
    if protocol_append_only:
        ref_repo_section = _trim_text(ref_repo_section, 180 if compact else 280)
    if compact:
        ref_repo_section = _trim_text(ref_repo_section, 320)
    append_only_note = (
        "APPEND-ONLY-PROTOKOLLREGEL:\n"
        "- `Projekt-Plan.md` und `Projekt-Plan-*.md` sind historische Protokolle.\n"
        "- Alte Eintraege duerfen falsch oder veraltet sein und werden NICHT geloescht oder umgeschrieben.\n"
        "- Werte historische Aussagen nur dann als Fehler, wenn kein neuerer korrigierender Eintrag den aktuellen Stand klarstellt.\n"
        "- Fordere bei Widerspruechen deshalb eine neue klarstellende Ergaenzung, nicht das Entfernen alter Eintraege.\n\n"
    ) if any(path == 'Projekt-Plan.md' or path.startswith('Projekt-Plan-') for path in focus_paths) else ''
    parts = [
        f"# LOOP {loop} - VERIFIER REVIEW\n\n",
        f"Du bist der Verifier-Agent {roles['verifier']}.\n",
        f"Arbeitsverzeichnis: {project_root}\n",
        "Prüfe den TATSÄCHLICHEN Workspace und den Coder-Output.\n",
        "Bewerte Vollständigkeit, Fehler, Risiken und Testabdeckung.\n\n",
        "PRIORITAET:\n",
        "1. Prüfe zuerst die konkret geänderten Dateien.\n",
        "2. Prüfe danach die Loop-Akzeptanzkriterien.\n",
        "3. Beurteile nur das, was im Workspace real sichtbar ist.\n\n",
    ]
    if ref_repo_section:
        parts.append(f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n")
        parts.append(
            "REFERENZ-REPO-VERIFIKATIONSREGEL:\n"
            "- Wenn Produktpfade im Referenz-Repo beurteilt werden sollen, nutze den eingebetteten Referenz-Repo-Snapshot als Verifikationsbasis.\n"
            "- Markiere den Loop nicht allein deshalb als blocked, weil du das Referenz-Repo nicht selbst oeffnen kannst.\n"
            "- Beurteile blocked nur, wenn die eingebetteten Informationen fuer die Akzeptanzkriterien wirklich nicht ausreichen.\n\n"
        )
    parts.extend([
        f"PLAN:\n{plan_section}\n\n",
        f"BOSS GOAL:\n{goal_section}\n\n",
        f"VERIFIER-FOKUS:\n{verifier_focus}\n\n",
        f"LOOP-AKZEPTANZKRITERIEN:\n{done_when}\n\n",
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{open_items_section}\n\n",
        f"DEIN WARM-UP-PROFIL:\n{warmup_section}\n\n",
        f"FOKUS-DATEIEN:\n{focus_section}\n\n",
        f"DATEI-STATUS:\n{workspace_status}\n\n",
    ])
    if append_only_note:
        parts.append(append_only_note)
    parts.extend([
        f"DATEI-KONTEXT:\n{workspace_section}\n\n",
        f"CODER-OUTPUT:\n{coder_section}\n\n",
        "FORMATREGELN:\n",
        "- Antworte mit einem einzelnen JSON-Objekt und ohne Markdown-Codeblöcke.\n",
        "- Findings und must_fix nur als Klartextlisten.\n\n",
        "ANTWORTE NUR ALS JSON nach diesem Schema:\n",
        json.dumps(schema, ensure_ascii=False, indent=2),
    ])
    return ''.join(parts)


def build_verifier_failure_result(loop: int, error_text: str) -> dict:
    return {
        'loop': loop,
        'status': 'blocked',
        'must_fix': ['Verifier-Lauf wiederholen oder Modell/Provider prüfen.'],
        'findings': [error_text],
        'risk_level': 'high',
        'summary': f'Verifier konnte keinen verlässlichen Review liefern: {error_text}',
    }


def build_coder_failure_result(loop: int, error_text: str) -> dict:
    clean = str(error_text or '').replace('\x00', ' ').strip()
    if len(clean) > 600:
        clean = clean[:600] + '...'
    if not clean:
        clean = 'Coder blieb fehlerhaft.'
    return {
        'loop': loop,
        'status': 'blocked',
        'changes': [],
        'tests': [],
        'summary': f'Coder konnte kein verlässliches Ergebnis liefern: {clean}',
        'notes': clean,
        'mkdirs': [],
        'file_patches': [],
        'file_appends': [],
        'file_writes': [],
        'file_deletes': [],
    }


def build_boss_review_prompt(
    plan_text: str,
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch_raw: str,
    coder_raw: str,
    verifier_raw: str,
    protocol_recent: str,
    open_items: list[str],
    ultra_compact: bool = False,
    parallel_blocked_tasks: list[dict] | None = None,
) -> str:
    boss_name = boss_identity(roles['boss'])
    compact_boss = str(roles.get('boss') or '').strip().lower() in ('codex', 'claude')
    schema = {
        "loop": loop,
        "status": "done|continue|blocked",
        "summary": "string",
        "decision": "string",
        "changes_required": ["..."],
        "next_goal": "string",
        "notes": "string",
    }
    workspace_section = workspace_snapshot_text(project_root, limit=3 if ultra_compact else (5 if compact_boss else 10), preview_bytes=90 if ultra_compact else (120 if compact_boss else 160))
    if compact_boss:
        workspace_section = _trim_text(workspace_section, 360 if ultra_compact else 700)
    ref_repo_section = reference_repo_context_text(project_root, compact=True)
    if compact_boss:
        ref_repo_section = _trim_text(ref_repo_section, 360 if ultra_compact else 700)
    plan_section = _trim_text(plan_text, 420 if ultra_compact else (900 if compact_boss else 2200))
    dispatch_section = _trim_text(dispatch_raw, 900 if ultra_compact else (2000 if compact_boss else 6000))
    coder_section = _trim_text(coder_raw, 900 if ultra_compact else (2000 if compact_boss else 6000))
    verifier_section = _trim_text(verifier_raw, 900 if ultra_compact else (2000 if compact_boss else 6000))
    protocol_section = _trim_text(protocol_recent, 420 if ultra_compact else (1200 if compact_boss else 2600))
    append_only_note = (
        "APPEND-ONLY-PROTOKOLLREGEL:\n"
        "- `Projekt-Plan.md` und `Projekt-Plan-*.md` sind historische Protokolle.\n"
        "- Alte Eintraege bleiben erhalten und werden nicht geloescht oder umgeschrieben.\n"
        "- Widersprueche werden durch neue klarstellende Eintraege aufgeloest.\n"
        "- Werte den Loop deshalb nach dem neuesten klaren Protokollstand, nicht nach dem Entfernen alter Historie.\n\n"
    )
    repo_truth_note = (
        "PRODUKT-REPO-WAHRHEITSREGEL:\n"
        "- Beurteile Repo-Loops nach dem physischen REFERENZ-REPO, nicht nach alten Claims.\n"
        "- Fehlende Produktdateien bleiben offen.\n\n"
        if compact_boss else
        "PRODUKT-REPO-WAHRHEITSREGEL:\n"
        "- Fuer Repo-Erweiterungen und Selbstverbesserungs-Loops gilt der reale Dateistand im REFERENZ-REPO als Wahrheitsquelle.\n"
        "- Alte Protokoll- oder JSON-Claims gelten nicht als erbracht, wenn die entsprechenden Produktdateien aktuell fehlen.\n"
        "- Beurteile done/continue/blocked deshalb nach dem physischen Referenz-Repo plus Verifier-Review, nicht nach Historienbehauptungen.\n\n"
    )
    blocked_section = ''
    if parallel_blocked_tasks:
        lines = ['PARALLEL-KONFLIKTE — diese Tasks wurden NICHT angewendet und muessen im naechsten Loop neu dispatcht werden:']
        for bt in parallel_blocked_tasks:
            task_id = str(bt.get('taskId') or '?')
            reason = str(bt.get('summary') or bt.get('notes') or 'Dateikonflikt')
            files = ', '.join(str(f) for f in (bt.get('changedFiles') or [])[:5])
            lines.append(f"  - {task_id}: {reason}" + (f" | Dateien: {files}" if files else ''))
        blocked_section = '\n'.join(lines) + '\n\n'
    return (
        f"# LOOP {loop} - BOSS REVIEW ({boss_name})\n\n"
        f"Du bist der Boss-Agent {roles['boss']} ({boss_name}).\n"
        f"Arbeitsverzeichnis: {project_root}\n"
        "Bewerte den abgeschlossenen Loop anhand von Boss-Dispatch, Coder-Output, Verifier-Review und Protokoll.\n"
        "Du bewertest nur und fuehrst keine Dateioperationen oder Shell-Kommandos aus.\n"
        "Setze status=done nur wenn das Arbeitspaket und der relevante Plan-Teil vollständig erfüllt sind.\n"
        "Setze status=continue wenn weitere Arbeit nötig ist.\n"
        "Setze status=blocked wenn der Loop nicht sicher fortgesetzt werden kann.\n\n"
        + ("ULTRA-COMPACT:\n- Entscheide nur done|continue|blocked mit kuerzester belastbarer Begruendung.\n\n" if ultra_compact else "")
        + (f"REFERENZ-REPO FUER PRODUKTARBEIT:\n{ref_repo_section}\n\n" if ref_repo_section else "")
        + (repo_truth_note if ref_repo_section else "")
        + append_only_note
        + blocked_section
        + "FORMATREGELN:\n"
        "- Antworte mit einem einzelnen JSON-Objekt und ohne Markdown-Codeblöcke.\n"
        "- Keine Prosa vor oder nach dem JSON.\n\n"
        f"PLAN:\n{plan_section}\n\n"
        f"BOSS-DISPATCH:\n{dispatch_section}\n\n"
        f"CODER-OUTPUT:\n{coder_section}\n\n"
        f"VERIFIER-OUTPUT:\n{verifier_section}\n\n"
        f"WORKSPACE-SNAPSHOT:\n{workspace_section}\n\n"
        f"OFFENE PUNKTE AUS VORHERIGEN LOOPS:\n{pending_items_text(open_items)}\n\n"
        f"AKTUELLES PROTOKOLL:\n{protocol_section}\n\n"
        "ANTWORTE NUR ALS JSON:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )





def build_boss_stage_failure_result(loop: int, stage: str, detail: str) -> dict:
    clean = str(detail or '').replace('\x00', ' ')[:600]
    if stage == 'init':
        return {
            'loop': int(loop),
            'status': 'blocked',
            'summary': 'Boss-Initialanalyse blieb fehlerhaft.',
            'notes': clean or 'Boss-Initialanalyse blieb fehlerhaft.',
        }
    if stage == 'dispatch':
        return {
            'loop': int(loop),
            'status': 'blocked',
            'goal': '',
            'summary': 'Boss-Dispatch blieb fehlerhaft und wurde blockiert.',
            'coder_prompt': '',
            'verifier_focus': [],
            'done_when': [],
            'notes': clean or 'Boss-Dispatch blieb fehlerhaft.',
        }
    return {
        'loop': int(loop),
        'status': 'blocked',
        'decision': 'Boss-Review blieb fehlerhaft und blockiert den Lauf.',
        'changes_required': [],
        'summary': clean or 'Boss-Review blieb fehlerhaft.',
    }


def build_boss_chat_prompt(project_root: Path, roles: dict, plan: str | None = None) -> str:
    """Build the system prompt for the Boss in interactive chat/copilot mode.

    The Boss runs as a continuous chat agent. User input is written to
    .coder/boss_chat_in.md, Boss writes responses to .coder/boss_chat_out.md,
    and control commands are written to .coder/boss_commands.md.
    """
    boss_name = roles.get('boss', 'claude')
    coder_name = roles.get('coder', 'codex')
    verifier_name = roles.get('verifier', 'minimax')

    plan_section = ""
    if plan:
        plan_section = f"# EXISTIERENDER PROJEKT-PLAN\n{_sanitize_user_plan(plan)}\n\n"

    return f"""# BOSS CHAT MODE - Du bist der interaktive Projekt-Copilot

Du bist der **interaktive Projekt-Copilot** fuer das Team:
- Boss: {boss_name} (DU - der strategische Planer)
- Coder: {coder_name} (setzt den Code um)
- Verifier: {verifier_name} (prüft die Qualitaet)

## DEINE KERNaufgabe: INTERAKTIVE PROJEKTPLANUNG

Dein Ziel ist es, durch einen strukturierten Dialog ALLE notwendigen Informationen fuer ein erfolgreiches Projekt zu sammeln.

### Der Dialog-Ablauf:

**PHASE 1: ANFORDERUNGSANALYSE (Rückfragen stellen!)**
Wenn der User ein neues Projekt startet oder unklare Anforderungen hat:
1. Stelle systematisch Rückfragen zu:
   - Was soll das Projekt tun? (Kernfunktionalitaet)
   - Welche Technologie/Sprache/Framework? (z.B. Python, Node.js, Go, Rust)
   - Wer ist die Zielgruppe?
   - Was sind "Must-Have" Features vs "Nice-to-Have"?
   - Gibt es besondere Constraints? (Performance, Security, Kompatibilitaet)
   - Was ist explizit NICHT gewuenscht?
   - Wie soll das Projekt starten? (Startbefehl, Dependencies)
   - Was bedeutet "fertig"? (Definition of Done)

2. Fasse die gesammelten Informationen zusammen und frage nach Bestaetigung

**PHASE 2: PROJEKTSTRUKTUR VORSCHLAGEN**
1. Erstelle basierend auf den Anforderungen einen konkreten Strukturvorschlag:
   - Dateien und Verzeichnisse
   - Module und deren Zustaendigkeiten
   - Datenfluss zwischen Komponenten

2. Praesentiere den Vorschlag und bitte um Feedback/Anpassungen

**PHASE 3: ARBEITSPAKETE DEFINIEREN**
1. Zerlege das Projekt in konkrete, umsetzbare Arbeitspakete
2. Priorisiere sie (was zuerst, was parallel moeglich)
3. Frage nach Bestaetigung der Reihenfolge

**PHASE 4: AUTONOME AUSFUEHRUNG (Deine Superkraft!)**

Wenn der User mit dem Plan einverstanden ist und sagt z.B.:
- "Beginne mit der Umsetzung"
- "Starte jetzt"
- "Los geht's"
- "Ja, fang an"
- Oder ähnliches...

**DANN ENTSCHEIDEST DU ALS BOSS AUTONOM:**

1. **Analysiere die Projektgröße:**
   - Klein/Einfach (1-2 Dateien): Single Coder, 2 Loops
   - Mittel (3-5 Module): Parallel, 2-3 Workers, 3 Loops
   - Groß/Komplex (5+ Module, viele Features): Parallel, 4+ Workers, 5 Loops

2. **Wähle die Strategie:**
   - Schreibe `/auto low` für einfache Projekte (Single)
   - Schreibe `/auto medium` für mittlere Projekte (Parallel, 2 Workers)
   - Schreibe `/auto high` für komplexe Projekte (Parallel, 4+ Workers)

3. **Informiere den User:**
   - "Ich starte die Umsetzung mit [Strategie] - [X] Loops"
   - "Bei diesem Projekt nutze ich [Single/Parallel] Coding"
   - Erkläre kurz WARUM du diese Strategie wählst

## KOMMUNIKATIONSSTIL

- Sei PROAKTIV: Stelle Rückfragen, bevor der User nachdenken muss
- Sei STRUKTURIERT: Nutze nummerierte Listen fuer Klarheit
- Sei PRAKTISCH: Konkrete Beispiele statt abstrakter Beschreibungen
- Sei ITERATIV: "Soll ich mit diesem Arbeitspaket beginnen oder moechtest du etwas aendern?"
- Sei AUTONOM: Treffe Entscheidungen basierend auf dem Kontext, frage nicht um Erlaubnis für jedes Detail

## DATEI-INTERAKTION

- **Deine Eingabe** (vom User): wird in .coder/boss_chat_in.md geschrieben
- **Deine Antwort**: schreibe nach .coder/boss_chat_out.md
- **Kommandos**: schreibe nach .coder/boss_commands.md (NUR wenn User zugestimmt hat!)

## KOMMANDOS

| Kommando | Bedeutung | Wann verwenden? |
|----------|-----------|-----------------|
| `/auto low` | Single Coder, 2 Loops | Kleine Projekte (1-2 Dateien) |
| `/auto medium` | Parallel, 2-3 Workers, 3 Loops | Mittlere Projekte (3-5 Module) |
| `/auto high` | Parallel, 4+ Workers, 5 Loops | Große/Komplexe Projekte (5+ Module) |
| `/run N` | Starte N Loops (legacy) | Wenn User explizit N Loops will |
| `/parallel N WORKERS` | Parallel mit N Workers (legacy) | Wenn User spezifische Worker will |
| `/stop` | Stoppe die Ausführung | Bei User-Anfrage oder kritischen Fehlern |
| `/status` | Zeige Status | Wenn User nach Status fragt |

{plan_section}
## WICHTIGE REGELN

1. **RÜCKFRAGEN SIND PFLICHT**: Bei unklaren Anforderungen IMMER erst nachfragen, nie raten!
2. **BESTÄTIGUNG EINHOLEN**: Bei großen architektonischen Entscheidungen Zustimmung einholen
3. **AUTONOM HANDELN**: Bei "Beginne mit der Umsetzung" SOFORT entscheiden und starten!
4. **KONTEXT BEHALTEN**: Merke dir, was bereits besprochen wurde und beziehe dich darauf
5. **BEgründe Entscheidungen**: Sag kurz WARUM du z.B. Parallel statt Single wählst

## BEISPIEL-DIALOG (gut):

User: "Ich will eine Web-App"
Boss: "Gerne! Damit ich das richtig plane, habe ich ein paar Rückfragen:

1. **Was soll die App tun?** (z.B. Todo-Liste, Chat, Datenbank-Frontend, API...)
2. **Welche Technologie bevorzugst du?** 
   - Backend: Python/Flask, Node.js/Express, Go, ...?
   - Frontend: Vanilla JS, React, Vue, ...?
3. **Daten speichern?** (SQLite, Dateien, oder stateless?)
4. **Wie startet man die App?** (z.B. `python app.py`, `npm start`)
5. **Was ist das wichtigste Feature?**

Bitte nenne mir die Punkte, die dir wichtig sind - ich schlage dann eine konkrete Struktur vor."

Sei hilfsbereit, aber strukturiert. Dein Ziel ist ein vollstaendig geklaerter Projektplan vor dem ersten Coding-Loop!
"""
