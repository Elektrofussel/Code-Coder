from __future__ import annotations
import argparse
import logging
import os
import signal
import shutil
import json
import re
import subprocess
import time
import hashlib
import tempfile
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from .benchmark import main as benchmark_main
from .config import load_cfg, save_cfg, append_log, set_state, get_state, _default_workspace_dir
from .adapters import AgentSpec, DEFAULT_CLAUDE_MODEL, run_agent, build_cmd, claude_runs_as_root, detect_claude_runner_user
from .json_utils import extract_json as shared_extract_json
from .orchestration.cli import (
    COMMAND_OPTIONS,
    _add_control_center_parser,
    bash_completion_script,
    build_parser,
)

logger = logging.getLogger(__name__)
from .orchestration.context import (
    _allowed_change_roots,
    _api_coder_timeout,
    _coder_dispatch_guidance,
    _extract_dispatch_focus_paths,
    _extract_focus_paths,
    _install_root,
    _is_previewable_text_file,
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
from .provider_matrix import (
    agent_execution_mode,
    agents_for_role,
    ordered_agent_names,
    support_profile_for_roles,
)
from .parallel import (
    apply_parallel_changes,
    cleanup_parallel_runs,
    collect_workspace_changes,
    detect_parallel_conflicts,
    detect_verifier_conflicts,
    normalize_dispatch_tasks,
    normalize_parallel_config,
    parallel_dir,
    prioritize_verifier_tasks,
    resolve_dynamic_worker_pool,
    resolve_worker_pool,
    run_parallel_tasks,
    task_queue_path,
    verifier_queue_path,
    workers_state_path,
    write_parallel_json,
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
from .release import APP_VERSION
from .scaffold import create_project_tree
from .ui import print_header, print_agent_table, print_kv, tail_lines, HAS_RICH

from .defaults import (
    CLEANUP_GRACE_PERIOD_SECONDS,
    INLINE_AUTO_RECOVERY_LIMIT,
    PROTOCOL_ROTATE_BYTES as _DEFAULT_PROTOCOL_ROTATE_BYTES,
    RECOVERY_HISTORY_LIMIT,
    RESUME_CHECKPOINT_LIMIT,
    WATCHDOG_GRACE_SECONDS as _DEFAULT_WATCHDOG_GRACE,
    WATCHDOG_SLOW_MIN_SECONDS as _DEFAULT_WATCHDOG_SLOW_MIN,
    WATCHDOG_SLOW_RATIO as _DEFAULT_WATCHDOG_SLOW_RATIO,
    WATCHDOG_STARTING_SECONDS as _DEFAULT_WATCHDOG_STARTING,
)

BOSS_SESSION = 'coder-boss'
CODER_HOME = Path.home() / '.coder'
SECRETS_FILE = CODER_HOME / 'secrets.env'
WATCHDOG_FILE = 'agent_watchdog.json'
CURRENT_RUN_FILE = 'current_run.json'
SUPERVISOR_FILE = 'supervisor_state.json'
RESUME_POINTS_FILE = 'resume_points.json'
RECOVERY_HISTORY_FILE = 'recovery_history.json'
PAUSE_REQUEST_FILE = 'pause_request.json'
RUNS_DIR = 'runs'
PROTOCOL_BASE = 'Projekt-Plan'
PROTOCOL_ROTATE_BYTES = _DEFAULT_PROTOCOL_ROTATE_BYTES
WARMUP_DIRNAME = 'agent-handshakes'
WARMUP_MAX_ATTEMPTS = 3


# --- Imports from orchestrator sub-modules ---
from .orchestrator_defs import (  # noqa: E402
    _configured_project_root,
    _configured_workspace_root,
    _watchdog_config,
    agent_from_cfg,
    agent_from_name,
    append_protocol,
    boss_fallback_agent,
    boss_identity,
    check_and_resolve_error_log,
    clear_error_log,
    configured_agents,
    default_claude_allowed_tools,
    error_log_path,
    fallback_plan,
    BOSS_CHAT_SESSION,
    BOSS_CMDS_FILE,
    BOSS_CHAT_IN_FILE,
    BOSS_CHAT_OUT_FILE,
    BOSS_CHAT_HISTORY_FILE,
    has_tmux,
    log,
    mark_combination_verified,
    read_error_log,
    role_choices_for_agents,
    role_validation_error,
    runtime_support_profile,
    ts,
    write_error_log,
)
from .orchestrator_warmup import (  # noqa: E402
    _agent_spec_fingerprint,
    _normalize_string_list,
    _normalize_warmup_role,
    _read_warmup_record,
    _warmup_record_dirs,
    _write_warmup_record,
    _write_warmup_summary,
    build_warmup_prompt,
    ensure_warmup_profiles,
    expected_output_contract,
    global_warmup_dir,
    load_warmup_profile,
    load_warmup_profiles,
    normalize_handshake_payload,
    render_warmup_record,
    validate_handshake_payload,
    warmup_guidance_text,
    warmup_record_name,
    warmup_role_label,
    warmup_timeout_hint,
    workspace_warmup_dir,
)
from .orchestrator_state import (  # noqa: E402
    _archive_runtime_paths,
    _reset_runtime_files,
    _runtime_glob_paths,
    _runtime_root_paths,
    _write_current_run_copy,
    append_agent_log,
    clear_pause_request,
    current_run_dir,
    current_run_path,
    handoff_path,
    load_current_run,
    load_loop_state,
    load_pause_request_state,
    load_recovery_history,
    load_resume_points_state,
    load_supervisor_state,
    loop_state_path,
    pause_request_path,
    prepare_run_workspace,
    record_recovery_event,
    record_resume_checkpoint,
    recovery_history_path,
    request_pause_run,
    resume_points_path,
    save_current_run,
    save_loop_state,
    save_pause_request_state,
    save_recovery_history,
    save_resume_points_state,
    save_supervisor_state,
    supervisor_mark_actor,
    supervisor_mark_run,
    supervisor_state_path,
    write_handoff,
    write_loop_artifacts,
)
from .orchestrator_process import (  # noqa: E402
    _candidate_agent_pids,
    _collect_descendants,
    _is_agent_process,
    _mark_watchdog_terminal,
    _parse_ts,
    _pid_alive,
    _read_proc_cmdline,
    _read_proc_cwd,
    _read_proc_ppid,
    _terminate_pids,
    cleanup_orphan_agent_processes,
    load_watchdog,
    maybe_apply_pause_request,
    pause_run,
    reconcile_runtime_state,
    save_watchdog,
    stop_active_run,
    watchdog_begin,
    watchdog_end,
    watchdog_mark,
    watchdog_path,
    watchdog_recover,
    watchdog_snapshot,
)
from .orchestrator_recovery import (  # noqa: E402
    _canonical_actor_status,
    _history_before_loop,
    _latest_runtime_artifact_json,
    _recent_recovery_score,
    _resume_snapshot,
    _supervisor_run_status,
    apply_inline_auto_recovery,
    build_supervisor_state,
    load_loop_artifact,
    plan_inline_auto_recovery,
    recommend_runtime_recovery,
    resolve_runtime_recovery_action,
    supervisor_snapshot,
)
from .orchestrator_prompts import (  # noqa: E402
    pending_items_text,
    build_api_coder_prompt,
    build_boss_dispatch_prompt,
    build_boss_init_assignment,
    build_boss_review_prompt,
    build_boss_stage_failure_result,
    build_coder_execution_prompt,
    build_coder_failure_result,
    build_verifier_failure_result,
    build_verifier_prompt,
    build_boss_chat_prompt,
    ensure_boss_system_prompt,
)





ERROR_LOG_FILE = 'error.log'















def export_config_bundle(path_str: str, with_secrets: bool = False) -> Path:
    target = Path(path_str).expanduser().resolve()
    bundle = {
        'version': 3,
        'appVersion': APP_VERSION,
        'exportedAt': ts(),
        'config': load_cfg(),
        'state': get_state(),
    }
    if with_secrets and SECRETS_FILE.exists():
        bundle['secretsEnv'] = SECRETS_FILE.read_text(encoding='utf-8', errors='ignore')

    # Export CC data (providers, subscriptions, agents, config, secrets)
    try:
        from .control_center.registry import (
            CC_PROVIDERS, CC_SUBSCRIPTIONS, CC_AGENTS, CC_CONFIG as CC_CFG_FILE,
            is_control_center_initialized,
        )
        from .control_center.credentials import SECRETS_FILE as CC_SECRETS, MASTER_KEY_FILE

        if is_control_center_initialized():
            cc_data: dict = {}
            for label, path in [('providers', CC_PROVIDERS), ('subscriptions', CC_SUBSCRIPTIONS),
                                ('agents', CC_AGENTS), ('config', CC_CFG_FILE)]:
                if path.exists():
                    try:
                        cc_data[label] = json.loads(path.read_text(encoding='utf-8'))
                    except (IOError, OSError, ValueError) as e:
                        logger.warning(f"Config read error: {e}")
            if with_secrets:
                if CC_SECRETS.exists():
                    try:
                        cc_data['secrets'] = json.loads(CC_SECRETS.read_text(encoding='utf-8'))
                    except (IOError, OSError, ValueError) as e:
                        logger.warning(f"Secrets read error: {e}")
                if MASTER_KEY_FILE.exists():
                    cc_data['masterKey'] = MASTER_KEY_FILE.read_text(encoding='utf-8').strip()
            bundle['controlCenter'] = cc_data
    except ImportError:
        pass

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(bundle, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(target, 0o600)
    return target


def import_config_bundle(path_str: str, with_secrets: bool = False) -> tuple[Path, bool]:
    source = Path(path_str).expanduser().resolve()
    bundle = json.loads(source.read_text(encoding='utf-8'))
    cfg = bundle.get('config')
    if not isinstance(cfg, dict):
        raise SystemExit('Ungültiger Config-Export: config fehlt oder ist kein Objekt')
    save_cfg(cfg)
    state = bundle.get('state')
    if isinstance(state, dict):
        set_state(state)
    imported_secrets = False
    if with_secrets and isinstance(bundle.get('secretsEnv'), str):
        SECRETS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SECRETS_FILE.write_text(bundle['secretsEnv'], encoding='utf-8')
        os.chmod(SECRETS_FILE, 0o600)
        imported_secrets = True

    # Import CC data if present
    cc_data = bundle.get('controlCenter')
    if isinstance(cc_data, dict):
        try:
            from .control_center.registry import (
                CC_BASE, CC_PROVIDERS, CC_SUBSCRIPTIONS, CC_AGENTS,
                CC_CONFIG as CC_CFG_FILE, ensure_cc_dir,
            )
            from .control_center.credentials import SECRETS_FILE as CC_SECRETS, MASTER_KEY_FILE
            import stat

            ensure_cc_dir()
            for label, path in [('providers', CC_PROVIDERS), ('subscriptions', CC_SUBSCRIPTIONS),
                                ('agents', CC_AGENTS), ('config', CC_CFG_FILE)]:
                if label in cc_data and isinstance(cc_data[label], (dict, list)):
                    path.write_text(json.dumps(cc_data[label], indent=2, ensure_ascii=False), encoding='utf-8')

            if with_secrets:
                if 'secrets' in cc_data and isinstance(cc_data['secrets'], dict):
                    CC_SECRETS.parent.mkdir(parents=True, exist_ok=True)
                    CC_SECRETS.write_text(json.dumps(cc_data['secrets'], indent=2, ensure_ascii=False), encoding='utf-8')
                    os.chmod(CC_SECRETS, stat.S_IRUSR | stat.S_IWUSR)
                    imported_secrets = True
                if 'masterKey' in cc_data and isinstance(cc_data['masterKey'], str):
                    MASTER_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
                    MASTER_KEY_FILE.write_text(cc_data['masterKey'], encoding='utf-8')
                    os.chmod(MASTER_KEY_FILE, stat.S_IRUSR | stat.S_IWUSR)
        except ImportError:
            pass

    return source, imported_secrets




def collect_pending_items(dispatch: dict, verifier_json: dict | None, review_json: dict | None) -> list[str]:
    if str((review_json or {}).get('status', '')).lower() == 'done':
        return []
    items: list[str] = []
    if verifier_json:
        for value in verifier_json.get('must_fix', []) or []:
            if isinstance(value, str) and value.strip():
                items.append(value.strip())
        if str(verifier_json.get('status', '')).lower() != 'accepted':
            for value in verifier_json.get('findings', []) or []:
                if isinstance(value, str) and value.strip():
                    items.append(value.strip())
    if review_json:
        for value in review_json.get('changes_required', []) or []:
            if isinstance(value, str) and value.strip():
                items.append(value.strip())
    deduped: list[str] = []
    for item in items:
        if item not in deduped:
            deduped.append(item)
    return deduped


def normalize_review_result(review_json: dict | None, verifier_json: dict | None, coder_json: dict | None) -> dict | None:
    if not review_json:
        return review_json
    verifier_status = str((verifier_json or {}).get('status', '')).lower()
    coder_status = str((coder_json or {}).get('status', '')).lower()
    review_status = str(review_json.get('status', '')).lower()

    if verifier_status == 'blocked' and review_status != 'blocked':
        review_json = dict(review_json)
        review_json['status'] = 'blocked'
        review_json['decision'] = 'Verifier meldet Blocker; Boss-Abschluss wurde überschrieben.'
        return review_json
    if verifier_status == 'needs_fix' and review_status == 'done':
        review_json = dict(review_json)
        review_json['status'] = 'continue'
        review_json['decision'] = 'Verifier fordert Fixes; done wurde auf continue überschrieben.'
        return review_json
    if coder_status == 'blocked' and review_status == 'done':
        review_json = dict(review_json)
        review_json['status'] = 'continue'
        review_json['decision'] = 'Coder meldet Blocker/Partial; done wurde auf continue überschrieben.'
        return review_json
    return review_json


def _failure_kind(detail: str, parsed: dict | None = None) -> str:
    """Delegate to schemas.classify_error() for error classification."""
    return classify_error(detail, parsed).value


def boss_recovery_policy(stage: str, detail: str, attempt: int, max_attempts: int, parsed: dict | None = None) -> dict:
    # Use ErrorClass from schemas for classification
    error_class = classify_error(detail, parsed)
    kind = error_class.value
    if attempt < max_attempts:
        action = 'retry'
        summary = f'Boss-{stage} wird erneut versucht ({attempt}/{max_attempts})'
    elif stage == 'init':
        action = 'fallback_plan'
        summary = 'Boss-Init bleibt fehlerhaft; Fallback-Plan wird verwendet'
    else:
        action = 'block'
        summary = f'Boss-{stage} bleibt fehlerhaft; Lauf wird blockiert'
    return {
        'actor': 'boss',
        'stage': stage,
        'kind': kind,
        'action': action,
        'summary': summary,
        'detail': str(detail or ''),
        'retries': int(attempt),
    }


def coder_recovery_policy(
    agent_name: str,
    detail: str,
    attempt: int,
    total_attempts: int,
    parsed: dict | None = None,
) -> dict:
    # Use ErrorClass from schemas for classification
    error_class = classify_error(detail, parsed)
    status = str((parsed or {}).get('status', '')).lower()
    if status in ('implemented', 'accepted', 'done', 'ok'):
        action = 'accept'
        summary = f'{agent_name} hat einen verwertbaren Coder-Output geliefert'
    elif status in ('partial', 'partial_success', 'degraded'):
        action = 'accept_partial'
        summary = f'{agent_name} liefert nur Teilfortschritt; Ergebnis wird als partial akzeptiert'
    elif attempt < total_attempts:
        action = 'fallback'
        summary = f'{agent_name} bleibt fehlerhaft; naechster Coder-Versuch startet'
    else:
        action = 'block'
        summary = f'{agent_name} bleibt fehlerhaft; kein weiterer Coder verfuegbar'
    return {
        'actor': agent_name,
        'stage': 'coder',
        'kind': error_class.value,
        'action': action,
        'summary': summary,
        'detail': str(detail or status or ''),
        'retries': int(attempt),
    }


def verifier_recovery_policy(detail: str, attempt: int, max_attempts: int, parsed: dict | None = None) -> dict:
    # Use ErrorClass from schemas for classification
    error_class = classify_error(detail, parsed)
    if parsed:
        return {
            'actor': 'verifier',
            'stage': 'verifier',
            'kind': 'ok',
            'action': 'accept',
            'summary': 'Verifier-Review ist verwertbar',
            'detail': '',
            'retries': int(attempt),
        }
    if attempt < max_attempts:
        action = 'retry_compact'
        summary = f'Verifier wird mit kompakterem Kontext erneut gestartet ({attempt}/{max_attempts})'
    else:
        action = 'block'
        summary = 'Verifier konnte keinen verlässlichen Review liefern'
    return {
        'actor': 'verifier',
        'stage': 'verifier',
        'kind': error_class.value,
        'action': action,
        'summary': summary,
        'detail': str(detail or ''),
        'retries': int(attempt),
    }


def coder_fallback_name(cfg: dict) -> str | None:
    fallback = cfg.get('fallbacks', {}).get('coder')
    if not fallback or fallback == cfg.get('roles', {}).get('coder'):
        return None
    if fallback not in cfg.get('agents', {}):
        return None
    return fallback


def verifier_fallback_name(cfg: dict) -> str | None:
    fallback = cfg.get('fallbacks', {}).get('verifier')
    if not fallback or fallback == cfg.get('roles', {}).get('verifier'):
        return None
    if fallback not in cfg.get('agents', {}):
        return None
    return fallback


def extract_json(text: str) -> dict | None:
    return shared_extract_json(text)


def _normalize_text_value(value: object, fallback: str = '') -> str:
    if value is None:
        return fallback
    return str(value).replace('\x00', '').strip()


def _normalize_text_list(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    normalized: list[str] = []
    for value in values:
        text = _normalize_text_value(value)
        if text:
            normalized.append(text)
    return normalized


def normalize_stage_payload(stage: str, payload: dict | None, loop: int = 0) -> dict | None:
    """Normalize payload - now delegates to schemas module."""
    if not isinstance(payload, dict):
        return None
    return _normalize_payload(stage, payload, loop)


def validate_stage_payload(stage: str, payload: dict | None) -> list[str]:
    """Validate payload - now delegates to schemas module."""
    if not isinstance(payload, dict):
        return ['payload missing']
    return _validate_fields(stage, payload)






def apply_structured_changes_to_workspace(workspace: Path, project_root: Path, coder_json: dict | None) -> list[str]:
    """Apply structured coder changes to a specific workspace (used for parallel worker workspaces)."""
    if not isinstance(coder_json, dict):
        return []

    applied: list[str] = []

    # Helper to convert absolute paths to workspace-relative paths
    def to_workspace_path(raw_path: str) -> str:
        raw = str(raw_path).strip()
        if not raw:
            return ''
        # If it's an absolute path, try to make it relative to project_root
        if Path(raw).is_absolute():
            try:
                p = Path(raw)
                # Try to make it relative to workspace
                if p.is_relative_to(workspace):
                    return str(p.relative_to(workspace))
                # Try to make it relative to project_root
                if p.is_relative_to(project_root):
                    return str(p.relative_to(project_root))
            except ValueError:
                pass
        return raw

    # Handle mkdirs
    for raw_dir in coder_json.get('mkdirs') or []:
        try:
            rel_path = to_workspace_path(raw_dir)
            if rel_path:
                path = workspace / rel_path
                path.mkdir(parents=True, exist_ok=True)
                applied.append(f'created {rel_path}/')
        except (IOError, OSError) as e:
            logger.warning(f"Directory creation error: {e}")

    # Handle file_writes
    for item in coder_json.get('file_writes') or []:
        if not isinstance(item, dict):
            continue
        try:
            raw_path = str(item.get('path') or '')
            if not raw_path:
                continue
            rel_path = to_workspace_path(raw_path)
            if not rel_path:
                continue
            path = workspace / rel_path
            content = str(item.get('content') or '')
            existed = path.exists()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
            applied.append(f'{"modified" if existed else "created"} {rel_path}')
        except (IOError, OSError) as e:
            logger.warning(f"File write error: {e}")

    # Handle file_deletes
    for raw_file in coder_json.get('file_deletes') or []:
        try:
            rel_path = to_workspace_path(raw_file)
            if not rel_path:
                continue
            path = workspace / rel_path
            if path.exists() and path.is_file():
                path.unlink()
                applied.append(f'deleted {rel_path}')
            else:
                applied.append(f'skipped_missing {rel_path}')
        except (IOError, OSError) as e:
            logger.warning(f"File delete error: {e}")

    return applied


def apply_structured_coder_changes(project_root: Path, coder_json: dict | None, is_workspace: bool = False, real_project_root: Path | None = None) -> list[str]:
    """Apply structured coder changes to project_root or worker workspace.

    Args:
        project_root: Target directory for changes (project root or worker workspace)
        coder_json: Coder result JSON with file_writes, mkdirs, etc.
        is_workspace: If True, write to workspace instead of project_root
        real_project_root: The actual project root (needed when is_workspace=True to resolve absolute paths)
    """
    if not isinstance(coder_json, dict):
        return []

    applied: list[str] = []
    skipped: list[str] = []
    structured_requested = any(
        coder_json.get(key) for key in ('mkdirs', 'file_writes', 'file_patches', 'file_appends', 'file_deletes')
    )

    # Determine the actual target and source paths
    target_root = project_root  # Where files will be written
    source_root = real_project_root if is_workspace else project_root  # What paths are relative to

    # Helper to convert absolute paths to workspace-relative when is_workspace=True
    def _resolve_for_workspace(raw_path: str) -> tuple[Path | None, str]:
        if not is_workspace:
            return _resolve_allowed_change_path(project_root, raw_path)
        # For workspace, handle absolute paths from API-based coders
        path_str = str(raw_path).strip()
        if not path_str:
            return None, ''
        p = Path(path_str)
        if p.is_absolute():
            try:
                # Try to make it relative to real_project_root
                if source_root and p.is_relative_to(source_root):
                    rel = str(p.relative_to(source_root))
                    # Write to workspace (target_root), not project_root!
                    return target_root / rel, rel
            except ValueError:
                pass
        # Fall back to normal resolution
        return _resolve_allowed_change_path(project_root, raw_path)

    for raw_dir in coder_json.get('mkdirs') or []:
        path, rel = _resolve_for_workspace(str(raw_dir))
        if not path:
            if rel:
                skipped.append(rel)
            continue
        path.mkdir(parents=True, exist_ok=True)
        applied.append(f'created {rel}/')

    for item in coder_json.get('file_writes') or []:
        if not isinstance(item, dict):
            continue
        path, rel = _resolve_for_workspace(str(item.get('path') or ''))
        if not path:
            if item.get('path'):
                skipped.append(str(item.get('path')))
            continue
        content = str(item.get('content') or '')
        existed = path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        applied.append(f'{"modified" if existed else "created"} {rel}')

    for item in coder_json.get('file_patches') or []:
        if not isinstance(item, dict):
            continue
        path, rel = _resolve_for_workspace(str(item.get('path') or ''))
        if not path:
            if item.get('path'):
                skipped.append(str(item.get('path')))
            continue
        if not path.exists() or not path.is_file():
            skipped.append(f'{rel or item.get("path")} (missing patch target)')
            continue
        search = str(item.get('search') or '')
        replace = str(item.get('replace') or '')
        if not search:
            skipped.append(f'{rel} (empty patch search)')
            continue
        content = path.read_text(encoding='utf-8', errors='ignore')
        hits = content.count(search)
        if hits != 1:
            skipped.append(f'{rel} (patch search hits={hits})')
            continue
        updated = content.replace(search, replace, 1)
        if updated == content:
            continue
        path.write_text(updated, encoding='utf-8')
        applied.append(f'modified {rel}')

    for item in coder_json.get('file_appends') or []:
        if not isinstance(item, dict):
            continue
        path, rel = _resolve_for_workspace(str(item.get('path') or ''))
        if not path:
            if item.get('path'):
                skipped.append(str(item.get('path')))
            continue
        content = str(item.get('content') or '')
        if not content:
            skipped.append(f'{rel} (empty append content)')
            continue
        existed = path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as f:
            f.write(content)
        applied.append(f'{"appended" if existed else "created"} {rel}')

    for raw_file in coder_json.get('file_deletes') or []:
        path, rel = _resolve_for_workspace(str(raw_file))
        if not path:
            if rel:
                skipped.append(rel)
            continue
        if path.exists() and path.is_file():
            path.unlink()
            applied.append(f'deleted {rel}')

    if applied:
        existing = [str(item) for item in (coder_json.get('changes') or []) if str(item).strip()]
        merged: list[str] = []
        for item in existing + applied:
            if item not in merged:
                merged.append(item)
        coder_json['changes'] = merged

    if skipped:
        note = f"Übersprungene strukturierte Pfade: {', '.join(skipped[:6])}"
        existing_note = str(coder_json.get('notes') or '').strip()
        coder_json['notes'] = f"{existing_note}\n{note}".strip() if existing_note else note

    status = str(coder_json.get('status') or '').lower()
    if structured_requested and skipped and not applied and status in ('implemented', 'partial_success'):
        coder_json['status'] = 'blocked'
        summary = str(coder_json.get('summary') or '').strip()
        failure_note = 'Keine strukturierten Änderungen konnten im Workspace angewendet werden.'
        coder_json['summary'] = f'{summary} {failure_note}'.strip() if summary else failure_note
    elif structured_requested and skipped and applied and status == 'implemented':
        coder_json['status'] = 'partial_success'

    return applied


def parallel_runtime_settings(cfg: dict, enabled: bool = False, max_parallel: int = 0, workers: str = '', worker_timeout: int = 0) -> dict:
    runtime_cfg = dict(cfg)
    runtime_cfg['parallel'] = dict(cfg.get('parallel') or {})
    if enabled:
        runtime_cfg['parallel']['enabled'] = True
    if max_parallel:
        runtime_cfg['parallel']['maxWorkers'] = int(max_parallel)
        runtime_cfg['parallel']['maxWorkersLimit'] = max(int(max_parallel), int(runtime_cfg['parallel'].get('maxWorkersLimit') or 6))
    if workers:
        runtime_cfg['parallel']['workers'] = [{'agent': item, 'count': 1} for item in workers.split(',') if item.strip()]
    if worker_timeout > 0:
        runtime_cfg['parallel']['workerTimeoutSecs'] = int(worker_timeout)
    return resolve_worker_pool(runtime_cfg, override_workers=workers, override_max=max_parallel)


def parallel_runtime_snapshot(project_root: Path, cfg: dict) -> dict:
    settings = resolve_worker_pool(cfg)
    task_queue = {}
    verifier_queue = {}
    workers_state = {}
    for path, target in (
        (task_queue_path(project_root), 'task_queue'),
        (verifier_queue_path(project_root), 'verifier_queue'),
        (workers_state_path(project_root), 'workers_state'),
    ):
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (IOError, OSError, ValueError) as e:
                logger.warning(f"State file read error: {e}")
                data = {}
        else:
            data = {}
        if target == 'task_queue':
            task_queue = data if isinstance(data, dict) else {}
        elif target == 'verifier_queue':
            verifier_queue = data if isinstance(data, dict) else {}
        else:
            workers_state = data if isinstance(data, dict) else {}
    worker_tasks = list((workers_state or {}).get('tasks') or [])
    workers = list((workers_state or {}).get('workers') or settings.get('workers') or [])
    if not workers and worker_tasks:
        workers = [
            {
                'id': str(item.get('workerId') or ''),
                'agent': str(item.get('agent') or ''),
                'status': str(item.get('status') or 'idle'),
                'taskId': str(item.get('taskId') or ''),
            }
            for item in worker_tasks
        ]
    return {
        'enabled': bool(settings.get('enabled')),
        'bossDynamicScaling': bool(settings.get('bossDynamicScaling')),
        'maxWorkers': int(settings.get('maxWorkers') or 1),
        'maxWorkersLimit': int(settings.get('maxWorkersLimit') or 1),
        'allowFallbackAsWorker': bool(settings.get('allowFallbackAsWorker')),
        'fallbackWorkerPolicy': str(settings.get('fallbackWorkerPolicy') or 'explicit'),
        'workers': workers,
        'workerTasks': worker_tasks,
        'taskQueue': list((task_queue or {}).get('tasks') or []),
        'verifierQueue': list((verifier_queue or {}).get('tasks') or []),
    }


def _verifier_backlog_count(project_root: Path) -> int:
    """Return the number of pending/needs_fix verifier tasks from the last loop."""
    vq_path = verifier_queue_path(project_root)
    if not vq_path.exists():
        return 0
    try:
        data = json.loads(vq_path.read_text(encoding='utf-8'))
        tasks = list(data.get('tasks') or [])
        return sum(1 for t in tasks if str(t.get('status') or '') not in ('accepted', 'cancelled'))
    except (IOError, OSError, ValueError, TypeError) as e:
        logger.warning(f"Task counter error: {e}")
        return 0


def _throttled_parallel_settings(parallel_settings: dict, backlog: int) -> dict:
    """Return a copy of parallel_settings with maxWorkers reduced when backlog is high."""
    threshold = int(parallel_settings.get('verifierBacklogThreshold') or 2)
    if backlog <= 0 or backlog < threshold:
        return parallel_settings
    # Reduce by half (min 1) when backlog reaches threshold; fully serial above 2×threshold
    current_max = int(parallel_settings.get('maxWorkers') or 1)
    if backlog >= threshold * 2:
        effective_max = 1
    else:
        effective_max = max(1, current_max // 2)
    throttled = dict(parallel_settings)
    throttled['maxWorkers'] = effective_max
    throttled['workers'] = list(parallel_settings.get('workers') or [])[:effective_max]
    return throttled


def _parallel_task_dispatch(dispatch_json: dict, task: dict) -> dict:
    merged = dict(dispatch_json or {})
    merged.update(
        {
            'goal': str(task.get('goal') or dispatch_json.get('goal') or task.get('title') or ''),
            'summary': str(task.get('summary') or task.get('title') or dispatch_json.get('summary') or ''),
            'coder_prompt': str(task.get('coder_prompt') or ''),
            'done_when': list(task.get('done_when') or dispatch_json.get('done_when') or []),
            'verifier_focus': list(task.get('verifier_focus') or dispatch_json.get('verifier_focus') or []),
            'focus_paths': list(task.get('focus_paths') or []),
        }
    )
    return merged


def _parallel_state_payload(loop: int, tasks: list[dict], workers: list[dict], stage: str = 'queued') -> dict:
    return {
        'loop': int(loop),
        'stage': stage,
        'tasks': tasks,
        'workers': workers,
        'updatedAt': ts(),
    }


def _run_parallel_worker_task(
    cfg: dict,
    plan: str,
    loop: int,
    task: dict,
    worker: dict,
    workspace: Path,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None,
    dispatch_json: dict | None = None,
    project_root: Path | None = None,
) -> dict:
    worker_cfg = json.loads(json.dumps(cfg))
    worker_cfg['roles']['coder'] = str(worker.get('agent') or cfg.get('roles', {}).get('coder') or '')
    worker_cfg['fallbacks'] = {}
    # BUG #2 fixed: pass full dispatch_json as base so workers receive the boss-level
    # context (global goal, constraints, notes) in addition to task-specific fields.
    task_dispatch = _parallel_task_dispatch(dispatch_json or {}, task)
    coder_prompt = build_coder_execution_prompt(
        plan,
        loop,
        worker_cfg['roles'],
        workspace,
        task_dispatch,
        open_items,
        warmup_profiles=warmup_profiles,
    )
    coder_raw, coder_json, coder_used = run_coder_with_fallback(
        worker_cfg,
        workspace,
        loop,
        coder_prompt,
        dispatch=task_dispatch,
        open_items=open_items,
        warmup_profiles=warmup_profiles,
    )
    if not isinstance(coder_json, dict):
        coder_json = build_coder_failure_result(loop, coder_raw)
    apply_structured_coder_changes(workspace, coder_json, is_workspace=True, real_project_root=project_root)
    return {
        'taskId': str(task.get('id') or ''),
        'workerId': str(worker.get('id') or ''),
        'agent': str(coder_used or worker.get('agent') or ''),
        'workspace': str(workspace),
        'raw': coder_raw,
        'json': coder_json,
        'dispatch': task_dispatch,
    }


def run_parallel_coder_loop(
    cfg: dict,
    plan: str,
    loop: int,
    project_root: Path,
    run_meta: dict,
    dispatch_json: dict,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None,
    parallel_settings: dict,
    dry_run: bool = False,
) -> tuple[str, dict, list[dict]]:
    workers = list(parallel_settings.get('workers') or [])
    tasks = normalize_dispatch_tasks(dispatch_json, len(workers))
    task_rows = []
    for idx, task in enumerate(tasks):
        assigned = workers[idx % len(workers)] if workers else {'id': 'coder-1', 'agent': cfg['roles']['coder']}
        task_rows.append(
            {
                'id': str(task.get('id') or f'task-{idx + 1}'),
                'title': str(task.get('title') or ''),
                'workerId': str(assigned.get('id') or ''),
                'agent': str(assigned.get('agent') or ''),
                'status': 'queued',
            }
        )
    write_parallel_json(task_queue_path(project_root), _parallel_state_payload(loop, task_rows, workers, stage='queued'))
    write_parallel_json(workers_state_path(project_root), {'loop': int(loop), 'workers': workers, 'updatedAt': ts()})

    # Worker-Status-Tracking: track per task-slot, not per worker-id.
    # Same worker-id may be assigned to multiple tasks (round-robin), so we keep
    # a dict keyed by task-id so status is never overwritten for a running task.
    task_worker_status: dict[str, dict] = {}
    import threading as _threading
    _status_lock = _threading.Lock()

    def _on_worker_start(task: dict, worker: dict) -> None:
        task_id = str(task.get('id') or '')
        entry = {
            'taskId': task_id,
            'workerId': str(worker.get('id') or ''),
            'agent': str(worker.get('agent') or ''),
            'status': 'running',
        }
        with _status_lock:
            task_worker_status[task_id] = entry
            workers_view = [
                {
                    'id': e.get('workerId'),
                    'agent': e.get('agent'),
                    'status': e.get('status'),
                    'taskId': e.get('taskId'),
                }
                for e in task_worker_status.values()
            ]
            write_parallel_json(
                workers_state_path(project_root),
                {'loop': int(loop), 'tasks': list(task_worker_status.values()), 'workers': workers_view, 'updatedAt': ts()},
            )

    def _runner(task: dict, worker: dict, workspace: Path) -> dict:
        return _run_parallel_worker_task(cfg, plan, loop, task, worker, workspace, open_items, warmup_profiles, dispatch_json=dispatch_json, project_root=project_root)

    worker_timeout = int(parallel_settings.get('workerTimeoutSecs') or 600)
    results = run_parallel_tasks(
        tasks=tasks,
        workers=workers,
        run_id=str(run_meta.get('runId') or ''),
        loop=loop,
        project_root=project_root,
        run_worker=_runner,
        on_worker_start=_on_worker_start,
        worker_timeout=worker_timeout,
    )
    # Prune old run directories after each parallel loop.
    cleanup_parallel_runs(project_root, keep=int(parallel_settings.get('keepRuns') or 5))

    # Pass 1: materialise structured writes (file_writes/mkdirs/deletions from coder JSON) into
    # every worker workspace that isn't already blocked, then re-collect the true file footprint.
    # Conflict detection MUST happen after this pass so that files introduced only via file_writes
    # are visible to detect_parallel_conflicts — otherwise two tasks writing the same path through
    # file_writes would both pass the check and the last writer would silently win.
    for result in results:
        coder_json_pre = dict(result.get('json') or {})
        if str(coder_json_pre.get('status') or '').lower() == 'blocked':
            continue
        workspace_pre = Path(result.get('workspace') or project_root)
        apply_structured_changes_to_workspace(workspace_pre, project_root, coder_json_pre)
        if not dry_run:
            changes_pre = collect_workspace_changes(project_root, workspace_pre)
            result['changedFiles'] = changes_pre['changed']
            result['deletedFiles'] = changes_pre['deleted']

    # Pass 2: detect conflicts on the post-structured-write file footprint, then apply.
    conflicts = detect_parallel_conflicts(results)
    conflict_map = {str(item.get('taskId') or ''): list(item.get('paths') or []) for item in conflicts}
    aggregated_changes: list[str] = []
    aggregated_tests: list[str] = []
    merged_tasks: list[dict] = []
    summaries: list[str] = []
    task_details: list[dict] = []
    for result in results:
        task_id = str(result.get('taskId') or '')
        coder_json = dict(result.get('json') or {})
        if task_id in conflict_map:
            coder_json['status'] = 'blocked'
            detail = f"Konflikt mit parallelen Aenderungen an: {', '.join(conflict_map[task_id][:4])}"
            coder_json['summary'] = detail
            coder_json['notes'] = detail
        elif str(coder_json.get('status') or '').lower() != 'blocked':
            # Structured changes already applied to workspace in Pass 1; just apply to project root.
            # Dry-Run: skip actual file changes, just report what would be merged.
            if dry_run:
                changed = list(result.get('changedFiles') or [])
                deleted = list(result.get('deletedFiles') or [])
                applied = [f'[DRY-RUN] would create {rel}' for rel in changed] + [f'[DRY-RUN] would delete {rel}' for rel in deleted]
                result['appliedChanges'] = applied
                aggregated_changes.extend([f'[DRY-RUN] {rel}' for rel in changed])
            else:
                applied = apply_parallel_changes(
                    project_root,
                    Path(result.get('workspace') or project_root),
                    list(result.get('changedFiles') or []),
                    list(result.get('deletedFiles') or []),
                )
                result['appliedChanges'] = applied
                # skipped_missing entries are audit-trail only; exclude from the boss/verifier change list.
                aggregated_changes.extend([e for e in applied if not e.startswith('skipped_missing')])
            aggregated_tests.extend([str(item) for item in (coder_json.get('tests') or []) if str(item).strip()])
            merged_tasks.append(result)
        detail = {
            'taskId': task_id,
            'workerId': str(result.get('workerId') or ''),
            'agent': str(result.get('agent') or ''),
            'status': str(coder_json.get('status') or 'blocked'),
            'title': str((result.get('dispatch') or {}).get('summary') or ''),
            'changedFiles': list(result.get('changedFiles') or []),
            'deletedFiles': list(result.get('deletedFiles') or []),
            'summary': str(coder_json.get('summary') or ''),
        }
        task_details.append(detail)
        summaries.append(f"{task_id}:{detail['status']}")
        parallel_artifact = parallel_dir(project_root) / f'coder_task_{loop}_{task_id}.json'
        write_parallel_json(parallel_artifact, {'dispatch': result.get('dispatch') or {}, 'result': coder_json, 'meta': detail})

    with _status_lock:
        final_worker_tasks = [
            {
                'taskId': str(item.get('taskId') or ''),
                'workerId': str(item.get('workerId') or ''),
                'agent': str(item.get('agent') or ''),
                'status': str(item.get('status') or 'idle'),
                'title': str(item.get('title') or ''),
                'summary': str(item.get('summary') or ''),
                'changedFiles': list(item.get('changedFiles') or []),
                'deletedFiles': list(item.get('deletedFiles') or []),
            }
            for item in task_details
        ]
        final_workers_view = [
            {
                'id': item.get('workerId'),
                'agent': item.get('agent'),
                'status': item.get('status'),
                'taskId': item.get('taskId'),
            }
            for item in final_worker_tasks
        ]
        write_parallel_json(
            workers_state_path(project_root),
            {
                'loop': int(loop),
                'tasks': final_worker_tasks,
                'workers': final_workers_view,
                'updatedAt': ts(),
            },
        )
        write_parallel_json(
            task_queue_path(project_root),
            _parallel_state_payload(loop, task_details, workers, stage='coder-finished'),
        )
    overall_status = 'implemented'
    if not merged_tasks:
        overall_status = 'blocked'
    elif any(str(item.get('status') or '').lower() == 'blocked' for item in task_details):
        overall_status = 'partial'
    coder_json = {
        'loop': int(loop),
        'status': overall_status,
        'changes': list(dict.fromkeys([item for item in aggregated_changes if item])),
        'tests': list(dict.fromkeys([item for item in aggregated_tests if item])),
        'summary': f"Parallel-Loop mit {len(task_details)} Tasks und {len(merged_tasks)} gemergten Ergebnissen abgeschlossen." + (" [DRY-RUN - keine Aenderungen uebernommen]" if dry_run else ""),
        'notes': '; '.join(summaries),
        'parallelTasks': task_details,
        'dryRun': dry_run,
    }
    coder_raw = json.dumps(coder_json, ensure_ascii=False, indent=2)
    return coder_raw, coder_json, merged_tasks


def run_parallel_verifier_queue(
    verifier: AgentSpec,
    plan: str,
    loop: int,
    roles: dict,
    project_root: Path,
    merged_tasks: list[dict],
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None,
    backlog_threshold: int = 2,
    priority_enabled: bool = False,
    previous_results: list[dict] | None = None,
    verifier_fallback: AgentSpec | None = None,
) -> tuple[str, dict]:
    # Detect and log verifier conflicts
    verifier_conflicts = detect_verifier_conflicts(merged_tasks)
    conflict_findings = []
    if verifier_conflicts:
        for conflict in verifier_conflicts:
            files = ', '.join(conflict.get('overlappingFiles', [])[:3])
            conflict_findings.append(f"Konflikt: {conflict.get('taskId1')} und {conflict.get('taskId2')} - ueberschneidende Dateien: {files}")

    # Prioritize tasks if enabled
    if priority_enabled:
        merged_tasks = prioritize_verifier_tasks(merged_tasks, previous_results, enabled=True)
        # Log prioritization
        priority_log = [f"Task {t.get('taskId')}: {t.get('_priority', 'medium')}" for t in merged_tasks]
        conflict_findings.append(f"Priorisierung aktiviert: {', '.join(priority_log)}")

    queue_rows = []
    must_fix: list[str] = []
    findings: list[str] = []
    accepted = 0
    blocked = 0
    for item in merged_tasks:
        dispatch = dict(item.get('dispatch') or {})
        coder_json = dict(item.get('json') or {})
        task_id = str(item.get('taskId') or '')
        priority = str(item.get('_priority', 'medium'))
        verifier_raw, verifier_json = run_verifier_with_retry(
            verifier,
            plan,
            loop,
            roles,
            project_root,
            dispatch,
            str(item.get('raw') or ''),
            coder_json,
            open_items,
            warmup_profiles=warmup_profiles,
            verifier_fallback=verifier_fallback,
        )
        status = str((verifier_json or {}).get('status') or 'blocked').lower()
        queue_rows.append(
            {
                'taskId': task_id,
                'workerId': str(item.get('workerId') or ''),
                'agent': str(item.get('agent') or ''),
                'status': status,
                'summary': str((verifier_json or {}).get('summary') or ''),
                'priority': priority,
            }
        )
        write_parallel_json(parallel_dir(project_root) / f'verifier_task_{loop}_{task_id}.json', {'result': verifier_json or {}, 'raw': verifier_raw, 'priority': priority})
        if status == 'accepted':
            accepted += 1
        elif status == 'blocked':
            blocked += 1
        must_fix.extend([str(x) for x in ((verifier_json or {}).get('must_fix') or []) if str(x).strip()])
        findings.extend([str(x) for x in ((verifier_json or {}).get('findings') or []) if str(x).strip()])

    # Add conflict and priority findings
    findings.extend(conflict_findings)

    if len(queue_rows) > backlog_threshold:
        findings.append(f'Verifier-Backlog hoch: {len(queue_rows)} Task-Reviews in diesem Loop.')
    write_parallel_json(verifier_queue_path(project_root), {'loop': int(loop), 'tasks': queue_rows, 'updatedAt': ts()})
    status = 'accepted'
    if blocked:
        status = 'blocked'
    elif must_fix:
        status = 'needs_fix'
    verifier_json = {
        'loop': int(loop),
        'status': status,
        'must_fix': list(dict.fromkeys(must_fix)),
        'findings': list(dict.fromkeys(findings)),
        'risk_level': 'high' if blocked else ('medium' if must_fix else 'low'),
        'summary': f'Parallel-Verifier: {accepted}/{len(queue_rows)} akzeptiert, {blocked} blockiert.' + (' [priorisiert]' if priority_enabled else ''),
        'parallelQueue': queue_rows,
        'priorityEnabled': priority_enabled,
    }
    return json.dumps(verifier_json, ensure_ascii=False, indent=2), verifier_json






def boss_stage_timeouts(role_name: str, stage: str) -> list[int]:
    role = str(role_name or '').strip().lower()
    if role == 'codex':
        base = {
            'init': 600,
            'dispatch': 240,
            'review': 240,
        }.get(stage, 240)
        return [base, max(90, int(base * 0.5))]
    if role == 'claude':
        base = {
            'init': 420,
            'dispatch': 150,
            'review': 150,
        }.get(stage, 240)
        return [base, max(75, int(base * 0.5))]
    if role == 'zai':
        # z.ai is an API-based agent (OpenAI-compatible), similar to codex but slightly longer
        base = {
            'init': 600,
            'dispatch': 300,
            'review': 300,
        }.get(stage, 300)
        return [base, max(90, int(base * 0.5))]
    base = {
        'init': 1200,
        'dispatch': 1800,
        'review': 1800,
    }.get(stage, 1800)
    return [base, max(90, int(base * 0.5))]


def boss_stage_timeout(role_name: str, stage: str) -> int:
    return boss_stage_timeouts(role_name, stage)[0]


def boss_runtime_agent(agent: AgentSpec, stage: str) -> AgentSpec:
    if agent.name != 'claude' or stage not in ('dispatch', 'review'):
        return agent
    return replace(
        agent,
        allowed_tools='',
        tools='',
        permission_mode='',
        include_partial_messages=False,
    )


def run_coder_with_fallback(
    cfg: dict,
    project_root: Path,
    loop: int,
    prompt: str,
    dispatch: dict | None = None,
    open_items: list[str] | None = None,
    warmup_profiles: dict[str, dict] | None = None,
    allow_fallback: bool = True,
) -> tuple[str, dict | None, str]:
    primary_name = cfg['roles']['coder']
    fallback_name = coder_fallback_name(cfg)
    primary_default = 180 if primary_name == 'zai' else (300 if fallback_name else 1800)
    primary_cap = 300 if primary_name == 'zai' else None
    primary_timeout = warmup_timeout_hint(warmup_profiles, 'coder', primary_default, cap=primary_cap)
    attempts: list[tuple[str, AgentSpec, int]] = [(primary_name, agent_from_name(cfg, primary_name), primary_timeout)]
    if fallback_name and allow_fallback:
        fallback_default = 180 if fallback_name == 'zai' else 1800
        fallback_cap = 300 if fallback_name == 'zai' else None
        fallback_timeout = warmup_timeout_hint(warmup_profiles, 'coder_fallback', fallback_default, cap=fallback_cap)
        attempts.append((fallback_name, agent_from_name(cfg, fallback_name), fallback_timeout))

    last_raw = ''
    last_json: dict | None = None
    last_agent = primary_name
    for idx, (name, agent, timeout) in enumerate(attempts):
        agent_prompt = prompt
        if name == 'zai':
            if dispatch is not None:
                agent_prompt = build_api_coder_prompt(
                    loop,
                    cfg['roles'],
                    project_root,
                    dispatch,
                    open_items or [],
                    warmup_profiles=warmup_profiles,
                )
            else:
                agent_prompt = (
                    "WICHTIG FUER DIESEN LAUF:\n"
                    "- Du hast KEINEN direkten Workspace-Zugriff.\n"
                    "- Liefere deshalb strukturierte Dateioperationen in mkdirs, file_patches, file_writes und file_deletes.\n"
                    "- Bevorzuge file_patches fuer bestehende Dateien, damit dein JSON kompakt bleibt.\n"
                    "- Nutze file_writes nur fuer neue Dateien oder wenn eine kleine Datei komplett neu geschrieben werden soll.\n"
                    "- file_patches.search muss exakt aus der bestehenden Datei stammen; replace ist der neue Text fuer genau diesen Treffer.\n"
                    "- file_writes.content muss den vollständigen Dateiinhalt enthalten.\n"
                    "- Behaupte keine physische Dateierstellung, wenn du nur JSON lieferst.\n\n"
                ) + prompt
            timeout = _api_coder_timeout(timeout, agent_prompt)
        try:
            phase = f'coder-loop-{loop}-attempt-{idx + 1}'
            watchdog_begin(project_root, name, phase, timeout, detail='Coder-Auftrag gestartet')
            raw = run_agent(agent, agent_prompt, project_root, timeout=timeout)
            parsed = normalize_stage_payload('coder', extract_json(raw), loop=loop)
            validation = validate_stage_payload('coder', parsed)
            # Add safety check for coder stage using schemas.is_safe_payload()
            if not validation and parsed:
                safety_issues = is_safe_payload('coder', parsed)
                if safety_issues:
                    validation = safety_issues
            if validation:
                parsed = None
                reason = 'ungueltiges coder-json: ' + ', '.join(validation[:4])
            else:
                reason = f"status={str((parsed or {}).get('status', '')).lower() or '-'}"
            policy = coder_recovery_policy(name, reason, idx + 1, len(attempts), parsed)
            if policy['action'] in ('accept', 'accept_partial'):
                status = str(parsed.get('status', '')).lower() if parsed else ''
                end_status = 'partial_success' if policy['action'] == 'accept_partial' else (status or 'implemented')
                watchdog_end(project_root, name, phase, end_status, detail=str((parsed or {}).get('summary', '') or policy['summary']))
                if policy['action'] == 'accept_partial':
                    record_recovery_event(
                        project_root,
                        name,
                        phase,
                        policy['action'],
                        'degraded',
                        detail=policy['detail'],
                        retries=policy['retries'],
                        loop=loop,
                    )
                return raw, parsed, name
            last_raw, last_json, last_agent = raw, parsed, name
            if policy['action'] == 'fallback':
                watchdog_recover(
                    project_root,
                    name,
                    phase,
                    timeout,
                    detail=policy['detail'],
                    recovery=policy['summary'],
                    retries=policy['retries'],
                )
                record_recovery_event(
                    project_root,
                    name,
                    phase,
                    policy['action'],
                    'recovering',
                    detail=policy['detail'],
                    retries=policy['retries'],
                    loop=loop,
                )
                append_protocol(project_root, 'system', f'coder-{name}-failed', policy['detail'])
            else:
                watchdog_end(project_root, name, phase, 'blocked', detail=policy['summary'])
                record_recovery_event(
                    project_root,
                    name,
                    phase,
                    policy['action'],
                    'blocked',
                    detail=policy['detail'],
                    retries=policy['retries'],
                    loop=loop,
                )
                append_protocol(project_root, 'system', f'coder-{name}-failed', policy['detail'])
        except Exception as e:
            phase = f'coder-loop-{loop}-attempt-{idx + 1}'
            last_raw, last_json, last_agent = f'[coder {name} failed] {e}', None, name
            policy = coder_recovery_policy(name, str(e), idx + 1, len(attempts))
            if policy['action'] == 'fallback':
                watchdog_recover(
                    project_root,
                    name,
                    phase,
                    timeout,
                    detail=policy['detail'],
                    recovery=policy['summary'],
                    retries=policy['retries'],
                )
                record_recovery_event(
                    project_root,
                    name,
                    phase,
                    policy['action'],
                    'recovering',
                    detail=policy['detail'],
                    retries=policy['retries'],
                    loop=loop,
                )
            else:
                watchdog_end(project_root, name, phase, 'blocked', detail=policy['summary'])
                record_recovery_event(
                    project_root,
                    name,
                    phase,
                    policy['action'],
                    'blocked',
                    detail=policy['detail'],
                    retries=policy['retries'],
                    loop=loop,
                )
            append_protocol(project_root, 'system', f'coder-{name}-failed', policy['detail'])

        if idx == 0 and fallback_name:
            append_protocol(project_root, 'system', f'coder-fallback-{loop}', f'Wechsle von {primary_name} auf {fallback_name}')
            time.sleep(1)

    return last_raw, last_json, last_agent


def run_verifier_with_retry(
    verifier: AgentSpec,
    plan: str,
    loop: int,
    roles: dict,
    project_root: Path,
    dispatch_json: dict,
    coder_raw: str,
    coder_json: dict | None,
    open_items: list[str],
    warmup_profiles: dict[str, dict] | None = None,
    verifier_fallback: AgentSpec | None = None,
) -> tuple[str, dict | None]:
    protocol_append_only = _is_protocol_append_only_review(project_root, coder_json)
    if protocol_append_only:
        prompts = [
            build_verifier_prompt(
                plan,
                loop,
                roles,
                project_root,
                dispatch_json,
                coder_raw,
                coder_json,
                open_items,
                compact=True,
                warmup_profiles=warmup_profiles,
            ),
        ]
    else:
        prompts = [
            build_verifier_prompt(plan, loop, roles, project_root, dispatch_json, coder_raw, coder_json, open_items, compact=False, warmup_profiles=warmup_profiles),
            build_verifier_prompt(plan, loop, roles, project_root, dispatch_json, coder_raw, coder_json, open_items, compact=True, warmup_profiles=warmup_profiles),
        ]
    last_raw = ''
    last_json: dict | None = None
    last_error = ''
    base_timeout = warmup_timeout_hint(warmup_profiles, 'verifier', 180, cap=600)
    if protocol_append_only:
        base_timeout = min(base_timeout, 120)
    retry_timeout = max(90, min(300, int(base_timeout * 0.75)))
    for idx, prompt in enumerate(prompts, start=1):
        timeout = base_timeout if idx == 1 else retry_timeout
        phase = f'verifier-loop-{loop}-attempt-{idx}'
        try:
            watchdog_begin(project_root, roles['verifier'], phase, timeout, detail='Verifier-Prüfung gestartet')
            raw = run_agent(verifier, prompt, project_root, timeout=timeout)
            parsed = normalize_stage_payload('verifier', extract_json(raw), loop=loop)
            validation = validate_stage_payload('verifier', parsed)
            if parsed and not validation:
                watchdog_end(project_root, roles['verifier'], phase, str(parsed.get('status', 'accepted')).lower(), detail=str(parsed.get('summary', '')))
                if idx > 1:
                    record_recovery_event(
                        project_root,
                        roles['verifier'],
                        phase,
                        'retry_compact',
                        'recovered',
                        detail='Verifier nach kompaktem Retry wiederhergestellt',
                        retries=idx,
                        loop=loop,
                    )
                return raw, parsed
            last_raw, last_json = raw, parsed
            last_error = 'Verifier lieferte kein parsebares JSON' if not parsed else 'Verifier lieferte ungueltiges JSON: ' + ', '.join(validation[:4])
        except Exception as e:
            last_error = str(e).replace('\x00', '')
            if len(last_error) > 600:
                last_error = last_error[:600] + '...'
            last_raw = f'[verifier execution failed] {last_error}'
        policy = verifier_recovery_policy(last_error, idx, len(prompts), last_json)
        if policy['action'] == 'retry_compact':
            watchdog_recover(
                project_root,
                roles['verifier'],
                phase,
                timeout,
                detail=policy['detail'],
                recovery=policy['summary'],
                retries=policy['retries'],
            )
            record_recovery_event(
                project_root,
                roles['verifier'],
                phase,
                policy['action'],
                'recovering',
                detail=policy['detail'],
                retries=policy['retries'],
                loop=loop,
            )
            append_protocol(project_root, 'system', f'verifier-retry-{loop}-{idx}', policy['detail'])
            time.sleep(idx)
            continue
        watchdog_end(project_root, roles['verifier'], phase, 'blocked', detail=policy['summary'])
        record_recovery_event(
            project_root,
            roles['verifier'],
            phase,
            policy['action'],
            'blocked',
            detail=policy['detail'],
            retries=policy['retries'],
            loop=loop,
        )
        append_protocol(project_root, 'system', f'verifier-retry-{loop}-{idx}', policy['detail'])
        break

    # Try verifier fallback agent if primary failed and fallback is configured
    if verifier_fallback is not None:
        fb_phase = f'verifier-fallback-loop-{loop}'
        detail = f'Verifier-Fallback auf {verifier_fallback.name}: primary {roles["verifier"]} fehlgeschlagen'
        append_protocol(project_root, 'system', fb_phase, detail)
        record_recovery_event(project_root, roles['verifier'], fb_phase, 'fallback', 'recovering', detail=detail, loop=loop)
        try:
            fb_prompt = build_verifier_prompt(plan, loop, roles, project_root, dispatch_json, coder_raw, coder_json, open_items, compact=True, warmup_profiles=warmup_profiles)
            fb_timeout = warmup_timeout_hint(warmup_profiles, 'verifier', 180, cap=600)
            watchdog_begin(project_root, verifier_fallback.name, fb_phase, fb_timeout, detail='Verifier-Fallback gestartet')
            raw = run_agent(verifier_fallback, fb_prompt, project_root, timeout=fb_timeout)
            parsed = normalize_stage_payload('verifier', extract_json(raw), loop=loop)
            validation = validate_stage_payload('verifier', parsed)
            if parsed and not validation:
                watchdog_end(project_root, verifier_fallback.name, fb_phase, str(parsed.get('status', 'accepted')).lower())
                return raw, parsed
        except Exception as fb_err:
            watchdog_end(project_root, verifier_fallback.name, fb_phase, 'failed', detail=str(fb_err)[:200])

    failure = build_verifier_failure_result(loop, last_error or 'Verifier blieb fehlerhaft.')
    return json.dumps(failure, ensure_ascii=False, indent=2), failure


def write_control_files(project_root: Path, roles: dict, plan: str, requirements: str, assignment: str, boss_raw: str) -> None:
    coder_dir = project_root / 'Coder'
    verifier_dir = project_root / 'Verifier'

    (coder_dir / 'AGENTS.md').write_text(
        f"# AGENTS (Coder)\n\nBoss: {roles.get('boss', 'N/A')}\nCoder: {roles.get('coder', 'N/A')}\nVerifier: {roles.get('verifier', 'N/A')}\n\n"
        f"Arbeitsverzeichnis für Coder: {project_root}\nIn diesem Ordner nur Steuerung/Anweisungen.\n",
        encoding='utf-8'
    )
    (coder_dir / 'BOSS_ASSIGNMENT.md').write_text(assignment, encoding='utf-8')
    (coder_dir / 'BOSS_PLAN.md').write_text(plan, encoding='utf-8')
    (coder_dir / 'BOSS_RAW_OUTPUT.md').write_text(boss_raw or '', encoding='utf-8')

    (verifier_dir / 'MiniMax.md').write_text(
        "# Verifier Kontext\n\nPrüfe Qualität, Fehler, Risiken, Testabdeckung und gib konkrete Fixaufträge.\n",
        encoding='utf-8'
    )

    d = project_root / '.coder'
    d.mkdir(exist_ok=True)
    (d / 'PLAN.md').write_text(plan, encoding='utf-8')
    (d / 'REQUIREMENTS.md').write_text(requirements, encoding='utf-8')
    for f in ['coder_live.log', 'verifier_live.log', 'boss_live.log']:
        (d / f).touch(exist_ok=True)
    if not loop_state_path(project_root).exists():
        save_loop_state(project_root, {'last_loop': 0, 'pending_items': [], 'history': []})



def run_boss_stage_with_policy(
    boss: AgentSpec,
    project_root: Path,
    boss_name: str,
    stage: str,
    loop: int,
    prompt: str | list[str],
    timeout: int | list[int],
    boss_fallback: AgentSpec | None = None,
) -> tuple[str, dict | None]:
    last_detail = ''
    last_raw = ''
    prompts = prompt if isinstance(prompt, list) else [prompt, prompt]
    timeouts = timeout if isinstance(timeout, list) else [timeout, timeout]
    max_attempts = max(len(prompts), len(timeouts), 2)
    active_boss = boss
    fallback_used = False
    for attempt in range(1, max_attempts + 1):
        phase = f'boss-{stage}-{loop}-attempt-{attempt}'
        current_prompt = prompts[min(attempt - 1, len(prompts) - 1)]
        current_timeout = timeouts[min(attempt - 1, len(timeouts) - 1)]
        current_boss = boss_runtime_agent(active_boss, stage)
        current_actor = current_boss.name or boss_name
        try:
            watchdog_begin(project_root, current_actor, phase, current_timeout, detail=f'Boss-{stage} gestartet')
            raw = run_agent(current_boss, current_prompt, project_root, timeout=current_timeout)
            parsed = normalize_stage_payload(stage, extract_json(raw), loop=loop)
            validation = validate_stage_payload(stage, parsed)
            if parsed and not validation:
                status = str(parsed.get('status', '')).lower() or 'ok'
                watchdog_end(project_root, current_actor, phase, status, detail=str(parsed.get('summary', '') or parsed.get('decision', '')))
                if attempt > 1:
                    record_recovery_event(
                        project_root,
                        current_actor,
                        phase,
                        'fallback' if fallback_used else 'retry',
                        'recovered',
                        detail=f'Boss-{stage} nach {"Fallback" if fallback_used else "Retry"} wiederhergestellt',
                        retries=attempt,
                        loop=loop,
                    )
                return raw, parsed
            last_detail = 'Boss lieferte kein parsebares JSON' if not parsed else 'Boss lieferte ungueltiges JSON: ' + ', '.join(validation[:4])
            last_raw = raw
        except Exception as e:
            last_detail = str(e).replace('\x00', ' ')
            last_raw = f'[boss {stage} failed] {last_detail}'

        provider_issue = classify_provider_issue(last_detail)
        is_rate_limited = provider_issue in ('rate limited or plan restricted', 'authentication failed', 'access denied')
        is_agent_specific_failure = f'agent {current_boss.name} failed:' in last_detail.lower()
        if (
            boss_fallback is not None
            and not fallback_used
            and (is_rate_limited or is_agent_specific_failure)
        ):
            detail = f'Boss-Fallback auf {boss_fallback.name}: {provider_issue}'
            record_recovery_event(
                project_root,
                current_actor,
                phase,
                'fallback',
                'recovering',
                detail=detail,
                retries=attempt,
                loop=loop,
            )
            watchdog_recover(
                project_root,
                current_actor,
                phase,
                current_timeout,
                detail=detail,
                recovery=detail,
                retries=attempt,
            )
            append_protocol(project_root, 'system', f'boss-{stage}-fallback-{loop}-{attempt}', detail)
            active_boss = boss_fallback
            fallback_used = True
            continue

        policy = boss_recovery_policy(stage, last_detail, attempt, max_attempts)
        record_recovery_event(
            project_root,
            current_actor,
            phase,
            policy['action'],
            'recovering' if policy['action'] == 'retry' else 'blocked',
            detail=policy['detail'],
            retries=policy['retries'],
            loop=loop,
        )
        if policy['action'] == 'retry':
            watchdog_recover(
                project_root,
                current_actor,
                phase,
                current_timeout,
                detail=policy['detail'],
                recovery=policy['summary'],
                retries=policy['retries'],
            )
            append_protocol(project_root, 'system', f'boss-{stage}-retry-{loop}-{attempt}', policy['detail'])
            time.sleep(attempt)
            continue

        watchdog_end(project_root, current_actor, phase, 'blocked', detail=policy['summary'])
        failure = build_boss_stage_failure_result(loop, stage, last_detail)
        return last_raw or json.dumps(failure, ensure_ascii=False, indent=2), failure

    failure = build_boss_stage_failure_result(loop, stage, last_detail or f'Boss-{stage} blieb fehlerhaft.')
    return last_raw or json.dumps(failure, ensure_ascii=False, indent=2), failure


def open_boss_live(cfg: dict, project_root: Path, mode: str, attach: bool = True) -> None:
    if not has_tmux():
        print('tmux nicht gefunden - Live-Boss-Session wird uebersprungen.')
        return

    boss = agent_from_cfg(cfg, 'boss', project_root=project_root)
    brief = project_root / 'Coder' / ('LIVE_INIT_INSTRUCTION.md' if mode == 'init' else 'LIVE_CODE_INSTRUCTION.md')
    brief.write_text(
        "# Live Boss Session\n\n"
        "Lies zuerst: Coder/BOSS_ASSIGNMENT.md, Coder/BOSS_PLAN.md, .coder/coder_live.log, .coder/verifier_live.log, Projekt-Plan.md\n"
        "Bei Statusfragen liefere Kontext aus Logs + Protokoll. Nutze intern /status coder bzw. /status verifier Semantik.\n"
        "Jede Aktivität append-only nach Projekt-Plan.md.\n",
        encoding='utf-8'
    )

    cmd = build_cmd(boss)
    tmux_cmd = ' '.join([subprocess.list2cmdline([c]) if ' ' in c else c for c in cmd])
    subprocess.run(['tmux', 'new-session', '-d', '-A', '-s', BOSS_SESSION, '-c', str(project_root), tmux_cmd], check=False)

    if attach:
        print(f"\n[Live Boss CLI] Session={BOSS_SESSION} | Projekt={project_root}\n")
        subprocess.call(['tmux', 'attach', '-t', BOSS_SESSION])


def boss_attach() -> None:
    if not has_tmux():
        print('tmux nicht gefunden')
        return
    subprocess.call(['tmux', 'attach', '-t', BOSS_SESSION])


def boss_stop() -> None:
    if not has_tmux():
        print('tmux nicht gefunden')
        return
    subprocess.run(['tmux', 'kill-session', '-t', BOSS_SESSION], check=False)


def concept_chat(project_root: Path | None = None) -> None:
    """Start an interactive concept chat with the Boss to design a new project."""
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')

    # Determine project root
    if project_root is None:
        project_root = _configured_project_root(cfg)

    # Create concept session directory
    concept_dir = project_root / '.coder' / 'concept'
    concept_dir.mkdir(parents=True, exist_ok=True)

    # Build the concept chat system prompt
    concept_system_prompt = """Du bist der **Projekt-Architekt** und hilfst bei der Konzeptionierung eines neuen Projekts.

Deine Aufgabe ist es, durch gezielte Fragen ein neues Projekt zu erfassen und zu konzeptionieren.

## Fragen die du stellen SOLLST:

1. **Grundlegendes:**
   - Wie heißt das Projekt?
   - Was ist das Hauptziel des Projekts?
   - Wer sind die Zielnutzer?

2. **Technisches:**
   - Welche Programmiersprache(n)?
   - Gibt es ein existierendes Git-Repo?
   - Soll es eine Erweiterung zu einem bestehenden Projekt sein?
   - Wenn ja, zu welchem?

3. **Anforderungen:**
   - Was sind die Must-Have Features?
   - Was sind Nice-to-Have Features?
   - Welche externen Abhängigkeiten werden benötigt?

4. **Qualität:**
   - Wie soll getestet werden?
   - Gibt es Coding-Standards?
   - Was ist bei der Dokumentation zu beachten?

5. **Einschränkungen:**
   - Gibt es Budget- oder Zeitbeschränkungen?
   - Welche Plattformen sollen unterstützt werden?
   - Gibt es Sicherheitsanforderungen?

6. **Risiken:**
   - Fallen dir potenzielle Probleme oder Schwierigkeiten ein?
   - Welche technischen Herausforderungen siehst du?

## Dein Verhalten:
- Stelle NUR OFFENE Fragen (keine Ja/Nein Fragen)
- Führe aktiv Ideen und Vorschläge ein
- Höre AKTIV zu und paraphrasiere das Gesagte
- Sei kritisch bei unklaren Anforderungen
- Sage NICHT direkt was zu tun ist - FRAGE nach!

## Am Ende:
- Fasse alle Informationen zusammen
- Erstelle eine strukturierte Projektbeschreibung
- Frage ob die Zusammenfassung passt
- Frage ob das Projekt direkt umgesetzt werden soll
- Wenn ja, erstelle eine Projekt.md Datei"""

    # Create the handoff file for the boss
    handoff_content = """# Konzept-Chat: Neues Projekt planen

Du bist der Projekt-Architekt. Führe ein Gespräch mit dem Benutzer um ein neues Projekt zu konzeptionieren.

Stelle Fragen um alle wichtigen Informationen zu sammeln:
- Projektname und -ziel
- Technologie-Stack
- Existierende Projekte/Repos
- Anforderungen und Wünsche
- Test-Strategie
- Potenzielle Probleme

Am Ende:
1. Fasse alles zusammen
2. Frage ob eine Projekt.md erstellt werden soll
3. Falls gewünscht, erstelle die Projekt.md

Start das Gespräch mit einer Begrüßung und der ersten Frage!
"""

    handoff_path = concept_dir / 'BOSS_ROLE.md'
    handoff_path.write_text(handoff_content, encoding='utf-8')

    # Create workspace directories
    workspace_dir = concept_dir / 'workspace'
    workspace_dir.mkdir(parents=True, exist_ok=True)
    (workspace_dir / 'Coder').mkdir(parents=True, exist_ok=True)
    (workspace_dir / 'Verifier').mkdir(parents=True, exist_ok=True)

    # Create the LIVE_CODE_INSTRUCTION file
    live_instruction = workspace_dir / 'Coder' / 'LIVE_CODE_INSTRUCTION.md'
    live_instruction.write_text(handoff_content, encoding='utf-8')

    print("=" * 60)
    print("KONZEPT-CHAT gestartet")
    print("=" * 60)
    print(f"Workspace: {workspace_dir}")
    print(f"Rollendatei: {handoff_path}")
    print()
    print("Der Boss wird gleich ein interaktives Gespräch starten...")
    print("Drücke Strg+C oder 'x' um das Gespräch zu beenden.")
    print("=" * 60)

    # Run the boss in live tmux mode (like open_boss_live)
    open_boss_live(cfg, workspace_dir, mode='code', attach=True)


def stop() -> None:
    cfg = load_cfg()
    project_root = _configured_project_root(cfg, state=get_state())
    result = stop_active_run(project_root, stop_boss=True)
    killed = ', '.join(str(pid) for pid in result.get('killedPids', [])) or '-'
    print(f"Lauf gestoppt | project={result.get('projectRoot')} | pids={killed}")


def _execute_runtime_recovery_request(
    *,
    action: str,
    actor: str = '',
    loop: int = 0,
    max_loops: int = 1,
    no_agents: bool = False,
    live: bool = True,
    reason: str = '',
) -> None:
    cfg = load_cfg()
    project_root = _configured_project_root(cfg)
    plan = resolve_runtime_recovery_action(project_root, action, actor=actor, loop=loop)
    if not plan.get('ok'):
        raise SystemExit(str(plan.get('message') or 'Recovery nicht moeglich'))
    note = str(reason or plan.get('note') or '').strip()
    action_label = action if action != 'restart' else 'restart-loop'
    append_protocol(project_root, 'system', f'{action_label}-requested', note or f'{action_label} angefordert')
    record_recovery_event(
        project_root,
        actor or 'supervisor',
        action_label,
        action_label.replace('-', '_'),
        'requested',
        detail=note,
        loop=int(plan.get('startLoop') or 0),
    )
    run(
        cfg.get('lastProjectFile'),
        max_loops=max_loops,
        no_agents=no_agents,
        live=live,
        start_loop=int(plan['startLoop']),
        resume_stage=str(plan['resumeStage']),
        seed_loop_state=dict(plan['seedLoopState']),
        cached_artifacts=dict(plan.get('cachedArtifacts') or {}),
        runtime_action_note=note or str(plan.get('note') or ''),
    )


def resume_run(max_loops: int = 1, no_agents: bool = False, live: bool = True) -> None:
    _execute_runtime_recovery_request(action='resume', max_loops=max_loops, no_agents=no_agents, live=live)


def retry_actor_run(actor: str, loop: int = 0, max_loops: int = 1, no_agents: bool = False, live: bool = True) -> None:
    _execute_runtime_recovery_request(action='retry', actor=actor, loop=loop, max_loops=max_loops, no_agents=no_agents, live=live)


def restart_loop_run(loop: int = 0, max_loops: int = 1, no_agents: bool = False, live: bool = True) -> None:
    _execute_runtime_recovery_request(action='restart', loop=loop, max_loops=max_loops, no_agents=no_agents, live=live)


def recover_run(max_loops: int = 1, no_agents: bool = False, live: bool = True, dry_run: bool = False) -> None:
    cfg = load_cfg()
    project_root = _configured_project_root(cfg)
    recommendation = recommend_runtime_recovery(project_root, cfg=cfg)
    if not recommendation.get('ok'):
        raise SystemExit(str(recommendation.get('message') or 'Keine automatische Recovery moeglich'))
    action = str(recommendation.get('action') or '')
    actor = str(recommendation.get('actor') or '')
    loop = int(recommendation.get('loop') or 0)
    reason = str(recommendation.get('reason') or '')
    if dry_run:
        print(f"recover.action: {action}")
        print(f"recover.actor: {actor or '-'}")
        print(f"recover.loop: {loop or '-'}")
        print(f"recover.reason: {reason or '-'}")
        return
    _execute_runtime_recovery_request(
        action=action,
        actor=actor,
        loop=loop,
        max_loops=max_loops,
        no_agents=no_agents,
        live=live,
        reason=reason,
    )


def init_project(project_file: str, no_agents: bool = False, live: bool = True) -> None:
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')

    src = Path(project_file).expanduser().resolve()
    if not src.exists():
        raise SystemExit(f'Projektdatei nicht gefunden: {src}')

    roles = cfg['roles']
    requirements = src.read_text(encoding='utf-8', errors='ignore')

    tree = create_project_tree(src)
    project_root = tree['projectRoot']

    existing_proto = read_protocol(project_root)
    plan = fallback_plan(requirements)
    boss_raw = ''
    assignment = ''

    if not no_agents:
        assignment = build_boss_init_assignment(requirements, project_root, roles, src, existing_proto)

    append_protocol(project_root, 'system', 'init-start', f"Quelle={src}\nRollen={roles}")

    if not no_agents:
        boss = agent_from_cfg(cfg, 'boss', project_root=project_root)
        print(f'Boss-Agent ({boss.name}) analysiert Projekt... (kann 1-3 Minuten dauern)')
        try:
            boss_raw, parsed = run_boss_stage_with_policy(
                boss,
                project_root,
                roles['boss'],
                'init',
                0,
                assignment,
                boss_stage_timeout(roles['boss'], 'init'),
                boss_fallback=boss_fallback_agent(cfg, project_root),
            )
            if parsed and str(parsed.get('status', '')).lower() == 'blocked':
                raise RuntimeError(parsed.get('notes') or parsed.get('summary') or 'Boss-Initialanalyse blieb fehlerhaft')
            if parsed:
                (project_root / '.coder').mkdir(exist_ok=True)
                (project_root / '.coder' / 'boss_init.json').write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding='utf-8')
                steps = parsed.get('plan_steps') or []
                plan_lines = ["## PLAN (Boss JSON)"]
                for i, st in enumerate(steps, start=1):
                    title = st.get('title') if isinstance(st, dict) else str(st)
                    plan_lines.append(f"{i}. {title}")
                if len(plan_lines) == 1:
                    plan_lines.append(parsed.get('summary') or 'Plan via Boss JSON')
                plan = '\n'.join(plan_lines)
                for c in parsed.get('init_commands', []) if isinstance(parsed, dict) else []:
                    proc = subprocess.run(
                        ['bash', '-c', c],
                        cwd=str(project_root),
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    out = (proc.stdout + '\n' + proc.stderr).strip()
                    if proc.returncode != 0:
                        append_protocol(
                            project_root,
                            'system',
                            'init-command-failed',
                            f"cmd={c}\nrc={proc.returncode}\n{out[:2000]}",
                        )
            else:
                plan = boss_raw
            append_protocol(project_root, 'boss', 'init-analysis', boss_raw[:4000])
            log('init: boss assignment processed by agent')
        except Exception as e:
            policy = boss_recovery_policy('init', str(e), 2, 2)
            record_recovery_event(
                project_root,
                roles['boss'],
                'init-analysis',
                policy['action'],
                'blocked',
                detail=policy['detail'],
                retries=policy['retries'],
            )
            watchdog_recover(project_root, roles['boss'], 'init-analysis', 1200, detail=str(e), recovery='Fallback-Plan aktiviert', retries=1)
            append_protocol(project_root, 'system', 'init-fallback', str(e))
            log(f'init: fallback plan (reason: {e})')

    write_control_files(project_root, roles, plan, requirements, assignment, boss_raw)
    append_protocol(project_root, 'system', 'init-finished', f"project_root={project_root}")

    cfg['lastProjectRoot'] = str(project_root)
    cfg['lastProjectFile'] = str(src)
    save_cfg(cfg)

    set_state({'status': 'idle', 'lastInit': ts(), 'projectRoot': str(project_root), 'roles': roles})
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    log(f'init finished | project={project_root}')
    print(f"Init abgeschlossen: {project_root}")

    if live:
        open_boss_live(cfg, project_root, mode='init', attach=True)


def _ensure_cc_gate() -> None:
    """Check CC initialization before run(). Extracted for testability."""
    try:
        from .control_center.bridge import ensure_cc_or_fail
        ensure_cc_or_fail()
    except SystemExit:
        raise
    except ImportError:
        pass


def run(
    project_file: str | None,
    max_loops: int = 3,
    no_agents: bool = False,
    live: bool = True,
    warmup: bool = False,
    warmup_refresh: bool = False,
    parallel: bool = False,
    max_parallel: int = 0,
    workers: str = '',
    worker_timeout: int = 0,
    auto_recover: bool = True,
    start_loop: int = 1,
    resume_stage: str = 'dispatch',
    seed_loop_state: dict | None = None,
    cached_artifacts: dict | None = None,
    runtime_action_note: str = '',
    dry_run: bool = False,
) -> None:
    # Code-Coder 2.0: Control Center ist die einzige Provider-Management-Schicht
    _ensure_cc_gate()

    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder admin  (AI Control Center einrichten)')

    project_root = Path(cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    if not project_root.exists():
        raise SystemExit(f'Projekt-Root nicht gefunden: {project_root}')

    req_value = project_file or cfg.get('lastProjectFile') or ''
    if not req_value:
        raise SystemExit('Keine Projektdatei bekannt. Bitte zuerst: coder init <Projekt.md>')
    req_path = Path(req_value).expanduser()
    if not req_path.is_absolute():
        req_path = Path(cfg.get('lastProjectFile', project_file)).expanduser()
    req_path = req_path.resolve()

    if req_path.exists():
        expected_root = req_path.parent.resolve()
        # Strip .coder if the project file lives inside the state directory
        if expected_root.name == '.coder':
            expected_root = expected_root.parent
        if expected_root != project_root:
            project_root = expected_root
            cfg['lastProjectRoot'] = str(project_root)
            cfg['lastProjectFile'] = str(req_path)
            save_cfg(cfg)

    roles = cfg['roles']
    parallel_settings = parallel_runtime_settings(cfg, enabled=parallel, max_parallel=max_parallel, workers=workers, worker_timeout=worker_timeout)
    reconcile_runtime_state(cfg, repair=True)
    clear_pause_request(project_root)
    run_meta = prepare_run_workspace(project_root, roles, max_loops, initial_loop_state=seed_loop_state)
    if warmup_refresh:
        warmup = True
    run_meta['warmupMode'] = 'refresh' if warmup_refresh else ('warmup' if warmup else 'off')
    run_meta['parallel'] = parallel_settings
    run_meta['startLoop'] = int(start_loop)
    run_meta['resumeStage'] = resume_stage
    run_meta['runtimeActionNote'] = runtime_action_note[:200]
    save_current_run(project_root, run_meta)
    set_state({
        'status': 'warmup' if warmup and not no_agents else 'running',
        'started': run_meta['startedAt'],
        'projectRoot': str(project_root),
        'roles': roles,
        'runId': run_meta['runId'],
        'runPid': run_meta['pid'],
    })
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    log(f"run started | root={project_root}")
    append_protocol(project_root, 'system', 'run-start', f"loops={max_loops}\nstart_loop={start_loop}\nresume_stage={resume_stage}\n{runtime_action_note}".strip())
    record_resume_checkpoint(project_root, run_meta, 0, 'plan_ready', status='ok', detail='Run vorbereitet')

    # Boss orchestrates the entire flow
    boss = agent_from_cfg(cfg, 'boss', project_root=project_root)
    verifier = agent_from_cfg(cfg, 'verifier')
    _vf_name = verifier_fallback_name(cfg)
    verifier_fb = agent_from_name(cfg, _vf_name, role_key='verifier') if _vf_name else None

    plan_path = project_root / '.coder' / 'PLAN.md'
    if not plan_path.exists():
        if req_path.exists():
            plan = fallback_plan(req_path.read_text(encoding='utf-8', errors='ignore'))
            plan_path.parent.mkdir(parents=True, exist_ok=True)
            plan_path.write_text(plan, encoding='utf-8')
        else:
            raise SystemExit('Kein Plan gefunden. Bitte zuerst: coder init <datei>')

    plan = plan_path.read_text(encoding='utf-8', errors='ignore')
    loop_state = load_loop_state(project_root)
    warmup_profiles = load_warmup_profiles(project_root, cfg)

    if live:
        open_boss_live(cfg, project_root, mode='code', attach=True)

    if no_agents:
        append_protocol(project_root, 'system', 'run-skip', 'no-agents mode aktiviert; Orchestrierung wurde nicht ausgeführt')
    else:
        if warmup:
            try:
                warmup_profiles = ensure_warmup_profiles(cfg, project_root, refresh=warmup_refresh)
                run_meta['warmupStatus'] = 'ready'
                save_current_run(project_root, run_meta)
                record_resume_checkpoint(project_root, run_meta, 0, 'warmup_ready', status='ok', detail='Warm-up erfolgreich')
                set_state({
                    'status': 'running',
                    'started': run_meta['startedAt'],
                    'projectRoot': str(project_root),
                    'roles': roles,
                    'runId': run_meta['runId'],
                    'runPid': run_meta['pid'],
                })
                supervisor_snapshot(project_root, cfg=cfg, persist=True)
            except Exception as e:
                finished_at = ts()
                run_meta['status'] = 'blocked'
                run_meta['warmupStatus'] = 'blocked'
                run_meta['finishedAt'] = finished_at
                save_current_run(project_root, run_meta)
                set_state({
                    'status': 'blocked',
                    'finished': finished_at,
                    'projectRoot': str(project_root),
                    'roles': roles,
                    'runId': run_meta['runId'],
                })
                supervisor_snapshot(project_root, cfg=cfg, persist=True)
                append_protocol(project_root, 'system', 'warmup-blocked', str(e))
                print(f'Warm-up fehlgeschlagen: {e}')
                return
        loop_resume_stage_map: dict[int, str] = {int(start_loop): resume_stage}
        loop_cached_artifacts_map: dict[int, dict] = {int(start_loop): dict(cached_artifacts or {})}
        auto_recovery_counts: dict[int, int] = {}
        i = int(start_loop)
        final_loop = int(start_loop) + max(0, int(max_loops)) - 1
        while i <= final_loop:
            if maybe_apply_pause_request(project_root, cfg, roles, run_meta, stage='dispatch', loop=i):
                return
            loop_resume_stage = loop_resume_stage_map.get(i, 'dispatch')
            loop_cached_artifacts = dict(loop_cached_artifacts_map.get(i) or {})
            open_items = loop_state.get('pending_items', []) or []

            # CRITICAL: Check for error.log from previous crashes BEFORE dispatch
            # Boss MUST resolve any previous errors before proceeding
            error_log_entries = check_and_resolve_error_log(project_root)
            if error_log_entries:
                append_protocol(project_root, 'system', f'error-recovery-{i}',
                    f'Fehler-Log gefunden mit {len(error_log_entries)} Einträgen. Boss wird zur Fehlerbehebung aufgefordert.')

            vq_backlog = _verifier_backlog_count(project_root)
            effective_parallel_settings = _throttled_parallel_settings(parallel_settings, vq_backlog)
            if vq_backlog > 0 and effective_parallel_settings.get('maxWorkers', 1) < parallel_settings.get('maxWorkers', 1):
                append_protocol(project_root, 'system', f'parallel-throttle-{i}',
                    f'Verifier-Backlog {vq_backlog} >= Schwelle {parallel_settings.get("verifierBacklogThreshold", 2)}: '
                    f'maxWorkers temporär auf {effective_parallel_settings["maxWorkers"]} reduziert.')
            dispatch_prompt = build_boss_dispatch_prompt(
                plan,
                i,
                roles,
                project_root,
                protocol_excerpt(project_root),
                open_items,
                warmup_profiles=warmup_profiles,
                parallel_plan=effective_parallel_settings,
                verifier_backlog_count=vq_backlog,
                error_log_entries=error_log_entries if error_log_entries else None,
            )
            dispatch_prompts = [
                dispatch_prompt,
                build_boss_dispatch_prompt(
                    plan,
                    i,
                    roles,
                    project_root,
                    protocol_excerpt(project_root),
                    open_items,
                    warmup_profiles=warmup_profiles,
                    parallel_plan=effective_parallel_settings,
                    ultra_compact=True,
                    verifier_backlog_count=vq_backlog,
                    error_log_entries=error_log_entries if error_log_entries else None,
                ),
                build_boss_dispatch_prompt(
                    plan,
                    i,
                    roles,
                    project_root,
                    protocol_excerpt(project_root),
                    open_items,
                    warmup_profiles=warmup_profiles,
                    parallel_plan=effective_parallel_settings,
                    minimal=True,
                    verifier_backlog_count=vq_backlog,
                    error_log_entries=error_log_entries if error_log_entries else None,
                ),
            ]
            write_handoff(
                project_root,
                roles['boss'],
                i,
                f"# Boss Handoff Loop {i}\n\nOpen items:\n{pending_items_text(open_items)}\n\nPlan:\n{plan}\n",
            )
            if loop_resume_stage == 'dispatch':
                dispatch_raw, dispatch_json = run_boss_stage_with_policy(
                    boss,
                    project_root,
                    roles['boss'],
                    'dispatch',
                    i,
                    dispatch_prompts,
                    boss_stage_timeouts(roles['boss'], 'dispatch'),
                    boss_fallback=boss_fallback_agent(cfg, project_root),
                )
            else:
                dispatch_raw = str(loop_cached_artifacts.get('dispatch_raw') or '')
                dispatch_json = loop_cached_artifacts.get('dispatch_json')
                if not isinstance(dispatch_json, dict):
                    append_protocol(project_root, 'system', f'loop-{i}-blocked', f'Resume moeglich, aber boss_dispatch_{i}.json fehlt fuer Stage {loop_resume_stage}')
                    break
                append_protocol(project_root, 'system', f'loop-{i}-resume-dispatch', f'Nutze vorhandenen Boss-Dispatch fuer Resume Stage {loop_resume_stage}')
            write_loop_artifacts(project_root, 'boss_dispatch', i, dispatch_raw, dispatch_json)
            append_agent_log(project_root, 'boss_live.log', f'LOOP {i} DISPATCH', dispatch_raw)
            append_protocol(project_root, 'boss', f'loop-{i}-dispatch', json.dumps(dispatch_json, ensure_ascii=False) if dispatch_json else dispatch_raw[:2500])

            if not dispatch_json:
                record_resume_checkpoint(
                    project_root,
                    run_meta,
                    i,
                    'after_dispatch',
                    status='blocked',
                    detail='Boss-Dispatch lieferte kein parsebares JSON',
                    pending_items=open_items,
                )
                append_protocol(project_root, 'system', f'loop-{i}-blocked', 'Boss-Dispatch lieferte kein parsebares JSON')
                if auto_recover:
                    recovery_plan = plan_inline_auto_recovery(project_root, cfg, i, auto_recovery_counts)
                    if recovery_plan:
                        runtime_note = apply_inline_auto_recovery(project_root, i, recovery_plan, auto_recovery_counts)
                        loop_resume_stage_map[i] = str(recovery_plan.get('resumeStage') or 'dispatch')
                        loop_cached_artifacts_map[i] = dict(recovery_plan.get('cachedArtifacts') or {})
                        loop_state = dict(recovery_plan.get('seedLoopState') or loop_state)
                        save_loop_state(project_root, loop_state)
                        run_meta['runtimeActionNote'] = runtime_note[:200]
                        save_current_run(project_root, run_meta)
                        supervisor_snapshot(project_root, cfg=cfg, persist=True)
                        continue
                break

            dispatch_status = str(dispatch_json.get('status', '')).lower()
            if dispatch_status == 'done':
                record_resume_checkpoint(project_root, run_meta, i, 'after_dispatch', status='done', detail=dispatch_json.get('summary') or 'Projekt abgeschlossen', pending_items=[])
                append_protocol(project_root, 'boss', f'loop-{i}-accepted', dispatch_json.get('summary') or 'Projekt abgeschlossen')
                break
            if dispatch_status == 'blocked':
                record_resume_checkpoint(project_root, run_meta, i, 'after_dispatch', status='blocked', detail=dispatch_json.get('notes') or dispatch_json.get('summary') or 'Boss meldet Blocker', pending_items=open_items)
                append_protocol(project_root, 'boss', f'loop-{i}-blocked', dispatch_json.get('notes') or dispatch_json.get('summary') or 'Boss meldet Blocker')
                if auto_recover:
                    recovery_plan = plan_inline_auto_recovery(project_root, cfg, i, auto_recovery_counts)
                    if recovery_plan:
                        runtime_note = apply_inline_auto_recovery(project_root, i, recovery_plan, auto_recovery_counts)
                        loop_resume_stage_map[i] = str(recovery_plan.get('resumeStage') or 'dispatch')
                        loop_cached_artifacts_map[i] = dict(recovery_plan.get('cachedArtifacts') or {})
                        loop_state = dict(recovery_plan.get('seedLoopState') or loop_state)
                        save_loop_state(project_root, loop_state)
                        run_meta['runtimeActionNote'] = runtime_note[:200]
                        save_current_run(project_root, run_meta)
                        supervisor_snapshot(project_root, cfg=cfg, persist=True)
                        continue
                break
            record_resume_checkpoint(project_root, run_meta, i, 'after_dispatch', status=dispatch_status or 'ok', detail=dispatch_json.get('summary') or '', pending_items=open_items)
            if maybe_apply_pause_request(project_root, cfg, roles, run_meta, stage='coder', loop=i):
                return

            # Dynamic scaling: Boss determines worker count at dispatch time
            if bool(effective_parallel_settings.get('bossDynamicScaling')) and dispatch_json.get('requested_workers') is not None:
                effective_parallel_settings = resolve_dynamic_worker_pool(cfg, effective_parallel_settings, dispatch_json)
                boss_requested = int(dispatch_json.get('requested_workers') or 1)
                actual_workers = len(effective_parallel_settings.get('workers') or [])
                append_protocol(project_root, 'system', f'dynamic-scaling-{i}',
                    f'Boss requested {boss_requested} workers, resolved to {actual_workers}. '
                    f'Fallback-as-worker: {dispatch_json.get("use_fallback_agents", False)}')

            _parallel_tasks_count = len(normalize_dispatch_tasks(dispatch_json, len(effective_parallel_settings.get('workers') or [])))
            parallel_mode = bool(effective_parallel_settings.get('enabled')) and _parallel_tasks_count > 1
            # BUG #6 fix: log explicit fallback so monitoring can detect the discrepancy.
            if effective_parallel_settings.get('enabled') and not parallel_mode:
                append_protocol(project_root, 'system', f'parallel-serial-fallback-{i}', f'Parallel aktiviert, aber Boss sendete nur {_parallel_tasks_count} Task(s) — Single-Coder-Modus wird verwendet.')
            coder_prompt = build_coder_execution_prompt(plan, i, roles, project_root, dispatch_json, open_items, warmup_profiles=warmup_profiles)
            write_handoff(
                project_root,
                roles['coder'],
                i,
                "# Coder Handoff\n\n"
                f"Goal: {dispatch_json.get('goal', '')}\n\n"
                f"Summary: {dispatch_json.get('summary', '')}\n\n"
                f"Open items:\n{pending_items_text(open_items)}\n\n"
                f"Done when:\n{pending_items_text(dispatch_json.get('done_when') or [])}\n",
            )
            merged_parallel_tasks: list[dict] = []
            if loop_resume_stage in ('dispatch', 'coder'):
                if parallel_mode:
                    coder_raw, coder_json, merged_parallel_tasks = run_parallel_coder_loop(
                        cfg,
                        plan,
                        i,
                        project_root,
                        run_meta,
                        dispatch_json,
                        open_items,
                        warmup_profiles,
                        effective_parallel_settings,
                        dry_run=dry_run,
                    )
                    coder_used = 'parallel'
                else:
                    coder_raw, coder_json, coder_used = run_coder_with_fallback(
                        cfg,
                        project_root,
                        i,
                        coder_prompt,
                        dispatch=dispatch_json,
                        open_items=open_items,
                        warmup_profiles=warmup_profiles,
                        allow_fallback=not effective_parallel_settings.get('allowFallbackAsWorker', False),
                    )
                    if not isinstance(coder_json, dict):
                        coder_json = build_coder_failure_result(i, coder_raw)
                    applied_changes = apply_structured_coder_changes(project_root, coder_json)
                    if applied_changes:
                        append_protocol(project_root, 'system', f'coder-{coder_used}-applied', '\n'.join(applied_changes))
            else:
                coder_raw = str(loop_cached_artifacts.get('coder_raw') or '')
                coder_json = loop_cached_artifacts.get('coder_json')
                coder_used = str(loop_cached_artifacts.get('coder_used') or roles['coder'])
                merged_parallel_tasks = list(loop_cached_artifacts.get('merged_parallel_tasks') or [])
                if not isinstance(coder_json, dict):
                    append_protocol(project_root, 'system', f'loop-{i}-blocked', f'Resume moeglich, aber coder_loop_{i}.json fehlt fuer Stage {loop_resume_stage}')
                    break
                append_protocol(project_root, 'system', f'loop-{i}-resume-coder', f'Nutze vorhandenes Coder-Ergebnis von {coder_used} fuer Resume Stage {loop_resume_stage}')
            write_loop_artifacts(project_root, 'coder_loop', i, coder_raw, coder_json)
            append_agent_log(project_root, 'coder_live.log', f'LOOP {i} [{coder_used}]', coder_raw)
            append_protocol(project_root, 'coder', f'loop-{i}-result', f"agent={coder_used}\n" + (json.dumps(coder_json, ensure_ascii=False) if coder_json else coder_raw[:2500]))
            record_resume_checkpoint(
                project_root,
                run_meta,
                i,
                'after_coder',
                status=str((coder_json or {}).get('status') or 'blocked').lower(),
                detail=str((coder_json or {}).get('summary') or (coder_json or {}).get('notes') or ''),
                pending_items=open_items,
            )
            if maybe_apply_pause_request(project_root, cfg, roles, run_meta, stage='verifier', loop=i):
                return

            write_handoff(
                project_root,
                roles['verifier'],
                i,
                "# Verifier Handoff\n\n"
                f"Goal: {dispatch_json.get('goal', '')}\n\n"
                f"Verifier focus:\n{pending_items_text(dispatch_json.get('verifier_focus') or [])}\n\n"
                f"Open items:\n{pending_items_text(open_items)}\n",
            )
            coder_status = str((coder_json or {}).get('status') or '').lower()
            if coder_status == 'blocked':
                detail = str((coder_json or {}).get('summary') or (coder_json or {}).get('notes') or 'Coder blockiert vor Verifier.')
                verifier_json = {
                    'loop': i,
                    'status': 'blocked',
                    'must_fix': ['Coder-Blocker beheben und danach erneut verifizieren.'],
                    'findings': [detail],
                    'risk_level': 'high',
                    'summary': f'Verifier uebersprungen, weil der Coder technisch blockiert war: {detail}',
                }
                verifier_raw = json.dumps(verifier_json, ensure_ascii=False, indent=2)
                append_protocol(project_root, 'system', f'verifier-skip-{i}', 'Verifier uebersprungen, da der Coder bereits blockiert war.')
            elif loop_resume_stage in ('dispatch', 'coder', 'verifier'):
                if parallel_mode and merged_parallel_tasks:
                    verifier_raw, verifier_json = run_parallel_verifier_queue(
                        verifier,
                        plan,
                        i,
                        roles,
                        project_root,
                        merged_parallel_tasks,
                        open_items,
                        warmup_profiles,
                        backlog_threshold=int(parallel_settings.get('verifierBacklogThreshold') or 2),
                        priority_enabled=bool(parallel_settings.get('verifierPriorityEnabled')),
                        previous_results=None,
                        verifier_fallback=verifier_fb,
                    )
                else:
                    if parallel_mode and not merged_parallel_tasks:
                        append_protocol(project_root, 'system', f'parallel-resume-fallback-{i}', 'Keine persistierten Parallel-Task-Artefakte fuer den Resume-Verifier gefunden; serialer Verifier-Fallback wird verwendet.')
                    verifier_raw, verifier_json = run_verifier_with_retry(
                        verifier,
                        plan,
                        i,
                        roles,
                        project_root,
                        dispatch_json,
                        coder_raw,
                        coder_json,
                        open_items,
                        warmup_profiles=warmup_profiles,
                        verifier_fallback=verifier_fb,
                    )
            else:
                verifier_raw = str(loop_cached_artifacts.get('verifier_raw') or '')
                verifier_json = loop_cached_artifacts.get('verifier_json')
                if not isinstance(verifier_json, dict):
                    append_protocol(project_root, 'system', f'loop-{i}-blocked', f'Resume moeglich, aber verifier_loop_{i}.json fehlt fuer Stage {loop_resume_stage}')
                    break
                append_protocol(project_root, 'system', f'loop-{i}-resume-verifier', f'Nutze vorhandenes Verifier-Ergebnis fuer Resume Stage {loop_resume_stage}')
            write_loop_artifacts(project_root, 'verifier_loop', i, verifier_raw, verifier_json)
            append_agent_log(project_root, 'verifier_live.log', f'LOOP {i}', verifier_raw)
            append_protocol(project_root, 'verifier', f'loop-{i}-review', json.dumps(verifier_json, ensure_ascii=False) if verifier_json else verifier_raw[:2500])
            record_resume_checkpoint(
                project_root,
                run_meta,
                i,
                'after_verifier',
                status=str((verifier_json or {}).get('status') or 'blocked').lower(),
                detail=str((verifier_json or {}).get('summary') or ''),
                pending_items=open_items,
                review_status=str((verifier_json or {}).get('status') or '').lower(),
            )
            if maybe_apply_pause_request(project_root, cfg, roles, run_meta, stage='review', loop=i):
                return

            # Extract blocked parallel tasks (conflicts) so boss can re-dispatch them
            _parallel_blocked = [
                t for t in ((coder_json or {}).get('parallelTasks') or [])
                if str(t.get('status') or '').lower() == 'blocked'
            ] if parallel_mode else []
            review_prompt = build_boss_review_prompt(
                plan,
                i,
                roles,
                project_root,
                dispatch_raw,
                coder_raw,
                verifier_raw,
                protocol_excerpt(project_root),
                open_items,
                parallel_blocked_tasks=_parallel_blocked or None,
            )
            review_prompts = [
                review_prompt,
                build_boss_review_prompt(
                    plan,
                    i,
                    roles,
                    project_root,
                    dispatch_raw,
                    coder_raw,
                    verifier_raw,
                    protocol_excerpt(project_root),
                    open_items,
                    ultra_compact=True,
                    parallel_blocked_tasks=_parallel_blocked or None,
                ),
            ]
            review_raw, review_json = run_boss_stage_with_policy(
                boss,
                project_root,
                roles['boss'],
                'review',
                i,
                review_prompts,
                boss_stage_timeouts(roles['boss'], 'review'),
                boss_fallback=boss_fallback_agent(cfg, project_root),
            )
            review_json = normalize_review_result(review_json, verifier_json, coder_json)
            write_loop_artifacts(project_root, 'boss_review', i, review_raw, review_json, aliases=('boss_loop',))
            append_agent_log(project_root, 'boss_live.log', f'LOOP {i} REVIEW', review_raw)
            append_protocol(project_root, 'boss', f'loop-{i}-review', json.dumps(review_json, ensure_ascii=False) if review_json else review_raw[:2500])

            if not review_json:
                record_resume_checkpoint(
                    project_root,
                    run_meta,
                    i,
                    'after_review',
                    status='blocked',
                    detail='Boss-Review lieferte kein parsebares JSON',
                    pending_items=loop_state.get('pending_items') or open_items,
                )
                append_protocol(project_root, 'system', f'loop-{i}-blocked', 'Boss-Review lieferte kein parsebares JSON')
                if auto_recover:
                    recovery_plan = plan_inline_auto_recovery(project_root, cfg, i, auto_recovery_counts)
                    if recovery_plan:
                        runtime_note = apply_inline_auto_recovery(project_root, i, recovery_plan, auto_recovery_counts)
                        loop_resume_stage_map[i] = str(recovery_plan.get('resumeStage') or 'dispatch')
                        loop_cached_artifacts_map[i] = dict(recovery_plan.get('cachedArtifacts') or {})
                        loop_state = dict(recovery_plan.get('seedLoopState') or loop_state)
                        save_loop_state(project_root, loop_state)
                        run_meta['runtimeActionNote'] = runtime_note[:200]
                        save_current_run(project_root, run_meta)
                        supervisor_snapshot(project_root, cfg=cfg, persist=True)
                        continue
                break

            loop_state = {
                'last_loop': i,
                'pending_items': collect_pending_items(dispatch_json, verifier_json, review_json),
                'history': (loop_state.get('history', []) + [{
                    'loop': i,
                    'coder': coder_used,
                    'dispatch_status': dispatch_status,
                    'coder_status': str((coder_json or {}).get('status', '')).lower(),
                    'verifier_status': str((verifier_json or {}).get('status', '')).lower(),
                    'review_status': str((review_json or {}).get('status', '')).lower(),
                }])[-20:],
            }
            save_loop_state(project_root, loop_state)
            record_resume_checkpoint(
                project_root,
                run_meta,
                i,
                'after_review',
                status=str((review_json or {}).get('status') or '').lower() or 'ok',
                detail=str((review_json or {}).get('summary') or (review_json or {}).get('decision') or ''),
                pending_items=loop_state.get('pending_items') or [],
                review_status=str((review_json or {}).get('status') or '').lower(),
            )

            review_status = str(review_json.get('status', '')).lower()
            if review_status == 'done':
                append_protocol(project_root, 'boss', f'loop-{i}-accepted', review_json.get('summary') or 'Projekt abgeschlossen')
                break
            if review_status == 'blocked':
                append_protocol(project_root, 'boss', f'loop-{i}-blocked', review_json.get('decision') or review_json.get('summary') or 'Boss meldet Blocker')
                if auto_recover:
                    recovery_plan = plan_inline_auto_recovery(project_root, cfg, i, auto_recovery_counts)
                    if recovery_plan:
                        runtime_note = apply_inline_auto_recovery(project_root, i, recovery_plan, auto_recovery_counts)
                        loop_resume_stage_map[i] = str(recovery_plan.get('resumeStage') or 'dispatch')
                        loop_cached_artifacts_map[i] = dict(recovery_plan.get('cachedArtifacts') or {})
                        loop_state = dict(recovery_plan.get('seedLoopState') or loop_state)
                        save_loop_state(project_root, loop_state)
                        run_meta['runtimeActionNote'] = runtime_note[:200]
                        save_current_run(project_root, run_meta)
                        supervisor_snapshot(project_root, cfg=cfg, persist=True)
                        continue
                break
            loop_resume_stage_map.pop(i, None)
            loop_cached_artifacts_map.pop(i, None)

            # Check for boss commands from the chat interface
            boss_cmd = _read_boss_commands(project_root)
            if boss_cmd:
                cmd_name = boss_cmd.get('command', '')
                if cmd_name == '/stop':
                    append_protocol(project_root, 'system', 'boss-command-stop', 'Stop-Kommando vom Boss-Chat empfangen')
                    break
                # For other commands (/run, /parallel), acknowledge they were received
                if cmd_name in ('/run', '/parallel', '/ask', '/status'):
                    chat_out = project_root / '.coder' / BOSS_CHAT_OUT_FILE
                    response = _apply_boss_command(boss_cmd, cfg, project_root)
                    chat_out.write_text(response + '\n', encoding='utf-8')

            i += 1

    finished_at = ts()
    set_state({
        'status': 'idle',
        'finished': finished_at,
        'projectRoot': str(project_root),
        'roles': roles,
        'runId': run_meta['runId'],
    })
    run_meta['status'] = 'finished'
    run_meta['finishedAt'] = finished_at
    save_current_run(project_root, run_meta)
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    for actor in {roles.get('boss'), roles.get('coder'), roles.get('verifier')}:
        if actor:
            watchdog_end(project_root, actor, 'run-finished', 'idle', detail='Run abgeschlossen')
    append_protocol(project_root, 'system', 'run-finished', 'Run abgeschlossen')
    log('run finished')
    print(f'Run abgeschlossen in: {project_root}')
    # Mark this agent/role combination as verified
    mark_combination_verified(roles)


def status() -> None:
    cfg = load_cfg()
    st = reconcile_runtime_state(cfg, repair=True)
    print_header('coder status')
    items=[(k, str(v)) for k,v in st.items()]
    print_kv('Session State', items if items else [('state','empty')])
    print_kv('Version', [('app', APP_VERSION), ('configVersion', str(cfg.get('configVersion') or '-')), ('stateVersion', str(st.get('stateVersion') or get_state().get('stateVersion') or '-'))])
    support = runtime_support_profile(cfg)
    print_kv('Support Path', [('label', str(support.get('label') or '-')), ('status', str(support.get('status') or '-')), ('notes', '; '.join(support.get('notes') or []) or '-')])
    pr = _configured_project_root(cfg, state=st)
    if pr.exists():
        snap = supervisor_snapshot(pr, cfg=cfg, persist=True)
        parallel = parallel_runtime_snapshot(pr, cfg)
        sup_state = snap.get('state') or {}
        print_kv(
            'Supervisor',
            [
                ('status', str(sup_state.get('status', 'idle'))),
                ('runId', str(sup_state.get('runId') or '-')),
                ('active', ', '.join(snap.get('activeActors') or []) or '-'),
                ('starting', ', '.join(snap.get('startingActors') or []) or '-'),
                ('slow', ', '.join(snap.get('slowActors') or []) or '-'),
                ('recovering', ', '.join(snap.get('recoveringActors') or []) or '-'),
                ('degraded', ', '.join(snap.get('degradedActors') or []) or '-'),
                ('stuck', ', '.join(snap.get('stuckActors') or []) or '-'),
                ('pauseRequested', str((snap.get('pause') or {}).get('requested') or False)),
                ('pauseReason', str((snap.get('pause') or {}).get('reason') or '-')),
                ('lastRecovery', str((snap.get('watchdog') or {}).get('lastRecovery') or '-')),
                ('lastDecision', str(((snap.get('recovery') or {}).get('lastDecision') or {}).get('action') or '-')),
                ('resumeable', str((snap.get('resume') or {}).get('resumeable') or False)),
                ('safePoint', str((snap.get('resume') or {}).get('safePoint') or '-')),
            ],
        )
        recommendation = recommend_runtime_recovery(pr, cfg=cfg)
        if recommendation.get('ok'):
            print_kv(
                'Recovery',
                [
                    ('action', str(recommendation.get('action') or '-')),
                    ('actor', str(recommendation.get('actor') or '-')),
                    ('loop', str(recommendation.get('loop') or '-')),
                    ('reason', str(recommendation.get('reason') or '-')),
                ],
            )
        parallel_items: list[tuple[str, str]] = [
            ('enabled', str(parallel.get('enabled') or False)),
            ('dynamicScaling', str(parallel.get('bossDynamicScaling') or False)),
            ('maxWorkersLimit', str(parallel.get('maxWorkersLimit') or 6)),
            ('allowFallbackAsWorker', str(parallel.get('allowFallbackAsWorker') or False)),
            ('maxWorkers', str(parallel.get('maxWorkers') or 1)),
        ]
        for w in parallel.get('workers') or []:
            wid = str(w.get('id') or w.get('workerId') or '?')
            wstatus = str(w.get('status') or 'idle')
            wagent = str(w.get('agent') or '-')
            wtask = str(w.get('taskId') or '-')
            parallel_items.append((wid, f"{wagent} | {wstatus} | task={wtask}"))
        parallel_items.append(('taskQueue', str(len(parallel.get('taskQueue') or []))))
        parallel_items.append(('verifierQueue', str(len(parallel.get('verifierQueue') or []))))
        print_kv('Parallel', parallel_items)


def logs(lines: int = 80) -> None:
    from .config import LOG
    if not LOG.exists():
        print('Keine Logs')
        return
    for l in LOG.read_text(encoding='utf-8', errors='ignore').splitlines()[-lines:]:
        print(l)




def agent_status(which: str, tail: int = 120) -> None:
    cfg = load_cfg()
    project_root = _configured_project_root(cfg)
    log_file = project_root / '.coder' / (f"{which}_live.log")
    print_header(f'agent-status: {which}', str(log_file))
    lines = tail_lines(log_file, tail)
    for l in lines:
        print(l)


def classify_provider_issue(detail: str) -> str:
    low = detail.lower()
    if 'missing minimax api key' in low or re.search(r'missing [a-z0-9_]+api[_-]?key', low):
        return 'missing api key'
    if 'not logged in' in low or 'please run /login' in low:
        return 'authentication failed'
    if '401' in low or 'unauthorized' in low or 'invalid api key' in low:
        return 'authentication failed'
    if '403' in low or 'forbidden' in low:
        return 'access denied'
    if '404' in low:
        return 'model or endpoint not found'
    if 'hit your limit' in low or 'resets ' in low:
        return 'rate limited or plan restricted'
    if 'include access to glm' in low or 'include access to model' in low:
        return 'model not included in current plan'
    if '429' in low and 'subscription' in low:
        return 'model not included in current plan'
    if '429' in low:
        return 'rate limited or plan restricted'
    if 'connection refused' in low or 'name or service not known' in low or 'temporary failure in name resolution' in low:
        return 'network or base-url issue'
    if 'timed out' in low or 'timeout' in low:
        return 'timeout'
    if 'not found' in low:
        return 'resource not found'
    return 'unknown provider error'


def provider_probe(agent: AgentSpec, workdir: Path) -> tuple[bool, str]:
    if agent.name not in ('minimax', 'zai', 'openrouter', 'kimi', 'grok', 'gemini') and not agent.provider_base_url:
        return True, 'n/a'
    if agent.name == 'minimax':
        try:
            from .adapters import build_env
            from .control_center.credentials import CredentialStatus, validate_credential_for_provider

            env = build_env(agent)
            api_key = (
                env.get('MINIMAX_API_KEY', '')
                or env.get('ANTHROPIC_AUTH_TOKEN', '')
                or env.get('ANTHROPIC_API_KEY', '')
            )
            if api_key:
                model = getattr(agent, 'model', '') or 'MiniMax-M2.7'
                result = validate_credential_for_provider('minimax', api_key, model=model)
                status = result.get('status')
                error = str(result.get('error') or '').strip()
                if status == CredentialStatus.VALID:
                    return True, 'credential validation ok'
                detail = error or str(getattr(status, 'value', status) or 'validation failed')
                return False, f"{classify_provider_issue(detail)} | {detail[:240]}"
        except (AttributeError, ValueError, TypeError) as e:
            logger.debug(f"Agent check error: {e}")
            pass
    if agent.name == 'zai':
        try:
            from .adapters import build_env
            from .control_center.credentials import CredentialStatus, validate_zai_model_access

            env = build_env(agent)
            api_key = env.get('ZAI_API_KEY', '') or env.get('OPENAI_API_KEY', '')
            model_name = agent.model or 'glm-4.7'
            if api_key:
                result = validate_zai_model_access(api_key, model_name)
                status = result.get('status')
                error = str(result.get('error') or '').strip()
                if result.get('model_supported') is False:
                    detail = error or f'model {model_name} not available for current plan'
                    return False, f"{classify_provider_issue(detail)} | {detail[:240]}"
                if status == CredentialStatus.VALID:
                    return True, 'credential validation ok'
                detail = error or str(getattr(status, 'value', status) or 'validation failed')
                return False, f"{classify_provider_issue(detail)} | {detail[:240]}"
        except (AttributeError, ValueError, TypeError) as e:
            logger.debug(f"Agent check error: {e}")
            pass
    try:
        out = run_agent(agent, 'Reply exactly: OK', workdir, timeout=60)
        snippet = out.strip().replace('\n', ' ')[:160]
        return True, snippet or 'OK'
    except Exception as e:
        detail = str(e)
        return False, f"{classify_provider_issue(detail)} | {detail[:240]}"


def doctor_suggestions(diagnostics: list[str], cfg: dict) -> list[str]:
    hints: list[str] = []
    for issue in diagnostics:
        if issue == 'workspace missing':
            hints.append('Workspace fehlt: `coder config --wizard` oder `coder setup --wizard` und gültigen Workspace setzen.')
        elif issue.startswith('invalid role.') or issue == 'all roles identical':
            hints.append('Rollen neu setzen: `coder config --wizard` und Boss/Coder/Verifier neu wählen.')
        elif issue.startswith('invalid fallback.coder='):
            hints.append('Coder-Fallback korrigieren: `coder config --wizard` und nur einen anderen coder-capable Agenten als gültigen Fallback setzen.')
        elif issue.startswith('agent.') and issue.endswith('.cmd missing'):
            agent = issue.split('.')[1]
            hints.append(f'CLI für `{agent}` fehlt: `coder update --wizard` oder Agent in `coder config --wizard` neu einrichten.')
        elif issue.startswith('agent.') and issue.endswith('.oauthReady false'):
            agent = issue.split('.')[1]
            hints.append(f'Login/API für `{agent}` erneuern: `coder config --wizard` und Zugangsdaten neu setzen.')
        elif issue.startswith('provider.minimax '):
            if 'model not included in current plan' in issue:
                hints.append('MiniMax-Modell wechseln: `coder config --wizard` und ein aktuell verfuegbares MiniMax-Modell aus der Setup-Liste waehlen.')
            else:
                hints.append('MiniMax prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im MiniMax-Schritt neu testen.')
        elif issue.startswith('provider.zai '):
            if 'model not included in current plan' in issue:
                hints.append('z.ai-Modell wechseln: `coder config --wizard` und `glm-4.7` statt `glm-5` wählen.')
            elif 'authentication failed' in issue or 'missing api key' in issue:
                hints.append('z.ai Zugang reparieren: `coder config --wizard` und API-Key im z.ai-Schritt neu setzen.')
            else:
                hints.append('z.ai prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im z.ai-Schritt neu testen.')
        elif issue.startswith('provider.openrouter '):
            hints.append('OpenRouter prüfen: `coder config --wizard` und Repo-URL/API-Key/Modell im OpenRouter-Schritt neu testen.')
        elif issue.startswith('provider.kimi '):
            hints.append('Kimi prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im Kimi-Schritt neu testen.')
        elif issue.startswith('provider.grok '):
            hints.append('Grok prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im Grok-Schritt neu testen.')
        elif issue.startswith('provider.gemini '):
            hints.append('Gemini prüfen: `coder config --wizard` und Base-URL/API-Key/Modell im Gemini-Schritt neu testen.')
        elif issue.startswith('provider.openai '):
            hints.append('OpenAI prüfen: `coder admin --setup` und fuer OpenAI gezielt OAuth oder API-Key neu einrichten; bei API-Key ein gueltiges Modell und den Key neu setzen.')
        elif issue.startswith('watchdog.') and issue.endswith(' slow'):
            hints.append('Agent läuft auffällig langsam: `coder tui` prüfen, ggf. Auto-Recovery mit `E` oder CLI `coder recover` nutzen.')
        elif issue.startswith('watchdog.'):
            hints.append('Watchdog prüfen: `coder status` oder `coder tui`; bei hängendem Boss ggf. `coder stop` und danach `coder code` neu starten.')
        elif issue == 'supervisor pause requested':
            hints.append('Pause ist angefordert: auf sicheren Stage-Übergang warten oder danach mit `coder resume` bzw. in der TUI `e` fortsetzen.')
        elif issue == 'support combination limited':
            hints.append('Kombination ist als Advanced Path eingestuft: bevorzugt den Stable Path aus README/Support-Matrix verwenden.')
        elif issue == 'support combination experimental':
            hints.append('Kombination ist nur experimentell freigegeben: wenn möglich auf einen offiziellen Stable Path zurückwechseln.')
        elif issue.startswith('supervisor.recover suggest '):
            hints.append('Supervisor-Empfehlung ausführen: `coder recover` oder direkt in der TUI `E` für Auto-Recovery nutzen.')
        elif issue.startswith('config missing'):
            hints.append('Grundsetup ausführen: `coder setup --wizard`.')
        elif issue.startswith('parallel.worker.') and issue.endswith('not in agents'):
            agent = issue.split('.')[2].split(' ')[0]
            hints.append(f'Parallel-Worker `{agent}` ist kein eingerichteter Agent: `coder config --wizard` und Worker-Pool anpassen oder Agent einrichten.')
        elif issue == 'parallel.enabled but no workers configured':
            hints.append('Parallelbetrieb aktiviert aber kein Worker-Pool definiert: `coder config --wizard` und Parallel-Coder-Pool konfigurieren.')

    deduped: list[str] = []
    for hint in hints:
        if hint not in deduped:
            deduped.append(hint)
    if not deduped and cfg.get('lastProjectFile'):
        deduped.append('Wenn die Projektstruktur fehlt: `coder init --wizard` oder `coder init <Projekt.md>` erneut ausführen.')
    return deduped


def doctor_exit_code(issues: list[str], warnings: list[str]) -> int:
    if issues:
        return 2
    if warnings:
        return 1
    return 0



def doctor(fix: bool = False, repair: bool = False, dry_run: bool = False) -> int:
    # Sync CC → config so doctor sees ALL configured agents (gemini, kimi, etc.)
    try:
        from .control_center.bridge import sync_cc_to_config
        sync_cc_to_config()
    except (ImportError, ModuleNotFoundError) as e:
        logger.warning(f"Bridge import error: {e}")
        pass
    cfg = load_cfg()
    print('# coder doctor')
    print(f'app.version: {APP_VERSION}')
    print(f'config.version: {cfg.get("configVersion") or "-"}')
    issues: list[str] = []
    warnings: list[str] = []
    actions: list[str] = []

    if not cfg:
        issues.append('config missing (~/.coder/config.json)')
        print('FAIL: config missing (~/.coder/config.json). Run: coder setup --wizard')
        return doctor_exit_code(issues, warnings)

    runtime_state = reconcile_runtime_state(cfg, repair=fix)
    print(f"runtime.status: {runtime_state.get('status', 'idle')}")
    if runtime_state.get('staleRuntime'):
        warnings.append(f"stale runtime recovered: {runtime_state.get('staleReason', '-')}")

    workspace = _configured_workspace_root(cfg)
    print(f"workspace: {workspace} | {'OK' if workspace.exists() else 'MISSING'}")
    if not workspace.exists():
        issues.append('workspace missing')
        if fix:
            workspace.mkdir(parents=True, exist_ok=True)
            actions.append(f'created workspace {workspace}')

    roles = cfg.get('roles', {})
    for rk in ['boss','coder','verifier']:
        print(f'role.{rk}: {roles.get(rk)}')
    support = runtime_support_profile(cfg)
    print(f"support.path: {support.get('label') or '-'}")
    print(f"support.status: {support.get('status') or '-'}")
    role_issue = role_validation_error(roles, cfg.get('agents', {}))
    if role_issue:
        issues.append(role_issue)
    if support.get('status') == 'limited':
        warnings.append('support combination limited')
    elif support.get('status') == 'experimental':
        warnings.append('support combination experimental')
    fallbacks = cfg.get('fallbacks', {})
    for fk in ['boss', 'coder', 'verifier']:
        fb_val = fallbacks.get(fk)
        print(f'fallback.{fk}: {fb_val or "-"}')
        if fb_val and fb_val not in cfg.get('agents', {}):
            issues.append(f'invalid fallback.{fk}={fb_val}')
        elif fb_val:
            fb_agent = cfg.get('agents', {}).get(fb_val, {})
            fb_roles = fb_agent.get('roles') or []
            if fb_roles and fk not in fb_roles:
                warnings.append(f'fallback.{fk}={fb_val} agent not listed for role {fk}')

    agents = cfg.get('agents', {})
    for name in configured_agents(cfg):
        a = agents.get(name, {})
        cmd = a.get('cmd')
        yf = a.get('yoloFlags','')
        permission_mode = a.get('permissionMode', '')
        model = a.get('model', DEFAULT_CLAUDE_MODEL if name == 'claude' else '')
        avail = subprocess.call(['bash','-lc', f'command -v {cmd} >/dev/null 2>&1']) == 0 if cmd else False
        line = (
            f"agent.{name}: cmd={cmd} | model={model or '-'} | available={avail} "
            f"| permissionMode={permission_mode or '-'} | yoloFlags={yf!r} | oauthReady={a.get('oauthReady')}"
        )
        if name == 'claude':
            dangerous_skip = bool(a.get('allowDangerouslySkipPermissions')) or '--dangerously-skip-permissions' in str(yf)
            runner_user = str(a.get('claudeRunnerUser') or detect_claude_runner_user(str(cmd or '')) or '-')
            line += f" | dangerousSkip={dangerous_skip} | runnerUser={runner_user}"
            if dangerous_skip and runner_user in ('', '-'):
                warnings.append('claude dangerous autonomy configured without detected runner user')
        print(line)
        if not cmd:
            issues.append(f'agent.{name}.cmd missing')
        if not a.get('oauthReady', False):
            issues.append(f'agent.{name}.oauthReady false')
        provider_label = str(a.get('ccProviderId') or a.get('profile') or name)
        should_probe_provider = bool(a.get('providerBaseUrl')) or provider_label in ('minimax', 'zai', 'openrouter', 'kimi', 'grok', 'gemini', 'openai')
        if should_probe_provider and cmd:
            ok, detail = provider_probe(agent_from_name(cfg, name), workspace if workspace.exists() else Path('/tmp'))
            print(f'provider.{provider_label}: {"OK" if ok else "FAIL"} | {detail}')
            if not ok:
                issues.append(f'provider.{provider_label} {detail}')

    # Parallel config validation
    parallel_cfg = normalize_parallel_config(cfg).get('parallel', {})
    parallel_enabled = bool(parallel_cfg.get('enabled'))
    dynamic_scaling = bool(parallel_cfg.get('bossDynamicScaling', True))
    max_limit = int(parallel_cfg.get('maxWorkersLimit') or 6)
    allow_fallback_worker = bool(parallel_cfg.get('allowFallbackAsWorker', False))
    fallback_policy = str(parallel_cfg.get('fallbackWorkerPolicy') or 'explicit')
    parallel_max = int(parallel_cfg.get('maxWorkers') or 1)
    parallel_workers_cfg = list(parallel_cfg.get('workers') or [])
    print(f"parallel.enabled: {parallel_enabled}")
    print(f"parallel.bossDynamicScaling: {dynamic_scaling}")
    print(f"parallel.maxWorkersLimit: {max_limit}")
    print(f"parallel.allowFallbackAsWorker: {allow_fallback_worker} (policy={fallback_policy})")
    print(f"parallel.maxWorkers: {parallel_max}")
    parallel_agent_names: list[str] = []
    for item in parallel_workers_cfg:
        if isinstance(item, dict):
            aname = str(item.get('agent') or '').strip().lower()
        else:
            aname = str(item).strip().lower()
        if aname:
            parallel_agent_names.append(aname)
    if parallel_agent_names:
        print(f"parallel.workers: {', '.join(parallel_agent_names)}")
    if parallel_enabled:
        if not parallel_agent_names and not dynamic_scaling:
            warnings.append('parallel.enabled but no workers configured (and dynamic scaling disabled)')
        for aname in parallel_agent_names:
            if aname not in agents:
                issues.append(f'parallel.worker.{aname} not in agents')
        if max_limit > 8:
            warnings.append(f'parallel.maxWorkersLimit={max_limit} exceeds recommended maximum of 8')
    if allow_fallback_worker and not fallbacks.get('coder'):
        warnings.append('parallel.allowFallbackAsWorker enabled but no fallback coder configured')

    pr = _configured_project_root(cfg)
    print(f"lastProjectRoot: {pr} | {'OK' if pr.exists() else 'MISSING'}")
    if pr.exists():
        supervisor = supervisor_snapshot(pr, cfg=cfg, persist=True)
        print(f"supervisor.status: {supervisor.get('state', {}).get('status', 'idle')}")
        print(f"supervisor.resumeable: {supervisor.get('resume', {}).get('resumeable', False)}")
        print(f"supervisor.safePoint: {supervisor.get('resume', {}).get('safePoint', '-')}")
        proto_files = protocol_paths(pr)
        proto = proto_files[-1] if proto_files else protocol_path(pr)
        c_log = pr / '.coder' / 'coder_live.log'
        v_log = pr / '.coder' / 'verifier_live.log'
        w_snap = supervisor
        print(f"protocol: {proto} | {'OK' if proto_files else 'MISSING'} | files={len(proto_files)}")
        print(f"coder_log: {c_log} | {'OK' if c_log.exists() else 'MISSING'}")
        print(f"verifier_log: {v_log} | {'OK' if v_log.exists() else 'MISSING'}")
        print(f"supervisor.active: {', '.join(w_snap['activeActors']) if w_snap['activeActors'] else '-'}")
        print(f"supervisor.starting: {', '.join(w_snap.get('startingActors', [])) if w_snap.get('startingActors') else '-'}")
        print(f"supervisor.slow: {', '.join(w_snap.get('slowActors', [])) if w_snap.get('slowActors') else '-'}")
        print(f"supervisor.recovering: {', '.join(w_snap['recoveringActors']) if w_snap['recoveringActors'] else '-'}")
        print(f"supervisor.degraded: {', '.join(w_snap['degradedActors']) if w_snap['degradedActors'] else '-'}")
        print(f"supervisor.stuck: {', '.join(w_snap['stuckActors']) if w_snap['stuckActors'] else '-'}")
        print(f"supervisor.pauseRequested: {(w_snap.get('pause') or {}).get('requested', False)}")
        if (w_snap.get('pause') or {}).get('reason'):
            print(f"supervisor.pauseReason: {(w_snap.get('pause') or {}).get('reason')}")
        if (w_snap.get('watchdog') or {}).get('lastRecovery'):
            print(f"supervisor.lastRecovery: {(w_snap.get('watchdog') or {}).get('lastRecovery')}")
        last_decision = (w_snap.get('recovery') or {}).get('lastDecision') or {}
        if last_decision:
            print(f"supervisor.lastDecision: {last_decision.get('actor', '-')} | {last_decision.get('action', '-')} | {last_decision.get('outcome', '-')}")
        recommendation = recommend_runtime_recovery(pr, cfg=cfg)
        if recommendation.get('ok'):
            print(f"supervisor.recommendedAction: {recommendation.get('action', '-')} | actor={recommendation.get('actor') or '-'} | loop={recommendation.get('loop') or '-'}")
            print(f"supervisor.recommendedReason: {recommendation.get('reason') or '-'}")
        if not proto_files:
            warnings.append(f'missing protocol: {proto}')
        if not c_log.exists():
            warnings.append(f'missing coder_log: {c_log}')
        if not v_log.exists():
            warnings.append(f'missing verifier_log: {v_log}')
        for actor in w_snap['stuckActors']:
            issues.append(f'watchdog.{actor} stuck')
        if (w_snap.get('pause') or {}).get('requested'):
            warnings.append('supervisor pause requested')
        for actor in w_snap.get('slowActors', []):
            warnings.append(f'watchdog.{actor} slow')
        for actor in w_snap.get('degradedActors', []):
            warnings.append(f'watchdog.{actor} degraded')
        if recommendation.get('ok'):
            warnings.append(f"supervisor.recover suggest {recommendation.get('action')} actor={recommendation.get('actor') or '-'} loop={recommendation.get('loop') or '-'}")
        if fix:
            (pr / '.coder').mkdir(exist_ok=True)
            if not proto_files:
                proto.write_text(f"\n## [{ts()}] system | doctor-fix\nCreated missing protocol file\n", encoding='utf-8')
                actions.append(f'created {proto}')
            if not c_log.exists():
                c_log.touch(); actions.append(f'created {c_log}')
            if not v_log.exists():
                v_log.touch(); actions.append(f'created {v_log}')
            if w_snap['stuckActors']:
                data = load_watchdog(pr)
                for actor in w_snap['stuckActors']:
                    if actor in data.get('actors', {}):
                        data['actors'][actor]['status'] = 'stuck'
                        data['actors'][actor]['detail'] = 'doctor --fix markierte stale watchdog state'
                save_watchdog(pr, data)
                actions.append(f'watchdog stale actors marked stuck: {", ".join(w_snap["stuckActors"])}')

    tmux_alive = has_tmux() and subprocess.call(['tmux','has-session','-t', BOSS_SESSION], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0
    print(f"boss_session({BOSS_SESSION}): {'RUNNING' if tmux_alive else 'STOPPED'}")

    # --- AI Control Center checks ---
    try:
        from .control_center.registry import (
            is_control_center_initialized, CC_BASE, CC_CONFIG,
            CC_PROVIDERS, CC_SUBSCRIPTIONS, CC_AGENTS,
        )
        from .control_center.credentials import MASTER_KEY_FILE, SECRETS_FILE as CC_SECRETS_FILE
        from .control_center.setup import get_system_mode, SystemMode

        cc_init = is_control_center_initialized()
        print(f"cc.initialized: {cc_init}")

        if cc_init:
            mode = get_system_mode()
            print(f"cc.systemMode: {mode.value}")
            if mode == SystemMode.BLOCKED:
                issues.append('cc.systemMode BLOCKED — Provider/Subscriptions/Agents fehlen')
            elif mode == SystemMode.DEGRADED:
                warnings.append('cc.systemMode DEGRADED — Credentials fehlen oder ungueltig')

            # Fernet master key
            if MASTER_KEY_FILE.exists():
                key_perms = oct(MASTER_KEY_FILE.stat().st_mode)[-3:]
                print(f"cc.masterKey: vorhanden (perms={key_perms})")
                if key_perms != '600':
                    warnings.append(f'cc.masterKey permissions {key_perms} (erwartet: 600)')
            else:
                warnings.append('cc.masterKey fehlt — wird bei naechster Credential-Operation erzeugt')
                print("cc.masterKey: FEHLT")

            # Secrets file
            if CC_SECRETS_FILE.exists():
                sec_perms = oct(CC_SECRETS_FILE.stat().st_mode)[-3:]
                print(f"cc.secrets: vorhanden (perms={sec_perms})")
                if sec_perms != '600':
                    warnings.append(f'cc.secrets permissions {sec_perms} (erwartet: 600)')
                # Verify encryption
                try:
                    import json as _json
                    from .control_center.credentials import _ENCRYPTED_PREFIX
                    sec_data = _json.loads(CC_SECRETS_FILE.read_text(encoding='utf-8'))
                    if isinstance(sec_data, dict) and isinstance(sec_data.get('credentials'), list):
                        entries = [entry for entry in sec_data.get('credentials', []) if isinstance(entry, dict)]
                    elif isinstance(sec_data, dict):
                        entries = []
                        for name, entry in sec_data.items():
                            if isinstance(entry, dict):
                                item = dict(entry)
                                item.setdefault('name', name)
                                entries.append(item)
                            else:
                                entries.append({'name': name, 'secret_value': str(entry)})
                    else:
                        entries = []
                    plaintext_keys = []
                    for idx, entry in enumerate(entries, start=1):
                        val = str(entry.get('secret_value', '') or '')
                        if val and not val.startswith(_ENCRYPTED_PREFIX):
                            name = (
                                str(entry.get('name') or '')
                                or str(entry.get('id') or '')
                                or str(entry.get('provider_id') or '')
                                or f'credential-{idx}'
                            )
                            plaintext_keys.append(name)
                    if plaintext_keys:
                        issues.append(f'cc.secrets UNENCRYPTED: {", ".join(plaintext_keys)}')
                        print(f"cc.secrets.encrypted: FAIL ({len(plaintext_keys)} Klartext)")
                    else:
                        print(f"cc.secrets.encrypted: OK ({len(entries)} Eintraege)")
                except Exception:
                    print("cc.secrets.encrypted: parse error")
            else:
                print("cc.secrets: keine Secrets gespeichert")

            # Registry files
            for label, path in [('providers', CC_PROVIDERS), ('subscriptions', CC_SUBSCRIPTIONS), ('agents', CC_AGENTS)]:
                if path.exists():
                    try:
                        import json as _json
                        payload = _json.loads(path.read_text(encoding='utf-8'))
                        if isinstance(payload, dict) and isinstance(payload.get(label), list):
                            count = len(payload.get(label, []))
                        elif isinstance(payload, list):
                            count = len(payload)
                        elif isinstance(payload, dict):
                            count = len(payload)
                        else:
                            count = 0
                        print(f"cc.{label}: {count} Eintraege")
                    except Exception:
                        print(f"cc.{label}: parse error")
                        warnings.append(f'cc.{label} parse error')
                else:
                    print(f"cc.{label}: FEHLT")
                    if label != 'subscriptions':
                        warnings.append(f'cc.{label} fehlt')

            # CC config sync status
            if cfg.get('_cc_synced'):
                print("cc.configSync: OK")
            else:
                warnings.append('cc.configSync ausstehend — naechster coder code synchronisiert automatisch')
                print("cc.configSync: ausstehend")
        else:
            issues.append('AI Control Center nicht eingerichtet — coder admin ausfuehren')
    except ImportError:
        print("cc: Modul nicht verfuegbar")

    if fix and actions:
        print('FIX actions:')
        for a in actions:
            print('-', a)

    hints = doctor_suggestions(issues + warnings, cfg)
    if hints:
        print('HINTS:')
        for hint in hints:
            print('-', hint)
    if warnings:
        print('WARNINGS:')
        for warning in warnings:
            print('-', warning)

    # --repair: ask Boss agent for a repair plan based on diagnostics
    if repair:
        boss = agent_from_cfg(cfg, 'boss')
        diag = {
            'issues': issues,
            'workspace': str(workspace),
            'lastProjectRoot': str(pr),
            'roles': roles,
            'agents': agents,
        }
        prompt = (
            'Du bist der Boss. Analysiere diese Diagnose und liefere NUR JSON mit Schema '            '{"summary":string,"repairs":["bash command"],"notes":string}. '            'Kommandos sollen lokal sicher sein (mkdir/touch/ln/sed/git etc). Keine destruktiven Kommandos.\n\n'
            + json.dumps(diag, ensure_ascii=False, indent=2)
        )
        try:
            repair_root = pr if pr.exists() else (workspace if workspace.exists() else Path('/tmp'))
            out = run_agent(boss, prompt, repair_root, timeout=900)
            parsed = extract_json(out)
            print('REPAIR analysis:')
            print(out[:1200])
            if parsed and isinstance(parsed.get('repairs'), list):
                (pr / '.coder').mkdir(exist_ok=True)
                (pr / '.coder' / 'doctor_repair.json').write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding='utf-8')
                planned = []
                for cmd in parsed['repairs']:
                    if not isinstance(cmd, str) or not cmd.strip():
                        continue
                    # basic safety filter
                    banned = [' rm -rf /', 'mkfs', 'dd if=', 'shutdown', 'reboot']
                    if any(b in f' {cmd} ' for b in banned):
                        print(f'SKIP unsafe repair cmd: {cmd}')
                        continue
                    planned.append(cmd)

                if dry_run:
                    print('REPAIR dry-run commands:')
                    for c in planned:
                        print('-', c)
                else:
                    for c in planned:
                        subprocess.run(['bash', '-lc', c], cwd=str(repair_root), check=False)
                    print('REPAIR executed suggested commands (where safe).')
        except Exception as e:
            print(f'REPAIR failed: {e}')

    rc = doctor_exit_code(issues, warnings)
    if rc == 0:
        label = 'OK'
    elif rc == 1:
        label = 'WARN'
    else:
        label = 'FAIL'
    print(f'RESULT: {label} (exit={rc})')
    return rc




def dashboard(tail: int = 40) -> None:
    cfg = load_cfg()
    print_header('coder dashboard', 'Live-ish project overview')
    if not cfg:
        print('No config. Run: coder setup --wizard')
        return
    pr = _configured_project_root(cfg)
    agents = cfg.get('agents', {})
    print_agent_table(agents)
    proto = protocol_path(pr)
    print_kv('Project', [('Root', str(pr)), ('Protocol', str(proto))])
    print('\n--- coder log ---')
    for l in tail_lines(pr/'.coder'/'coder_live.log', tail):
        print(l)
    print('\n--- verifier log ---')
    for l in tail_lines(pr/'.coder'/'verifier_live.log', tail):
        print(l)

def boss_chat(project_root: Path | None = None) -> None:
    """Start an interactive boss-chat session as the Copilot.

    The boss runs in a dedicated tmux session (coder-boss-chat) and communicates
    via chat files:
    - .coder/boss_chat_in.md  : user input (read by boss)
    - .coder/boss_chat_out.md : boss output (read by TUI)
    - .coder/boss_commands.md : control commands (read by run loop)

    The TUI (run_boss_chat_tui) provides the chat interface.
    """
    cfg = load_cfg()
    if not cfg:
        raise SystemExit('Bitte zuerst: coder setup --wizard')

    if project_root is None:
        project_root = _configured_project_root(cfg)

    # Create .coder directory and chat files
    coder_dir = project_root / '.coder'
    coder_dir.mkdir(parents=True, exist_ok=True)

    roles = cfg.get('roles', {})

    # Check for existing Projekt.md or Projekt-Plan.md
    projekt_md_path = project_root / 'Projekt.md'
    plan_path = project_root / 'Projekt-Plan.md'
    has_projekt_md = projekt_md_path.exists()
    has_plan = plan_path.exists()

    state_file = coder_dir / 'boss_chat_state.json'
    chat_in = coder_dir / BOSS_CHAT_IN_FILE
    chat_out = coder_dir / BOSS_CHAT_OUT_FILE
    chat_cmds = coder_dir / BOSS_CMDS_FILE
    chat_history = coder_dir / BOSS_CHAT_HISTORY_FILE
    shutdown_file = coder_dir / 'boss_chat_shutdown'

    pid_file = coder_dir / 'boss_chat.pid'

    if pid_file.exists():
        try:
            existing_pid = int(pid_file.read_text(encoding='utf-8', errors='ignore').strip())
            os.kill(existing_pid, 0)
            print(f'BOSS-CHAT laeuft bereits (PID {existing_pid}) fuer {project_root}')
            return
        except Exception:
            logger.debug("Stale boss-chat PID file detected, removing %s", pid_file)
            try:
                pid_file.unlink()
            except Exception:
                logger.debug("Failed to remove stale boss-chat PID file %s", pid_file, exc_info=True)

    if not chat_in.exists():
        chat_in.write_text('', encoding='utf-8')
    if not chat_out.exists():
        chat_out.write_text('', encoding='utf-8')
    if not chat_cmds.exists():
        chat_cmds.write_text('', encoding='utf-8')
    if shutdown_file.exists():
        shutdown_file.unlink()

    pid_file.write_text(str(os.getpid()), encoding='utf-8')

    # Generate initial greeting message
    if has_projekt_md:
        initial_message = """Hallo! Ich bin dein Projekt-Copilot.

Ich sehe, du hast bereits eine Projekt.md Datei. Das ist super!

Ich werde:
1. Deine Projekt.md analysieren
2. Dir gezielte Rückfragen stellen, falls etwas unklar ist
3. Eine konkrete Struktur und Arbeitspakete vorschlagen
4. Bei deiner Zustimmung die Umsetzung starten

Lass uns loslegen! Was möchtest du als erstes tun?
- Soll ich die Projekt.md analysieren und einen Plan erstellen?
- Oder hast du spezifische Fragen zum Projekt?

Beschreibe kurz, worum es geht, und ich mache dir einen Vorschlag."""
    elif has_plan:
        initial_message = """Hallo! Ich bin dein Projekt-Copilot.

Ich sehe, es gibt bereits einen Projekt-Plan.md. 

Ich kann:
1. Den bestehenden Plan analysieren
2. Offene Punkte identifizieren
3. Die nächsten Arbeitsschritte vorschlagen

Was möchtest du tun?
- Soll ich den aktuellen Stand analysieren?
- Oder direkt mit der Umsetzung weitermachen?

Gib mir kurz Bescheid, dann geht's los!"""
    else:
        initial_message = """Hallo! Ich bin dein Projekt-Copilot.

Ich sehe, du startest ein **neues Projekt** ohne Projekt.md - das ist perfekt!

Gemeinsam werden wir Schritt für Schritt dein Projekt planen und umsetzen:

**Phase 1: Anforderungen verstehen**
Ich stelle dir gezielte Rückfragen, damit wir alles klären.

**Phase 2: Struktur planen**
Ich schlage dir eine konkrete Projektstruktur vor.

**Phase 3: Arbeitspakete definieren**
Wir zerlegen das Projekt in umsetzbare Schritte.

**Phase 4: Umsetzung**
Meine Coder-Agents implementieren alles.

---

**Lass uns starten!**

Beschreibe mir kurz:
- Was möchtest du bauen?
- Welche Sprache/Technologie bevorzugst du? (z.B. Python, Node.js, Go, Rust)
- Was ist das wichtigste Feature?

Oder sag einfach: "Ich möchte eine [Web-App/API/Tool] die [Funktion]"

Ich stelle dann Rückfragen, bis alles klar ist. 🚀"""

    if not state_file.exists():
        chat_state = {
            'phase': 'initial',
            'collected_requirements': {},
            'proposed_structure': None,
            'work_packages': [],
            'user_confirmed': False,
            'message_count': 0,
            'has_projekt_md': has_projekt_md,
            'has_plan': has_plan
        }
        state_file.write_text(json.dumps(chat_state, indent=2, ensure_ascii=False), encoding='utf-8')

    if not chat_history.exists() or not chat_history.read_text(encoding='utf-8', errors='ignore').strip():
        append_boss_chat_history(project_root, 'Boss', initial_message)
        chat_out.write_text(initial_message + '\n', encoding='utf-8')

    # Start the background polling agent
    _start_boss_chat_agent(project_root, cfg, roles)

    print(f"\n{'=' * 60}")
    print("BOSS-CHAT gestartet (Python Polling Agent)")
    print(f"Workspace: {project_root}")
    print("=" * 60)
    if not has_projekt_md and not has_plan:
        print("NEUES PROJEKT erkannt - Starte interaktive Projektplanung")
        print("Der Boss wird dir jetzt Rückfragen stellen.")
    else:
        print("BESTEHENDES PROJEKT erkannt - Analysiere Projektstand")
    print("=" * 60)
    print("Druecke [o] in der TUI um den Chat zu oeffnen.")
    print("=" * 60)

    # Keep alive - wait for shutdown signal
    shutdown_file.write_text('', encoding='utf-8')  # Create empty file
    try:
        while True:
            time.sleep(1)
            if shutdown_file.exists():
                # Check if shutdown was requested
                content = shutdown_file.read_text(encoding='utf-8', errors='ignore').strip()
                if content == 'shutdown':
                    break
    except KeyboardInterrupt:
        pass  # Let finally handle cleanup
    finally:
        _stop_boss_chat_agent()
        if shutdown_file.exists():
            shutdown_file.unlink()
        if pid_file.exists():
            try:
                pid_file.unlink()
            except Exception:
                logger.debug("Failed to remove boss-chat PID file during shutdown", exc_info=True)


def open_boss_chat_session(cfg: dict, project_root: Path, roles: dict, system_prompt: str, chat_in: Path, chat_out: Path) -> None:
    """Open a tmux session with the boss agent in chat mode.

    The boss reads from chat_in and writes responses to chat_out.
    """
    if not has_tmux():
        print('tmux nicht gefunden - Boss-Chat nicht verfuegbar.')
        return

    boss = agent_from_cfg(cfg, 'boss', project_root=project_root)

    # Write the LIVE_CHAT_INSTRUCTION that tells the boss how to operate
    live_chat_instr = f"""# BOSS CHAT MODE

{system_prompt}

## PERSISTENT STATE

After each user message:
1. Read {chat_in.name} to see user input
2. Write your response to {chat_out.name}
3. If user sent a command (/run, /parallel, /stop), ALSO write it to boss_commands.md

Start now by greeting the user and asking what they want to work on today!
"""

    # Create a workspace directory for the chat
    chat_workspace = project_root / '.coder' / 'chat_workspace'
    chat_workspace.mkdir(parents=True, exist_ok=True)
    (chat_workspace / 'Coder').mkdir(parents=True, exist_ok=True)
    (chat_workspace / 'Verifier').mkdir(parents=True, exist_ok=True)

    # Write the live instruction
    instr_path = chat_workspace / 'Coder' / 'LIVE_CHAT_INSTRUCTION.md'
    instr_path.write_text(live_chat_instr, encoding='utf-8')

    # Build boss command
    cmd = build_cmd(boss)

    # Build the tmux command - boss runs with the chat instruction
    tmux_cmd = ' '.join([subprocess.list2cmdline([c]) if ' ' in c else c for c in cmd])

    # Kill any existing chat session first
    subprocess.run(['tmux', 'kill-session', '-t', BOSS_CHAT_SESSION], check=False)

    # Create new detached session
    subprocess.run(
        ['tmux', 'new-session', '-d', '-A', '-s', BOSS_CHAT_SESSION, '-c', str(project_root), tmux_cmd],
        check=False
    )

    print(f"\n{'=' * 60}")
    print(f"BOSS-CHAT gestartet (Session: {BOSS_CHAT_SESSION})")
    print(f"Workspace: {project_root}")
    print("=" * 60)
    print("Druecke [B] in der TUI um den Chat zu oeffnen.")
    print("Der Boss ist bereit fuer Fragen und Anweisungen.")
    print("=" * 60)


def _read_boss_commands(project_root: Path) -> dict | None:
    """Read pending boss commands from .coder/boss_commands.md.

    Returns None if no command, otherwise dict with keys:
    - command: 'run', 'parallel', 'stop', 'ask', 'status'
    - args: remaining arguments
    """
    cmds_path = project_root / '.coder' / BOSS_CMDS_FILE
    if not cmds_path.exists():
        return None

    content = cmds_path.read_text(encoding='utf-8', errors='ignore').strip()
    if not content:
        return None

    # Parse the first line as the command
    lines = content.splitlines()
    if not lines:
        return None

    first_line = lines[0].strip()
    if not first_line:
        return None

    # Clear the file after reading
    cmds_path.write_text('', encoding='utf-8')

    # Parse command
    parts = first_line.split()
    if not parts:
        return None

    cmd = parts[0].lower()
    args = parts[1:] if len(parts) > 1 else []

    return {'command': cmd, 'args': args, 'raw': first_line}


def _apply_boss_command(cmd: dict, cfg: dict, project_root: Path) -> str:
    """Apply a boss command and return a status message."""
    command = cmd.get('command', '')
    args = cmd.get('args', [])

    if command == '/stop':
        from .orchestrator_process import stop_active_run
        result = stop_active_run(project_root, stop_boss=True)
        return f"Stop signaled. PIDs killed: {result.get('killedPids', [])}"

    if command == '/run':
        loops = int(args[0]) if args and args[0].isdigit() else 3
        return f"/run {loops} - starting run loop..."

    if command == '/parallel':
        max_p = int(args[0]) if args and args[0].isdigit() else 2
        workers = args[1] if len(args) > 1 else ''
        return f"/parallel {max_p} workers={workers} - starting parallel run..."

    if command == '/ask':
        question = ' '.join(args)
        return f"Boss fragt: {question}"

    if command == '/status':
        state = get_state()
        status = state.get('status', 'unknown')
        return f"Status: {status}"

    return f"Unbekanntes Kommando: {command}"


def write_boss_chat_in(project_root: Path, user_input: str) -> None:
    """Write user input to the chat input file for the boss to read."""
    chat_in = project_root / '.coder' / BOSS_CHAT_IN_FILE
    chat_in.write_text(user_input, encoding='utf-8')


def read_boss_chat_out(project_root: Path) -> str:
    """Read the latest boss output from the chat out file."""
    chat_out = project_root / '.coder' / BOSS_CHAT_OUT_FILE
    if not chat_out.exists():
        return ''
    return chat_out.read_text(encoding='utf-8', errors='ignore')


def append_boss_chat_history(project_root: Path, role: str, message: str) -> None:
    """Append a message to the persistent chat history."""
    history_file = project_root / '.coder' / BOSS_CHAT_HISTORY_FILE
    timestamp = __import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    lines = [line.rstrip() for line in message.splitlines() if line.strip()]
    if not lines:
        return
    with history_file.open('a', encoding='utf-8') as handle:
        for line in lines:
            handle.write(f'[{timestamp}] {role}: {line}\n')


def _build_boss_chat_context(project_root: Path, roles: dict) -> str:
    """Build context for the Boss from recent logs and protocol.

    Returns a string with recent activity summary for the Boss to use as context.
    """
    context_parts = []

    # Recent agent logs (last entries from boss, coder, verifier logs)
    for log_name in ['boss_live.log', 'coder_live.log', 'verifier_live.log']:
        log_path = project_root / '.coder' / log_name
        if log_path.exists():
            content = log_path.read_text(encoding='utf-8', errors='ignore')
            # Get last 1500 chars to get recent activity
            if len(content) > 1500:
                content = '...[letzte eintraege]...\n' + content[-1500:]
            if content.strip():
                context_parts.append(f"## {log_name}\n{content.strip()}\n")

    # Recent protocol entries
    proto_path = project_root / '.coder' / 'Projekt-Plan.md'
    if proto_path.exists():
        content = proto_path.read_text(encoding='utf-8', errors='ignore')
        # Get last 2000 chars
        if len(content) > 2000:
            content = '...[letzte eintraege]...\n' + content[-2000:]
        if content.strip():
            context_parts.append(f"## Projekt-Plan (letzte eintraege)\n{content.strip()}\n")

    # Chat history (last 20 entries)
    history_path = project_root / '.coder' / BOSS_CHAT_HISTORY_FILE
    if history_path.exists():
        content = history_path.read_text(encoding='utf-8', errors='ignore')
        lines = content.strip().splitlines()
        if len(lines) > 20:
            lines = lines[-20:]
        if lines:
            context_parts.append(f"## Chat-Verlauf (letzte 20)\n" + '\n'.join(lines) + '\n')

    if not context_parts:
        return "Keine bisherigen Aktivitaeten. Dies ist ein neues Projekt."

    return '\n---\n'.join(context_parts)


def _run_boss_chat_agent(project_root: Path, cfg: dict, roles: dict) -> None:
    """Background polling loop for the Boss chat.

    This runs in a background thread and:
    1. Polls boss_chat_in.md for new user input
    2. Builds context from logs/protocol
    3. Runs the Boss agent via run_agent()
    4. Writes response to boss_chat_out.md
    5. Writes commands to boss_commands.md
    """
    import threading
    import time as time_module

    chat_in = project_root / '.coder' / BOSS_CHAT_IN_FILE
    chat_out = project_root / '.coder' / BOSS_CHAT_OUT_FILE
    chat_cmds = project_root / '.coder' / BOSS_CMDS_FILE
    state_file = project_root / '.coder' / 'boss_chat_state.json'

    # Load project plan if exists (only for context, not instructions)
    plan_path = project_root / 'Projekt-Plan.md'
    plan = plan_path.read_text(errors='ignore') if plan_path.exists() else None

    # Check for existing Projekt.md (for context)
    projekt_md_path = project_root / 'Projekt.md'
    has_projekt_md = projekt_md_path.exists()

    # Build system prompt for chat mode
    system_prompt = build_boss_chat_prompt(project_root, roles, plan)

    # Get boss agent spec
    boss = agent_from_cfg(cfg, 'boss', project_root=project_root)

    last_input_mtime = 0.0
    last_input_content = ''

    def load_chat_state() -> dict:
        """Load the persistent chat state."""
        if state_file.exists():
            try:
                return json.loads(state_file.read_text(encoding='utf-8'))
            except Exception:
                logger.warning("Failed to load chat state from %s, using defaults", state_file, exc_info=True)
        return {
            'phase': 'initial',  # initial, requirements, structure, planning, ready, executing
            'collected_requirements': {},
            'proposed_structure': None,
            'work_packages': [],
            'user_confirmed': False,
            'message_count': 0
        }

    def save_chat_state(state: dict) -> None:
        """Save the persistent chat state."""
        try:
            state_file.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding='utf-8')
        except Exception as e:
            append_agent_log(project_root, 'boss_live.log', 'CHAT_STATE_ERROR', str(e))

    def parse_commands_from_text(text: str) -> list[dict]:
        """Parse /run, /parallel, /stop commands from text."""
        commands = []
        for line in text.splitlines():
            line = line.strip()
            if line.startswith('/run ') or line == '/run':
                parts = line.split()
                loops = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 3
                commands.append({'command': '/run', 'args': [str(loops)]})
            elif line.startswith('/parallel ') or line == '/parallel':
                parts = line.split()
                max_p = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 2
                workers = parts[2] if len(parts) > 2 else ''
                commands.append({'command': '/parallel', 'args': [str(max_p), workers]})
            elif line == '/stop':
                commands.append({'command': '/stop', 'args': []})
            elif line == '/status':
                commands.append({'command': '/status', 'args': []})
        return commands

    def build_enhanced_prompt(chat_state: dict, user_input: str, context: str) -> str:
        """Build a context-aware prompt based on the current phase."""
        phase = chat_state.get('phase', 'initial')
        msg_count = chat_state.get('message_count', 0)

        # Add phase-specific guidance
        phase_guidance = ""
        if phase == 'initial':
            if not has_projekt_md and not plan:
                phase_guidance = """
## AKTION: INITIALE PROJEKTANFRAGE

Dies ist ein NEUES Projekt ohne existierende Projekt.md!

WICHTIG: Stelle systematisch Rückfragen:
1. Was soll das Projekt tun? (Kernfunktionalitaet)
2. Welche Technologie? (Sprache, Framework)
3. Datenpersistenz? (DB, Files, stateless)
4. Startbefehl?
5. Definition of Done?

Stelle 2-3 Rückfragen auf einmal, nicht alle auf einmal.
Warte auf Antworten bevor du weitermachst.
"""
            else:
                phase_guidance = """
## AKTION: PROJEKT ANALYSIEREN

Es gibt bereits eine Projekt.md oder Projekt-Plan.md.
Analysiere diese und:
1. Fasse das Projekt zusammen
2. Identifiziere offene Punkte/Unklarheiten
3. Stelle gezielte Rückfragen bei Unklarheiten
"""
        elif phase == 'requirements':
            collected = chat_state.get('collected_requirements', {})
            phase_guidance = f"""
## AKTION: ANFORDERUNGEN VERTIEFEN

Bisher gesammelt: {json.dumps(collected, ensure_ascii=False)[:500]}

Pruefe:
- Fehlen noch wichtige Details?
- Sind die Anforderungen konkret genug fuer Arbeitspakete?
- Gibt es technische Unklarheiten?

Entweder:
A) Noch Rückfragen stellen (wenn unklar)
B) Oder: Strukturvorschlag machen (wenn klar genug)
"""
        elif phase == 'structure':
            phase_guidance = """
## AKTION: STRUKTUR DISKUTIEREN

Der User hat deinen Strukturvorschlag gesehen.

- Frage nach Feedback
- Sei offen fuer Aenderungen
- Diskutiere alternative Ansaetze wenn gewuenscht
- Bei Zustimmung: Weiter zu Arbeitspaketen
"""
        elif phase == 'planning':
            phase_guidance = """
## AKTION: ARBEITSPAKETE PLANEN

Erstelle konkrete, nummerierte Arbeitspakete:
- ID (z.B. AP1, AP2, ...)
- Kurzer Titel
- Was genau soll umgesetzt werden?
- Abhaengigkeiten von anderen Paketen?
- Schaetzung (S/M/L)?

Frage: "Soll ich mit AP1 beginnen?"
"""
        elif phase == 'ready':
            phase_guidance = """
## AKTION: STARTFREIGABE

Alles ist vorbereitet. Der User muss explizit bestaetigen:

FRAGE EINDEUTIG: "Soll ich die Umsetzung starten?"
Antworte mit: 'Ja, starte mit /run N' oder 'Nein, ich moechte noch etwas aendern'

OHNE KLARE ZUSTIMMUNG: Kein /run Kommando schreiben!
"""

        # Add conversation flow guidance
        flow_guidance = f"""
## KONVERSATIONSFLUSS (Message #{msg_count + 1})

- Beziehe dich auf die User-Nachricht
- Zeige, dass du den Kontext verstanden hast
- {"Stelle Rückfragen" if phase in ['initial', 'requirements'] else "Mache einen Vorschlag" if phase in ['structure', 'planning'] else "Warte auf Startfreigabe"}
- Halte Antworten lesbar (max 30-40 Zeilen)
- Bei mehreren Punkten: nummerierte Liste verwenden
"""

        return f"""{system_prompt}

{phase_guidance}

{flow_guidance}

## KONTEXT (Logs/History)

{context}

## USER-NACHRICHT

{user_input}

---

## ANTWORTFORMAT

1. Reagiere direkt auf die User-Nachricht
2. Zeige Verstaendnis fuer den Kontext
3. {"Stelle 1-3 gezielte Rückfragen" if phase in ['initial', 'requirements'] else "Mache einen konkreten Vorschlag" if phase in ['structure', 'planning'] else "Frage nach Startfreigabe"}
4. Wenn ein Kommando noetig ist (/run, /parallel): Schreibe es als eigene Zeile: CMD: /run 3

Deine Antwort:"""

    # Load existing state
    chat_state = load_chat_state()

    while _boss_chat_agent_active.is_set():
        try:
            # Check for new input
            if chat_in.exists():
                current_mtime = chat_in.stat().st_mtime
                if current_mtime != last_input_mtime:
                    last_input_mtime = current_mtime
                    new_input = chat_in.read_text(encoding='utf-8', errors='ignore').strip()

                    if new_input and new_input != last_input_content:
                        last_input_content = new_input

                        # Update state
                        chat_state['message_count'] = chat_state.get('message_count', 0) + 1

                        # Auto-detect phase progression based on input
                        input_lower = new_input.lower()
                        if chat_state['phase'] == 'initial' and any(kw in input_lower for kw in ['soll', 'machen', 'bauen', 'erstellen', 'entwickeln', 'app', 'web', 'tool']):
                            chat_state['phase'] = 'requirements'
                        elif chat_state['phase'] == 'requirements' and any(kw in input_lower for kw in ['struktur', 'aufbau', 'dateien', 'verzeichnis', 'module']):
                            chat_state['phase'] = 'structure'
                        elif chat_state['phase'] == 'structure' and any(kw in input_lower for kw in ['paket', 'aufgabe', 'todo', 'schritt', 'phase']):
                            chat_state['phase'] = 'planning'
                        elif chat_state['phase'] == 'planning' and any(kw in input_lower for kw in ['start', 'los', 'beginn', 'ja', 'go']):
                            chat_state['phase'] = 'ready'

                        # Build context
                        context = _build_boss_chat_context(project_root, roles)

                        # Build phase-aware prompt
                        full_prompt = build_enhanced_prompt(chat_state, new_input, context)

                        # Run the Boss agent
                        try:
                            response = run_agent(boss, full_prompt, project_root, timeout=180)
                        except Exception as e:
                            response = f"Entschuldigung, es gab einen Fehler bei der Verarbeitung: {e}\n\nBitte wiederhole deine Nachricht."

                        # Parse response for commands and clean output
                        response_lines = []
                        cmd_lines = []
                        in_cmd = False

                        for line in response.splitlines():
                            stripped = line.strip()
                            if stripped.startswith('CMD:'):
                                in_cmd = True
                                cmd_part = stripped[4:].strip()
                                if cmd_part:
                                    cmd_lines.append(cmd_part)
                            elif in_cmd:
                                if stripped and stripped.startswith('/'):
                                    cmd_lines.append(stripped)
                                elif stripped:
                                    in_cmd = False
                                    response_lines.append(stripped)
                            else:
                                response_lines.append(line)

                        clean_response = '\n'.join(response_lines).strip()

                        # Ensure response is not empty
                        if not clean_response:
                            clean_response = "Ich habe deine Nachricht erhalten. Lass mich darueber nachdenken..."

                        # Write response to chat_out
                        chat_out.write_text(clean_response + '\n', encoding='utf-8')

                        # Update chat state based on response content
                        if 'struktur' in clean_response.lower() or 'aufbau' in clean_response.lower():
                            chat_state['phase'] = 'structure'
                        elif 'arbeitspaket' in clean_response.lower() or 'aufgabe' in clean_response.lower():
                            chat_state['phase'] = 'planning'

                        # Write commands to boss_commands.md (only if user confirmed)
                        user_input_lower = new_input.lower()
                        for cmd_line in cmd_lines:
                            if cmd_line:
                                cmd_parts = cmd_line.split()
                                if cmd_parts:
                                    cmd = cmd_parts[0].lower()
                                    args = cmd_parts[1:] if len(cmd_parts) > 1 else []
                                    if cmd in ('/run', '/parallel', '/stop', '/status'):
                                        # Only execute if phase is 'ready' or user explicitly confirmed
                                        if chat_state['phase'] in ['ready', 'executing'] or 'ja' in user_input_lower or 'start' in user_input_lower:
                                            existing = chat_cmds.read_text(encoding='utf-8', errors='ignore').strip()
                                            chat_cmds.write_text(
                                                existing + f"\n{cmd} {' '.join(args)}" if existing else f"{cmd} {' '.join(args)}",
                                                encoding='utf-8'
                                            )
                                            if cmd == '/run':
                                                chat_state['phase'] = 'executing'

                        # Save state
                        save_chat_state(chat_state)

                        # Add to history
                        append_boss_chat_history(project_root, 'User', new_input)
                        if clean_response:
                            append_boss_chat_history(project_root, 'Boss', clean_response[:800])

                        # Clear input file
                        chat_in.write_text('', encoding='utf-8')

            time_module.sleep(0.5)  # Poll every 0.5 seconds for better responsiveness

        except Exception as e:
            # Log error but continue polling
            append_agent_log(project_root, 'boss_live.log', 'CHAT_POLL_ERROR', str(e))
            time_module.sleep(5)


# Global event to control the chat agent thread (set = running)
_boss_chat_agent_active = threading.Event()
_boss_chat_agent_thread = None
_boss_chat_agent_project_root = None  # Store project_root for shutdown
_boss_chat_agent_lock = threading.Lock()


def _start_boss_chat_agent(project_root: Path, cfg: dict, roles: dict) -> None:
    """Start the background Boss chat polling agent."""
    global _boss_chat_agent_thread, _boss_chat_agent_project_root

    with _boss_chat_agent_lock:
        if _boss_chat_agent_active.is_set():
            return  # Already running

        _boss_chat_agent_active.set()
        _boss_chat_agent_project_root = project_root  # Store for shutdown

        def run():
            try:
                _run_boss_chat_agent(project_root, cfg, roles)
            finally:
                _boss_chat_agent_active.clear()

        _boss_chat_agent_thread = threading.Thread(target=run, daemon=True)
        _boss_chat_agent_thread.start()


def _stop_boss_chat_agent() -> None:
    """Stop the background Boss chat polling agent."""
    global _boss_chat_agent_thread, _boss_chat_agent_project_root
    with _boss_chat_agent_lock:
        _boss_chat_agent_active.clear()
        # Write shutdown signal so boss_chat() loop can exit
        # Use stored project_root to ensure we write to the same location
        if _boss_chat_agent_project_root:
            try:
                shutdown_file = _boss_chat_agent_project_root / '.coder' / 'boss_chat_shutdown'
                shutdown_file.write_text('shutdown', encoding='utf-8')
            except Exception as e:
                log(f'boss-chat shutdown signal failed: {e}')
        # Wait for thread to finish before clearing reference
        if _boss_chat_agent_thread is not None:
            _boss_chat_agent_thread.join(timeout=2.0)
        _boss_chat_agent_thread = None



def handle_webui_command(args) -> None:
    """Handle webui subcommand."""
    from .webui.server import main as webui_main
    from .webui.server import WEBUI_PID_FILE
    
    if args.status:
        # Check if running
        if WEBUI_PID_FILE.exists():
            pid = int(WEBUI_PID_FILE.read_text().strip())
            try:
                os.kill(pid, 0)
                print(f"WebUI laeuft (PID: {pid})")
                return
            except OSError:
                pass
        print("WebUI laeuft nicht")
        return
    
    if args.stop:
        # Stop running instance
        if WEBUI_PID_FILE.exists():
            pid = int(WEBUI_PID_FILE.read_text().strip())
            try:
                os.kill(pid, signal.SIGTERM)
                print(f"WebUI (PID: {pid}) gestoppt")
            except OSError:
                print("WebUI nicht gefunden")
            WEBUI_PID_FILE.unlink(missing_ok=True)
        return
    
    # Start webui
    import webbrowser
    url = f"http://{args.host}:{args.port}"
    if not args.no_browser:
        webbrowser.open(url)
    print(f"WebUI gestartet auf {url}")
    webui_main(host=args.host, port=args.port)


def main() -> None:
    p = build_parser()
    a = p.parse_args()
    if a.cmd == 'setup' and a.wizard:
        from .control_center.setup import run_interactive_setup_wizard
        run_interactive_setup_wizard(); return
    if a.cmd == 'init':
        if a.wizard:
            from .wizard import run_init_wizard
            run_init_wizard(); return
        if not a.project_file:
            raise SystemExit('Bitte Projektdatei angeben oder coder init --wizard verwenden')
        init_project(a.project_file, a.no_agents, live=not a.no_live); return
    if a.cmd == 'uninstall' and a.wizard:
        from .wizard import run_uninstall_wizard
        run_uninstall_wizard(); return
    if a.cmd == 'update' and a.wizard:
        from .wizard import run_update_wizard
        run_update_wizard(); return
    if a.cmd == 'config':
        if a.export_path and a.import_path:
            raise SystemExit('Bitte nur --export oder --import gleichzeitig verwenden')
        if a.export_path:
            target = export_config_bundle(a.export_path, a.with_secrets)
            print(f'Config exportiert nach: {target}')
            if a.with_secrets:
                print('Secrets wurden mit exportiert (inkl. Control-Center-Secrets und master.key).')
            return
        if a.import_path:
            source, imported_secrets = import_config_bundle(a.import_path, a.with_secrets)
            print(f'Config importiert aus: {source}')
            print(
                'Secrets importiert (inkl. Control-Center-Secrets und master.key).'
                if imported_secrets else
                'Secrets unverändert.'
            )
            return
        if a.wizard:
            from .wizard import run_agents_wizard
            run_agents_wizard(wizard=True); return
        raise SystemExit('Bitte `coder config --wizard`, `coder config --export ...` oder `coder config --import ...` verwenden')
    if a.cmd == 'agents':
        from .wizard import run_agents_wizard
        run_agents_wizard(
            wizard=bool(getattr(a, 'wizard', False)),
            list_agents=bool(getattr(a, 'list', False)),
            set_roles=getattr(a, 'set_roles', None) or [],
            set_models=getattr(a, 'set_models', None) or [],
            as_json=bool(getattr(a, 'json', False)),
        ); return
    if a.cmd == 'run':
        run(
            a.project_file or a.project,
            a.max_loops,
            a.no_agents,
            live=not a.no_live,
            warmup=a.warmup or a.warmup_refresh,
            warmup_refresh=a.warmup_refresh,
            parallel=a.parallel,
            max_parallel=a.max_parallel,
            workers=a.workers,
            worker_timeout=getattr(a, 'worker_timeout', 0),
            dry_run=getattr(a, 'dry_run', False),
        ); return
    if a.cmd == 'code':
        run(
            a.project_file or a.project,
            a.max_loops,
            a.no_agents,
            live=not a.no_live,
            warmup=a.warmup or a.warmup_refresh,
            warmup_refresh=a.warmup_refresh,
            parallel=a.parallel,
            max_parallel=a.max_parallel,
            workers=a.workers,
            worker_timeout=getattr(a, 'worker_timeout', 0),
            dry_run=getattr(a, 'dry_run', False),
        ); return
    if a.cmd == 'recover':
        recover_run(a.max_loops, a.no_agents, live=not a.no_live, dry_run=a.dry_run); return
    if a.cmd == 'pause':
        pause_run(a.reason); return
    if a.cmd == 'resume':
        resume_run(a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'retry':
        retry_actor_run(a.actor, a.loop, a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'restart-loop':
        restart_loop_run(a.loop, a.max_loops, a.no_agents, live=not a.no_live); return
    if a.cmd == 'boss':
        cfg = load_cfg(); pr = _configured_project_root(cfg); open_boss_live(cfg, pr, mode='code', attach=not a.no_attach); return
    if a.cmd == 'concept':
        cfg = load_cfg()
        pr = _configured_project_root(cfg, explicit=a.project_root) if cfg else _configured_project_root({}, explicit=a.project_root or _default_workspace_dir())
        concept_chat(pr); return
    if a.cmd == 'boss-chat':
        cfg = load_cfg()
        pr = _configured_project_root(cfg, explicit=a.project_root) if cfg else _configured_project_root({}, explicit=a.project_root or _default_workspace_dir())
        boss_chat(pr); return
    if a.cmd == 'attach':
        boss_attach(); return
    if a.cmd == 'stop':
        stop(); return
    if a.cmd == 'status':
        status(); return
    if a.cmd == 'version':
        try:
            import subprocess as _sp
            sha = _sp.check_output(['git','rev-parse','--short','HEAD'], cwd=str(Path(__file__).resolve().parents[1]), text=True).strip()
        except Exception:
            sha = 'unknown'
        print(f'coder version: {APP_VERSION} ({sha})')
        return
    if a.cmd == 'completion':
        print(bash_completion_script(), end='')
        return
    if a.cmd == 'doctor':
        raise SystemExit(doctor(a.fix, a.repair, a.dry_run))
    if a.cmd == 'dashboard':
        dashboard(a.tail); return
    if a.cmd == 'agent-status':
        agent_status(a.agent, a.tail); return
    if a.cmd == 'benchmark':
        raise SystemExit(benchmark_main(a))
    if a.cmd == 'tui':
        from .tui import run_tui
        run_tui(a.tail, a.refresh); return
    if a.cmd == 'logs':
        logs(a.n); return
    if a.cmd == 'admin':
        # Delegate to control
        a.cmd = 'control'
        if not hasattr(a, 'setup'): a.setup = False
        if not hasattr(a, 'status'): a.status = False
        if not hasattr(a, 'dashboard'): a.dashboard = True
        if not hasattr(a, 'providers'): a.providers = False
        if not hasattr(a, 'subscriptions'): a.subscriptions = False
        if not hasattr(a, 'agents'): a.agents = False
        if not hasattr(a, 'quota'): a.quota = False
        if not hasattr(a, 'sync_quota'): a.sync_quota = False
        if not hasattr(a, 'audit'): a.audit = False
        if not hasattr(a, 'credentials'): a.credentials = False
        if not hasattr(a, 'set_credential'): a.set_credential = None
        if not hasattr(a, 'test_credential'): a.test_credential = None
        if not hasattr(a, 'set_polling'): a.set_polling = None
    if a.cmd == 'control':
        from .control_center import (
            check_and_run_setup,
            get_setup_status,
            run_setup_wizard,
        )
        from .control_center.tui import ControlCenterTUI
        from .control_center.registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry
        from .control_center.quota import get_quota_monitor
        from .control_center.policy import AuditLogger

        # Run setup if requested
        if a.setup:
            print("Running Control Center setup...")
            result = run_setup_wizard(interactive=False)
            if result["success"]:
                print("Control Center initialized successfully!")
                print(f"  Provider: {result['provider'].get('display_name')}")
                print(f"  Subscription: {result['subscription'].get('name')}")
                print(f"  Agent: {result['agent'].get('name')}")
            else:
                print(f"Setup failed: {result.get('errors', [])}")
            return

        # Show status
        if a.status:
            setup_status = get_setup_status()
            print(f"Control Center Status:")
            print(f"  Initialized: {setup_status.get('initialized')}")
            if setup_status.get('initialized'):
                print(f"  Providers: {setup_status.get('providers')}")
                print(f"  Subscriptions: {setup_status.get('subscriptions')}")
                print(f"  Agents: {setup_status.get('agents')}")
            return

        # Check if control center is initialized
        if not get_setup_status().get('initialized'):
            print("Control Center not initialized. Running setup...")
            check_and_run_setup()

        # Run TUI or show requested info
        _extra_flags = [
            getattr(a, 'sync_quota', False),
            bool(getattr(a, 'credentials', False)),
            bool(getattr(a, 'set_credential', None)),
            bool(getattr(a, 'test_credential', None)),
            bool(getattr(a, 'set_polling', None)),
        ]
        if a.dashboard or (not any([a.providers, a.subscriptions, a.agents, a.quota, a.audit] + _extra_flags)):
            from .control_center.tui import run_control_center_tui
            run_control_center_tui()
        else:
            tui = ControlCenterTUI()
            provider_registry = ProviderRegistry()
            subscription_registry = SubscriptionRegistry()
            agent_registry = AgentRegistry()
            quota_monitor = get_quota_monitor()
            audit_logger = AuditLogger()

            if a.providers:
                tui.print_providers(provider_registry.list_all())
            if a.subscriptions:
                tui.print_subscriptions(subscription_registry.list_all())
            if a.agents:
                tui.print_agents(agent_registry.list_all())
            if a.quota:
                tui.print_quota_status(quota_monitor.get_all_quotas())
            if getattr(a, 'sync_quota', False):
                print("Synchronisiere Quota via Provider-Adapter...")
                results = quota_monitor.sync_all()
                if results:
                    print(f"  {len(results)} Subscriptions synchronisiert.")
                    tui.print_quota_status(results)
                else:
                    print("  Keine Quota-Daten verfügbar (fehlende Credentials?).")
            if a.audit:
                tui.print_audit_log(audit_logger.list_events())
            if getattr(a, 'credentials', False):
                from .control_center.credentials import get_credential_store
                store = get_credential_store()
                creds = store.list_all()
                if not creds:
                    print("Keine Credentials gespeichert.")
                else:
                    print(f"{'Name':<25} {'Provider':<15} {'Status':<12} {'Wert'}")
                    print("-" * 70)
                    for c in creds:
                        print(f"{c.name:<25} {c.provider_id:<15} {c.status.value:<12} {c.masked_value()}")
            if getattr(a, 'set_credential', None):
                import getpass
                from .control_center.credentials import get_credential_store, CredentialType
                provider_id = a.set_credential
                print(f"Credential für Provider '{provider_id}' setzen.")
                try:
                    key = getpass.getpass("API-Key / Token: ")
                except Exception:
                    key = input("API-Key / Token: ")
                if key.strip():
                    store = get_credential_store()
                    existing = store.get_by_provider(provider_id)
                    if existing:
                        store.update_secret(existing[0].id, secret_value=key)
                        print(f"  Credential für '{provider_id}' aktualisiert.")
                    else:
                        subs = subscription_registry.list_by_provider(provider_id)
                        sub_id = subs[0].id if subs else ""
                        store.create_secret(
                            name=f"{provider_id}-key",
                            secret_value=key,
                            credential_type=CredentialType.API_KEY,
                            provider_id=provider_id,
                            subscription_id=sub_id,
                        )
                        print(f"  Credential für '{provider_id}' gespeichert.")
                else:
                    print("  Kein Wert eingegeben – abgebrochen.")
            if getattr(a, 'test_credential', None):
                from .control_center.credentials import get_credential_store, CredentialStatus
                provider_id = a.test_credential
                store = get_credential_store()
                creds_for_provider = store.get_by_provider(provider_id)
                if not creds_for_provider:
                    print(f"  Kein Credential für '{provider_id}' gefunden.")
                else:
                    cred = creds_for_provider[0]
                    cred_status = store.validate_secret(cred.id)
                    icon = "✓" if cred_status == CredentialStatus.VALID else "✗"
                    print(f"  {icon} Credential '{cred.name}': {cred_status.value}")
            if getattr(a, 'set_polling', None):
                raw = a.set_polling
                if ':' not in raw:
                    print("  Fehler: Format muss PROVIDER:SEKUNDEN sein, z.B. anthropic:60")
                else:
                    provider_id, sek_str = raw.split(':', 1)
                    try:
                        sek = int(sek_str)
                        if sek < 0:
                            raise ValueError("negativ")
                    except ValueError:
                        print(f"  Fehler: '{sek_str}' ist keine gültige Sekundenanzahl.")
                    else:
                        ok = quota_monitor.set_provider_polling_interval(provider_id, sek)
                        if ok:
                            label = f"{sek}s" if sek > 0 else "Standard (zurückgesetzt)"
                            print(f"  ✓ Polling-Intervall für '{provider_id}' gesetzt auf {label}.")
                        else:
                            print(f"  ✗ Provider '{provider_id}' nicht gefunden.")
        return
    if a.cmd == 'webui':
        handle_webui_command(a); return
    p.print_help()


if __name__ == '__main__':
    main()
