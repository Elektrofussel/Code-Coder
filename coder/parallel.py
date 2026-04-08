from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeoutError
from pathlib import Path
from typing import Callable

from .defaults import (
    CLEANUP_GRACE_PERIOD_SECONDS,
    DEFAULT_KEEP_RUNS,
    DEFAULT_MAX_WORKERS_LIMIT,
    DEFAULT_VERIFIER_BACKLOG_THRESHOLD,
    DEFAULT_VERIFIER_MAX_RETRIES,
    DEFAULT_VERIFIER_PRIORITY_ENABLED,
    DEFAULT_VERIFIER_RETRY_BACKOFF,
    WORKER_THREAD_TIMEOUT,
)

PARALLEL_DIR = 'parallel'
TASK_QUEUE_FILE = 'task_queue.json'
VERIFIER_QUEUE_FILE = 'verifier_queue.json'
WORKERS_FILE = 'coder_workers.json'

RUNTIME_DIRS = {
    '.coder',
    'Coder',
    'Verifier',
    '.pytest_cache',
    '__pycache__',
}

# Verifier queue priority levels
VERIFIER_PRIORITY_HIGH = 'high'
VERIFIER_PRIORITY_MEDIUM = 'medium'
VERIFIER_PRIORITY_LOW = 'low'


def normalize_parallel_config(cfg: dict) -> dict:
    data = dict(cfg or {})
    block = data.get('parallel')
    changed = False
    if not isinstance(block, dict):
        block = {}
        changed = True
    if 'enabled' not in block:
        block['enabled'] = False
        changed = True
    # Intelligent parallel: bossDynamicScaling replaces static worker config
    if 'bossDynamicScaling' not in block:
        block['bossDynamicScaling'] = True
        changed = True
    if int(block.get('maxWorkersLimit') or 0) <= 0:
        # Migrate old maxWorkers to maxWorkersLimit
        old_max = int(block.get('maxWorkers') or 0)
        block['maxWorkersLimit'] = max(1, old_max) if old_max > 0 else DEFAULT_MAX_WORKERS_LIMIT
        changed = True
    if not isinstance(block.get('allowFallbackAsWorker'), bool):
        block['allowFallbackAsWorker'] = False
        changed = True
    if block.get('fallbackWorkerPolicy') not in ('explicit', 'auto', 'disabled'):
        block['fallbackWorkerPolicy'] = 'explicit'
        changed = True
    # Keep legacy maxWorkers for backwards compat but default to maxWorkersLimit
    if int(block.get('maxWorkers') or 0) <= 0:
        block['maxWorkers'] = int(block.get('maxWorkersLimit') or 6)
        changed = True
    workers = block.get('workers')
    if not isinstance(workers, list):
        block['workers'] = []
        changed = True
    if int(block.get('verifierBacklogThreshold') or 0) <= 0:
        block['verifierBacklogThreshold'] = DEFAULT_VERIFIER_BACKLOG_THRESHOLD
        changed = True
    if int(block.get('workerTimeoutSecs') or 0) <= 0:
        block['workerTimeoutSecs'] = WORKER_THREAD_TIMEOUT
        changed = True
    if int(block.get('keepRuns') or 0) <= 0:
        block['keepRuns'] = DEFAULT_KEEP_RUNS
        changed = True
    # Verifier priority settings
    if not isinstance(block.get('verifierPriorityEnabled'), bool):
        block['verifierPriorityEnabled'] = DEFAULT_VERIFIER_PRIORITY_ENABLED
        changed = True
    if int(block.get('verifierMaxRetries') or 0) <= 0:
        block['verifierMaxRetries'] = DEFAULT_VERIFIER_MAX_RETRIES
        changed = True
    if int(block.get('verifierRetryBackoff') or 0) <= 0:
        block['verifierRetryBackoff'] = DEFAULT_VERIFIER_RETRY_BACKOFF
        changed = True
    if changed:
        data['parallel'] = block
    return data


def migrate_static_to_dynamic_parallel(cfg: dict) -> dict:
    """Migrate a static parallel config to the new intelligent dynamic parallel config.

    This is called by the installer to upgrade existing installations.
    Old static fields (workers, maxWorkers) are preserved as defaults but
    bossDynamicScaling is enabled so the Boss decides at runtime.
    """
    data = dict(cfg or {})
    block = dict(data.get('parallel') or {})

    # Detect old-style static config (has workers but no bossDynamicScaling)
    had_static = bool(block.get('workers')) and 'bossDynamicScaling' not in block

    # Migrate maxWorkers -> maxWorkersLimit (hard ceiling)
    old_max = int(block.get('maxWorkers') or 0)
    if old_max > 0 and 'maxWorkersLimit' not in block:
        block['maxWorkersLimit'] = old_max

    # Enable dynamic scaling
    block['bossDynamicScaling'] = True

    # Set fallback-as-worker defaults
    if 'allowFallbackAsWorker' not in block:
        block['allowFallbackAsWorker'] = False
    if 'fallbackWorkerPolicy' not in block:
        block['fallbackWorkerPolicy'] = 'explicit'

    data['parallel'] = block
    # Normalize to fill any missing fields
    data = normalize_parallel_config(data)

    if had_static:
        data['_parallel_migrated'] = True

    return data


def parse_worker_spec(value: str) -> list[str]:
    """Parse worker specification like '3xcodex,zai' into agent names.

    Security: Only allows alphanumeric, underscore and hyphen in agent names.
    Path traversal and shell injection attempts are filtered out.
    """
    items: list[str] = []
    # Valid agent name pattern: alphanumeric, underscore, hyphen only
    valid_agent_pattern = re.compile(r'^[a-z0-9_-]+$')
    for raw in (value or '').split(','):
        token = raw.strip().lower()
        if not token:
            continue
        # Match count prefix like "3xcodex"
        match = re.match(r'^(\d+)x([a-z0-9_-]+)$', token)
        if match:
            left, right = match.groups()
            # Validate agent name is safe
            if not valid_agent_pattern.match(right):
                continue
            try:
                count = max(1, min(5, int(left)))
            except Exception:
                count = 1
            items.extend([right.strip()] * count)
        else:
            # Direct agent name - validate it's safe
            if valid_agent_pattern.match(token):
                items.append(token)
    return [item for item in items if item]


def resolve_worker_pool(cfg: dict, override_workers: str = '', override_max: int = 0) -> dict:
    """Resolve the worker pool configuration.

    In dynamic mode (bossDynamicScaling=True), the pool is initially set up
    with the primary coder. The Boss will request specific worker counts and
    assignments at dispatch time via resolve_dynamic_worker_pool().
    """
    cfg = normalize_parallel_config(cfg)
    block = cfg.get('parallel', {})
    enabled = bool(block.get('enabled'))
    dynamic = bool(block.get('bossDynamicScaling', True))
    max_limit = int(block.get('maxWorkersLimit') or 6)
    max_workers = int(override_max or block.get('maxWorkers') or max_limit)
    # Clamp to hard limit
    max_workers = min(max_workers, max_limit)

    raw_workers = parse_worker_spec(override_workers)
    if not raw_workers:
        stored = block.get('workers') or []
        if isinstance(stored, list):
            for item in stored:
                if isinstance(item, dict):
                    name = str(item.get('agent') or '').strip().lower()
                    count = max(1, min(5, int(item.get('count') or 1)))
                    raw_workers.extend([name] * count)
                else:
                    raw_workers.extend(parse_worker_spec(str(item)))
    if not raw_workers:
        coder_name = str((cfg.get('roles') or {}).get('coder') or 'codex').strip().lower()
        raw_workers = [coder_name]
    raw_workers = [item for item in raw_workers if item]
    if max_workers <= 0:
        max_workers = len(raw_workers) or 1
    raw_workers = raw_workers[:max_workers]
    workers = [
        {'id': f'coder-{idx + 1}', 'agent': agent_name, 'status': 'idle'}
        for idx, agent_name in enumerate(raw_workers)
    ]
    return {
        'enabled': bool(enabled and (len(workers) > 1 or dynamic)),
        'bossDynamicScaling': dynamic,
        'maxWorkersLimit': max_limit,
        'maxWorkers': max_workers,
        'workers': workers,
        'allowFallbackAsWorker': bool(block.get('allowFallbackAsWorker', False)),
        'fallbackWorkerPolicy': str(block.get('fallbackWorkerPolicy') or 'explicit'),
        'verifierBacklogThreshold': int(block.get('verifierBacklogThreshold') or 2),
        'workerTimeoutSecs': int(block.get('workerTimeoutSecs') or WORKER_THREAD_TIMEOUT),
        'keepRuns': int(block.get('keepRuns') or DEFAULT_KEEP_RUNS),
        'verifierPriorityEnabled': bool(block.get('verifierPriorityEnabled', DEFAULT_VERIFIER_PRIORITY_ENABLED)),
        'verifierMaxRetries': int(block.get('verifierMaxRetries') or DEFAULT_VERIFIER_MAX_RETRIES),
        'verifierRetryBackoff': int(block.get('verifierRetryBackoff') or DEFAULT_VERIFIER_RETRY_BACKOFF),
    }


def resolve_dynamic_worker_pool(
    cfg: dict,
    parallel_settings: dict,
    dispatch_json: dict,
) -> dict:
    """Resolve the worker pool dynamically based on the Boss dispatch output.

    The Boss can request:
    - requested_workers: number of coder workers to spawn
    - requested_verifiers: number of verifiers (for parallel verification)
    - use_fallback_agents: whether to include fallback agents in the worker pool
    - worker_assignment: explicit list of [{"agent": "codex", "count": 2}, ...]

    Returns an updated parallel_settings dict with the resolved workers.
    """
    settings = dict(parallel_settings)
    max_limit = int(settings.get('maxWorkersLimit') or 6)
    allow_fallback = bool(settings.get('allowFallbackAsWorker', False))
    fallback_policy = str(settings.get('fallbackWorkerPolicy') or 'explicit')

    # Boss-requested values
    requested_workers = dispatch_json.get('requested_workers')
    requested_verifiers = dispatch_json.get('requested_verifiers')
    use_fallback = bool(dispatch_json.get('use_fallback_agents', False))
    worker_assignment = dispatch_json.get('worker_assignment')

    # Available agents
    roles = cfg.get('roles') or {}
    primary_coder = str(roles.get('coder') or 'codex').strip().lower()
    fallback_coder = str((cfg.get('fallbacks') or {}).get('coder') or '').strip().lower()
    available_agents = cfg.get('agents') or {}

    # Determine if fallback agents can be used as workers
    can_use_fallback = (
        allow_fallback
        and fallback_coder
        and fallback_coder in available_agents
        and (fallback_policy == 'auto' or (fallback_policy == 'explicit' and use_fallback))
    )

    # Build worker list from Boss assignment or defaults
    raw_workers: list[str] = []

    if isinstance(worker_assignment, list) and worker_assignment:
        # Boss explicitly assigned workers
        for item in worker_assignment:
            if not isinstance(item, dict):
                continue
            agent = str(item.get('agent') or '').strip().lower()
            count = max(1, min(max_limit, int(item.get('count') or 1)))
            # Validate agent is available and allowed
            if agent == primary_coder:
                raw_workers.extend([agent] * count)
            elif agent == fallback_coder:
                # Fallback agent ONLY if explicitly permitted
                if can_use_fallback:
                    raw_workers.extend([agent] * count)
            elif agent in available_agents and agent != fallback_coder:
                # Allow other configured agents (not fallback unless permitted)
                raw_workers.extend([agent] * count)
    elif requested_workers is not None:
        # Boss requested a specific count, fill with primary + fallback
        count = max(1, min(max_limit, int(requested_workers)))
        raw_workers = [primary_coder] * count
        # If Boss wants fallback agents and we have permission, swap some in
        if can_use_fallback and count > 1:
            # Use fallback for roughly half the extra workers
            fallback_count = max(1, (count - 1) // 2)
            for fb_idx in range(fallback_count):
                idx = count - 1 - fb_idx
                if idx > 0:
                    raw_workers[idx] = fallback_coder
    else:
        # No dynamic request from Boss - use existing static pool
        raw_workers = [
            str(w.get('agent') or primary_coder)
            for w in (settings.get('workers') or [])
        ]
        if not raw_workers:
            raw_workers = [primary_coder]

    # Enforce hard limit
    raw_workers = raw_workers[:max_limit]

    # Build worker dicts
    workers = [
        {'id': f'coder-{idx + 1}', 'agent': agent_name, 'status': 'idle'}
        for idx, agent_name in enumerate(raw_workers)
    ]

    settings['workers'] = workers
    settings['maxWorkers'] = len(workers)
    settings['enabled'] = len(workers) > 1 or bool(settings.get('bossDynamicScaling'))

    # Store requested_verifiers for downstream use
    if requested_verifiers is not None:
        settings['requestedVerifiers'] = max(1, min(max_limit, int(requested_verifiers)))

    return settings


def normalize_dispatch_tasks(dispatch: dict, worker_count: int) -> list[dict]:
    tasks: list[dict] = []
    for idx, item in enumerate(dispatch.get('coding_tasks') or [], start=1):
        if not isinstance(item, dict):
            continue
        prompt = str(item.get('coder_prompt') or '').strip()
        if not prompt:
            continue
        tasks.append(
            {
                'id': str(item.get('id') or f'task-{idx}'),
                'title': str(item.get('title') or item.get('goal') or f'Task {idx}'),
                'coder_prompt': prompt,
                'goal': str(item.get('goal') or item.get('title') or ''),
                'summary': str(item.get('summary') or item.get('title') or ''),
                'done_when': [str(x) for x in (item.get('done_when') or []) if str(x).strip()],
                'verifier_focus': [str(x) for x in (item.get('verifier_focus') or []) if str(x).strip()],
                'priority': str(item.get('priority') or 'medium'),
                'focus_paths': [str(x) for x in (item.get('focus_paths') or []) if str(x).strip()],
            }
        )
    if tasks:
        return tasks[: max(1, worker_count)]
    return [
        {
            'id': 'task-1',
            'title': str(dispatch.get('goal') or dispatch.get('summary') or 'Loop Task'),
            'coder_prompt': str(dispatch.get('coder_prompt') or ''),
            'goal': str(dispatch.get('goal') or ''),
            'summary': str(dispatch.get('summary') or ''),
            'done_when': [str(x) for x in (dispatch.get('done_when') or []) if str(x).strip()],
            'verifier_focus': [str(x) for x in (dispatch.get('verifier_focus') or []) if str(x).strip()],
            'priority': 'medium',
            'focus_paths': [],
        }
    ]


def parallel_dir(project_root: Path) -> Path:
    return project_root / '.coder' / PARALLEL_DIR


def task_queue_path(project_root: Path) -> Path:
    return parallel_dir(project_root) / TASK_QUEUE_FILE


def verifier_queue_path(project_root: Path) -> Path:
    return parallel_dir(project_root) / VERIFIER_QUEUE_FILE


def workers_state_path(project_root: Path) -> Path:
    return parallel_dir(project_root) / WORKERS_FILE


def write_parallel_json(path: Path, payload: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    tmp_path = path.with_suffix(path.suffix + '.tmp')
    try:
        tmp_path.write_text(text, encoding='utf-8')
        tmp_path.replace(path)
    except OSError:
        path.write_text(text, encoding='utf-8')
        tmp_path.unlink(missing_ok=True)


def cleanup_parallel_runs(project_root: Path, keep: int = DEFAULT_KEEP_RUNS, grace_seconds: int = CLEANUP_GRACE_PERIOD_SECONDS) -> list[str]:
    """Delete old run directories under .coder/parallel/runs/, keeping the *keep* newest.

    Directories younger than *grace_seconds* are never deleted to prevent
    race conditions where a running worker's workspace is cleaned up.

    Returns a list of paths that were removed.
    """
    runs_dir = parallel_dir(project_root) / 'runs'
    if not runs_dir.exists():
        return []
    keep = max(1, int(keep))
    now = time.time()
    run_dirs = sorted(
        [d for d in runs_dir.iterdir() if d.is_dir()],
        key=lambda d: d.stat().st_mtime,
    )
    to_delete = run_dirs[: max(0, len(run_dirs) - keep)]
    removed: list[str] = []
    for d in to_delete:
        try:
            age = now - d.stat().st_mtime
            if age < grace_seconds:
                continue
            shutil.rmtree(d)
            removed.append(str(d))
        except Exception:
            pass
    return removed


def _sanitize_path_component(value: str) -> str:
    """Return a safe filesystem component; raises ValueError if invalid."""
    if not value or not re.match(r'^[a-zA-Z0-9_.-]+$', value):
        raise ValueError(f'Unsafe path component: {value!r}')
    return value


def ensure_worker_workspace(project_root: Path, run_id: str, loop: int, slot_id: str) -> Path:
    """Create an isolated workspace copy for a worker slot.

    *slot_id* should be the **task id** (not the worker id) so that each task
    gets its own clean directory even when fewer workers than tasks exist.
    """
    slot_id = _sanitize_path_component(slot_id)
    base = parallel_dir(project_root) / 'runs' / run_id / f'loop-{loop}' / slot_id
    workspace = base / 'workspace'
    if workspace.exists():
        shutil.rmtree(workspace)

    def ignore(src: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()
        src_path = Path(src)
        try:
            rel = src_path.resolve().relative_to(project_root.resolve()) if src_path.resolve() != project_root.resolve() else Path('.')
        except ValueError:
            rel = Path('.')
        if rel == Path('.'):
            ignored.update({'.coder'})
        for name in names:
            # BUG #4 fixed: .git was previously skipped via `continue` and not ignored.
            if name in {'.git'}:
                ignored.add(name)
                continue
            if name in RUNTIME_DIRS:
                ignored.add(name)
        return ignored

    shutil.copytree(project_root, workspace, ignore=ignore, dirs_exist_ok=False)
    return workspace


def _collect_file_map(root: Path) -> dict[str, str]:
    file_map: dict[str, str] = {}
    for path in root.rglob('*'):
        if path.is_dir():
            if path.name in RUNTIME_DIRS and path != root:
                continue
            continue
        rel = path.relative_to(root)
        if any(part in RUNTIME_DIRS for part in rel.parts):
            continue
        try:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
        except Exception:
            continue
        file_map[str(rel)] = digest
    return file_map


def collect_workspace_changes(base_root: Path, worker_root: Path) -> dict:
    base = _collect_file_map(base_root)
    worker = _collect_file_map(worker_root)
    changed = sorted([path for path, digest in worker.items() if base.get(path) != digest])
    deleted = sorted([path for path in base if path not in worker])
    return {'changed': changed, 'deleted': deleted}


def detect_parallel_conflicts(task_results: list[dict]) -> list[dict]:
    owners: dict[str, str] = {}
    conflicts: list[dict] = []
    for result in task_results:
        files = set(result.get('changedFiles') or []) | set(result.get('deletedFiles') or [])
        overlap = sorted([path for path in files if path in owners and owners[path] != result.get('taskId')])
        if overlap:
            conflicts.append({'taskId': result.get('taskId'), 'paths': overlap})
        for path in files:
            owners.setdefault(path, str(result.get('taskId') or ''))
    return conflicts


def compute_verifier_priority(task: dict, previous_results: list[dict] | None = None) -> str:
    """Compute priority for a verifier task based on multiple factors.

    Priority factors:
    - Failed attempts from previous loops (higher priority)
    - Task has 'high' priority flag
    - Has dependencies on other tasks
    - Risk level of changes
    """
    priority_score = 50  # Default medium

    # Check if task has explicit high priority
    if str(task.get('priority', '')).lower() == 'high':
        priority_score += 30

    # Check for previous failed verification attempts
    task_id = str(task.get('taskId') or '')
    if previous_results:
        for prev in previous_results:
            if str(prev.get('taskId') or '') == task_id:
                prev_status = str(prev.get('status') or '').lower()
                if prev_status in ('blocked', 'needs_fix'):
                    priority_score += 40
                elif prev_status == 'partial':
                    priority_score += 20

    # Check for critical files in changes (config, security, main entry points)
    changed_files = set(task.get('changedFiles') or []) | set(task.get('deletedFiles') or [])
    critical_patterns = {'config', 'security', 'auth', 'main', 'index', 'app.js', 'main.py', '__init__'}
    critical_files = [f for f in changed_files if any(p in f.lower() for p in critical_patterns)]
    if critical_files:
        priority_score += 15

    # Determine final priority
    if priority_score >= 80:
        return VERIFIER_PRIORITY_HIGH
    elif priority_score >= 50:
        return VERIFIER_PRIORITY_MEDIUM
    else:
        return VERIFIER_PRIORITY_LOW


def prioritize_verifier_tasks(tasks: list[dict], previous_results: list[dict] | None = None, enabled: bool = True) -> list[dict]:
    """Sort tasks by priority if enabled, otherwise return in original order."""
    if not enabled or not tasks:
        return tasks

    # Assign priorities
    for task in tasks:
        task['_priority'] = compute_verifier_priority(task, previous_results)

    # Sort by priority (high > medium > low)
    priority_order = {VERIFIER_PRIORITY_HIGH: 0, VERIFIER_PRIORITY_MEDIUM: 1, VERIFIER_PRIORITY_LOW: 2}
    return sorted(tasks, key=lambda t: priority_order.get(t.get('_priority', 'medium'), 1))


def detect_verifier_conflicts(merged_tasks: list[dict]) -> list[dict]:
    """Detect conflicts between verifier tasks based on overlapping file changes."""
    conflicts = []

    for i, task1 in enumerate(merged_tasks):
        files1 = set(task1.get('changedFiles') or []) | set(task1.get('deletedFiles') or [])
        for task2 in merged_tasks[i + 1:]:
            files2 = set(task2.get('changedFiles') or []) | set(task2.get('deletedFiles') or [])
            overlap = sorted(files1 & files2)
            if overlap:
                conflicts.append({
                    'taskId1': str(task1.get('taskId') or ''),
                    'taskId2': str(task2.get('taskId') or ''),
                    'overlappingFiles': overlap,
                })

    return conflicts


def apply_parallel_changes(project_root: Path, worker_root: Path, changed: list[str], deleted: list[str]) -> list[str]:
    applied: list[str] = []
    for rel in changed:
        src = worker_root / rel
        dst = project_root / rel
        if not src.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        # BUG #7 fixed: check dst.exists() BEFORE copy2 so "created" is reachable.
        action = 'modified' if dst.exists() else 'created'
        shutil.copy2(src, dst)
        applied.append(f'{action} {rel}')
    for rel in deleted:
        dst = project_root / rel
        if dst.exists() and dst.is_file():
            dst.unlink()
            applied.append(f'deleted {rel}')
        else:
            # BUG #8: log skipped deletions so callers have a complete audit trail.
            applied.append(f'skipped_missing {rel}')
    return applied


def run_parallel_tasks(
    *,
    tasks: list[dict],
    workers: list[dict],
    run_id: str,
    loop: int,
    project_root: Path,
    run_worker: Callable[[dict, dict, Path], dict],
    on_worker_start: Callable[[dict, dict], None] | None = None,
    worker_timeout: int = WORKER_THREAD_TIMEOUT,
) -> list[dict]:
    """Execute *tasks* in parallel across *workers*.

    Each task gets its own isolated workspace named by **task id** (not worker
    id) so that round-robin assignment of tasks to workers never overwrites a
    workspace that is still being used.

    Parameters
    ----------
    on_worker_start:
        Optional callback invoked with (task, worker) just before the worker
        thread is submitted.  Useful for updating live status displays.
    worker_timeout:
        Maximum seconds to wait for a single worker thread.  Timed-out workers
        are recorded as ``blocked``.
    """
    if not tasks:
        return []
    results: list[dict] = []
    with ThreadPoolExecutor(max_workers=max(1, len(workers))) as pool:
        future_map: dict = {}
        for idx, task in enumerate(tasks):
            # BUG #1 fixed: workspace named by task id, not worker id.
            # Previously same workspace was reused (and wiped) for multiple
            # tasks assigned to the same worker via round-robin.
            task_id = str(task.get('id') or f'task-{idx + 1}')
            worker = dict(workers[idx % len(workers)])
            worker['taskId'] = task_id
            workspace = ensure_worker_workspace(project_root, run_id, loop, task_id)
            if on_worker_start:
                try:
                    on_worker_start(task, worker)
                except Exception:
                    pass
            future = pool.submit(run_worker, task, worker, workspace)
            future_map[future] = {'task': task, 'worker': worker, 'workspace': workspace}
        # BUG #5 fixed: use timeout so a hanging worker doesn't block forever.
        try:
            completed_iter = as_completed(future_map, timeout=worker_timeout + 30)
        except Exception:
            completed_iter = as_completed(future_map)
        for future in completed_iter:
            meta = future_map[future]
            task = meta['task']
            worker = meta['worker']
            workspace = meta['workspace']
            cleanup_workspace = False
            try:
                result = dict(future.result(timeout=worker_timeout) or {})
            except FuturesTimeoutError:
                cleanup_workspace = True
                result = {
                    'taskId': task.get('id'),
                    'workerId': worker.get('id'),
                    'agent': worker.get('agent'),
                    'status': 'blocked',
                    'raw': f'[parallel worker timed out after {worker_timeout}s]',
                    'json': {
                        'status': 'blocked',
                        'summary': f'Worker timed out after {worker_timeout}s',
                        'notes': 'Provider did not respond in time',
                    },
                    'error': {
                        'type': 'FuturesTimeoutError',
                        'message': f'Worker timed out after {worker_timeout}s',
                        'timeout_seconds': worker_timeout,
                    },
                }
            except Exception as exc:
                cleanup_workspace = True
                import traceback
                tb = traceback.format_exception(type(exc), exc, exc.__traceback__)
                result = {
                    'taskId': task.get('id'),
                    'workerId': worker.get('id'),
                    'agent': worker.get('agent'),
                    'status': 'blocked',
                    'raw': f'[parallel worker failed] {exc}',
                    'json': {'status': 'blocked', 'summary': str(exc), 'notes': str(exc)},
                    'error': {
                        'type': type(exc).__name__,
                        'message': str(exc),
                        'traceback': ''.join(tb[-3:]) if tb else '',
                    },
                }
            if cleanup_workspace:
                changes = {'changed': [], 'deleted': []}
                try:
                    shutil.rmtree(workspace)
                except Exception:
                    pass
            else:
                changes = collect_workspace_changes(project_root, workspace)
            result['taskId'] = str(task.get('id'))
            result['workerId'] = str(worker.get('id'))
            result['agent'] = str(worker.get('agent'))
            result['workspace'] = str(workspace)
            result['changedFiles'] = changes['changed']
            result['deletedFiles'] = changes['deleted']
            results.append(result)
    return sorted(results, key=lambda item: str(item.get('taskId') or ''))
