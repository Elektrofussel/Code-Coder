from __future__ import annotations

import json
import shutil
from pathlib import Path

from .orchestrator_defs import (
    CURRENT_RUN_FILE,
    SUPERVISOR_FILE,
    RESUME_POINTS_FILE,
    RECOVERY_HISTORY_FILE,
    PAUSE_REQUEST_FILE,
    RUNS_DIR,
    PROTOCOL_BASE,
    WATCHDOG_FILE,
    ts,
    log,
)
from .defaults import (
    RECOVERY_HISTORY_LIMIT,
    RESUME_CHECKPOINT_LIMIT,
)


def _atomic_write(path: Path, text: str) -> None:
    """Write text atomically when possible to avoid truncated JSON state."""
    tmp_path = path.with_suffix(path.suffix + '.tmp')
    try:
        tmp_path.write_text(text, encoding='utf-8')
        tmp_path.replace(path)
    except OSError:
        path.write_text(text, encoding='utf-8')
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Agent log helpers
# ---------------------------------------------------------------------------

def append_agent_log(project_root: Path, log_file: str, section: str, content: str) -> None:
    path = project_root / '.coder' / log_file
    path.parent.mkdir(parents=True, exist_ok=True)
    block = f"\n[{ts()}] {section}\n{content.strip()}\n"
    with path.open('a', encoding='utf-8') as f:
        f.write(block)
    _write_current_run_copy(project_root, f'.coder/{log_file}', block, append=True)


def write_loop_artifacts(project_root: Path, stem: str, loop: int, raw: str, parsed: dict | None, aliases: tuple[str, ...] = ()) -> None:
    coder_dir = project_root / '.coder'
    coder_dir.mkdir(parents=True, exist_ok=True)
    names = (stem,) + aliases
    for name in names:
        raw_path = coder_dir / f'{name}_{loop}.md'
        raw_path.write_text(raw, encoding='utf-8')
        _write_current_run_copy(project_root, f'.coder/{name}_{loop}.md', raw)
        if parsed:
            text = json.dumps(parsed, ensure_ascii=False, indent=2)
            (coder_dir / f'{name}_{loop}.json').write_text(text, encoding='utf-8')
            _write_current_run_copy(project_root, f'.coder/{name}_{loop}.json', text)


# ---------------------------------------------------------------------------
# Loop state
# ---------------------------------------------------------------------------

def loop_state_path(project_root: Path) -> Path:
    return project_root / '.coder' / 'loop_state.json'


def load_loop_state(project_root: Path) -> dict:
    path = loop_state_path(project_root)
    if not path.exists():
        return {'last_loop': 0, 'pending_items': [], 'history': []}
    try:
        return json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except (json.JSONDecodeError, ValueError):
        return {'last_loop': 0, 'pending_items': [], 'history': []}


def save_loop_state(project_root: Path, state: dict) -> None:
    path = loop_state_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(state, ensure_ascii=False, indent=2)
    _atomic_write(path, text)
    _write_current_run_copy(project_root, '.coder/loop_state.json', text + '\n')
    try:
        # NOTE: cross-module dependency – supervisor_snapshot lives in orchestrator.py
        from .orchestrator import supervisor_snapshot
        supervisor_snapshot(project_root, persist=True)
    except (ImportError, AttributeError):
        pass


# ---------------------------------------------------------------------------
# Current run
# ---------------------------------------------------------------------------

def current_run_path(project_root: Path) -> Path:
    return project_root / '.coder' / CURRENT_RUN_FILE


def load_current_run(project_root: Path) -> dict:
    path = current_run_path(project_root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except (json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_current_run(project_root: Path, data: dict) -> None:
    path = current_run_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2))
    try:
        # NOTE: cross-module dependency – supervisor_snapshot lives in orchestrator.py
        from .orchestrator import supervisor_snapshot
        supervisor_snapshot(project_root, persist=True)
    except (ImportError, AttributeError):
        pass


# ---------------------------------------------------------------------------
# Supervisor / resume / recovery / pause paths
# ---------------------------------------------------------------------------

def supervisor_state_path(project_root: Path) -> Path:
    return project_root / '.coder' / SUPERVISOR_FILE


def resume_points_path(project_root: Path) -> Path:
    return project_root / '.coder' / RESUME_POINTS_FILE


def recovery_history_path(project_root: Path) -> Path:
    return project_root / '.coder' / RECOVERY_HISTORY_FILE


def pause_request_path(project_root: Path) -> Path:
    return project_root / '.coder' / PAUSE_REQUEST_FILE


# ---------------------------------------------------------------------------
# Resume points
# ---------------------------------------------------------------------------

def load_resume_points_state(project_root: Path) -> dict:
    path = resume_points_path(project_root)
    if not path.exists():
        return {
            'runId': '',
            'latestLoop': 0,
            'safePoint': 'none',
            'resumeable': False,
            'reason': '',
            'pendingItems': [],
            'lastReviewStatus': '',
            'checkpoints': [],
        }
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except (json.JSONDecodeError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault('runId', '')
    data.setdefault('latestLoop', 0)
    data.setdefault('safePoint', 'none')
    data.setdefault('resumeable', False)
    data.setdefault('reason', '')
    data.setdefault('pendingItems', [])
    data.setdefault('lastReviewStatus', '')
    data.setdefault('checkpoints', [])
    return data


def save_resume_points_state(project_root: Path, data: dict) -> None:
    path = resume_points_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    checkpoints = list(data.get('checkpoints') or [])[-RESUME_CHECKPOINT_LIMIT:]
    payload = dict(data)
    payload['checkpoints'] = checkpoints
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    _atomic_write(path, text)
    _write_current_run_copy(project_root, f'.coder/{RESUME_POINTS_FILE}', text + '\n')


def record_resume_checkpoint(
    project_root: Path,
    run_meta: dict,
    loop: int,
    safe_point: str,
    *,
    status: str = 'ok',
    detail: str = '',
    pending_items: list[str] | None = None,
    review_status: str = '',
) -> None:
    data = load_resume_points_state(project_root)
    checkpoint = {
        'ts': ts(),
        'runId': str(run_meta.get('runId') or data.get('runId') or ''),
        'loop': int(loop or 0),
        'safePoint': safe_point,
        'status': status,
        'detail': detail[:300],
        'reviewStatus': review_status,
    }
    data['runId'] = checkpoint['runId']
    data['latestLoop'] = max(int(data.get('latestLoop', 0) or 0), checkpoint['loop'])
    data['safePoint'] = safe_point
    data['pendingItems'] = [str(item) for item in (pending_items or data.get('pendingItems') or []) if str(item).strip()]
    data['lastReviewStatus'] = review_status or str(data.get('lastReviewStatus') or '')
    checkpoints = list(data.get('checkpoints') or [])
    checkpoints.append(checkpoint)
    data['checkpoints'] = checkpoints[-RESUME_CHECKPOINT_LIMIT:]
    save_resume_points_state(project_root, data)


# ---------------------------------------------------------------------------
# Recovery history
# ---------------------------------------------------------------------------

def load_recovery_history(project_root: Path) -> dict:
    path = recovery_history_path(project_root)
    if not path.exists():
        return {'updatedAt': '', 'lastEvent': {}, 'events': []}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except (json.JSONDecodeError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault('updatedAt', '')
    data.setdefault('lastEvent', {})
    data.setdefault('events', [])
    return data


def save_recovery_history(project_root: Path, data: dict) -> None:
    path = recovery_history_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = dict(data)
    payload['events'] = list(payload.get('events') or [])[-RECOVERY_HISTORY_LIMIT:]
    payload['updatedAt'] = payload.get('updatedAt') or ts()
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    _atomic_write(path, text)
    _write_current_run_copy(project_root, f'.coder/{RECOVERY_HISTORY_FILE}', text + '\n')


def record_recovery_event(
    project_root: Path,
    actor: str,
    phase: str,
    action: str,
    outcome: str,
    *,
    detail: str = '',
    retries: int = 0,
    loop: int = 0,
) -> dict:
    history = load_recovery_history(project_root)
    event = {
        'ts': ts(),
        'runId': str(load_current_run(project_root).get('runId') or ''),
        'actor': actor,
        'phase': phase,
        'loop': int(loop or 0),
        'action': action,
        'outcome': outcome,
        'retries': int(retries or 0),
        'detail': detail.replace('\x00', ' ')[:400],
    }
    events = list(history.get('events') or [])
    events.append(event)
    history['events'] = events[-RECOVERY_HISTORY_LIMIT:]
    history['lastEvent'] = event
    history['updatedAt'] = event['ts']
    save_recovery_history(project_root, history)
    return event


# ---------------------------------------------------------------------------
# Supervisor mark helpers
# ---------------------------------------------------------------------------

def supervisor_mark_run(project_root: Path, status: str, **fields: object) -> dict:
    current = load_current_run(project_root)
    updated = dict(current)
    updated['status'] = status
    for key, value in fields.items():
        updated[key] = value
    save_current_run(project_root, updated)
    return updated


def supervisor_mark_actor(
    project_root: Path,
    actor: str,
    phase: str,
    status: str,
    *,
    timeout_s: int = 0,
    detail: str = '',
    recovery: str = '',
    retries: int = 0,
) -> None:
    # NOTE: cross-module dependency – watchdog_mark lives in orchestrator.py
    from .orchestrator import watchdog_mark
    watchdog_mark(
        project_root,
        actor,
        phase,
        status,
        timeout_s=timeout_s,
        detail=detail,
        recovery=recovery,
        retries=retries,
    )


# ---------------------------------------------------------------------------
# Pause request
# ---------------------------------------------------------------------------

def load_pause_request_state(project_root: Path) -> dict:
    path = pause_request_path(project_root)
    if not path.exists():
        return {'runId': '', 'requestedAt': '', 'requestedBy': '', 'reason': '', 'appliedAt': ''}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except (json.JSONDecodeError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault('runId', '')
    data.setdefault('requestedAt', '')
    data.setdefault('requestedBy', '')
    data.setdefault('reason', '')
    data.setdefault('appliedAt', '')
    return data


def save_pause_request_state(project_root: Path, data: dict) -> None:
    path = pause_request_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        'runId': str(data.get('runId') or ''),
        'requestedAt': str(data.get('requestedAt') or ''),
        'requestedBy': str(data.get('requestedBy') or ''),
        'reason': str(data.get('reason') or '')[:300],
        'appliedAt': str(data.get('appliedAt') or ''),
    }
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    _atomic_write(path, text)
    _write_current_run_copy(project_root, f'.coder/{PAUSE_REQUEST_FILE}', text + '\n')


def clear_pause_request(project_root: Path) -> None:
    path = pause_request_path(project_root)
    if path.exists():
        try:
            path.unlink()
        except (PermissionError, OSError):
            save_pause_request_state(project_root, {'runId': '', 'requestedAt': '', 'requestedBy': '', 'reason': '', 'appliedAt': ''})


def request_pause_run(project_root: Path, reason: str = '', requested_by: str = 'cli') -> dict:
    current = load_current_run(project_root)
    payload = {
        'runId': str(current.get('runId') or ''),
        'requestedAt': ts(),
        'requestedBy': requested_by,
        'reason': (reason or '').strip()[:300],
        'appliedAt': '',
    }
    save_pause_request_state(project_root, payload)
    # NOTE: cross-module dependency – append_protocol lives in orchestrator.py
    from .orchestrator import append_protocol
    append_protocol(
        project_root,
        'system',
        'pause-requested',
        f"requested_by={payload['requestedBy']}\nreason={payload['reason'] or '-'}",
    )
    return payload


# ---------------------------------------------------------------------------
# Supervisor state
# ---------------------------------------------------------------------------

def load_supervisor_state(project_root: Path) -> dict:
    path = supervisor_state_path(project_root)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except (json.JSONDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_supervisor_state(project_root: Path, data: dict) -> None:
    path = supervisor_state_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2)
    _atomic_write(path, text)
    _write_current_run_copy(project_root, f'.coder/{SUPERVISOR_FILE}', text + '\n')
    resume = data.get('resume') or {}
    resume_state = load_resume_points_state(project_root)
    resume_state.update(resume)
    save_resume_points_state(project_root, resume_state)


# ---------------------------------------------------------------------------
# Run directory helpers
# ---------------------------------------------------------------------------

def current_run_dir(project_root: Path) -> Path | None:
    run_id = str(load_current_run(project_root).get('runId') or '').strip()
    if not run_id:
        return None
    return project_root / '.coder' / RUNS_DIR / run_id


def _write_current_run_copy(project_root: Path, relative: str, content: str, append: bool = False) -> None:
    run_dir = current_run_dir(project_root)
    if run_dir is None:
        return
    target = run_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    mode = 'a' if append else 'w'
    with target.open(mode, encoding='utf-8') as f:
        f.write(content)


# ---------------------------------------------------------------------------
# Runtime file management
# ---------------------------------------------------------------------------

def _runtime_glob_paths(project_root: Path) -> list[Path]:
    coder_dir = project_root / '.coder'
    patterns = [
        '*_handoff_*.md',
        'boss_dispatch_*.json',
        'boss_dispatch_*.md',
        'coder_loop_*.json',
        'coder_loop_*.md',
        'verifier_loop_*.json',
        'verifier_loop_*.md',
        'boss_review_*.json',
        'boss_review_*.md',
        'boss_loop_*.json',
        'boss_loop_*.md',
        'parallel/coder_task_*.json',
        'parallel/verifier_task_*.json',
    ]
    paths: list[Path] = []
    for pattern in patterns:
        paths.extend(sorted(coder_dir.glob(pattern)))
    return paths


def _runtime_root_paths(project_root: Path) -> list[Path]:
    return [
        project_root / '.coder' / 'boss_live.log',
        project_root / '.coder' / 'coder_live.log',
        project_root / '.coder' / 'verifier_live.log',
        project_root / '.coder' / 'loop_state.json',
        project_root / '.coder' / WATCHDOG_FILE,
        project_root / '.coder' / SUPERVISOR_FILE,
        project_root / '.coder' / RESUME_POINTS_FILE,
        project_root / '.coder' / RECOVERY_HISTORY_FILE,
        project_root / '.coder' / CURRENT_RUN_FILE,
        project_root / '.coder' / 'parallel' / 'task_queue.json',
        project_root / '.coder' / 'parallel' / 'verifier_queue.json',
        project_root / '.coder' / 'parallel' / 'coder_workers.json',
    ]


def _archive_runtime_paths(project_root: Path, run_id: str) -> None:
    prev = load_current_run(project_root)
    prev_dir = current_run_dir(project_root) if prev else None
    if prev_dir is not None and prev_dir.exists():
        return
    paths = [path for path in _runtime_root_paths(project_root) if path.exists()]
    paths.extend(path for path in _runtime_glob_paths(project_root) if path.exists())
    if not paths:
        return
    archive_dir = project_root / '.coder' / RUNS_DIR / f'legacy-{run_id}'
    for path in paths:
        rel = path.relative_to(project_root)
        target = archive_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(target))


def _reset_runtime_files(project_root: Path) -> None:
    for path in _runtime_root_paths(project_root):
        try:
            if path.exists():
                path.unlink()
        except IsADirectoryError:
            shutil.rmtree(path, ignore_errors=True)
    for path in _runtime_glob_paths(project_root):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def clear_parallel_runtime_state(project_root: Path) -> None:
    """Remove volatile parallel queue/task state without touching archived workspaces."""
    for path in _runtime_root_paths(project_root):
        if '/parallel/' not in str(path).replace('\\', '/'):
            continue
        try:
            if path.exists():
                path.unlink()
        except FileNotFoundError:
            pass
    parallel_dir = project_root / '.coder' / 'parallel'
    if parallel_dir.exists():
        for path in sorted(parallel_dir.glob('coder_task_*.json')):
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        for path in sorted(parallel_dir.glob('verifier_task_*.json')):
            try:
                path.unlink()
            except FileNotFoundError:
                pass


def prepare_run_workspace(project_root: Path, roles: dict, max_loops: int, initial_loop_state: dict | None = None) -> dict:
    import os
    from datetime import datetime
    run_id = datetime.now().strftime('%Y%m%dT%H%M%S')
    _archive_runtime_paths(project_root, run_id)
    _reset_runtime_files(project_root)
    coder_dir = project_root / '.coder'
    coder_dir.mkdir(parents=True, exist_ok=True)
    run_dir = project_root / '.coder' / RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        'runId': run_id,
        'startedAt': ts(),
        'pid': os.getpid(),
        'projectRoot': str(project_root),
        'roles': roles,
        'status': 'running',
        'maxLoops': int(max_loops),
    }
    save_current_run(project_root, meta)
    for name in ('boss_live.log', 'coder_live.log', 'verifier_live.log'):
        (coder_dir / name).touch()
        _write_current_run_copy(project_root, f'.coder/{name}', '')
    save_loop_state(project_root, initial_loop_state or {'last_loop': 0, 'pending_items': [], 'history': []})
    return meta


# ---------------------------------------------------------------------------
# Handoff
# ---------------------------------------------------------------------------

def handoff_path(project_root: Path, agent_name: str, loop: int) -> Path:
    safe = agent_name.replace('/', '-')
    return project_root / '.coder' / f'{safe}_handoff_{loop}.md'


def write_handoff(project_root: Path, agent_name: str, loop: int, content: str) -> None:
    path = handoff_path(project_root, agent_name, loop)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding='utf-8')
    _write_current_run_copy(project_root, str(path.relative_to(project_root)), content)
