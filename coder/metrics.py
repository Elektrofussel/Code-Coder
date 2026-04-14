# Metrics Export
# ==============
# Exposes runtime metrics in Prometheus/OpenMetrics format and JSON.

import json
import os
from pathlib import Path
from datetime import datetime
from .config import _get_cfg_cached, get_state, LOG

METRICS_FILE = Path.home() / '.coder' / 'metrics.json'
METRICS_PROM = Path.home() / '.coder' / 'metrics.prom'


def _task_queue_status_counts(tasks: list[dict]) -> dict[str, int]:
    counts = {
        'total': len(tasks or []),
        'pending': 0,
        'running': 0,
        'completed': 0,
        'blocked': 0,
    }
    for task in tasks or []:
        status = str(task.get('status') or task.get('stage') or '').strip().lower()
        if status in {'queued', 'pending', 'waiting'}:
            counts['pending'] += 1
        elif status in {'running', 'dispatch', 'starting', 'warmup', 'recovering'}:
            counts['running'] += 1
        else:
            counts['completed'] += 1
            if status in {'blocked', 'failed', 'error', 'cancelled'}:
                counts['blocked'] += 1
    return counts


def collect_metrics(project_root: Path | None = None) -> dict:
    """Collect current runtime metrics."""
    cfg = _get_cfg_cached()
    state = get_state()

    metrics = {
        'timestamp': datetime.now().isoformat(timespec='seconds'),
        'app': 'code-coder',
        'version': os.environ.get('CODE_CODER_VERSION', 'unknown'),
        'runtime': {
            'status': state.get('status', 'idle'),
            'project_root': str(project_root or state.get('projectRoot', '')),
            'run_id': state.get('runId', ''),
            'loop': state.get('loop', 0),
        },
        'config': {
            'boss': cfg.get('roles', {}).get('boss', '-'),
            'coder': cfg.get('roles', {}).get('coder', '-'),
            'verifier': cfg.get('roles', {}).get('verifier', '-'),
            'parallel_enabled': cfg.get('parallel', {}).get('enabled', False),
            'parallel_workers': len(cfg.get('parallel', {}).get('workers', [])),
        },
    }

    # Add parallel metrics if project root exists
    if project_root and project_root.exists():
        try:
            from .orchestrator import parallel_runtime_snapshot
            parallel = parallel_runtime_snapshot(project_root, cfg)
            task_counts = _task_queue_status_counts(list(parallel.get('taskQueue') or []))
            metrics['parallel'] = {
                'enabled': parallel.get('enabled', False),
                'max_workers': parallel.get('maxWorkers', 0),
                'active_workers': len([w for w in (parallel.get('workers') or []) if w.get('status') == 'running']),
                'task_queue_total': task_counts['total'],
                'task_queue_pending': task_counts['pending'],
                'task_queue_running': task_counts['running'],
                'task_queue_completed': task_counts['completed'],
                'task_queue_blocked': task_counts['blocked'],
                'verifier_queue': len(parallel.get('verifierQueue', [])),
            }
        except Exception:
            pass

    # Add log file info
    if LOG.exists():
        metrics['log'] = {
            'path': str(LOG),
            'size_bytes': LOG.stat().st_size,
            'modified': datetime.fromtimestamp(LOG.stat().st_mtime).isoformat(),
        }

    return metrics


def export_metrics_json(path: str | Path | None = None) -> str:
    """Export metrics as JSON to file or return as string."""
    project_root = None
    state = get_state()
    pr = state.get('projectRoot')
    if pr:
        project_root = Path(pr)

    metrics = collect_metrics(project_root)
    json_str = json.dumps(metrics, indent=2, ensure_ascii=False)

    if path:
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json_str, encoding='utf-8')
        return str(out_path)

    return json_str


def export_metrics_prometheus(path: str | Path | None = None) -> str:
    """Export metrics in Prometheus/OpenMetrics format."""
    project_root = None
    state = get_state()
    pr = state.get('projectRoot')
    if pr:
        project_root = Path(pr)

    metrics = collect_metrics(project_root)
    lines = ['# HELP code_coder_info Code-Coder information']
    lines.append('# TYPE code_coder_info gauge')
    lines.append(f'code_coder_info{{version="{metrics["version"]}"}} 1')

    runtime = metrics.get('runtime', {})
    lines.append('# HELP code_coder_runtime_status Current runtime status')
    lines.append('# TYPE code_coder_runtime_status gauge')
    status_map = {'idle': 0, 'running': 1, 'paused': 2, 'blocked': 3, 'done': 4}
    status_val = status_map.get(runtime.get('status', 'idle'), 0)
    lines.append(f'code_coder_runtime_status {status_val}')

    if runtime.get('loop'):
        lines.append('# HELP code_coder_loop Current loop number')
        lines.append('# TYPE code_coder_loop gauge')
        lines.append(f'code_coder_loop {runtime.get("loop", 0)}')

    config = metrics.get('config', {})
    lines.append('# HELP code_coder_parallel_enabled Whether parallel mode is enabled')
    lines.append('# TYPE code_coder_parallel_enabled gauge')
    lines.append(f'code_coder_parallel_enabled {int(config.get("parallel_enabled", False))}')

    if config.get('parallel_workers'):
        lines.append('# HELP code_coder_parallel_workers Number of configured workers')
        lines.append('# TYPE code_coder_parallel_workers gauge')
        lines.append(f'code_coder_parallel_workers {config.get("parallel_workers", 0)}')

    parallel = metrics.get('parallel', {})
    if parallel:
        lines.append('# HELP code_coder_active_workers Number of currently running workers')
        lines.append('# TYPE code_coder_active_workers gauge')
        lines.append(f'code_coder_active_workers {parallel.get("active_workers", 0)}')

        lines.append('# HELP code_coder_task_queue_total Total tasks in queue')
        lines.append('# TYPE code_coder_task_queue_total gauge')
        lines.append(f'code_coder_task_queue_total {parallel.get("task_queue_total", 0)}')

        lines.append('# HELP code_coder_task_queue_pending Pending tasks in queue')
        lines.append('# TYPE code_coder_task_queue_pending gauge')
        lines.append(f'code_coder_task_queue_pending {parallel.get("task_queue_pending", 0)}')

        lines.append('# HELP code_coder_task_queue_running Running tasks in queue')
        lines.append('# TYPE code_coder_task_queue_running gauge')
        lines.append(f'code_coder_task_queue_running {parallel.get("task_queue_running", 0)}')

        lines.append('# HELP code_coder_task_queue_completed Completed tasks in queue')
        lines.append('# TYPE code_coder_task_queue_completed gauge')
        lines.append(f'code_coder_task_queue_completed {parallel.get("task_queue_completed", 0)}')

        lines.append('# HELP code_coder_verifier_queue Verifier queue length')
        lines.append('# TYPE code_coder_verifier_queue gauge')
        lines.append(f'code_coder_verifier_queue {parallel.get("verifier_queue", 0)}')

    lines.append(f'# Exported at {metrics["timestamp"]}')
    prom_str = '\n'.join(lines) + '\n'

    if path:
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(prom_str, encoding='utf-8')
        return str(out_path)

    return prom_str


def metrics_command(output_format: str = 'json') -> None:
    """CLI command to print metrics."""
    if output_format == 'prometheus' or output_format == 'prom':
        print(export_metrics_prometheus())
    else:
        print(export_metrics_json())


if __name__ == '__main__':
    import sys
    fmt = sys.argv[1] if len(sys.argv) > 1 else 'json'
    metrics_command(fmt)
