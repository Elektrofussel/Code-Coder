from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from datetime import datetime
from pathlib import Path

from .config import load_cfg, get_state
from .orchestrator_defs import (
    CODER_HOME,
    WATCHDOG_FILE,
    BOSS_SESSION,
    ts,
    log,
    _watchdog_config,
)
from .defaults import (
    CLEANUP_GRACE_PERIOD_SECONDS,
)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _read_proc_cmdline(pid: int) -> str:
    try:
        raw = Path(f'/proc/{pid}/cmdline').read_bytes()
    except Exception:
        return ''
    return raw.replace(b'\x00', b' ').decode('utf-8', errors='ignore').strip()


def _read_proc_cwd(pid: int) -> str:
    try:
        return os.readlink(f'/proc/{pid}/cwd')
    except Exception:
        return ''


def _read_proc_ppid(pid: int) -> int:
    try:
        raw = Path(f'/proc/{pid}/stat').read_text(encoding='utf-8', errors='ignore').split()
        return int(raw[3])
    except Exception:
        return 0


def _collect_descendants(root_pid: int) -> set[int]:
    parents: dict[int, list[int]] = {}
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        ppid = _read_proc_ppid(pid)
        parents.setdefault(ppid, []).append(pid)
    seen: set[int] = set()
    pending = [root_pid]
    while pending:
        pid = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        pending.extend(parents.get(pid, []))
    return seen


def _is_agent_process(cmdline: str) -> bool:
    markers = (
        'python3 -m coder.orchestrator code',
        'python3 -m coder.orchestrator run',
        'claude --model',
        '/usr/bin/codex',
        '@openai/codex',
        'kimi --quiet',
        'kimi -p',
        'gemini -p',
        'gemini --yolo',
    )
    return any(marker in cmdline for marker in markers)


def _find_orphan_boss_processes(project_root: Path | None) -> list[int]:
    """Find boss-agent processes (kimi, gemini, etc.) that are not children of a tracked run_pid."""
    if not project_root:
        return []
    project_str = str(project_root)
    boss_markers = ('kimi --quiet', 'kimi -p', 'gemini -p', 'gemini --yolo')
    pids: list[int] = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid <= 1 or pid == os.getpid():
            continue
        cmdline = _read_proc_cmdline(pid)
        if not cmdline:
            continue
        # Check if it's a boss agent process
        is_boss = any(m in cmdline for m in boss_markers)
        if not is_boss:
            continue
        # Check if it's associated with our project
        cwd = _read_proc_cwd(pid)
        if cwd == project_str or project_str in cmdline:
            pids.append(pid)
    return sorted(set(pids))


def _candidate_agent_pids(project_root: Path) -> list[int]:
    project_str = str(project_root)
    pids: list[int] = []
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        cmdline = _read_proc_cmdline(pid)
        if not cmdline or not _is_agent_process(cmdline):
            continue
        cwd = _read_proc_cwd(pid)
        if cwd == project_str or project_str in cmdline:
            pids.append(pid)
    return sorted(set(pids))


def _terminate_pids(pids: set[int], force_after: float = 2.0) -> list[int]:
    targets = sorted(pid for pid in pids if pid > 1 and pid != os.getpid())
    if not targets:
        return []
    for pid in targets:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except Exception:
            pass
    deadline = time.time() + force_after
    alive = {pid for pid in targets if _pid_alive(pid)}
    while alive and time.time() < deadline:
        time.sleep(0.1)
        alive = {pid for pid in alive if _pid_alive(pid)}
    for pid in sorted(alive):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except Exception:
            pass
    time.sleep(0.05)
    return targets


def cleanup_orphan_agent_processes(project_root: Path, keep: set[int] | None = None) -> list[int]:
    keep = keep or set()
    stale = {pid for pid in _candidate_agent_pids(project_root) if pid not in keep}
    return _terminate_pids(stale)


def _mark_watchdog_terminal(project_root: Path, status: str, detail: str) -> None:
    data = load_watchdog(project_root)
    now = ts()
    changed = False
    for actor, raw in (data.get('actors') or {}).items():
        if str(raw.get('status', '')) in ('running', 'recovering'):
            raw['status'] = status
            raw['updatedAt'] = now
            raw['heartbeatAt'] = now
            raw['detail'] = detail[:500]
            changed = True
    if changed:
        data['updatedAt'] = now
        data['lastRecovery'] = f'[{now}] system: {detail[:120]}'
        save_watchdog(project_root, data)


def reconcile_runtime_state(cfg: dict | None = None, repair: bool = True) -> dict:
    from .orchestrator_state import (
        clear_parallel_runtime_state,
        load_current_run,
        save_current_run,
    )
    from .config import set_state
    from .orchestrator import _configured_project_root, supervisor_snapshot

    cfg = cfg or load_cfg()
    state = get_state()
    if str(state.get('status', 'idle')) != 'running':
        return state
    project_root = _configured_project_root(cfg, state=state)
    run_meta = load_current_run(project_root) if project_root.exists() else {}
    run_pid = int(state.get('runPid') or run_meta.get('pid') or 0)
    if run_pid and _pid_alive(run_pid):
        return state
    reason = f'run pid {run_pid} is not alive' if run_pid else 'run pid missing'
    killed: list[int] = []
    if repair and project_root.exists():
        killed = cleanup_orphan_agent_processes(project_root)
        _mark_watchdog_terminal(project_root, 'stale', f'Stale runtime bereinigt: {reason}')
    corrected = dict(state)
    corrected['status'] = 'idle'
    corrected['finished'] = ts()
    corrected['projectRoot'] = str(project_root)
    corrected['roles'] = state.get('roles') or cfg.get('roles', {})
    corrected['staleRuntime'] = True
    corrected['staleReason'] = reason
    corrected.pop('runPid', None)
    if killed:
        corrected['recoveredPids'] = killed[:20]
    if repair:
        set_state(corrected)
        if run_meta:
            run_meta['status'] = 'stale'
            run_meta['finishedAt'] = corrected['finished']
            run_meta['staleReason'] = reason
            save_current_run(project_root, run_meta)
        if project_root.exists():
            clear_parallel_runtime_state(project_root)
            supervisor_snapshot(project_root, cfg=cfg, persist=True)
    return corrected


def stop_active_run(project_root: Path | None = None, stop_boss: bool = True) -> dict:
    from .orchestrator_state import (
        clear_parallel_runtime_state,
        load_current_run,
        save_current_run,
        clear_pause_request,
    )
    from .config import set_state
    from .orchestrator import _configured_project_root, has_tmux, supervisor_snapshot

    cfg = load_cfg()
    state = get_state()
    project_root = project_root or _configured_project_root(cfg, state=state)
    run_meta = load_current_run(project_root) if project_root.exists() else {}
    keep: set[int] = set()
    target_pids: set[int] = set()
    run_pid = int(state.get('runPid') or run_meta.get('pid') or 0)
    if run_pid and _pid_alive(run_pid):
        target_pids |= _collect_descendants(run_pid)
    killed = _terminate_pids(target_pids)
    killed += cleanup_orphan_agent_processes(project_root, keep=keep) if project_root.exists() else []
    if stop_boss:
        # Always try tmux session kill first
        if has_tmux():
            subprocess.run(['tmux', 'kill-session', '-t', BOSS_SESSION], check=False)
        # If run_pid was 0 (e.g. boss started via 'boss --no-attach'), the boss process
        # may not have been tracked. Find and kill any orphan boss process directly.
        if not run_pid or not _pid_alive(run_pid):
            orphan_boss_pids = _find_orphan_boss_processes(project_root)
            if orphan_boss_pids:
                killed.extend(_terminate_pids(set(orphan_boss_pids)))
    roles = state.get('roles') or cfg.get('roles', {})
    finished_at = ts()
    set_state({
        'status': 'idle',
        'finished': finished_at,
        'projectRoot': str(project_root),
        'roles': roles,
        'stopped': True,
        'stoppedPids': sorted(set(killed))[:20],
    })
    if project_root.exists():
        _mark_watchdog_terminal(project_root, 'stopped', 'Lauf manuell gestoppt')
    if run_meta:
        run_meta['status'] = 'stopped'
        run_meta['finishedAt'] = finished_at
        run_meta['stoppedPids'] = sorted(set(killed))[:20]
        save_current_run(project_root, run_meta)
    clear_pause_request(project_root)
    if project_root.exists():
        clear_parallel_runtime_state(project_root)
        supervisor_snapshot(project_root, cfg=cfg, persist=True)
    return {'projectRoot': str(project_root), 'killedPids': sorted(set(killed))}


def maybe_apply_pause_request(
    project_root: Path,
    cfg: dict,
    roles: dict,
    run_meta: dict,
    *,
    stage: str,
    loop: int,
) -> bool:
    from .orchestrator_state import (
        load_pause_request_state,
        save_pause_request_state,
        save_current_run,
        clear_pause_request,
        record_recovery_event,
    )
    from .orchestrator_defs import append_protocol
    from .config import set_state
    from .orchestrator import supervisor_snapshot

    pause = load_pause_request_state(project_root)
    if not pause.get('requestedAt'):
        return False
    paused_at = ts()
    reason = str(pause.get('reason') or '').strip()
    detail = f'Pause vor {stage} in Loop {loop}' if loop else f'Pause vor {stage}'
    note = reason or detail
    pause['appliedAt'] = paused_at
    save_pause_request_state(project_root, pause)
    append_protocol(
        project_root,
        'system',
        'run-paused',
        f"stage={stage}\nloop={loop or '-'}\nreason={note}",
    )
    record_recovery_event(
        project_root,
        'supervisor',
        f'pause-{stage}',
        'pause',
        'paused',
        detail=note,
        loop=loop,
    )
    _mark_watchdog_terminal(project_root, 'paused', f'Lauf pausiert: {note}')
    run_meta['status'] = 'paused'
    run_meta['finishedAt'] = paused_at
    run_meta['pausedAt'] = paused_at
    run_meta['pauseReason'] = note
    save_current_run(project_root, run_meta)
    set_state({
        'status': 'paused',
        'finished': paused_at,
        'projectRoot': str(project_root),
        'roles': roles,
        'runId': run_meta['runId'],
        'pauseReason': note,
    })
    clear_pause_request(project_root)
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    print(f'Run pausiert in: {project_root}')
    return True


def pause_run(reason: str = '') -> None:
    from .orchestrator_state import (
        load_current_run,
        request_pause_run,
    )
    from .orchestrator import _configured_project_root, supervisor_snapshot

    cfg = load_cfg()
    state = reconcile_runtime_state(cfg, repair=True)
    project_root = _configured_project_root(cfg, state=state)
    if not project_root.exists():
        raise SystemExit(f'Projekt-Root nicht gefunden: {project_root}')
    current = load_current_run(project_root)
    current_status = str((current.get('status') or state.get('status') or 'idle')).lower()
    if current_status == 'paused':
        print(f'Run ist bereits pausiert: {project_root}')
        return
    active_run = current_status in ('running', 'warmup', 'recovering', 'degraded') or bool(state.get('runPid'))
    if not active_run:
        raise SystemExit('Kein aktiver Run gefunden, der pausiert werden kann.')
    payload = request_pause_run(project_root, reason=reason, requested_by='cli')
    supervisor_snapshot(project_root, cfg=cfg, persist=True)
    print(f"Pause angefordert fuer: {project_root} | reason={payload.get('reason') or '-'}")


def watchdog_path(project_root: Path) -> Path:
    return project_root / '.coder' / WATCHDOG_FILE


def load_watchdog(project_root: Path) -> dict:
    path = watchdog_path(project_root)
    if not path.exists():
        return {'updatedAt': '', 'lastRecovery': '', 'actors': {}, 'history': []}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        return {'updatedAt': '', 'lastRecovery': '', 'actors': {}, 'history': []}
    data.setdefault('updatedAt', '')
    data.setdefault('lastRecovery', '')
    data.setdefault('actors', {})
    data.setdefault('history', [])
    return data


def save_watchdog(project_root: Path, data: dict) -> None:
    from .orchestrator_state import _write_current_run_copy
    from .orchestrator import supervisor_snapshot

    path = watchdog_path(project_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    data['history'] = (data.get('history') or [])[-30:]
    text = json.dumps(data, ensure_ascii=False, indent=2)
    path.write_text(text, encoding='utf-8')
    _write_current_run_copy(project_root, f'.coder/{WATCHDOG_FILE}', text + '\n')
    try:
        supervisor_snapshot(project_root, persist=True)
    except Exception:
        pass


def _parse_ts(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except Exception:
        return None


def watchdog_mark(
    project_root: Path,
    actor: str,
    phase: str,
    status: str,
    timeout_s: int = 0,
    detail: str = '',
    recovery: str = '',
    retries: int = 0,
) -> None:
    data = load_watchdog(project_root)
    now = ts()
    actors = data.setdefault('actors', {})
    current = actors.get(actor, {})
    started_at = current.get('startedAt') if current.get('status') in ('running', 'recovering') else now
    entry = {
        'actor': actor,
        'phase': phase,
        'status': status,
        'timeoutSec': int(timeout_s or 0),
        'startedAt': started_at,
        'heartbeatAt': now,
        'updatedAt': now,
        'detail': detail[:500],
        'recovery': recovery[:200],
        'retries': int(retries or 0),
    }
    started_dt = _parse_ts(started_at)
    if status not in ('running', 'recovering') and started_dt:
        entry['durationSec'] = max(0, int((datetime.now() - started_dt).total_seconds()))
    actors[actor] = entry
    data['updatedAt'] = now
    if recovery:
        data['lastRecovery'] = f'[{now}] {actor}: {recovery}'
    data.setdefault('history', []).append(
        {
            'ts': now,
            'actor': actor,
            'phase': phase,
            'status': status,
            'detail': detail[:200],
            'recovery': recovery[:120],
        }
    )
    save_watchdog(project_root, data)


def watchdog_begin(project_root: Path, actor: str, phase: str, timeout_s: int, detail: str = '') -> None:
    watchdog_mark(project_root, actor, phase, 'running', timeout_s=timeout_s, detail=detail)


def watchdog_recover(project_root: Path, actor: str, phase: str, timeout_s: int, detail: str, recovery: str, retries: int = 0) -> None:
    watchdog_mark(
        project_root,
        actor,
        phase,
        'recovering',
        timeout_s=timeout_s,
        detail=detail,
        recovery=recovery,
        retries=retries,
    )


def watchdog_end(project_root: Path, actor: str, phase: str, status: str, detail: str = '') -> None:
    watchdog_mark(project_root, actor, phase, status, detail=detail)


def watchdog_snapshot(project_root: Path, cfg: dict | None = None) -> dict:
    data = load_watchdog(project_root)
    now = datetime.now()
    _wc = _watchdog_config(cfg)
    actors_out: dict[str, dict] = {}
    active: list[str] = []
    stuck: list[str] = []
    starting: list[str] = []
    slow: list[str] = []
    for actor, raw in (data.get('actors') or {}).items():
        status = str(raw.get('status', 'idle'))
        heartbeat = _parse_ts(str(raw.get('heartbeatAt', '')))
        age = max(0, int((now - heartbeat).total_seconds())) if heartbeat else 0
        timeout_s = int(raw.get('timeoutSec') or 0)
        active_status = status in ('running', 'recovering', 'dispatch', 'warmup', 'starting', 'slow')
        stale = active_status and timeout_s > 0 and age > timeout_s + _wc['grace']
        starting_now = active_status and age <= _wc['starting']
        slow_threshold = max(_wc['slowMin'], int(timeout_s * _wc['slowRatio'])) if timeout_s > 0 else 0
        slow_now = active_status and not stale and not starting_now and timeout_s > 0 and age >= slow_threshold
        item = dict(raw)
        item['ageSec'] = age
        item['stale'] = stale
        item['starting'] = starting_now
        item['slow'] = slow_now
        actors_out[actor] = item
        if active_status:
            active.append(actor)
        if starting_now:
            starting.append(actor)
        if slow_now:
            slow.append(actor)
        if stale:
            stuck.append(actor)
    return {
        'updatedAt': data.get('updatedAt', ''),
        'lastRecovery': data.get('lastRecovery', ''),
        'actors': actors_out,
        'activeActors': active,
        'startingActors': starting,
        'slowActors': slow,
        'stuckActors': stuck,
    }
