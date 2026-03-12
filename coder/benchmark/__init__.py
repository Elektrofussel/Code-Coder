from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import types
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import BASE, CFG, LOG, STATE, load_cfg
from ..provider_matrix import AGENT_CATALOG, agent_execution_mode, support_profile_for_roles
from ..release import APP_VERSION, CONFIG_VERSION, STATE_VERSION

QUICK_CHECK_POINTS = 20
FULL_CHECK_POINTS = 12
RUNS_DIR_NAME = 'runs'
SUPERVISOR_STATE_NAME = 'supervisor_state.json'
RECOVERY_HISTORY_NAME = 'recovery_history.json'
WARMUP_DIR_NAME = 'agent-handshakes'


def _iso_timestamp() -> str:
    return datetime.now().isoformat(timespec='seconds')


def _project_root(project_root: str | Path | None = None) -> Path:
    if project_root is None:
        return Path.cwd()
    return Path(project_root).expanduser().resolve()


def _coder_dir(project_root: Path) -> Path:
    return project_root / '.coder'


def _state_path() -> Path:
    return STATE


def _runs_path(project_root: Path) -> Path:
    return _coder_dir(project_root) / RUNS_DIR_NAME


def _supervisor_state_path(project_root: Path) -> Path:
    return _coder_dir(project_root) / SUPERVISOR_STATE_NAME


def _warmup_dir_path(project_root: Path) -> Path:
    return _coder_dir(project_root) / WARMUP_DIR_NAME


def _recovery_history_path(project_root: Path) -> Path:
    return _coder_dir(project_root) / RECOVERY_HISTORY_NAME


def _read_json_file(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _is_readable(path: Path) -> bool:
    try:
        with path.open('r', encoding='utf-8'):
            return True
    except Exception:
        return False


def _is_dir_writable(path: Path) -> bool:
    try:
        if not path.exists() or not path.is_dir():
            return False
        probe = path / '.benchmark_write_probe'
        probe.write_text('ok', encoding='utf-8')
        probe.unlink()
        return True
    except Exception:
        return False


def _is_file_writable(path: Path) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8'):
            pass
        return True
    except Exception:
        return False


def collect_config_snapshot(project_root: str | Path | None = None) -> dict[str, Any]:
    cfg = load_cfg()
    roles = cfg.get('roles', {}) if isinstance(cfg.get('roles'), dict) else {}
    agents_cfg = cfg.get('agents', {}) if isinstance(cfg.get('agents'), dict) else {}
    fallbacks = cfg.get('fallbacks', {}) if isinstance(cfg.get('fallbacks'), dict) else {}
    agents: dict[str, dict[str, str]] = {}
    for name, entry in agents_cfg.items():
        if not isinstance(entry, dict):
            entry = {}
        catalog_entry = AGENT_CATALOG.get(name)
        agents[name] = {
            'cmd': str(entry.get('cmd') or (catalog_entry.default_cmd if catalog_entry else '')),
            'model': str(entry.get('model') or (catalog_entry.default_model if catalog_entry else '')),
            'execution_mode': agent_execution_mode(name) if name in AGENT_CATALOG else '',
            'support_tier': catalog_entry.support_tier if catalog_entry else '',
        }
    support_profile = support_profile_for_roles(roles, str(fallbacks.get('coder') or ''))
    root = _project_root(project_root)
    return {
        'app_version': APP_VERSION,
        'config_version': CONFIG_VERSION,
        'roles': {role: str(roles.get(role) or '') for role in ('boss', 'coder', 'verifier')},
        'agents': agents,
        'fallbacks': fallbacks,
        'support_profile': support_profile,
        'workspace_root': str(root),
        'timestamp': _iso_timestamp(),
    }


def probe_agents(cfg_snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    roles = cfg_snapshot.get('roles', {})
    agents = cfg_snapshot.get('agents', {})
    results: list[dict[str, Any]] = []
    for role in ('boss', 'coder', 'verifier'):
        agent_name = str(roles.get(role) or '')
        agent_entry = agents.get(agent_name, {}) if isinstance(agents, dict) else {}
        cmd = str(agent_entry.get('cmd') or '')
        found_cmd = shutil.which(cmd) if cmd else None
        result: dict[str, Any] = {
            'agent': agent_name,
            'role': role,
            'cmd_found': bool(found_cmd),
            'response_time_ms': None,
            'error': None,
        }
        if not agent_name:
            result['error'] = 'role_not_configured'
            results.append(result)
            continue
        if not cmd:
            result['error'] = 'cmd_not_configured'
            results.append(result)
            continue
        if not found_cmd:
            result['error'] = f'command_not_found: {cmd}'
            results.append(result)
            continue
        start = time.perf_counter()
        try:
            subprocess.run(
                [found_cmd, '--version'],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=10,
                check=False,
            )
            result['response_time_ms'] = round((time.perf_counter() - start) * 1000, 2)
        except Exception:
            try:
                subprocess.run(
                    [found_cmd, '-h'],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=10,
                    check=False,
                )
                result['response_time_ms'] = round((time.perf_counter() - start) * 1000, 2)
            except Exception as exc:
                result['error'] = str(exc)
        results.append(result)
    return results


def _quick_checks(cfg_snapshot: dict[str, Any], probes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    roles = cfg_snapshot.get('roles', {})
    agents = cfg_snapshot.get('agents', {})
    support_profile = cfg_snapshot.get('support_profile', {})
    return [
        {'name': 'config_valid', 'ok': all(str(roles.get(role) or '') for role in ('boss', 'coder', 'verifier')) and bool(agents)},
        {'name': 'support_official', 'ok': bool(support_profile.get('official'))},
        {'name': 'all_agents_reachable', 'ok': bool(probes) and all(bool(item.get('cmd_found')) for item in probes)},
        {'name': 'state_file_exists', 'ok': _state_path().exists()},
        {'name': 'config_file_exists', 'ok': CFG.exists()},
    ]


def _full_checks(cfg_snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    project_root = Path(str(cfg_snapshot.get('workspace_root') or Path.cwd())).expanduser().resolve()
    state_data = _read_json_file(_state_path()) if _state_path().exists() else None
    supervisor_path = _supervisor_state_path(project_root)
    recovery_history_path = _recovery_history_path(project_root)
    warmup_dir = _warmup_dir_path(project_root)
    return [
        {
            'name': 'state_file_valid',
            'ok': bool(
                state_data
                and int(state_data.get('stateVersion') or 0) == STATE_VERSION
                and str(state_data.get('projectRoot') or '') == str(project_root)
            ),
        },
        {'name': 'runs_dir_writable', 'ok': _is_dir_writable(_runs_path(project_root))},
        {'name': 'log_file_writable', 'ok': LOG.exists() and _is_file_writable(LOG)},
        {'name': 'supervisor_state_readable', 'ok': (not supervisor_path.exists()) or _is_readable(supervisor_path)},
        {'name': 'warmup_dir_readable', 'ok': (not warmup_dir.exists()) or os.access(warmup_dir, os.R_OK)},
        {'name': 'recovery_history_readable', 'ok': (not recovery_history_path.exists()) or _is_readable(recovery_history_path)},
    ]


def run_benchmark(cfg_snapshot: dict[str, Any], probes: list[dict[str, Any]], mode: str = 'quick') -> dict[str, Any]:
    start = time.perf_counter()
    selected_mode = 'full' if mode == 'full' else 'quick'
    checks = _quick_checks(cfg_snapshot, probes)
    quick_names = {check['name'] for check in checks}
    max_score = len(checks) * QUICK_CHECK_POINTS
    if selected_mode == 'full':
        extra_checks = _full_checks(cfg_snapshot)
        checks.extend(extra_checks)
        max_score += len(extra_checks) * FULL_CHECK_POINTS
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    score = 0
    for item in checks:
        if item['ok']:
            score += QUICK_CHECK_POINTS if item['name'] in quick_names else FULL_CHECK_POINTS
    return {
        'mode': selected_mode,
        'config': cfg_snapshot,
        'probes': probes,
        'checks': checks,
        'score': score,
        'max_score': max_score,
        'timestamp': _iso_timestamp(),
        'duration_ms': duration_ms,
    }


def render_markdown(result: dict[str, Any]) -> str:
    config = result.get('config', {}) if isinstance(result.get('config'), dict) else {}
    roles = config.get('roles', {}) if isinstance(config.get('roles'), dict) else {}
    support = config.get('support_profile', {}) if isinstance(config.get('support_profile'), dict) else {}
    lines = [
        '# coder benchmark',
        '',
        f"- Timestamp: {result.get('timestamp') or '-'}",
        f"- Modus: {result.get('mode') or 'quick'}",
        f"- Score: {result.get('score') or 0}/{result.get('max_score') or 0}",
        f"- Gesamtdauer: {result.get('duration_ms') or 0} ms",
        '',
        '## Config Uebersicht',
        '',
        f"- Workspace: {config.get('workspace_root') or '-'}",
        f"- App-Version: {config.get('app_version') or '-'}",
        f"- Config-Version: {config.get('config_version') or '-'}",
        f"- Rollen: boss={roles.get('boss') or '-'}, coder={roles.get('coder') or '-'}, verifier={roles.get('verifier') or '-'}",
        f"- Support: {support.get('label') or '-'} ({support.get('status') or '-'})",
        '',
        '## Checks',
        '',
        '| Check | OK |',
        '| --- | --- |',
    ]
    for item in result.get('checks', []):
        lines.append(f"| {item.get('name') or '-'} | {'yes' if item.get('ok') else 'no'} |")
    lines.extend([
        '',
        '## Agent Probes',
        '',
        '| Role | Agent | Found | Response ms | Error |',
        '| --- | --- | --- | --- | --- |',
    ])
    for item in result.get('probes', []):
        lines.append(
            f"| {item.get('role') or '-'} | {item.get('agent') or '-'} | "
            f"{'yes' if item.get('cmd_found') else 'no'} | "
            f"{'' if item.get('response_time_ms') is None else item.get('response_time_ms')} | "
            f"{item.get('error') or ''} |"
        )
    return '\n'.join(lines) + '\n'


def save_result(result: dict[str, Any], output_dir: Path) -> Path:
    target_dir = output_dir or (BASE / 'benchmarks')
    target_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%dT%H%M%S')
    json_target = target_dir / f'benchmark_{stamp}.json'
    md_target = target_dir / f'benchmark_{stamp}.md'
    latest_target = target_dir / 'latest.json'
    json_text = json.dumps(result, indent=2, ensure_ascii=False)
    json_target.write_text(json_text, encoding='utf-8')
    md_target.write_text(render_markdown(result), encoding='utf-8')
    latest_target.write_text(json_text, encoding='utf-8')
    return json_target


def benchmark_status_for_doctor() -> dict[str, Any]:
    latest_path = BASE / 'benchmarks' / 'latest.json'
    if not latest_path.exists():
        return {
            'status': 'warn',
            'last_score': None,
            'last_timestamp': None,
            'summary_line': 'benchmark history missing',
        }
    latest = _read_json_file(latest_path)
    if not latest:
        return {
            'status': 'fail',
            'last_score': None,
            'last_timestamp': None,
            'summary_line': 'benchmark history unreadable',
        }
    score = int(latest.get('score') or 0)
    status = 'ok' if score >= 80 else 'warn' if score >= 60 else 'fail'
    return {
        'status': status,
        'last_score': score,
        'last_timestamp': latest.get('timestamp'),
        'summary_line': f"benchmark {status}: {score}/{int(latest.get('max_score') or 0)} at {latest.get('timestamp') or '-'}",
    }


def get_active_config() -> Any:
    cfg = load_cfg()
    roles = cfg.get('roles', {}) if isinstance(cfg.get('roles'), dict) else {}
    agents = cfg.get('agents', {}) if isinstance(cfg.get('agents'), dict) else {}
    profile = support_profile_for_roles(roles, str((cfg.get('fallbacks') or {}).get('coder') or '')).get('label') or 'unknown'
    return types.SimpleNamespace(
        profile=profile,
        active_roles=[role for role, agent in roles.items() if agent],
        active_agents=[name for name in agents.keys()],
        source=str(CFG),
    )


def get_benchmark_snapshot() -> dict[str, Any]:
    active = sys.modules[__name__ + '.snapshot'].get_active_config()
    return {
        'profile': getattr(active, 'profile', 'unknown'),
        'active_roles': list(getattr(active, 'active_roles', []) or []),
        'active_agents': list(getattr(active, 'active_agents', []) or []),
        'metadata': {
            'config_source': getattr(active, 'source', str(CFG)),
            'description': 'Benchmark snapshot for active Code-Coder configuration',
        },
    }


def _print_pretty(result: dict[str, Any], output_path: Path) -> None:
    try:
        from rich.console import Console
        from rich.table import Table
    except Exception:
        print(json.dumps({**result, 'output_file': str(output_path)}, indent=2, ensure_ascii=False))
        return

    console = Console()
    console.print(
        f"[bold]coder benchmark[/bold] mode={result.get('mode')} "
        f"score={result.get('score')}/{result.get('max_score')} output={output_path}"
    )
    checks_table = Table(title='Checks')
    checks_table.add_column('Check')
    checks_table.add_column('OK')
    for item in result.get('checks', []):
        checks_table.add_row(str(item.get('name') or ''), 'yes' if item.get('ok') else 'no')
    console.print(checks_table)

    probes_table = Table(title='Agent Probes')
    probes_table.add_column('Role')
    probes_table.add_column('Agent')
    probes_table.add_column('Found')
    probes_table.add_column('Response ms')
    probes_table.add_column('Error')
    for item in result.get('probes', []):
        probes_table.add_row(
            str(item.get('role') or ''),
            str(item.get('agent') or ''),
            'yes' if item.get('cmd_found') else 'no',
            '' if item.get('response_time_ms') is None else str(item.get('response_time_ms')),
            str(item.get('error') or ''),
        )
    console.print(probes_table)


def main(args: Any) -> int:
    started = time.perf_counter()
    mode = 'full' if getattr(args, 'full', False) else 'quick'
    project_root = getattr(args, 'project', None)
    cfg_snapshot = collect_config_snapshot(project_root=project_root)
    probes = [] if getattr(args, 'no_probe', False) else probe_agents(cfg_snapshot)
    result = run_benchmark(cfg_snapshot, probes, mode=mode)
    result['duration_ms'] = round((time.perf_counter() - started) * 1000, 2)
    output_path = save_result(result, BASE / 'benchmarks')
    if getattr(args, 'json', False):
        print(json.dumps({**result, 'output_file': str(output_path)}, indent=2, ensure_ascii=False))
    else:
        _print_pretty(result, output_path)
    return 0 if int(result.get('score') or 0) >= 60 else 1


_snapshot_module = types.ModuleType(__name__ + '.snapshot')
_snapshot_module.get_active_config = get_active_config
_snapshot_module.get_benchmark_snapshot = get_benchmark_snapshot
sys.modules[__name__ + '.snapshot'] = _snapshot_module


__all__ = [
    'benchmark_status_for_doctor',
    'collect_config_snapshot',
    'get_active_config',
    'get_benchmark_snapshot',
    'main',
    'probe_agents',
    'render_markdown',
    'run_benchmark',
    'save_result',
]
