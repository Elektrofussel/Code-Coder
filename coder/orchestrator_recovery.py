from __future__ import annotations

import json
import re
from pathlib import Path

from .config import load_cfg, get_state
from .orchestrator_defs import (
    ts,
    log,
    append_protocol,
)
from .orchestrator_state import (
    load_current_run,
    load_loop_state,
    load_pause_request_state,
    load_recovery_history,
    load_resume_points_state,
    record_recovery_event,
    save_supervisor_state,
)
from .orchestrator_process import (
    _pid_alive,
    watchdog_snapshot,
)
from .orchestrator_status import (
    OrchestratorState,
    normalize_state,
    determine_state_from_runtime,
    get_state_metadata,
)
from .defaults import (
    INLINE_AUTO_RECOVERY_LIMIT,
)
from .provider_matrix import agent_execution_mode


def _canonical_actor_status(raw_status: str, stale: bool, slow: bool = False, starting: bool = False) -> str:
    """Determine canonical actor status using the OrchestratorState model.
    
    Maps raw actor statuses to canonical states for consistent UI representation.
    """
    status = str(raw_status or 'idle').strip().lower()
    
    # Map to canonical state first
    state = normalize_state(status)
    
    # Apply modifiers
    if stale:
        return 'stuck'
    if status == 'slow' or slow:
        return 'slow'
    
    # Map canonical states to actor-specific status strings
    actor_status_map = {
        OrchestratorState.STARTING: 'starting',
        OrchestratorState.RUNNING: 'running',
        OrchestratorState.RECOVERING: 'recovering',
        OrchestratorState.FAILED: 'blocked',
        OrchestratorState.COMPLETED: 'finished',
        OrchestratorState.IDLE: 'finished',
    }
    
    # Handle special actor statuses
    if status in ('partial', 'partial_success', 'degraded'):
        return 'degraded'
    if status in ('dispatch', 'warmup'):
        return 'running'
    if status in ('retrying',):
        return 'recovering'
    
    return actor_status_map.get(state, status or 'idle')


def _latest_runtime_artifact_json(project_root: Path, stem: str) -> tuple[int, dict | None]:
    coder_dir = project_root / '.coder'
    pattern = re.compile(rf'^{re.escape(stem)}_(\d+)\.json$')
    latest_loop = 0
    latest_data: dict | None = None
    if not coder_dir.exists():
        return 0, None
    for path in coder_dir.iterdir():
        match = pattern.match(path.name)
        if not match:
            continue
        loop = int(match.group(1))
        if loop >= latest_loop:
            latest_loop = loop
            try:
                data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
            except Exception:
                data = None
            latest_data = data if isinstance(data, dict) else None
    return latest_loop, latest_data


def load_loop_artifact(project_root: Path, stem: str, loop: int) -> tuple[str, dict | None]:
    coder_dir = project_root / '.coder'
    raw_path = coder_dir / f'{stem}_{loop}.md'
    json_path = coder_dir / f'{stem}_{loop}.json'
    raw = raw_path.read_text(encoding='utf-8', errors='ignore') if raw_path.exists() else ''
    parsed: dict | None = None
    if json_path.exists():
        try:
            data = json.loads(json_path.read_text(encoding='utf-8', errors='ignore'))
        except Exception:
            data = None
        parsed = data if isinstance(data, dict) else None
    elif raw:
        from .orchestrator import extract_json
        parsed = extract_json(raw)
    return raw, parsed


def _load_parallel_coder_task_artifacts(project_root: Path, loop: int, coder_json: dict | None) -> list[dict]:
    tasks = list((coder_json or {}).get('parallelTasks') or [])
    if not tasks:
        return []
    artifacts: list[dict] = []
    parallel_root = project_root / '.coder' / 'parallel'
    for task in tasks:
        if str(task.get('status') or '').lower() == 'blocked':
            continue
        task_id = str(task.get('taskId') or '').strip()
        if not task_id:
            continue
        path = parallel_root / f'coder_task_{int(loop)}_{task_id}.json'
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        result = dict(data.get('result') or {})
        dispatch = dict(data.get('dispatch') or {})
        meta = dict(data.get('meta') or {})
        artifacts.append(
            {
                'taskId': task_id,
                'workerId': str(meta.get('workerId') or task.get('workerId') or ''),
                'agent': str(meta.get('agent') or task.get('agent') or ''),
                'raw': str(data.get('raw') or json.dumps(result, ensure_ascii=False)),
                'json': result,
                'dispatch': dispatch,
                'changedFiles': list(meta.get('changedFiles') or task.get('changedFiles') or []),
                'deletedFiles': list(meta.get('deletedFiles') or task.get('deletedFiles') or []),
            }
        )
    return artifacts


def _history_before_loop(history: list[dict], loop: int) -> list[dict]:
    trimmed: list[dict] = []
    for entry in history:
        try:
            entry_loop = int(entry.get('loop', 0) or 0)
        except Exception:
            entry_loop = 0
        if entry_loop and entry_loop < loop:
            trimmed.append(entry)
    return trimmed


def resolve_runtime_recovery_action(
    project_root: Path,
    action: str,
    *,
    actor: str = '',
    loop: int = 0,
) -> dict:
    cfg = load_cfg()
    resume = load_resume_points_state(project_root)
    loop_state = load_loop_state(project_root)
    current = load_current_run(project_root)
    latest_loop = int(loop or resume.get('latestLoop') or loop_state.get('last_loop', 0) or 0)
    safe_point = str(resume.get('safePoint') or 'none')
    pending_items = [str(item) for item in (loop_state.get('pending_items') or []) if str(item).strip()]
    history = list(loop_state.get('history') or [])
    run_id = str(current.get('runId') or resume.get('runId') or '')
    last_review_status = str(resume.get('lastReviewStatus') or '').lower()
    start_loop = max(1, latest_loop or 1)
    resume_stage = 'dispatch'
    cached: dict[str, object] = {}
    note = ''

    if action == 'resume':
        if safe_point == 'after_review':
            if last_review_status == 'done':
                return {
                    'ok': False,
                    'message': 'Projekt ist bereits abgeschlossen; kein Resume noetig.',
                }
            start_loop = max(1, latest_loop + 1)
            resume_stage = 'dispatch'
            note = f'Resume ab Loop {start_loop} nach abgeschlossenem Review von Loop {latest_loop}'
            seed_history = history
        elif safe_point == 'after_verifier':
            resume_stage = 'review'
            note = f'Resume fuer Boss-Review von Loop {start_loop}'
            seed_history = _history_before_loop(history, start_loop)
        elif safe_point == 'after_coder':
            resume_stage = 'verifier'
            note = f'Resume fuer Verifier von Loop {start_loop}'
            seed_history = _history_before_loop(history, start_loop)
        elif safe_point == 'after_dispatch':
            resume_stage = 'coder'
            note = f'Resume fuer Coder von Loop {start_loop}'
            seed_history = _history_before_loop(history, start_loop)
        else:
            resume_stage = 'dispatch'
            note = f'Resume startet Loop {start_loop} neu ab Dispatch'
            seed_history = _history_before_loop(history, start_loop)
    elif action == 'restart':
        start_loop = max(1, loop or latest_loop or 1)
        resume_stage = 'dispatch'
        note = f'Loop {start_loop} wird komplett neu gestartet'
        seed_history = _history_before_loop(history, start_loop)
    elif action == 'retry':
        start_loop = max(1, loop or latest_loop or 1)
        if actor == 'coder':
            resume_stage = 'coder'
            note = f'Coder fuer Loop {start_loop} wird erneut gestartet'
        elif actor == 'verifier':
            resume_stage = 'verifier'
            note = f'Verifier fuer Loop {start_loop} wird erneut gestartet'
        else:
            resume_stage = 'review' if safe_point in ('after_verifier', 'after_review') else 'dispatch'
            note = f'Boss fuer Loop {start_loop} wird erneut gestartet ({resume_stage})'
        seed_history = _history_before_loop(history, start_loop)
    else:
        return {'ok': False, 'message': f'Unbekannte Recovery-Aktion: {action}'}

    if resume_stage in ('coder', 'verifier', 'review'):
        dispatch_raw, dispatch_json = load_loop_artifact(project_root, 'boss_dispatch', start_loop)
        if not dispatch_json:
            return {'ok': False, 'message': f'Kein Boss-Dispatch fuer Loop {start_loop} gefunden.'}
        cached['dispatch_raw'] = dispatch_raw
        cached['dispatch_json'] = dispatch_json
    if resume_stage in ('verifier', 'review'):
        coder_raw, coder_json = load_loop_artifact(project_root, 'coder_loop', start_loop)
        if not coder_json:
            return {'ok': False, 'message': f'Kein Coder-Ergebnis fuer Loop {start_loop} gefunden.'}
        cached['coder_raw'] = coder_raw
        cached['coder_json'] = coder_json
        cached['coder_used'] = str(next((item.get('coder') for item in history if int(item.get('loop', 0) or 0) == start_loop and item.get('coder')), cfg.get('roles', {}).get('coder', '')))
        merged_parallel_tasks = _load_parallel_coder_task_artifacts(project_root, start_loop, coder_json)
        if merged_parallel_tasks:
            cached['merged_parallel_tasks'] = merged_parallel_tasks
    if resume_stage == 'review':
        verifier_raw, verifier_json = load_loop_artifact(project_root, 'verifier_loop', start_loop)
        if not verifier_json:
            return {'ok': False, 'message': f'Kein Verifier-Ergebnis fuer Loop {start_loop} gefunden.'}
        cached['verifier_raw'] = verifier_raw
        cached['verifier_json'] = verifier_json

    seed_last_loop = 0
    if seed_history:
        try:
            seed_last_loop = max(int(entry.get('loop', 0) or 0) for entry in seed_history)
        except Exception:
            seed_last_loop = max(0, start_loop - 1)
    elif action == 'resume' and resume_stage == 'dispatch' and start_loop > 1:
        seed_last_loop = start_loop - 1

    return {
        'ok': True,
        'action': action,
        'actor': actor,
        'startLoop': start_loop,
        'resumeStage': resume_stage,
        'seedLoopState': {
            'last_loop': seed_last_loop,
            'pending_items': pending_items,
            'history': seed_history[-20:],
        },
        'cachedArtifacts': cached,
        'note': note,
        'sourceRunId': run_id,
        'safePoint': safe_point,
    }


def _recent_recovery_score(history: dict, actor_names: set[str], loop: int) -> int:
    score = 0
    for event in list(history.get('events') or [])[-12:]:
        try:
            event_loop = int(event.get('loop', 0) or 0)
        except Exception:
            event_loop = 0
        if loop and event_loop != loop:
            continue
        actor = str(event.get('actor') or '')
        if actor not in actor_names:
            continue
        outcome = str(event.get('outcome') or '').lower()
        action = str(event.get('action') or '').lower()
        if outcome in ('recovering', 'blocked', 'requested') or action in ('retry', 'retry_compact', 'restart_loop', 'resume'):
            score += 1
    return score


def recommend_runtime_recovery(project_root: Path, cfg: dict | None = None) -> dict:
    cfg = cfg or load_cfg()
    snap = supervisor_snapshot(project_root, cfg=cfg, persist=True)
    roles = snap.get('roles') or cfg.get('roles', {})
    resume = snap.get('resume') or {}
    recovery = snap.get('recovery') or {}
    safe_point = str(resume.get('safePoint') or 'none')
    latest_loop = int(resume.get('latestLoop') or (snap.get('loopState') or {}).get('lastLoop') or 0)
    run_status = str((snap.get('state') or {}).get('status') or 'idle').lower()
    blocked = set(str(item) for item in (snap.get('blockedActors') or []))
    recovering = set(str(item) for item in (snap.get('recoveringActors') or []))
    degraded = set(str(item) for item in (snap.get('degradedActors') or []))
    stuck = set(str(item) for item in (snap.get('stuckActors') or []))
    troubled = blocked | recovering | degraded | stuck
    verifier_names = {str(roles.get('verifier') or '')} - {''}
    boss_names = {str(roles.get('boss') or '')} - {''}
    coder_names = {str(roles.get('coder') or ''), str((cfg.get('fallbacks') or {}).get('coder') or '')} - {''}
    primary_coder_mode = agent_execution_mode(next(iter(coder_names), '')) if coder_names else ''
    history = {'events': list(recovery.get('events') or [])}
    last_review_status = str(resume.get('lastReviewStatus') or '').lower()

    if run_status in ('finished', 'stopped'):
        return {'ok': False, 'message': f'Kein Recovery-Bedarf: Laufstatus ist {run_status}.'}
    if not troubled and not bool(resume.get('resumeable')):
        return {'ok': False, 'message': 'Kein Recovery-Bedarf erkannt.'}
    if last_review_status == 'done':
        return {'ok': False, 'message': 'Projekt ist bereits abgeschlossen.'}

    if verifier_names & troubled and safe_point in ('after_coder', 'after_verifier', 'after_review'):
        if _recent_recovery_score(history, verifier_names, latest_loop) >= 2:
            return {
                'ok': True,
                'action': 'restart',
                'loop': latest_loop or 1,
                'actor': 'verifier',
                'reason': f'Verifier bleibt fuer Loop {latest_loop or 1} instabil; Loop wird komplett neu gestartet.',
            }
        return {
            'ok': True,
            'action': 'retry',
            'actor': 'verifier',
            'loop': latest_loop or 1,
            'reason': f'Verifier ist auffaellig ({safe_point}); gezielter Retry fuer Loop {latest_loop or 1}.',
        }

    if coder_names & troubled and safe_point in ('after_dispatch', 'after_coder', 'after_verifier', 'after_review'):
        if primary_coder_mode == 'api_structured_coder' and safe_point in ('after_review', 'after_verifier'):
            return {
                'ok': True,
                'action': 'restart',
                'loop': latest_loop or 1,
                'actor': 'coder',
                'reason': f'API-Coder blieb fuer Loop {latest_loop or 1} nach Review/Verifier zu unpraezise oder instabil; Boss soll den Loop neu und kleiner dispatchen.',
            }
        if _recent_recovery_score(history, coder_names, latest_loop) >= 2:
            return {
                'ok': True,
                'action': 'restart',
                'loop': latest_loop or 1,
                'actor': 'coder',
                'reason': f'Coder bleibt fuer Loop {latest_loop or 1} instabil; Loop wird komplett neu gestartet.',
            }
        return {
            'ok': True,
            'action': 'retry',
            'actor': 'coder',
            'loop': latest_loop or 1,
            'reason': f'Coder ist auffaellig ({safe_point}); gezielter Retry fuer Loop {latest_loop or 1}.',
        }

    if boss_names & troubled:
        if _recent_recovery_score(history, boss_names, latest_loop) >= 2:
            return {
                'ok': True,
                'action': 'restart',
                'loop': latest_loop or 1,
                'actor': 'boss',
                'reason': f'Boss bleibt fuer Loop {latest_loop or 1} instabil; Loop wird komplett neu gestartet.',
            }
        return {
            'ok': True,
            'action': 'retry',
            'actor': 'boss',
            'loop': latest_loop or 1,
            'reason': f'Boss ist auffaellig; gezielter Retry fuer Loop {latest_loop or 1}.',
        }

    if bool(resume.get('resumeable')) and safe_point != 'none':
        return {
            'ok': True,
            'action': 'resume',
            'loop': latest_loop or 1,
            'actor': '',
            'reason': f'Letzter sicherer Punkt {safe_point}; Lauf kann kontrolliert fortgesetzt werden.',
        }

    if run_status in ('blocked', 'recovering', 'degraded', 'resumeable') and latest_loop:
        return {
            'ok': True,
            'action': 'restart',
            'loop': latest_loop,
            'actor': '',
            'reason': f'Laufstatus ist {run_status}; Loop {latest_loop} wird konservativ neu gestartet.',
        }

    return {'ok': False, 'message': 'Supervisor konnte keine sinnvolle Recovery-Aktion ableiten.'}


def plan_inline_auto_recovery(
    project_root: Path,
    cfg: dict,
    current_loop: int,
    used_counts: dict[int, int],
) -> dict | None:
    recommendation = recommend_runtime_recovery(project_root, cfg=cfg)
    if not recommendation.get('ok'):
        return None
    action = str(recommendation.get('action') or '')
    actor = str(recommendation.get('actor') or '')
    target_loop = int(recommendation.get('loop') or current_loop or 0)
    if target_loop != current_loop:
        return None
    if used_counts.get(current_loop, 0) >= INLINE_AUTO_RECOVERY_LIMIT:
        return None
    plan = resolve_runtime_recovery_action(project_root, action, actor=actor, loop=target_loop)
    if not plan.get('ok'):
        return None
    merged = dict(plan)
    merged['recommendation'] = recommendation
    return merged


def apply_inline_auto_recovery(
    project_root: Path,
    loop: int,
    plan: dict,
    used_counts: dict[int, int],
) -> str:
    recommendation = plan.get('recommendation') or {}
    action = str(recommendation.get('action') or plan.get('action') or '')
    actor = str(recommendation.get('actor') or '')
    reason = str(recommendation.get('reason') or plan.get('note') or '').strip()
    used_counts[loop] = used_counts.get(loop, 0) + 1
    append_protocol(
        project_root,
        'system',
        f'loop-{loop}-auto-recover',
        f"action={action}\nactor={actor or '-'}\nreason={reason or '-'}",
    )
    record_recovery_event(
        project_root,
        actor or 'supervisor',
        f'loop-{loop}-auto-recover',
        f'auto_{action or "recover"}',
        'requested',
        detail=reason or f'Inline-Recovery fuer Loop {loop}',
        retries=used_counts[loop],
        loop=loop,
    )
    return reason or f'Auto-Recovery: {action} fuer Loop {loop}'


def _resume_snapshot(project_root: Path, run_meta: dict, loop_state: dict) -> dict:
    dispatch_loop, _ = _latest_runtime_artifact_json(project_root, 'boss_dispatch')
    coder_loop, _ = _latest_runtime_artifact_json(project_root, 'coder_loop')
    verifier_loop, _ = _latest_runtime_artifact_json(project_root, 'verifier_loop')
    review_loop, review = _latest_runtime_artifact_json(project_root, 'boss_review')
    latest_loop = max(dispatch_loop, coder_loop, verifier_loop, review_loop, int(loop_state.get('last_loop', 0) or 0))
    if review_loop:
        safe_point = 'after_review'
    elif verifier_loop:
        safe_point = 'after_verifier'
    elif coder_loop:
        safe_point = 'after_coder'
    elif dispatch_loop:
        safe_point = 'after_dispatch'
    elif (project_root / '.coder' / 'PLAN.md').exists():
        safe_point = 'plan_ready'
    else:
        safe_point = 'none'

    run_status = str(run_meta.get('status', '')).lower()
    resumeable = run_status in ('stale', 'blocked', 'recovering', 'paused')
    reason = str(run_meta.get('staleReason') or '')
    if run_status == 'running':
        pid = int(run_meta.get('pid') or 0)
        if pid and not _pid_alive(pid):
            resumeable = True
            reason = reason or f'run pid {pid} is not alive'
    stored = load_resume_points_state(project_root)
    stored_run_id = str(stored.get('runId') or '')
    current_run_id = str(run_meta.get('runId') or stored_run_id)
    if stored_run_id and current_run_id and stored_run_id == current_run_id:
        latest_loop = max(latest_loop, int(stored.get('latestLoop', 0) or 0))
        stored_safe_point = str(stored.get('safePoint') or '').strip()
        if stored_safe_point:
            safe_point = stored_safe_point
        if stored.get('pendingItems'):
            loop_pending = [str(item) for item in (stored.get('pendingItems') or []) if str(item).strip()]
        else:
            loop_pending = [str(item) for item in (loop_state.get('pending_items') or []) if str(item).strip()]
        last_review_status = str(stored.get('lastReviewStatus') or str((review or {}).get('status') or '')).lower()
    else:
        loop_pending = [str(item) for item in (loop_state.get('pending_items') or []) if str(item).strip()]
        last_review_status = str((review or {}).get('status') or '').lower()
    return {
        'runId': current_run_id,
        'latestLoop': latest_loop,
        'safePoint': safe_point,
        'resumeable': resumeable,
        'reason': reason,
        'pendingItems': loop_pending,
        'lastReviewStatus': last_review_status,
        'checkpoints': list(stored.get('checkpoints') or [])[-8:],
    }


def _supervisor_run_status(state: dict, run_meta: dict, actor_states: list[str], resume: dict) -> str:
    """Determine the canonical supervisor run status.
    
    Uses the canonical OrchestratorState model for consistent status reporting.
    """
    # Try canonical state determination first
    canonical = determine_state_from_runtime(run_meta, {"state": state, "resume": resume})
    
    # Map to supervisor-specific status strings for backward compatibility
    status_mapping = {
        OrchestratorState.IDLE: "idle",
        OrchestratorState.STARTING: "warmup",
        OrchestratorState.RUNNING: "running",
        OrchestratorState.STOPPING: "stopping",
        OrchestratorState.PAUSED: "paused",
        OrchestratorState.RESUMABLE: "resumeable",
        OrchestratorState.RECOVERING: "recovering",
        OrchestratorState.FAILED: "blocked",
        OrchestratorState.COMPLETED: "finished",
    }
    
    # Check for actor-specific overrides
    if "blocked" in actor_states:
        return "blocked"
    if "stuck" in actor_states:
        return "recovering"
    if "degraded" in actor_states:
        return "degraded"
    
    return status_mapping.get(canonical, "idle")


def build_supervisor_state(
    project_root: Path,
    cfg: dict | None = None,
    state: dict | None = None,
    run_meta: dict | None = None,
    watch: dict | None = None,
) -> dict:
    cfg = cfg or load_cfg()
    state = state or get_state()
    run_meta = run_meta or load_current_run(project_root)
    watch = watch or watchdog_snapshot(project_root)
    loop_state = load_loop_state(project_root)
    recovery = load_recovery_history(project_root)
    pause = load_pause_request_state(project_root)
    roles = run_meta.get('roles') or state.get('roles') or cfg.get('roles', {})
    pause_requested = bool(pause.get('requestedAt'))
    pause_reason = str(pause.get('reason') or run_meta.get('pauseReason') or '')
    pause_applied_at = str(pause.get('appliedAt') or run_meta.get('pausedAt') or '')

    actors: dict[str, dict] = {}
    active: list[str] = []
    stuck: list[str] = []
    starting: list[str] = []
    slow: list[str] = []
    degraded: list[str] = []
    recovering: list[str] = []
    blocked: list[str] = []
    actor_states: list[str] = []
    for actor, raw in (watch.get('actors') or {}).items():
        canonical = _canonical_actor_status(
            str(raw.get('status', 'idle')),
            bool(raw.get('stale')),
            slow=bool(raw.get('slow')),
            starting=bool(raw.get('starting')),
        )
        item = dict(raw)
        item['supervisorStatus'] = canonical
        actors[actor] = item
        actor_states.append(canonical)
        if canonical in ('starting', 'running', 'slow', 'recovering'):
            active.append(actor)
        if canonical == 'starting':
            starting.append(actor)
        if canonical == 'slow':
            slow.append(actor)
        if canonical == 'stuck':
            stuck.append(actor)
        if canonical == 'degraded':
            degraded.append(actor)
        if canonical == 'recovering':
            recovering.append(actor)
        if canonical == 'blocked':
            blocked.append(actor)

    resume = _resume_snapshot(project_root, run_meta, loop_state)
    run_status = _supervisor_run_status(state, run_meta, actor_states, resume)
    run_pid = int(state.get('runPid') or run_meta.get('pid') or 0)
    run_alive = bool(run_pid and _pid_alive(run_pid))
    
    # Include canonical state for new clients
    canonical_state = determine_state_from_runtime(run_meta, {"state": state, "resume": resume})
    state_metadata = get_state_metadata(canonical_state)

    supervisor = {
        'updatedAt': ts(),
        'projectRoot': str(project_root),
        'roles': roles,
        'state': {
            'status': run_status,
            'canonicalStatus': canonical_state.value,
            'stateMetadata': state_metadata,
            'projectRoot': str(project_root),
            'roles': roles,
            'runId': str(run_meta.get('runId') or state.get('runId') or ''),
            'runPid': run_pid,
            'runAlive': run_alive,
            'staleRuntime': bool(state.get('staleRuntime')),
            'staleReason': str(state.get('staleReason') or ''),
        },
        'run': run_meta,
        'actors': actors,
        'activeActors': active,
        'startingActors': starting,
        'slowActors': slow,
        'stuckActors': stuck,
        'degradedActors': degraded,
        'recoveringActors': recovering,
        'blockedActors': blocked,
        'watchdog': {
            'updatedAt': watch.get('updatedAt', ''),
            'lastRecovery': watch.get('lastRecovery', ''),
        },
        'recovery': {
            'updatedAt': recovery.get('updatedAt', ''),
            'lastDecision': recovery.get('lastEvent') or {},
            'events': list(recovery.get('events') or [])[-10:],
        },
        'pause': {
            'requested': pause_requested or str(run_meta.get('status') or '').lower() == 'paused',
            'requestedAt': str(pause.get('requestedAt') or pause_applied_at),
            'requestedBy': str(pause.get('requestedBy') or ''),
            'reason': pause_reason,
            'appliedAt': pause_applied_at,
        },
        'resume': resume,
        'loopState': {
            'lastLoop': int(loop_state.get('last_loop', 0) or 0),
            'pendingItems': [str(item) for item in (loop_state.get('pending_items') or []) if str(item).strip()],
        },
    }
    return supervisor


def supervisor_snapshot(project_root: Path, cfg: dict | None = None, persist: bool = False) -> dict:
    if not project_root.exists():
        return {
            'updatedAt': '',
            'projectRoot': str(project_root),
            'roles': (cfg or load_cfg()).get('roles', {}),
            'state': {'status': 'idle', 'projectRoot': str(project_root), 'roles': (cfg or load_cfg()).get('roles', {})},
            'run': {},
            'actors': {},
            'activeActors': [],
            'startingActors': [],
            'slowActors': [],
            'stuckActors': [],
            'degradedActors': [],
            'recoveringActors': [],
            'blockedActors': [],
            'watchdog': {'updatedAt': '', 'lastRecovery': ''},
            'recovery': {'updatedAt': '', 'lastDecision': {}, 'events': []},
            'pause': {'requested': False, 'requestedAt': '', 'requestedBy': '', 'reason': '', 'appliedAt': ''},
            'resume': {'runId': '', 'latestLoop': 0, 'safePoint': 'none', 'resumeable': False, 'reason': '', 'pendingItems': [], 'lastReviewStatus': '', 'checkpoints': []},
            'loopState': {'lastLoop': 0, 'pendingItems': []},
        }
    data = build_supervisor_state(project_root, cfg=cfg)
    if persist:
        save_supervisor_state(project_root, data)
    return data

