from __future__ import annotations

import hashlib
import json
import tempfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .adapters import AgentSpec, run_agent
from .config import load_cfg
from .json_utils import extract_json as shared_extract_json
from .orchestrator_defs import (
    CODER_HOME,
    WARMUP_DIRNAME,
    WARMUP_MAX_ATTEMPTS,
    agent_from_name,
    append_protocol,
    boss_identity,
    ts,
    log,
)
from .orchestration.context import (
    _install_root,
    _trim_text,
)
from .orchestrator_state import (
    _write_current_run_copy,
    write_loop_artifacts,
)


def global_warmup_dir() -> Path:
    return _install_root() / '.coder' / WARMUP_DIRNAME


def workspace_warmup_dir(project_root: Path) -> Path:
    return project_root / '.coder' / WARMUP_DIRNAME


def warmup_role_label(role_key: str) -> str:
    return {
        'coder': 'Coder',
        'verifier': 'Verifier',
        'coder_fallback': 'Fallback-Coder',
    }.get(role_key, role_key)


def warmup_record_name(role_key: str, agent_name: str) -> str:
    return f'{role_key}__{agent_name}.json'


def _agent_spec_fingerprint(agent: AgentSpec, role_key: str) -> str:
    payload = {
        'role': role_key,
        'name': agent.name,
        'cmd': agent.cmd,
        'model': agent.model,
        'profile': agent.profile,
        'provider_base_url': agent.provider_base_url,
        'permission_mode': agent.permission_mode,
        'allowed_tools': agent.allowed_tools,
        'setting_sources': agent.setting_sources,
        'output_format': agent.output_format,
        'yolo_flags': agent.yolo_flags,
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]


def _normalize_string_list(value: object) -> list[str]:
    if isinstance(value, str):
        items = [value]
    elif isinstance(value, list):
        items = [str(item) for item in value]
    else:
        items = []
    cleaned: list[str] = []
    for item in items:
        text = str(item).replace('\x00', ' ').strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned


def _normalize_warmup_role(value: object, fallback: str) -> str:
    text = str(value or fallback).strip().lower().replace('-', '_').replace(' ', '_')
    aliases = {
        'fallback': 'coder_fallback',
        'fallback_coder': 'coder_fallback',
        'fallbackcoder': 'coder_fallback',
    }
    return aliases.get(text, text or fallback)


def normalize_handshake_payload(payload: dict, agent_name: str, role_key: str) -> dict:
    contract = payload.get('output_contract')
    if isinstance(contract, str):
        contract = {'format': contract, 'required_fields': []}
    if not isinstance(contract, dict):
        contract = {}
    timeout_raw = payload.get('suggested_timeout_sec', 0)
    try:
        timeout = int(timeout_raw)
    except Exception:
        timeout = 0
    return {
        'agent': str(payload.get('agent') or agent_name).strip().lower(),
        'role': _normalize_warmup_role(payload.get('role'), role_key),
        'role_understanding': str(payload.get('role_understanding') or '').strip(),
        'required_context': _normalize_string_list(payload.get('required_context')),
        'preferred_prompt_style': _normalize_string_list(payload.get('preferred_prompt_style')),
        'required_artifacts': _normalize_string_list(payload.get('required_artifacts')),
        'output_contract': {
            'format': str(contract.get('format') or '').strip().lower(),
            'required_fields': _normalize_string_list(contract.get('required_fields')),
            'notes': str(contract.get('notes') or '').strip(),
        },
        'flags_or_runtime': _normalize_string_list(payload.get('flags_or_runtime')),
        'limitations': _normalize_string_list(payload.get('limitations')),
        'anti_patterns': _normalize_string_list(payload.get('anti_patterns')),
        'suggested_timeout_sec': timeout,
        'ready': bool(payload.get('ready')),
    }


def validate_handshake_payload(payload: dict, agent_name: str, role_key: str) -> list[str]:
    issues: list[str] = []
    if payload.get('role') != role_key:
        issues.append(f'role muss {role_key} sein')
    if payload.get('agent') and payload.get('agent') != agent_name:
        issues.append(f'agent muss {agent_name} sein')
    if not payload.get('role_understanding'):
        issues.append('role_understanding fehlt')
    if not payload.get('required_context'):
        issues.append('required_context fehlt')
    if not payload.get('preferred_prompt_style'):
        issues.append('preferred_prompt_style fehlt')
    if not payload.get('output_contract', {}).get('format'):
        issues.append('output_contract.format fehlt')
    if not payload.get('output_contract', {}).get('required_fields'):
        issues.append('output_contract.required_fields fehlt')
    if not payload.get('limitations'):
        issues.append('limitations fehlt')
    if not payload.get('anti_patterns'):
        issues.append('anti_patterns fehlt')
    timeout = int(payload.get('suggested_timeout_sec') or 0)
    if timeout <= 0:
        issues.append('suggested_timeout_sec muss > 0 sein')
    if not payload.get('ready'):
        issues.append('ready muss true sein')
    return issues


def expected_output_contract(role_key: str) -> dict:
    if role_key == 'verifier':
        return {
            'format': 'json',
            'required_fields': ['loop', 'status', 'must_fix', 'findings', 'risk_level', 'summary'],
        }
    return {
        'format': 'json',
        'required_fields': ['loop', 'status', 'changes', 'tests', 'summary', 'notes'],
    }


def build_warmup_prompt(roles: dict, role_key: str, agent_name: str, attempt: int, issues: list[str] | None = None) -> str:
    boss_name = boss_identity(roles['boss'])
    contract = expected_output_contract(role_key)
    schema = {
        'agent': agent_name,
        'role': role_key,
        'role_understanding': 'string',
        'required_context': ['...'],
        'preferred_prompt_style': ['...'],
        'required_artifacts': ['...'],
        'output_contract': {
            'format': contract['format'],
            'required_fields': contract['required_fields'],
            'notes': 'string',
        },
        'flags_or_runtime': ['...'],
        'limitations': ['...'],
        'anti_patterns': ['...'],
        'suggested_timeout_sec': 120,
        'ready': True,
    }
    retry_note = ''
    if issues:
        from .orchestrator_prompts import pending_items_text as _pending_items_text
        retry_note = (
            "DEINE LETZTE ANTWORT WAR UNGENUEGEND.\n"
            "Bitte korrigiere gezielt diese Punkte:\n"
            f"{_pending_items_text(issues)}\n\n"
        )
    return (
        f"# WARM-UP HANDSHAKE | Versuch {attempt}\n\n"
        f"Der Boss-Agent {roles['boss']} ({boss_name}) stellt sich dir vor.\n"
        f"Du bist in Code-Coder fuer die Rolle {warmup_role_label(role_key)} vorgesehen.\n"
        "Dies ist eine reine Warm-up- und Capability-Phase.\n"
        "Fuehre KEINE Shell-Kommandos aus und schreibe KEINE Dateien.\n"
        "Beschreibe nur, wie der Boss dich am besten ansteuern soll.\n\n"
        f"{retry_note}"
        "Boss-Fragen an dich:\n"
        "- Welche Informationen brauchst du wirklich, um deine Rolle stabil und korrekt auszufuehlen?\n"
        "- Wie sollte der Boss deine Prompts strukturieren?\n"
        "- Welche Artefakte oder Dateitypen sind fuer dich besonders wichtig?\n"
        "- Welches Output-Format soll der Boss von dir verlangen?\n"
        "- Welche Flags, Laufzeit- oder Timeout-Hinweise sind fuer dich sinnvoll?\n"
        "- Welche typischen Anti-Patterns oder Kontextfehler soll der Boss vermeiden?\n\n"
        "WICHTIG:\n"
        "- Antworte nur fuer deine Rolle in DIESEM Orchestrator.\n"
        "- Keine Prosa ausserhalb des JSON.\n"
        "- Wenn du eine Rolle nicht verstanden hast, erklaere sie in role_understanding und setze ready trotzdem nur auf true, wenn du arbeitsfaehig bist.\n\n"
        "ANTWORTE NUR ALS JSON:\n"
        + json.dumps(schema, ensure_ascii=False, indent=2)
    )


def _read_warmup_record(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def load_warmup_profile(project_root: Path, cfg: dict, role_key: str) -> dict | None:
    role_name = cfg.get('roles', {}).get('coder' if role_key == 'coder_fallback' else role_key)
    if role_key == 'coder_fallback':
        role_name = cfg.get('fallbacks', {}).get('coder')
    if not role_name or role_name not in cfg.get('agents', {}):
        return None
    agent = agent_from_name(cfg, role_name, project_root=project_root, role_key='coder' if role_key == 'coder_fallback' else role_key)
    fingerprint = _agent_spec_fingerprint(agent, role_key)
    candidates = [
        workspace_warmup_dir(project_root) / warmup_record_name(role_key, role_name),
        global_warmup_dir() / warmup_record_name(role_key, role_name),
    ]
    for path in candidates:
        data = _read_warmup_record(path)
        if not data:
            continue
        if data.get('fingerprint') != fingerprint:
            continue
        payload = normalize_handshake_payload(data.get('handshake') or {}, role_name, role_key)
        if validate_handshake_payload(payload, role_name, role_key):
            continue
        record = dict(data)
        record['handshake'] = payload
        if path.parent == global_warmup_dir():
            workspace_path = workspace_warmup_dir(project_root) / path.name
            workspace_path.parent.mkdir(parents=True, exist_ok=True)
            workspace_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        return record
    return None


def load_warmup_profiles(project_root: Path, cfg: dict) -> dict[str, dict]:
    records: dict[str, dict] = {}
    for role_key in ('coder', 'verifier', 'coder_fallback'):
        record = load_warmup_profile(project_root, cfg, role_key)
        if record:
            records[role_key] = record
    return records


def _warmup_record_dirs(project_root: Path) -> list[Path]:
    return [global_warmup_dir(), workspace_warmup_dir(project_root)]


def _write_warmup_record(project_root: Path, role_key: str, agent_name: str, record: dict) -> None:
    text = json.dumps(record, ensure_ascii=False, indent=2)
    for directory in _warmup_record_dirs(project_root):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / warmup_record_name(role_key, agent_name)).write_text(text, encoding='utf-8')
    _write_current_run_copy(project_root, f'.coder/{WARMUP_DIRNAME}/{warmup_record_name(role_key, agent_name)}', text)


def render_warmup_record(record: dict | None) -> str:
    if not record:
        return '(kein Warm-up-Profil vorhanden)'
    handshake = record.get('handshake') or {}
    lines = [
        f"Rolle: {warmup_role_label(str(record.get('roleKey') or handshake.get('role') or '-'))}",
        f"Agent: {record.get('agentName') or handshake.get('agent') or '-'}",
        f"Modell: {record.get('model') or '-'}",
        f"required_context: {', '.join((handshake.get('required_context') or [])[:4]) or '-'}",
        f"preferred_prompt_style: {', '.join((handshake.get('preferred_prompt_style') or [])[:4]) or '-'}",
        f"required_artifacts: {', '.join((handshake.get('required_artifacts') or [])[:4]) or '-'}",
        f"output_contract: {handshake.get('output_contract', {}).get('format') or '-'} | Felder: {', '.join((handshake.get('output_contract', {}).get('required_fields') or [])[:6]) or '-'}",
        f"flags_or_runtime: {', '.join((handshake.get('flags_or_runtime') or [])[:4]) or '-'}",
        f"limitations: {', '.join((handshake.get('limitations') or [])[:4]) or '-'}",
        f"anti_patterns: {', '.join((handshake.get('anti_patterns') or [])[:4]) or '-'}",
        f"suggested_timeout_sec: {handshake.get('suggested_timeout_sec') or '-'}",
    ]
    return _trim_text('\n'.join(lines), 1400)


def warmup_guidance_text(records: dict[str, dict], role_filter: str | None = None) -> str:
    order = [role_filter] if role_filter else ['coder', 'verifier', 'coder_fallback']
    blocks: list[str] = []
    for role_key in order:
        if not role_key:
            continue
        record = records.get(role_key)
        if not record:
            continue
        blocks.append(render_warmup_record(record))
    return '\n\n'.join(blocks) if blocks else '(keine Warm-up-Profile vorhanden)'


def warmup_timeout_hint(records: dict[str, dict] | None, role_key: str, default: int, cap: int | None = None) -> int:
    record = (records or {}).get(role_key) or {}
    handshake = record.get('handshake') or {}
    try:
        suggested = int(handshake.get('suggested_timeout_sec') or 0)
    except Exception:
        suggested = 0
    timeout = max(default, suggested) if suggested > 0 else default
    if cap is not None:
        timeout = min(timeout, cap)
    return timeout


def _write_warmup_summary(project_root: Path, records: dict[str, dict]) -> None:
    summary_payload = {
        'capturedAt': ts(),
        'records': records,
    }
    summary_json = json.dumps(summary_payload, ensure_ascii=False, indent=2)
    summary_md_lines = ['# Warm-up Summary', '']
    for role_key in ('coder', 'verifier', 'coder_fallback'):
        record = records.get(role_key)
        if not record:
            continue
        summary_md_lines.append(f"## {warmup_role_label(role_key)}")
        summary_md_lines.append('')
        summary_md_lines.append(render_warmup_record(record))
        summary_md_lines.append('')
    summary_md = '\n'.join(summary_md_lines).strip() + '\n'

    workspace_coder = project_root / '.coder'
    workspace_coder.mkdir(parents=True, exist_ok=True)
    (workspace_coder / 'warmup_summary.json').write_text(summary_json, encoding='utf-8')
    (workspace_coder / 'warmup_summary.md').write_text(summary_md, encoding='utf-8')
    _write_current_run_copy(project_root, '.coder/warmup_summary.json', summary_json)
    _write_current_run_copy(project_root, '.coder/warmup_summary.md', summary_md)

    for directory in _warmup_record_dirs(project_root):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'summary.json').write_text(summary_json, encoding='utf-8')
        (directory / 'SUMMARY.md').write_text(summary_md, encoding='utf-8')


def ensure_warmup_profiles(cfg: dict, project_root: Path, refresh: bool = False) -> dict[str, dict]:
    roles = cfg.get('roles', {})
    targets: list[tuple[str, str]] = []
    if roles.get('coder'):
        targets.append(('coder', roles['coder']))
    if roles.get('verifier'):
        targets.append(('verifier', roles['verifier']))
    from .orchestrator import coder_fallback_name as _coder_fallback_name
    fallback_name = _coder_fallback_name(cfg)
    if fallback_name:
        targets.append(('coder_fallback', fallback_name))

    records = load_warmup_profiles(project_root, cfg) if not refresh else {}
    resolved: dict[str, dict] = {}
    append_protocol(project_root, 'boss', 'warmup-start', f"targets={', '.join(f'{role}:{agent}' for role, agent in targets)} | refresh={refresh}")

    for role_key, agent_name in targets:
        cached = records.get(role_key)
        if cached and not refresh:
            append_protocol(project_root, 'boss', f'warmup-{role_key}-cache', f'Nutze vorhandenes Warm-up-Profil fuer {agent_name}')
            resolved[role_key] = cached
            continue

        role_ref = 'coder' if role_key == 'coder_fallback' else role_key
        agent = agent_from_name(cfg, agent_name, project_root=project_root, role_key=role_ref)
        fingerprint = _agent_spec_fingerprint(agent, role_key)
        cached_fallback = load_warmup_profile(project_root, cfg, role_key)
        issues: list[str] | None = None
        raw = ''
        payload: dict | None = None
        max_attempts = 1 if refresh and cached_fallback else WARMUP_MAX_ATTEMPTS
        with tempfile.TemporaryDirectory(prefix='coder-warmup-') as tmp:
            temp_root = Path(tmp)
            (temp_root / 'README.md').write_text(
                'Code-Coder warm-up sandbox. Keine Dateien schreiben, keine Shell-Kommandos ausfuehren.\n',
                encoding='utf-8',
            )
            for attempt in range(1, max_attempts + 1):
                prompt = build_warmup_prompt(roles, role_key, agent_name, attempt, issues)
                timeout = 180 if role_key.startswith('coder') else 120
                try:
                    raw = run_agent(agent, prompt, temp_root, timeout=timeout)
                except Exception as e:
                    issues = [str(e)]
                    raw = f'[warmup failed] {e}'
                    if cached_fallback and refresh:
                        break
                    continue
                parsed = shared_extract_json(raw)
                if not parsed:
                    issues = ['kein parsebares JSON geliefert']
                    if cached_fallback and refresh:
                        break
                    continue
                payload = normalize_handshake_payload(parsed, agent_name, role_key)
                issues = validate_handshake_payload(payload, agent_name, role_key)
                if not issues:
                    break

        if payload and not issues:
            record = {
                'roleKey': role_key,
                'agentName': agent_name,
                'model': agent.model,
                'cmd': agent.cmd,
                'fingerprint': fingerprint,
                'capturedAt': ts(),
                'source': 'agent',
                'handshake': payload,
            }
            _write_warmup_record(project_root, role_key, agent_name, record)
            write_loop_artifacts(project_root, f'warmup_{role_key}', 0, raw, record)
            append_protocol(project_root, 'boss', f'warmup-{role_key}-ok', json.dumps(payload, ensure_ascii=False))
            resolved[role_key] = record
            continue

        cached = cached_fallback or load_warmup_profile(project_root, cfg, role_key)
        if cached:
            append_protocol(project_root, 'system', f'warmup-{role_key}-fallback-cache', f'Warm-up Refresh fehlgeschlagen; nutze Cache fuer {agent_name}')
            resolved[role_key] = cached
            continue
        raise RuntimeError(f'Warm-up fuer {role_key}/{agent_name} fehlgeschlagen: {", ".join(issues or ["unbekannter Fehler"])}')

    _write_warmup_summary(project_root, resolved)
    append_protocol(project_root, 'boss', 'warmup-finished', f"profiles={', '.join(sorted(resolved))}")
    return resolved
