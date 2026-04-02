from __future__ import annotations
from typing import Any
import os
import sys
import json
import select
import termios
import tty
import subprocess
import time
import shutil
import re
import signal
from pathlib import Path
from datetime import datetime

# Terminal state for signal handlers (BUG-002 fix)
_tui_terminal_fd: int | None = None
_tui_terminal_old_settings: Any = None


def _tui_signal_handler(signum: int, frame: Any) -> None:
    """Restore terminal settings on signal (SIGTSTP, SIGTERM, etc)."""
    global _tui_terminal_fd, _tui_terminal_old_settings
    if _tui_terminal_fd is not None and _tui_terminal_old_settings is not None:
        try:
            termios.tcsetattr(_tui_terminal_fd, termios.TCSADRAIN, _tui_terminal_old_settings)
        except (IOError, OSError):
            pass
    # Re-raise default behavior
    if signum == signal.SIGTSTP:
        signal.signal(signal.SIGTSTP, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGTSTP)
    elif signum == signal.SIGTERM:
        sys.exit(143)  # 128 + SIGTERM(15)


def _register_tui_signal_handlers(fd: int, old_settings: Any) -> None:
    """Register signal handlers to restore terminal on interrupt."""
    global _tui_terminal_fd, _tui_terminal_old_settings
    _tui_terminal_fd = fd
    _tui_terminal_old_settings = old_settings
    signal.signal(signal.SIGTSTP, _tui_signal_handler)
    signal.signal(signal.SIGTERM, _tui_signal_handler)

from .benchmark import benchmark_status_for_doctor
from .config import get_state, load_cfg, save_cfg
from .adapters import build_cmd, build_env, AgentSpec
from .orchestrator_defs import agent_from_cfg, BOSS_SESSION, BOSS_CHAT_SESSION, BOSS_CHAT_IN_FILE, BOSS_CHAT_OUT_FILE, BOSS_CHAT_HISTORY_FILE, _configured_project_root
from .terminal_ui.artifacts import (
    _artifact_lines as _artifact_lines_impl,
    _changed_file_lines as _changed_file_lines_impl,
    _compact_text as _compact_text_impl,
    _extract_json_block as _extract_json_block_impl,
    _humanize_artifact as _humanize_artifact_impl,
    _humanize_coder as _humanize_coder_impl,
    _humanize_protocol as _humanize_protocol_impl,
    _humanize_verifier as _humanize_verifier_impl,
    _json_file as _json_file_impl,
    _latest_artifact_json as _latest_artifact_json_impl,
    _latest_protocol_entries as _latest_protocol_entries_impl,
    _loop_history_lines as _loop_history_lines_impl,
    _protocol_paths as _protocol_paths_impl,
    _protocol_tail_lines as _protocol_tail_lines_impl,
    _protocol_text as _protocol_text_impl,
    _short_list as _short_list_impl,
)
from .terminal_ui.git_view import (
    _build_auth_url as _build_auth_url_impl,
    _current_git_branch as _current_git_branch_impl,
    _format_diff_output as _format_diff_output_impl,
    _git_branch_lines as _git_branch_lines_impl,
    _git_cfg as _git_cfg_impl,
    _git_diff_lines as _git_diff_lines_impl,
    _git_history_lines as _git_history_lines_impl,
    _git_remote_url as _git_remote_url_impl,
    _git_status_snapshot as _git_status_snapshot_impl,
    _is_git_repo as _is_git_repo_impl,
    _mask_token as _mask_token_impl,
)
from .terminal_ui.processes import _run_bg as _run_bg_impl, _run_capture as _run_capture_impl

try:
    from rich.console import Group
    from rich.layout import Layout
    from rich.live import Live
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich import box
except ImportError as e:
    raise SystemExit(f"Rich TUI unavailable: {e}")

UI_CFG = Path.home() / '.coder' / 'ui.json'
SECRETS_FILE = Path.home() / '.coder' / 'secrets.env'

# Theme definitions for TUI color schemes
THEMES = {
    'dark': {
        'name': 'Dark',
        'primary': 'cyan',
        'secondary': 'blue',
        'success': 'green',
        'warning': 'yellow',
        'error': 'red',
        'muted': 'dim',
        'border': 'bright_black',
        'background': '',
    },
    'light': {
        'name': 'Light',
        'primary': 'blue',
        'secondary': 'cyan',
        'success': 'green',
        'warning': 'yellow',
        'error': 'red',
        'muted': 'white',
        'border': 'bright_white',
        'background': '',
    },
    'monochrome': {
        'name': 'Monochrome',
        'primary': 'white',
        'secondary': 'white',
        'success': 'white',
        'warning': 'white',
        'error': 'bright_white',
        'muted': 'dim',
        'border': 'bright_black',
        'background': '',
    },
    'matrix': {
        'name': 'Matrix',
        'primary': 'green',
        'secondary': 'green',
        'success': 'green',
        'warning': 'bright_green',
        'error': 'bright_green',
        'muted': 'dim green',
        'border': 'green',
        'background': '',
    },
    'solarized': {
        'name': 'Solarized',
        'primary': 'blue',
        'secondary': 'cyan',
        'success': 'green',
        'warning': 'yellow',
        'error': 'red',
        'muted': 'bright_black',
        'border': 'bright_black',
        'background': '',
    },
}


def get_current_theme() -> dict:
    """Return the current theme colors based on UI config."""
    cfg = _load_ui_cfg()
    theme_name = cfg.get('theme', 'dark')
    return THEMES.get(theme_name, THEMES['dark'])


def get_theme_names() -> list[str]:
    """Return list of available theme names."""
    return list(THEMES.keys())


def _load_ui_cfg() -> dict:
    try:
        d = json.loads(UI_CFG.read_text(encoding='utf-8'))
        d.setdefault('tail', 20)
        d.setdefault('refresh', 1.0)
        d.setdefault('focus', 0)
        d.setdefault('liveFocus', 0)
        d.setdefault('liveScroll', 0)
        d.setdefault('liveSearch', '')
        d.setdefault('liveSearchHit', 0)
        d.setdefault('liveSearchScope', 'all')
        d.setdefault('theme', 'dark')
        d.setdefault('view', 'human')
        d.setdefault('page', 'summary')
        d.setdefault('history', [])
        return d
    except (OSError, ValueError):
        return {
            "tail": 20,
            "refresh": 1.0,
            "focus": 0,
            "liveFocus": 0,
            "liveScroll": 0,
            "liveSearch": "",
            "liveSearchHit": 0,
            "liveSearchScope": "all",
            "theme": "dark",
            "view": "human",
            "page": "summary",
            "history": [],
        }


def _save_ui_cfg(cfg: dict) -> None:
    UI_CFG.parent.mkdir(parents=True, exist_ok=True)
    cfg['history'] = cfg.get('history', [])[-20:]
    UI_CFG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')


def _tail(path: Path, n: int = 20) -> list[str]:
    if not path.exists():
        return [f"(missing) {path}"]
    return path.read_text(encoding='utf-8', errors='ignore').splitlines()[-n:]


def _windowed_tail(path: Path, n: int = 20, offset: int = 0) -> list[str]:
    if not path.exists():
        return [f"(missing) {path}"]
    lines = path.read_text(encoding='utf-8', errors='ignore').splitlines()
    if len(lines) <= n:
        return lines
    max_offset = max(0, len(lines) - n)
    offset = max(0, min(offset, max_offset))
    end = len(lines) - offset
    start = max(0, end - n)
    view = lines[start:end]
    prefix = []
    suffix = []
    if start > 0:
        prefix.append(f'... {start} aeltere Zeilen davor ...')
    if end < len(lines):
        suffix.append(f'... {len(lines) - end} neuere Zeilen danach ...')
    return prefix + view + suffix


def _read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return path.read_text(encoding='utf-8', errors='ignore').splitlines()


def _run_bg(cmd: list[str], cwd: Path | None = None) -> tuple[str, int | None]:
    return _run_bg_impl(cmd, cwd)


def _run_capture(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    return _run_capture_impl(cmd, cwd)


def _load_secrets() -> dict[str, str]:
    data: dict[str, str] = {}
    if not SECRETS_FILE.exists():
        return data
    for line in SECRETS_FILE.read_text(encoding='utf-8', errors='ignore').splitlines():
        if not line or '=' not in line or line.lstrip().startswith('#'):
            continue
        key, value = line.split('=', 1)
        data[key.strip()] = value.strip()
    return data


def _save_secret(key: str, value: str) -> None:
    secrets = _load_secrets()
    if value:
        secrets[key] = value
    elif key in secrets:
        secrets.pop(key, None)
    SECRETS_FILE.parent.mkdir(parents=True, exist_ok=True)
    lines = [f'{name}={val}' for name, val in sorted(secrets.items())]
    SECRETS_FILE.write_text('\n'.join(lines) + ('\n' if lines else ''), encoding='utf-8')
    os.chmod(SECRETS_FILE, 0o600)


def _git_cfg(cfg: dict | None = None) -> dict:
    cfg = cfg or load_cfg()
    return _git_cfg_impl(cfg)


def _save_git_cfg(repo_url: str, branch: str, remote_name: str = 'origin') -> None:
    cfg = load_cfg()
    cfg['git'] = {
        'repoUrl': repo_url,
        'branch': branch,
        'remoteName': remote_name,
    }
    save_cfg(cfg)


def _is_git_repo(project_root: Path) -> bool:
    return _is_git_repo_impl(project_root)


def _current_git_branch(project_root: Path) -> str:
    return _current_git_branch_impl(project_root)


def _git_remote_url(project_root: Path, remote_name: str = 'origin') -> str:
    return _git_remote_url_impl(project_root, remote_name)


def _build_auth_url(repo_url: str, token: str) -> str:
    return _build_auth_url_impl(repo_url, token)


def _mask_token(text: str, token: str) -> str:
    return _mask_token_impl(text, token)


def _git_status_snapshot(project_root: Path) -> dict:
    return _git_status_snapshot_impl(project_root)


def _git_history_lines(project_root: Path, limit: int = 12) -> list[str]:
    return _git_history_lines_impl(project_root, limit)


def _git_branch_lines(project_root: Path) -> list[str]:
    return _git_branch_lines_impl(project_root)


def _git_diff_lines(project_root: Path, limit: int = 80, mode: str = 'full') -> list[str]:
    return _git_diff_lines_impl(project_root, limit, mode)


def _artifact_lines(project_root: Path, limit: int = 14) -> list[str]:
    return _artifact_lines_impl(project_root, limit)


def _changed_file_lines(project_root: Path, limit: int = 12) -> list[str]:
    return _changed_file_lines_impl(project_root, limit)


def _watchdog_file(project_root: Path) -> Path:
    return project_root / '.coder' / 'agent_watchdog.json'


def _load_watchdog(project_root: Path) -> dict:
    path = _watchdog_file(project_root)
    if not path.exists():
        return {'actors': {}, 'lastRecovery': '', 'updatedAt': ''}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except (OSError, ValueError):
        return {'actors': {}, 'lastRecovery': '', 'updatedAt': ''}
    data.setdefault('actors', {})
    data.setdefault('lastRecovery', '')
    data.setdefault('updatedAt', '')
    return data


def _watchdog_snapshot(project_root: Path) -> dict:
    try:
        from .orchestrator import supervisor_snapshot, recommend_runtime_recovery
        sup = supervisor_snapshot(project_root, cfg=load_cfg(), persist=True)
        try:
            recommendation = recommend_runtime_recovery(project_root, cfg=load_cfg())
        except (OSError, RuntimeError):
            recommendation = {}
        return {
            'active': list(sup.get('activeActors') or []),
            'starting': list(sup.get('startingActors') or []),
            'slow': list(sup.get('slowActors') or []),
            'stuck': list(sup.get('stuckActors') or []),
            'recovering': list(sup.get('recoveringActors') or []),
            'degraded': list(sup.get('degradedActors') or []),
            'pause': dict(sup.get('pause') or {}),
            'lastRecovery': str((sup.get('watchdog') or {}).get('lastRecovery') or ''),
            'lastDecision': dict((sup.get('recovery') or {}).get('lastDecision') or {}),
            'recommendedAction': recommendation if isinstance(recommendation, dict) else {},
            'actors': dict(sup.get('actors') or {}),
        }
    except (OSError, RuntimeError):
        raw = _load_watchdog(project_root)
        actors = raw.get('actors') or {}
        active: list[str] = []
        starting: list[str] = []
        slow: list[str] = []
        stuck: list[str] = []
        now = datetime.now()
        detailed: dict[str, dict] = {}
        for name, info in actors.items():
            status = str(info.get('status', 'idle'))
            heartbeat = str(info.get('heartbeatAt', '') or '')
            timeout_s = int(info.get('timeoutSec') or 0)
            age = 0
            stale = False
            starting_now = False
            slow_now = False
            if heartbeat:
                try:
                    age = max(0, int((now - datetime.fromisoformat(heartbeat)).total_seconds()))
                except (OSError, ValueError):
                    age = 0
            if status in ('running', 'recovering') and timeout_s > 0 and age > timeout_s + 30:
                stale = True
            if status in ('running', 'recovering'):
                active.append(name)
                starting_now = age <= 3
                slow_now = not stale and not starting_now and timeout_s > 0 and age >= max(20, int(timeout_s * 0.6))
            if starting_now:
                starting.append(name)
            if slow_now:
                slow.append(name)
            if stale:
                stuck.append(name)
            item = dict(info)
            item['ageSec'] = age
            item['stale'] = stale
            item['starting'] = starting_now
            item['slow'] = slow_now
            detailed[name] = item
        return {
            'active': active,
            'starting': starting,
            'slow': slow,
            'stuck': stuck,
            'recovering': [],
            'degraded': [],
            'pause': {'requested': False, 'requestedAt': '', 'requestedBy': '', 'reason': '', 'appliedAt': ''},
            'lastRecovery': raw.get('lastRecovery', ''),
            'lastDecision': {},
            'recommendedAction': {},
            'actors': detailed,
        }


def _json_file(path: Path) -> dict | None:
    return _json_file_impl(path)


def _latest_artifact_json(project_root: Path, stem: str) -> tuple[int, dict | None]:
    return _latest_artifact_json_impl(project_root, stem)


def _extract_json_block(text: str) -> dict | None:
    return _extract_json_block_impl(text)


def _compact_text(value: str, limit: int = 220) -> str:
    return _compact_text_impl(value, limit)


WATCHDOG_EXPLANATIONS = {
    'stuck': 'Agent antwortet nicht mehr. Auto-Recovery oder manuelles Retry empfohlen.',
    'slow': 'Agent arbeitet langsamer als erwartet. Timeout koennte bald greifen.',
    'recovering': 'Automatische Fehlerbehebung laeuft. Bitte warten.',
    'degraded': 'Agent funktioniert eingeschraenkt. Pruefe Provider-Status.',
    'starting': 'Agent startet gerade. Erste Antwort wird erwartet.',
    'idle': 'Bereit fuer naechste Aufgabe.',
    'running': 'Agent arbeitet aktiv.',
}


def _error_recommendations(state: dict, watchdog: dict) -> list[str]:
    """Return action recommendations based on error state."""
    recommendations: list[str] = []
    status = str(state.get('status', '')).lower()
    stuck = watchdog.get('stuck') or []
    slow = watchdog.get('slow') or []
    degraded = watchdog.get('degraded') or []
    recovering = watchdog.get('recovering') or []

    if stuck:
        recommendations.append('timeout -> Worker-Timeout erhoehen (--worker-timeout) oder Provider wechseln')
    if degraded:
        recommendations.append('provider -> API-Key pruefen (coder doctor), Provider-Status pruefen')
    if status == 'blocked':
        recommendations.append('blocked -> Manuellen Retry starten (coder retry) oder Plan anpassen')
    if recovering:
        recommendations.append('recovering -> Automatische Fehlerbehebung laeuft. Bitte warten.')

    # Check for parse errors in latest artifacts
    for stem in ('coder_loop', 'verifier_loop', 'boss_review'):
        try:
            _, data = _latest_artifact_json(Path(state.get('projectRoot', '/tmp')), stem)
            if data and 'parse' in str(data.get('error', '')).lower():
                recommendations.append('parse -> Agent liefert kein JSON. Retry oder Modell wechseln')
                break
        except (OSError, RuntimeError):
            pass

    return recommendations


def _context_help_text(page: str, state: dict, watchdog: dict) -> list[str]:
    """Return context-sensitive help based on page and state."""
    lines: list[str] = []
    status = str(state.get('status', '')).lower()
    stuck = watchdog.get('stuck') or []
    degraded = watchdog.get('degraded') or []

    # Show recovery actions prominently when blocked/stuck
    if stuck or status == 'blocked':
        lines.append('[!] Aktion erforderlich:')
        if stuck:
            lines.append('  [y] retry actor  [E] auto-recover  [l] restart loop')
        if status == 'blocked':
            lines.append('  [y] retry actor  [l] restart loop  [P] pause')
        lines.append('')

    if degraded:
        lines.append('[!] Eingeschraenkter Betrieb:')
        lines.append('  [d] doctor ausfuehren  [E] auto-recover')
        lines.append('')

    if page == 'summary':
        lines.append('Projekt-Steuerung:')
        lines.append('  [w] Code Run starten  [W] mit Warm-up  [O] Parallel Run')
        lines.append('  [P] pausieren  [e] fortsetzen  [x] stoppen')
        lines.append('Status-Erklaerung:')
        lines.append('  idle=bereit  running=aktiv  blocked=Blocker  done=fertig')
        lines.append('  recovering=Fehlerbehebung  paused=pausiert  warmup=Aufwaermen')
    elif page == 'live':
        lines.append('Live-Monitor Navigation:')
        lines.append('  [k/j] aelter/neuer scrollen  [/] Suche  [m/M] Treffer')
        lines.append('  [1-3] Fokus Boss/Coder/Verifier  [0] alle  [f] follow')
    elif page == 'review':
        lines.append('Review / Diff Navigation:')
        lines.append('  [1] Dateien  [2] Diff/History  [3] Artefakte  [0] alle')
        lines.append('Artefakt-Typen:')
        lines.append('  dispatch=Boss-Auftrag  coder_loop=Implementierung')
        lines.append('  verifier_loop=Pruefung  boss_review=Bewertung')

    # Experimental path warning
    try:
        from .orchestrator import runtime_support_profile
        cfg = load_cfg()
        support = runtime_support_profile(cfg)
        if support.get('status') == 'experimental':
            lines.append('')
            lines.append('[WARNUNG] Experimentelle Kombination aktiv!')
            lines.append('  Diese Rollenkombination ist nicht offiziell unterstuetzt.')
            lines.append('  Unerwartetes Verhalten moeglich.')
    except (OSError, RuntimeError):
        pass

    return lines


def _format_diff_output(raw_diff: str, limit: int = 80) -> list[str]:
    return _format_diff_output_impl(raw_diff, limit)


def _humanize_artifact(data: dict, artifact_type: str) -> list[str]:
    return _humanize_artifact_impl(data, artifact_type)


def _loop_history_lines(project_root: Path, max_loops: int = 5) -> list[str]:
    return _loop_history_lines_impl(project_root, max_loops)


def _short_list(title: str, items: list[str], limit: int = 4) -> list[str]:
    return _short_list_impl(title, items, limit)


def _protocol_paths(project_root: Path) -> list[Path]:
    return _protocol_paths_impl(project_root)


def _protocol_text(project_root: Path) -> str:
    return _protocol_text_impl(project_root)


def _protocol_tail_lines(project_root: Path, n: int = 12) -> list[str]:
    return _protocol_tail_lines_impl(project_root, n)


def _latest_protocol_entries(project_root: Path, limit: int = 4) -> list[tuple[str, str, str]]:
    return _latest_protocol_entries_impl(project_root, limit)


def _humanize_coder(project_root: Path) -> list[str]:
    return _humanize_coder_impl(project_root, _tail)


def _humanize_verifier(project_root: Path) -> list[str]:
    return _humanize_verifier_impl(project_root, _tail)


def _humanize_protocol(project_root: Path) -> list[str]:
    return _humanize_protocol_impl(project_root)


def _live_log_path(project_root: Path, actor: str) -> Path:
    mapping = {
        'boss': project_root / '.coder' / 'boss_live.log',
        'coder': project_root / '.coder' / 'coder_live.log',
        'verifier': project_root / '.coder' / 'verifier_live.log',
    }
    return mapping[actor]


def _live_actor_lines(project_root: Path, actor: str, tail: int = 20, scroll: int = 0) -> list[str]:
    path = _live_log_path(project_root, actor)
    lines = _windowed_tail(path, tail, scroll)
    if lines and lines[0].startswith('(missing)'):
        return [f'Kein Live-Log fuer {actor} vorhanden.', f'Pfad: {path}']
    return lines


def _page_label(page: str) -> str:
    labels = {
        'summary': 'Control Center',
        'live': 'Live Monitor',
        'review': 'Review / Diff',
        'help': 'Help',
    }
    return labels.get(page, 'Control Center')


def _live_focus_label(live_focus: int) -> str:
    labels = {0: 'all', 1: 'boss', 2: 'coder', 3: 'verifier'}
    return labels.get(live_focus, 'all')


def _live_focus_actor(live_focus: int) -> str | None:
    mapping = {1: 'boss', 2: 'coder', 3: 'verifier'}
    return mapping.get(live_focus)


def _live_search_actors(live_focus: int) -> list[str]:
    actor = _live_focus_actor(live_focus)
    return [actor] if actor else ['boss', 'coder', 'verifier']


def _find_live_matches(project_root: Path, scope: str, term: str) -> list[tuple[str, int]]:
    needle = term.strip().lower()
    if not needle:
        return []
    hits: list[tuple[str, int]] = []
    actors = [scope] if scope in ('boss', 'coder', 'verifier') else ['boss', 'coder', 'verifier']
    for actor in actors:
        for idx, line in enumerate(_read_lines(_live_log_path(project_root, actor))):
            if needle in line.lower():
                hits.append((actor, idx))
    return hits


def _scroll_for_match(project_root: Path, actor: str, line_idx: int, tail: int) -> int:
    lines = _read_lines(_live_log_path(project_root, actor))
    if not lines:
        return 0
    end = min(len(lines), line_idx + 1 + max(1, tail // 3))
    start = max(0, end - tail)
    end = min(len(lines), max(end, start + 1))
    return max(0, len(lines) - end)


def _highlight_text(lines: list[str], term: str) -> Text:
    text = Text()
    if not lines:
        return text
    if not term:
        text.append('\n'.join(lines))
        return text
    pattern = re.compile(re.escape(term), flags=re.I)
    for row, line in enumerate(lines):
        if row:
            text.append('\n')
        pos = 0
        for match in pattern.finditer(line):
            text.append(line[pos:match.start()])
            text.append(line[match.start():match.end()], style='bold black on yellow')
            pos = match.end()
        text.append(line[pos:])
    return text


def _pipeline_snapshot(project_root: Path, cfg: dict, state: dict) -> dict:
    loop_state = _json_file(project_root / '.coder' / 'loop_state.json') or {'last_loop': 0, 'pending_items': [], 'history': []}
    dispatch_loop, dispatch = _latest_artifact_json(project_root, 'boss_dispatch')
    coder_loop, coder = _latest_artifact_json(project_root, 'coder_loop')
    verifier_loop, verifier = _latest_artifact_json(project_root, 'verifier_loop')
    review_loop, review = _latest_artifact_json(project_root, 'boss_review')
    latest_loop = max(dispatch_loop, coder_loop, verifier_loop, review_loop, int(loop_state.get('last_loop', 0) or 0))
    roles = cfg.get('roles', {})
    status = str(state.get('status', 'idle'))
    review_status = str((review or {}).get('status', '')).lower()
    verifier_status = str((verifier or {}).get('status', '')).lower()
    coder_status = str((coder or {}).get('status', '')).lower()
    project_state = status
    activity = 'wartet'
    active_role = '-'
    if review_status == 'done':
        project_state = 'done'
        activity = 'Projekt abgeschlossen'
    elif review_status == 'blocked' or verifier_status == 'blocked' or coder_status == 'blocked':
        project_state = 'blocked'
        activity = 'Blocker erkannt'
    elif status == 'warmup':
        project_state = 'warmup'
        active_role = roles.get('boss', '-')
        activity = f'{active_role} fuehrt Agent-Warm-up aus'
    elif status == 'running':
        project_state = 'running'
        if dispatch_loop > coder_loop:
            active_role = roles.get('coder', '-')
            activity = f'{active_role} arbeitet an Loop {dispatch_loop}'
        elif coder_loop > verifier_loop:
            active_role = roles.get('verifier', '-')
            activity = f'{active_role} prueft Loop {coder_loop}'
        elif verifier_loop > review_loop:
            active_role = roles.get('boss', '-')
            activity = f'{active_role} bewertet Loop {verifier_loop}'
        else:
            active_role = roles.get('boss', '-')
            next_loop = latest_loop + 1 if latest_loop else 1
            activity = f'{active_role} plant Loop {next_loop}'
    elif status in ('recovering', 'degraded', 'resumeable', 'blocked', 'paused'):
        project_state = status
        activity_map = {
            'recovering': 'Recovery läuft',
            'degraded': 'Lauf nur eingeschränkt stabil',
            'resumeable': 'Lauf kann vom letzten sicheren Punkt fortgesetzt werden',
            'blocked': 'Blocker erkannt',
            'paused': 'Lauf ist kontrolliert pausiert',
        }
        activity = activity_map.get(status, status)
    elif latest_loop:
        if review_status == 'continue':
            project_state = 'idle'
            activity = 'bereit fuer naechsten Loop'
        elif review_status:
            project_state = review_status
            activity = str((review or {}).get('decision') or (review or {}).get('summary') or review_status)
    goal = str((dispatch or {}).get('goal') or (review or {}).get('next_goal') or '')
    decision = str((review or {}).get('decision') or (review or {}).get('summary') or '')
    pending = [str(x) for x in loop_state.get('pending_items', []) if str(x).strip()]
    return {
        'state': project_state,
        'activity': _compact_text(activity, 160),
        'active_role': active_role,
        'loop': latest_loop,
        'goal': _compact_text(goal, 160),
        'decision': _compact_text(decision, 160),
        'pending': pending,
    }


def _project_status_panel(project_root: Path, cfg: dict, state: dict, compact: bool = False) -> Panel:
    snap = _pipeline_snapshot(project_root, cfg, state)
    watchdog = _watchdog_snapshot(project_root)
    support = {'label': '-', 'status': '-'}
    parallel = {'enabled': False, 'workers': [], 'taskQueue': [], 'verifierQueue': []}
    try:
        from .orchestrator import runtime_support_profile, parallel_runtime_snapshot
        support = runtime_support_profile(cfg)
        parallel = parallel_runtime_snapshot(project_root, cfg)
    except (OSError, RuntimeError):
        pass
    txt = Text()
    txt.append('Projektstatus\n', style='bold cyan')
    if compact:
        txt.append(
            f"State: {snap['state']} | Loop: {snap['loop'] or '-'} | Rolle: {snap['active_role'] or '-'}\n",
            style='green' if snap['state'] in ('done', 'idle') else ('red' if snap['state'] == 'blocked' else 'yellow'),
        )
        txt.append(f"Support: {support.get('label', '-')} ({support.get('status', '-')})\n")
        txt.append(f"Aktiv: {snap['activity']}\n")
        txt.append(f"Offene Punkte: {len(snap['pending'])}\n")
        if parallel.get('enabled'):
            txt.append(
                f"Parallel: {len(parallel.get('workers') or [])} Worker | VQ {len(parallel.get('verifierQueue') or [])}\n",
                style='bold',
            )
        issue_parts: list[str] = []
        for label in ('stuck', 'slow', 'recovering', 'degraded', 'starting'):
            actors = watchdog.get(label) or []
            if actors:
                issue_parts.append(f"{label}={','.join(actors[:2])}")
        txt.append(f"Watchdog: {' | '.join(issue_parts) if issue_parts else 'ok'}\n", style='yellow' if issue_parts else 'dim')
        if state.get('status') in ('resumeable', 'paused'):
            txt.append('Resume: letzter sichere Punkt verfuegbar\n', style='bold yellow')
        if snap['goal']:
            txt.append(f"Ziel: {snap['goal']}\n", style='dim')
        return Panel(txt, title='Project', border_style='bright_green')
    txt.append(f"State: {snap['state']}\n", style='green' if snap['state'] in ('done', 'idle') else ('red' if snap['state'] == 'blocked' else 'yellow'))
    # Support tier with visual styling
    support_status = support.get('status', '-')
    support_label = support.get('label', '-')
    if support_status in ('stable', 'ok'):
        support_style = 'bold green'
        tier_tag = '[STABLE]'
    elif support_status in ('limited', 'advanced'):
        support_style = 'bold yellow'
        tier_tag = '[ADVANCED]'
    elif support_status == 'approved':
        support_style = 'bold green'
        tier_tag = '[APPROVED]'
    elif support_status == 'experimental':
        support_style = 'bold red'
        tier_tag = '[EXPERIMENTAL]'
    else:
        support_style = 'dim'
        tier_tag = ''
    txt.append(f"Support: {support_label} ({support_status}) {tier_tag}\n", style=support_style)
    txt.append(f"Aktiv: {snap['activity']}\n")
    txt.append(f"Loop: {snap['loop'] or '-'}\n")
    txt.append(f"Rolle: {snap['active_role'] or '-'}\n")
    txt.append(f"Offene Punkte: {len(snap['pending'])}\n")
    if parallel.get('enabled'):
        workers_list = parallel.get('workers') or []
        task_queue = parallel.get('taskQueue') or []
        verifier_queue = parallel.get('verifierQueue') or []
        txt.append(f"Parallel: {len(workers_list)} Worker aktiv\n", style='bold')
        for w in workers_list:
            wid = str(w.get('id') or w.get('workerId') or '?')
            agent = str(w.get('agent') or '-')
            status = str(w.get('status') or 'idle')
            task_id = str(w.get('taskId') or '')
            status_style = 'green' if status == 'running' else ('red' if status in ('blocked', 'stuck') else 'yellow' if status == 'recovering' else 'dim')
            line = f"  {wid} ({agent}): {status}"
            if task_id:
                line += f" [{task_id}]"
            txt.append(line + '\n', style=status_style)
        pending_tasks = [t for t in task_queue if str(t.get('stage') or t.get('status') or '') not in ('accepted', 'merged', 'cancelled')]
        txt.append(f"Task-Queue: {len(pending_tasks)} offen / {len(task_queue)} gesamt\n")
        backlog_count = len(verifier_queue)
        vq_style = 'yellow' if backlog_count > 2 else 'dim'
        txt.append(f"Verifier-Queue: {backlog_count}\n", style=vq_style if backlog_count > 0 else 'dim')
    txt.append(f"Watchdog aktiv: {', '.join(watchdog['active']) if watchdog['active'] else '-'}\n")
    if watchdog.get('starting'):
        txt.append(f"Watchdog startet: {', '.join(watchdog['starting'])}\n", style='yellow')
    if watchdog.get('slow'):
        txt.append(f"Watchdog langsam: {', '.join(watchdog['slow'])}\n", style='yellow')
    pause = watchdog.get('pause') or {}
    if pause.get('requested'):
        txt.append(f"Pause angefordert: {pause.get('reason') or '-'}\n", style='yellow')
    if watchdog.get('recovering'):
        txt.append(f"Recovery aktiv: {', '.join(watchdog['recovering'])}\n", style='yellow')
    if watchdog.get('degraded'):
        txt.append(f"Degraded: {', '.join(watchdog['degraded'])}\n", style='yellow')
    if watchdog['stuck']:
        txt.append(f"Watchdog stuck: {', '.join(watchdog['stuck'])}\n", style='bold red')
    elif watchdog.get('lastRecovery'):
        txt.append(f"Recovery: {_compact_text(str(watchdog['lastRecovery']), 120)}\n", style='dim')
    last_decision = watchdog.get('lastDecision') or {}
    if last_decision:
        txt.append(
            f"Recovery-Entscheid: {last_decision.get('actor', '-')} -> {last_decision.get('action', '-')} ({last_decision.get('outcome', '-')})\n",
            style='dim',
        )
    recommendation = watchdog.get('recommendedAction') or {}
    if recommendation.get('ok'):
        txt.append(
            f"Auto-Recovery: {recommendation.get('action', '-')} {recommendation.get('actor', '')} loop={recommendation.get('loop', '-')}\n",
            style='dim',
        )
    if state.get('status') in ('resumeable', 'paused'):
        txt.append('Resume: letzter sichere Punkt verfügbar\n', style='bold yellow')
    # Watchdog state explanations
    for wd_state in ('stuck', 'slow', 'recovering', 'degraded', 'starting'):
        actors_in_state = watchdog.get(wd_state) or []
        if actors_in_state and wd_state in WATCHDOG_EXPLANATIONS:
            txt.append(f"  {WATCHDOG_EXPLANATIONS[wd_state]}\n", style='dim italic')
    # Error recommendations
    error_recs = _error_recommendations(state, watchdog)
    if error_recs:
        txt.append('Empfehlungen:\n', style='bold yellow')
        for rec in error_recs[:3]:
            txt.append(f'  {rec}\n', style='yellow')
    if snap['goal']:
        txt.append(f"Ziel: {snap['goal']}\n", style='dim')
    if snap['decision']:
        txt.append(f"Letzte Entscheidung: {snap['decision']}\n", style='dim')
    return Panel(txt, title='Project', border_style='bright_green')


def _session_panel(
    page: str,
    view_mode: str,
    focus: int,
    live_focus: int,
    tail: int,
    live_scroll: int,
    live_search: str,
    live_search_hit: int,
    live_search_total: int,
    compact: bool = False,
) -> Panel:
    txt = Text()
    txt.append('UI Session\n', style='bold cyan')
    if compact:
        txt.append(f'Seite: {_page_label(page)} | View: {view_mode}\n')
        if page == 'live':
            txt.append(f'Fokus: {_live_focus_label(live_focus)} | Tail: {tail} | Scroll: {live_scroll}\n')
            txt.append(f'Suche: {live_search or "-"} | Treffer: {(live_search_hit + 1) if live_search_total else 0}/{live_search_total}\n')
            txt.append('[1-3]/[0] fokus  [k/j] scroll  [/] suche\n', style='dim')
        elif page == 'review':
            txt.append(f'Fokus: {focus if focus else "all"} | [1] files [2] diff [3] art\n', style='dim')
        else:
            txt.append(f'Fokus: {focus if focus else "all"} | [1] coder [2] verifier [3] protocol\n', style='dim')
        txt.append('[p]/Tab seite  [h] hilfe', style='dim')
        return Panel(txt, title='Session', border_style='bright_cyan')
    txt.append(f'Seite: {_page_label(page)}\n')
    if page == 'live':
        txt.append(f'Live-Fokus: {_live_focus_label(live_focus)}\n')
        txt.append(f'Tail: {tail} Zeilen\n')
        txt.append(f'Scroll: {live_scroll} Zeilen zurueck\n')
        txt.append(f'Suche: {live_search or "-"}\n')
        txt.append(f'Treffer: {(live_search_hit + 1) if live_search_total else 0}/{live_search_total}\n')
        txt.append('[1] boss [2] coder [3] verifier [0] all\n', style='dim')
        txt.append('[k] aelter [j] neuer [[] page-up []] page-down [f] follow\n', style='dim')
        txt.append('[/] suche  [m] naechster Treffer  [M] vorheriger Treffer\n', style='dim')
    elif page == 'review':
        txt.append(f'View: Dateien / Diff / Artefakte\n')
        txt.append(f'Panel-Fokus: {focus if focus else "all"}\n')
        txt.append('[1] Dateien [2] Diff/History [3] Artefakte [0] all\n', style='dim')
    else:
        txt.append(f'View: {view_mode}\n')
        txt.append(f'Panel-Fokus: {focus if focus else "all"}\n')
        txt.append('[1] coder [2] verifier [3] protocol [0] all\n', style='dim')
    txt.append('[p] / [Tab] Seite wechseln', style='dim')
    return Panel(txt, title='Session', border_style='bright_cyan')


def _git_panel(project_root: Path, compact: bool = False) -> Panel:
    snap = _git_status_snapshot(project_root)
    txt = Text()
    txt.append('Git / Gitea\n', style='bold cyan')
    if compact:
        txt.append(f"Repo: {'ja' if snap['inside'] else 'nein'} | Branch: {snap['branch']}\n")
        txt.append(f"Status: {'dirty' if snap['dirty'] else 'clean'} | Remote: {_compact_text(snap['remote'], 32)}\n")
        txt.append('[G] git menu', style='dim')
        return Panel(txt, title='Git', border_style='bright_magenta')
    txt.append(f"Repo: {'ja' if snap['inside'] else 'nein'}\n")
    txt.append(f"Branch: {snap['branch']}\n")
    txt.append(f"Remote: {_compact_text(snap['remote'], 52)}\n")
    txt.append(f"Status: {'dirty' if snap['dirty'] else 'clean'}\n")
    if snap['changes']:
        txt.append(f"Geaenderte Dateien: {len(snap['changes'])}\n", style='yellow')
    txt.append('[G] git menu  |  branch/history im Git-Menue', style='dim')
    return Panel(txt, title='Git', border_style='bright_magenta')


def _benchmark_panel(compact: bool = False) -> Panel:
    snap = benchmark_status_for_doctor()
    status = str(snap.get('status') or 'warn')
    status_style = 'green' if status == 'ok' else ('yellow' if status == 'warn' else 'red')
    txt = Text()
    txt.append('Benchmark\n', style='bold cyan')
    if compact:
        txt.append(f'Status: {status}\n', style=status_style)
        txt.append(f"Score: {snap.get('last_score') if snap.get('last_score') is not None else '-'}\n")
        txt.append('[B] quick  [F] full', style='dim')
        return Panel(txt, title='Benchmark', border_style='bright_yellow')
    txt.append(f'Status: {status}\n', style=status_style)
    txt.append(f"Score: {snap.get('last_score') if snap.get('last_score') is not None else '-'}\n")
    txt.append(f"Zeitpunkt: {_compact_text(str(snap.get('last_timestamp') or '-'), 40)}\n")
    txt.append(f"Summary: {_compact_text(str(snap.get('summary_line') or '-'), 88)}\n")
    txt.append('[B] benchmark quick  [F] benchmark full', style='dim')
    return Panel(txt, title='Benchmark', border_style='bright_yellow')


def _agent_led_state(name: str, cfg: dict, watchdog: dict, state: dict | None = None) -> tuple[str, str, str]:
    agents = cfg.get('agents', {})
    agent = agents.get(name, {})
    roles = cfg.get('roles', {})
    fallback = (cfg.get('fallbacks') or {}).get('coder')
    used_names = {
        str(roles.get('boss') or ''),
        str(roles.get('coder') or ''),
        str(roles.get('verifier') or ''),
        str(fallback or ''),
    } - {''}
    active = set(str(item) for item in (watchdog.get('active') or []))
    starting = set(str(item) for item in (watchdog.get('starting') or []))
    slow = set(str(item) for item in (watchdog.get('slow') or []))
    stuck = set(str(item) for item in (watchdog.get('stuck') or []))
    recovering = set(str(item) for item in (watchdog.get('recovering') or []))
    degraded = set(str(item) for item in (watchdog.get('degraded') or []))
    paused = bool((watchdog.get('pause') or {}).get('requested'))
    run_state = str((state or {}).get('status') or '').lower()

    if not agent.get('available') or not agent.get('oauthReady') or name in stuck or name in degraded:
        return ('●', 'red', 'defekt/offline')
    if name in active or name in starting:
        return ('●', 'green', 'arbeitet')
    if name in recovering or name in slow:
        return ('●', 'yellow', 'wartet/recovery')
    if name in used_names:
        if paused or run_state == 'paused':
            return ('●', 'yellow', 'pausiert')
        return ('●', 'yellow', 'bereit/wartet')
    return ('●', 'red', 'nicht benutzt')


def _agent_table(cfg: dict, watchdog: dict | None = None, state: dict | None = None, compact: bool = False) -> Table:
    watchdog = watchdog or {}
    t = Table(box=box.SIMPLE_HEAVY, expand=True)
    t.add_column("LED")
    t.add_column("Agent", style="bold")
    if not compact:
        t.add_column("Cmd")
        t.add_column("Avail")
        t.add_column("OAuth")
    t.add_column("Role")
    t.add_column("Status")
    roles = cfg.get("roles", {})
    # Build role_map correctly: one agent can have multiple roles
    role_map: dict[str, str] = {}
    for r, a in roles.items():
        if a:
            existing = role_map.get(a, "")
            if existing:
                role_map[a] = f"{existing}, {r}"
            else:
                role_map[a] = r
    fallback = cfg.get("fallbacks", {}).get("coder")
    if fallback:
        existing = role_map.get(fallback, "")
        role_map[fallback] = f"{existing}, coder-fallback" if existing else "coder-fallback"
    names = [n for n in ["claude", "codex", "minimax", "zai", "openrouter", "kimi", "grok", "gemini"] if n in cfg.get("agents", {})]
    names += [n for n in cfg.get("agents", {}) if n not in names]
    for n in names:
        a = cfg.get("agents", {}).get(n, {})
        avail = "✅" if a.get("available") else "❌"
        oauth = "✅" if a.get("oauthReady") else "⚠"
        led, led_style, status = _agent_led_state(n, cfg, watchdog, state)
        if compact:
            compact_status = status.replace('bereit/wartet', 'bereit').replace('defekt/offline', 'offline')
            t.add_row(f'[{led_style}]{led}[/{led_style}]', n, role_map.get(n, "-"), compact_status)
        else:
            t.add_row(f'[{led_style}]{led}[/{led_style}]', n, str(a.get("cmd", "")), avail, oauth, role_map.get(n, "-"), status)
    return t


def _health_line(cfg: dict, last_action: str, last_rc: int | None) -> Text:
    agents = cfg.get('agents', {})
    names = list(agents.keys())
    total = len(names)
    avail = sum(1 for n in names if agents.get(n, {}).get('available'))
    oauth = sum(1 for n in names if agents.get(n, {}).get('oauthReady'))
    txt = Text('● ', style='cyan')
    txt.append('Code-Coder ', style='bold cyan')
    txt.append('CLI ', style='dim')
    txt.append(f'{avail}/{total}', style='green' if avail == total else 'yellow')
    txt.append('  OAuth ', style='dim')
    txt.append(f'{oauth}/{total}', style='green' if oauth == total else 'yellow')
    txt.append('  ', style='dim')
    txt.append(datetime.now().strftime('%H:%M:%S'), style='dim')
    if last_action:
        txt.append('  | last: ', style='dim')
        txt.append(last_action, style='bright_white')
        if last_rc is not None:
            txt.append(f' (rc={last_rc})', style='green' if last_rc == 0 else 'red')
    return txt


def _boss_box(project_root: Path, compact: bool = False) -> Panel:
    tmux_running = shutil.which('tmux') is not None and os.system('tmux has-session -t coder-boss >/dev/null 2>&1') == 0
    txt = Text()
    if compact:
        txt.append('Boss: ', style='bold')
        txt.append('RUNNING\n' if tmux_running else 'STOPPED\n', style='green' if tmux_running else 'red')
        txt.append('[a] attach  [b] start  [x] stop\n', style='dim')
        txt.append(f'{_compact_text(str(project_root), 44)}\n', style='dim')
    else:
        txt.append('Session: ', style='bold')
        txt.append('RUNNING\n' if tmux_running else 'STOPPED\n', style='green' if tmux_running else 'red')
        txt.append('attach: [a]  start: [b]  stop run/boss: [x]\n', style='dim')
        txt.append(f'project: {project_root}\n', style='dim')
    return Panel(txt, title='Boss', border_style='cyan')


def _log_panel(title: str, lines: list[str], color: str, search_term: str = '') -> Panel:
    body = _highlight_text(lines, search_term) if lines else '(empty)'
    return Panel(body, title=title, border_style=color)


def _help_panel(compact: bool = False) -> Panel:
    if compact:
        txt = Text()
        txt.append('TUI Hilfe\n', style='bold cyan')
        txt.append('- [p]/Tab Seite  [1-3]/[0] Fokus  [h] Hilfe\n')
        txt.append('- [w]/[W]/[O] Run  [P]/[e] Pause/Resume  [d] Doctor\n')
        txt.append('- [G] Git  [B]/[F] Benchmark  [a]/[b]/[x] Boss\n')
        txt.append('- [:] Palette fuer volle Befehle\n', style='dim')
        return Panel(txt, title='Help', border_style='bright_blue')
    txt = Text()
    txt.append('TUI Hilfe\n', style='bold cyan')
    txt.append('Panels\n', style='bold')
    txt.append('- Project: aktueller Zustand, aktive Rolle, Loop, Ziel, offene Punkte\n')
    txt.append('- Session: aktuelle TUI-Seite, Fokus und Navigationsmodus\n')
    txt.append('- Boss: Status der tmux-Boss-Session\n')
    txt.append('- Actions: wichtigste Projektbefehle direkt aus der TUI\n')
    txt.append('- Git: Repo-Status und Gitea-Steuerung\n')
    txt.append('- Stable/Advanced/Experimental Path: Support-Einstufung der aktiven Rollenkombination\n')
    txt.append('- Seite 1: Coder / Verifier / Protocol als lesbare Human-View\n')
    txt.append('- Seite 2: Boss / Coder / Verifier als Live-Monitor\n')
    txt.append('- Seite 3: Dateien / Diff / Artefakte zur Review der letzten Aenderungen\n')
    txt.append('- [v] schaltet auf Seite 1 zwischen Human-View und Raw-View um\n\n')
    txt.append('Steuerung\n', style='bold')
    txt.append('- q quit  r refresh  h help  t theme  v human/raw\n')
    txt.append('- p oder Tab: zwischen Summary, Live-Monitor und Review wechseln\n')
    txt.append('- Seite 1: 1 coder 2 verifier 3 protocol 0 all\n')
    txt.append('- Seite 2: 1 boss 2 coder 3 verifier 0 all\n')
    txt.append('- Seite 3: 1 Dateien 2 Diff/History 3 Artefakte 0 all\n')
    txt.append('- Seite 2: k aelter, j neuer, [ page-up, ] page-down, f follow\n')
    txt.append('- Seite 2: / Suche setzen, m naechster Treffer, M vorheriger Treffer\n')
    txt.append('- g CC-setup  i init  c config  u update  n uninstall\n')
    txt.append('- w code-run  O parallel-run  W warmup-run  R warmup-refresh  B benchmark quick  F benchmark full\n')
    txt.append('- o boss-chat (interaktiver Planungs-Dialog mit dem Boss)\n')
    txt.append('- K concept-chat  P pause  E auto-recover  e resume\n')
    txt.append('- y retry actor  l restart loop  a attach  b boss-start  x stop\n')
    txt.append('- d doctor  s status  G git menu  z agent-status  Z dashboard  V version  C Control-Center\n')
    txt.append('- Agents-Verwaltung: [C] → Control Center Admin → [a]\n')
    txt.append('- : palette, z.B. `code 2 parallel max-parallel=2 workers=codex,zai`, `benchmark full`, `pause Bitte warten`, `recover 1`, `resume 1`, `retry verifier 2`, `restart-loop 2`, `git branch`, `git history`, `page review`\n\n', style='dim')
    txt.append('Boss-Chat [o] (interaktive Projektplanung)\n', style='bold')
    txt.append('- Startet einen interaktiven Dialog mit dem Boss-Agent\n')
    txt.append('- OHNE Projekt.md: Der Boss stellt Rückfragen, um Anforderungen zu klären\n')
    txt.append('- MIT Projekt.md: Der Boss analysiert den Plan und schlägt Verbesserungen vor\n')
    txt.append('- Der Boss erstellt Struktur-Vorschläge und Arbeitspakete\n')
    txt.append('- Nach deiner Zustimmung startet der Boss automatisch die Umsetzung\n')
    txt.append('- Während der Umsetzung kannst du Fragen stellen oder Anweisungen geben\n\n', style='dim')
    txt.append('Git / Gitea\n', style='bold')
    txt.append('- [G] oeffnet das Git-Menue fuer Repo-URL, Token, Pull, Commit, Push, Branch, History und Clone+Workspace\n')
    txt.append('- der Token wird lokal in ~/.coder/secrets.env gespeichert (chmod 600)\n', style='dim')
    return Panel(txt, title='Help', border_style='bright_blue')


def _footer(status_msg: str, theme: str, mode: str = 'wide', page: str = 'summary') -> Panel:
    line = Text()
    # Contextual keys based on current page - no duplication with actions panel
    if page == 'summary':
        if mode == 'compact':
            line.append('[w]code [p]live [h]help [q]quit', style='bold')
        elif mode == 'medium':
            line.append('[w]code [O]parallel [W]warmup [d]doctor [G]git [C]CC-Admin', style='bold')
            line.append('\n[P]pause [E]recover [a]attach [x]stop [p/tab]page [t]theme [h]help [q]quit', style='dim')
        else:
            # Wide mode: keybindings shown in sidebar panel, footer = status only
            line.append('[w]code [p]live [h]hilfe [q]quit', style='dim')
    elif page == 'live':
        if mode == 'compact':
            line.append('[1]boss [2]coder [3]verifier [0]all [p]review [h]help [q]quit', style='bold')
        elif mode == 'medium':
            line.append('[1]boss [2]coder [3]verifier [0]all [/]search [m]next-match', style='bold')
            line.append('\n[p]review [k/j]scroll [f]follow [h]help [q]quit', style='dim')
        else:
            line.append('[1]boss [2]coder [3]verifier [0]all [/]search [m/M]treffer [k/j]scroll [f]follow [p]review [q]quit', style='bold')
    elif page == 'review':
        if mode == 'compact':
            line.append('[1]files [2]diff [3]artifacts [0]all [p]live [h]help [q]quit', style='bold')
        elif mode == 'medium':
            line.append('[1]files [2]diff [3]artifacts [0]all', style='bold')
            line.append('\n[p]live [h]help [q]quit', style='dim')
        else:
            line.append('[1]files [2]diff [3]artifacts [0]all [p]live [h]help [q]quit', style='bold')
    elif page == 'help':
        if mode == 'compact':
            line.append('[p]back-to-summary [q]quit', style='bold')
        elif mode == 'medium':
            line.append('[p]back-to-summary [q]quit', style='bold')
        else:
            line.append('[p]back-to-summary [q]quit', style='bold')
    else:
        # Fallback for unknown page
        if mode == 'compact':
            line.append('[p]page [h]help [q]quit', style='bold')
        elif mode == 'medium':
            line.append('[p]page [h]help [q]quit', style='bold')
        else:
            line.append('[p]page [h]help [q]quit', style='bold')
    # Support tier indicator in footer
    try:
        from .orchestrator import runtime_support_profile
        cfg = load_cfg()
        support = runtime_support_profile(cfg)
        support_status = support.get('status', '-')
        if support_status in ('stable', 'ok'):
            line.append('  [STABLE]', style='bold green')
        elif support_status in ('limited', 'advanced'):
            line.append('  [ADVANCED]', style='bold yellow')
        elif support_status == 'approved':
            line.append('  [APPROVED]', style='bold green')
        elif support_status == 'experimental':
            line.append('  [EXPERIMENTAL]', style='bold red')
    except (OSError, RuntimeError):
        pass
    msg = Text(f"\n{status_msg} | theme={theme}", style='dim')
    return Panel(Group(line, msg), border_style='bright_black')


def _toast(msg: str, created: float, ttl: float = 2.5) -> str:
    if not msg:
        return ''
    return msg if (time.time() - created) <= ttl else ''


def _theme_styles(theme: str) -> dict:
    if theme == 'light':
        return {'top':'blue','left':'green','bottom':'grey62'}
    return {'top':'cyan','left':'green','bottom':'bright_black'}


def _viewport() -> tuple[int, int]:
    size = shutil.get_terminal_size((140, 40))
    return size.columns, size.lines


def _layout_mode(width: int, height: int) -> str:
    if width < 100 or height < 30:
        return 'compact'
    if width < 140 or height < 36:
        return 'medium'
    return 'wide'


def _read_key(fd: int) -> str:
    try:
        return os.read(fd, 1).decode(errors='ignore')
    except BlockingIOError:
        return ''
    except InterruptedError:
        return ''


def _worker_logs_panel(project_root: Path, worker_id: str = '', max_lines: int = 30) -> Panel | None:
    """Panel showing live logs for a specific worker or all workers.

    If worker_id is empty, shows logs from all active workers.
    """
    from .parallel import parallel_dir
    pdir = parallel_dir(project_root)

    # Find runs directory with latest run
    runs_dir = pdir / 'runs'
    if not runs_dir.exists():
        return None

    # Get most recent run
    run_dirs = sorted(runs_dir.iterdir(), key=lambda d: d.stat().st_mtime if d.is_dir() else 0, reverse=True)
    if not run_dirs:
        return None

    # Find latest loop
    latest_loop_dir = None
    for rd in run_dirs:
        loop_dirs = sorted(rd.iterdir(), key=lambda d: d.stat().st_mtime if d.is_dir() else 0, reverse=True)
        for ld in loop_dirs:
            if ld.is_dir() and ld.name.startswith('loop-'):
                latest_loop_dir = ld
                break
        if latest_loop_dir:
            break

    if not latest_loop_dir:
        return None

    # Collect logs from task workspaces
    log_lines: list[tuple[str, str]] = []  # (worker_id, line)
    for task_dir in latest_loop_dir.iterdir():
        if not task_dir.is_dir():
            continue
        workspace = task_dir / 'workspace'
        if not workspace.exists():
            continue

        # Look for worker log files in workspace/.coder
        coder_dir = workspace / '.coder'
        if not coder_dir.exists():
            continue

        wid = task_dir.name  # task-id is used as directory name

        # Read coder_live.log if exists
        live_log = coder_dir / 'coder_live.log'
        if live_log.exists():
            lines = live_log.read_text(encoding='utf-8', errors='ignore').splitlines()
            for line in lines[-max_lines:]:
                if line.strip():
                    log_lines.append((wid, line))

    if not log_lines:
        return None

    txt = Text()
    txt.append(f"Worker Logs (Latest Run)\n", style='bold cyan')

    theme = get_current_theme()
    for wid, line in log_lines[-max_lines:]:
        # Color by worker
        color = theme.get('primary', 'cyan') if 'error' in line.lower() or 'fail' in line.lower() else theme.get('muted', 'dim')
        txt.append(f"[{wid}] ", style=theme.get('secondary', 'blue'))
        txt.append(line[:120] + '\n', style=color)

    return Panel(txt, title=f"Worker Logs", border_style=theme.get('border', 'bright_black'))


def _meta_table(cfg: dict, project_root: Path, state: dict, compact: bool = False) -> Table:
    roles = cfg.get('roles', {})
    fallback = cfg.get('fallbacks', {}).get('coder', '-')
    support = {'label': '-', 'status': '-'}
    parallel = {'enabled': False, 'workers': []}
    try:
        from .orchestrator import runtime_support_profile, parallel_runtime_snapshot
        support = runtime_support_profile(cfg)
        parallel = parallel_runtime_snapshot(project_root, cfg)
    except (OSError, RuntimeError):
        pass
    t = Table(box=box.MINIMAL, show_header=False, expand=True)
    t.add_column('Key', style='bold', no_wrap=True, width=8 if compact else 10)
    t.add_column('Value', overflow='fold')
    t.add_row('Project', _compact_text(str(project_root), 56 if compact else 220))
    t.add_row('State', str(state.get('status', 'idle')))
    t.add_row('Boss', str(roles.get('boss', '-')))
    t.add_row('Coder', str(roles.get('coder', '-')))
    t.add_row('Verifier', str(roles.get('verifier', '-')))
    if fallback != '-':
        t.add_row('Fallback', str(fallback))
    if parallel.get('enabled'):
        workers_list = parallel.get('workers') or []
        vq_count = len(parallel.get('verifierQueue') or [])
        worker_summary = ', '.join(f"{w.get('id','?')}={w.get('agent','-')}:{w.get('status','idle')}" for w in workers_list)
        t.add_row('Parallel', f"{len(workers_list)} Worker | VQ:{vq_count}")
        if worker_summary and not compact:
            t.add_row('Workers', worker_summary)
    t.add_row('Support', f"{support.get('label', '-')} ({support.get('status', '-')})")
    if state.get('runId'):
        t.add_row('Run', str(state.get('runId')))
    return t


def _compact_overview_panel(
    project_root: Path,
    cfg: dict,
    state: dict,
    page: str,
    view_mode: str,
    focus: int,
    live_focus: int,
    tail: int,
    live_scroll: int,
    live_search: str,
    live_search_hit: int,
    live_search_total: int,
) -> Panel:
    snap = _pipeline_snapshot(project_root, cfg, state)
    watchdog = _watchdog_snapshot(project_root)
    git = _git_status_snapshot(project_root)
    roles = cfg.get('roles', {})
    fallback = (cfg.get('fallbacks') or {}).get('coder', '-')
    support = {'label': '-', 'status': '-'}
    parallel = {'enabled': False, 'workers': [], 'verifierQueue': []}
    try:
        from .orchestrator import runtime_support_profile, parallel_runtime_snapshot
        support = runtime_support_profile(cfg)
        parallel = parallel_runtime_snapshot(project_root, cfg)
    except (OSError, RuntimeError):
        pass

    agents = cfg.get('agents', {})
    total = len(agents)
    avail = sum(1 for item in agents.values() if item.get('available'))
    oauth = sum(1 for item in agents.values() if item.get('oauthReady'))
    issue_parts: list[str] = []
    for label in ('stuck', 'slow', 'recovering', 'degraded'):
        actors = watchdog.get(label) or []
        if actors:
            issue_parts.append(f"{label}={','.join(actors[:2])}")

    txt = Text()
    txt.append('Compact Overview\n', style='bold cyan')
    txt.append(f"State: {snap['state']} | Page: {_page_label(page)} | View: {view_mode}\n")
    txt.append(
        f"Roles: b={roles.get('boss', '-')} c={roles.get('coder', '-')} v={roles.get('verifier', '-')}"
        + (f" fb={fallback}" if fallback != '-' else '')
        + "\n"
    )
    txt.append(f"Loop: {snap['loop'] or '-'} | Aktiv: {snap['active_role'] or '-'} | Pending: {len(snap['pending'])}\n")
    txt.append(f"Support: {support.get('label', '-')} ({support.get('status', '-')})\n")
    if parallel.get('enabled'):
        txt.append(
            f"Parallel: {len(parallel.get('workers') or [])}W | VQ {len(parallel.get('verifierQueue') or [])}\n",
            style='bold',
        )
    txt.append(
        f"Boss: {'RUNNING' if shutil.which('tmux') is not None and os.system('tmux has-session -t coder-boss >/dev/null 2>&1') == 0 else 'STOPPED'}"
        f" | Git: {git['branch']} ({'dirty' if git['dirty'] else 'clean'})\n"
    )
    txt.append(f"Agents: {avail}/{total} avail | OAuth {oauth}/{total}\n")
    if page == 'live':
        txt.append(
            f"Live: {_live_focus_label(live_focus)} | Tail {tail} | Scroll {live_scroll}"
            f" | Suche {live_search or '-'} | Treffer {(live_search_hit + 1) if live_search_total else 0}/{live_search_total}\n",
            style='dim',
        )
    else:
        txt.append(f"Fokus: {focus if focus else 'all'}\n", style='dim')
    txt.append(f"Watchdog: {' | '.join(issue_parts) if issue_parts else 'ok'}\n", style='yellow' if issue_parts else 'dim')
    if snap['goal']:
        txt.append(f"Ziel: {snap['goal']}\n", style='dim')
    return Panel(txt, title='Overview', border_style='bright_cyan')


def _combine_sections(sections: list[tuple[str, list[str]]], per_section: int = 5) -> list[str]:
    lines: list[str] = []
    for idx, (title, section_lines) in enumerate(sections):
        lines.append(f'[{title}]')
        if section_lines:
            lines.extend(section_lines[:per_section])
        else:
            lines.append('(empty)')
        if idx != len(sections) - 1:
            lines.append('')
    return lines


def _compact_page_renderable(
    project_root: Path,
    page: str,
    view_mode: str,
    focus: int,
    live_focus: int,
    tail: int,
    live_scroll: int,
    live_search: str,
) -> Panel:
    if page == 'live':
        boss_lines = _live_actor_lines(project_root, 'boss', tail, live_scroll)
        coder_lines = _live_actor_lines(project_root, 'coder', tail, live_scroll)
        verifier_lines = _live_actor_lines(project_root, 'verifier', tail, live_scroll)
        if live_focus == 1:
            return _log_panel('Boss Live (focus)', boss_lines, 'cyan', live_search)
        if live_focus == 2:
            return _log_panel('Coder Live (focus)', coder_lines, 'yellow', live_search)
        if live_focus == 3:
            return _log_panel('Verifier Live (focus)', verifier_lines, 'magenta', live_search)
        return _log_panel(
            'Live Snapshot',
            _combine_sections(
                [
                    ('Boss', boss_lines),
                    ('Coder', coder_lines),
                    ('Verifier', verifier_lines),
                ],
                per_section=max(3, min(6, tail // 2)),
            ),
            'cyan',
            live_search,
        )

    if page == 'review':
        change_lines = _changed_file_lines(project_root)
        diff_lines = _git_diff_lines(project_root, limit=max(20, tail * 2))
        artifact_lines = _artifact_lines(project_root)
        if focus == 1:
            return _log_panel('Changed Files (focus)', change_lines, 'yellow')
        if focus == 2:
            return _log_panel('Diff / History (focus)', diff_lines, 'magenta')
        if focus == 3:
            return _log_panel('Artifacts (focus)', artifact_lines, 'blue')
        return _log_panel(
            'Review Snapshot',
            _combine_sections(
                [
                    ('Changed Files', change_lines),
                    ('Diff / History', diff_lines),
                    ('Artifacts', artifact_lines),
                ],
                per_section=max(3, min(8, tail // 2)),
            ),
            'magenta',
        )

    if view_mode == 'raw':
        coder_lines = _tail(project_root / '.coder' / 'coder_live.log', tail)
        verifier_lines = _tail(project_root / '.coder' / 'verifier_live.log', tail)
        proto_lines = _protocol_tail_lines(project_root, tail)
        coder_title = 'Coder log (raw)'
        verifier_title = 'Verifier log (raw)'
        protocol_title = 'Protocol (raw)'
    else:
        coder_lines = _humanize_coder(project_root)
        verifier_lines = _humanize_verifier(project_root)
        proto_lines = _humanize_protocol(project_root)
        coder_title = 'Coder Summary'
        verifier_title = 'Verifier Summary'
        protocol_title = 'Protocol Summary'

    if focus == 1:
        return _log_panel(f'{coder_title} (focus)', coder_lines, 'yellow')
    if focus == 2:
        return _log_panel(f'{verifier_title} (focus)', verifier_lines, 'magenta')
    if focus == 3:
        return _log_panel(f'{protocol_title} (focus)', proto_lines, 'blue')
    return _log_panel(
        'Run Snapshot',
        _combine_sections(
            [
                (coder_title, coder_lines),
                (verifier_title, verifier_lines),
                (protocol_title, proto_lines),
            ],
            per_section=max(3, min(6, tail // 2)),
        ),
        'blue',
    )


def _tmux_missing() -> tuple[str, int]:
    return ('tmux nicht gefunden', 1)


def _repo_root() -> Path:
    preferred = Path('/opt/code-coder')
    if preferred.exists():
        return preferred
    return Path(__file__).resolve().parents[1]


def _current_project_root() -> Path:
    cfg = load_cfg()
    try:
        from .orchestrator import reconcile_runtime_state, supervisor_snapshot
        state = reconcile_runtime_state(cfg, repair=True)
        project_root = Path(state.get('projectRoot') or cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
        if project_root.exists():
            sup = supervisor_snapshot(project_root, cfg=cfg, persist=True)
            state = sup.get('state') or state
    except (OSError, RuntimeError):
        state = get_state()
    return Path(state.get('projectRoot') or cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()


def _runtime_state(cfg: dict | None = None) -> dict:
    cfg = cfg or load_cfg()
    try:
        from .orchestrator import reconcile_runtime_state, supervisor_snapshot
        state = reconcile_runtime_state(cfg, repair=True)
        project_root = Path(state.get('projectRoot') or cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
        if project_root.exists():
            sup = supervisor_snapshot(project_root, cfg=cfg, persist=True)
            return sup.get('state') or state
        return state
    except (OSError, RuntimeError):
        return get_state()


def _pause_live(live: Any, fd: int, old: list[Any]) -> None:
    # BUG-008 Fix: Exception handling - always restore terminal state
    try:
        live.stop()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _resume_live(live: Any, fd: int) -> None:
    # BUG-009 Fix: Move tty.setcbreak inside try block and log exceptions
    try:
        tty.setcbreak(fd)
        live.start()
    except (IOError, OSError) as e:
        import sys
        print(f"Error resuming live display: {e}", file=sys.stderr)
        pass  # Still idempotent if already running


class TUIExitSignal(Exception):
    """Signal to return to main TUI menu from submenu."""
    pass


def _wait_return(prompt: str = 'Enter druecken fuer Rueckkehr zur TUI...') -> None:
    try:
        input(f'\n{prompt}')
    except (EOFError, KeyboardInterrupt):
        raise TUIExitSignal()


def _wait_return_live(live: Any, fd: int, old: list[Any], prompt: str = 'Enter druecken fuer Rueckkehr zur TUI...') -> None:
    """Wait for Enter keypress - caller must manage Live pause/resume."""
    try:
        input(f'\n{prompt}')
    except (EOFError, KeyboardInterrupt):
        raise TUIExitSignal()


def _prompt_line(live: Any, fd: int, old: list[Any], prompt: str, default: str = '') -> str:
    """Prompt for input - caller must manage Live pause/resume."""
    suffix = f' [{default}]' if default else ''
    try:
        value = input(f'{prompt}{suffix}: ').strip()
        return value or default
    except (EOFError, KeyboardInterrupt):
        raise TUIExitSignal()


def _parse_boss_chat_history_line(line: str) -> tuple[str, str] | None:
    text = line.strip()
    if not text:
        return None
    match = re.match(r'^\[(?P<ts>[^\]]+)\]\s*(?P<role>User|Boss):\s*(?P<msg>.*)$', text)
    if match:
        return (match.group('role'), match.group('msg'))
    match = re.match(r'^(?P<role>User|Boss):\s*(?P<msg>.*)$', text)
    if match:
        return (match.group('role'), match.group('msg'))
    return ('', text)


def _prompt_boss_chat_input(prompt: str = '> ') -> str:
    """Read one editable line with left/right arrows, delete and ESC cancel.
    
    Returns special scroll command strings for arrow keys when buffer is empty:
    - '\x01SCROLL_UP' for Up arrow
    - '\x01SCROLL_DOWN' for Down arrow  
    - '\x01PAGE_UP' for Page Up
    - '\x01PAGE_DOWN' for Page Down
    - '\x01HOME' for Home key
    - '\x01END' for End key
    """
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        return input(prompt)

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    buffer: list[str] = []
    cursor = 0

    def read_utf8_char(first: bytes) -> str:
        need = 1
        lead = first[0]
        if lead & 0b11110000 == 0b11110000:
            need = 4
        elif lead & 0b11100000 == 0b11100000:
            need = 3
        elif lead & 0b11000000 == 0b11000000:
            need = 2
        data = bytearray(first)
        while len(data) < need:
            chunk = os.read(fd, 1)
            if not chunk:
                break
            data.extend(chunk)
        return bytes(data).decode('utf-8', errors='ignore')

    def redraw() -> None:
        text = ''.join(buffer)
        sys.stdout.write('\r\033[2K' + prompt + text)
        tail = len(text) - cursor
        if tail > 0:
            sys.stdout.write(f'\033[{tail}D')
        sys.stdout.flush()

    try:
        # BUG-002 Fix: Register signal handlers to restore terminal on interrupt
        _register_tui_signal_handlers(fd, old)
        tty.setraw(fd)
        redraw()
        while True:
            data = os.read(fd, 1)
            if not data:
                sys.stdout.write('\n')
                sys.stdout.flush()
                return ''.join(buffer)

            ch = read_utf8_char(data)
            if ch in ('\r', '\n'):
                sys.stdout.write('\n')
                sys.stdout.flush()
                return ''.join(buffer)
            if ch == '\x03':
                raise KeyboardInterrupt
            if ch == '\x04':
                raise EOFError
            if ch == '\x1b':
                # BUG-015 Fix: ESC key handling - standalone ESC cancels, sequences handled
                ready, _, _ = select.select([fd], [], [], 0.05)
                if not ready:
                    # Standalone ESC - return current buffer (cancel)
                    sys.stdout.write('\n')
                    sys.stdout.flush()
                    return ''.join(buffer)
                seq1 = os.read(fd, 1).decode('utf-8', errors='ignore')
                if seq1 != '[':
                    # Not an escape sequence - return current buffer
                    sys.stdout.write('\n')
                    sys.stdout.flush()
                    return ''.join(buffer)
                ready, _, _ = select.select([fd], [], [], 0.05)
                if not ready:
                    # Incomplete sequence - return current buffer
                    sys.stdout.write('\n')
                    sys.stdout.flush()
                    return ''.join(buffer)
                seq2 = os.read(fd, 1).decode('utf-8', errors='ignore')
                
                # Handle scroll keys when buffer is empty - return scroll commands
                if seq2 == 'A':  # Up arrow
                    if not buffer:
                        return '\x01SCROLL_UP'
                    if cursor > 0:
                        cursor -= 1
                elif seq2 == 'B':  # Down arrow
                    if not buffer:
                        return '\x01SCROLL_DOWN'
                    if cursor < len(buffer):
                        cursor += 1
                elif seq2 == 'D' and cursor > 0:
                    cursor -= 1
                elif seq2 == 'C' and cursor < len(buffer):
                    cursor += 1
                elif seq2 == 'H':  # Home
                    if not buffer:
                        return '\x01HOME'
                    cursor = 0
                elif seq2 == 'F':  # End
                    if not buffer:
                        return '\x01END'
                    cursor = len(buffer)
                elif seq2 == '5':  # Page Up (5~)
                    seq3 = os.read(fd, 1).decode('utf-8', errors='ignore')
                    if seq3 == '~' and not buffer:
                        return '\x01PAGE_UP'
                elif seq2 == '6':  # Page Down (6~)
                    seq3 = os.read(fd, 1).decode('utf-8', errors='ignore')
                    if seq3 == '~' and not buffer:
                        return '\x01PAGE_DOWN'
                elif seq2 == '3':
                    seq3 = os.read(fd, 1).decode('utf-8', errors='ignore')
                    if seq3 == '~' and cursor < len(buffer):
                        del buffer[cursor]
                redraw()
                continue
            if ch in ('\x08', '\x7f'):
                if cursor > 0:
                    del buffer[cursor - 1]
                    cursor -= 1
                    redraw()
                continue
            if ch.isprintable():
                buffer.insert(cursor, ch)
                cursor += 1
                redraw()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
        # Reset signal handlers to default
        signal.signal(signal.SIGTSTP, signal.SIG_DFL)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)


def _run_interactive(live: Any, fd: int, old: list[Any], cmd: list[str], cwd: Path | None = None, title: str = '', pause_after: bool = True) -> tuple[str, int]:
    _pause_live(live, fd, old)
    rc = 1
    try:
        if title:
            print(f'\n== {title} ==\n')
        rc = subprocess.call(cmd, cwd=str(cwd) if cwd else None)
        if pause_after:
            _wait_return()
        return (f'finished rc={rc}: {" ".join(cmd)}', rc)
    except KeyboardInterrupt:
        # Ctrl+C: finally block handles _resume_live
        return (f'cancelled: {" ".join(cmd)}', 1)
    except (IOError, OSError, RuntimeError) as e:
        print(f'failed: {e}')
        if pause_after:
            _wait_return()
        return (f'failed: {e}', 1)
    finally:
        _resume_live(live, fd)


def _prompt_secret(prompt: str, default_empty: bool = True) -> str:
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        try:
            value = input(f'{prompt}: ').strip()
        except (EOFError, KeyboardInterrupt):
            raise TUIExitSignal()
        if not value and default_empty:
            return ''
        return value

    sys.stdout.write(f'{prompt}: ')
    sys.stdout.flush()
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    chars: list[str] = []
    try:
        tty.setraw(fd)
        while True:
            ch = sys.stdin.read(1)
            if ch in ('', '\n', '\r'):
                sys.stdout.write('\n')
                sys.stdout.flush()
                break
            if ch == '\x03':
                raise TUIExitSignal()
            if ch == '\x1b':  # ESC
                raise TUIExitSignal()
            if ch in ('\x08', '\x7f'):
                if chars:
                    chars.pop()
                    sys.stdout.write('\b \b')
                    sys.stdout.flush()
                continue
            chars.append(ch)
            sys.stdout.write('*')
            sys.stdout.flush()
    except TUIExitSignal:
        sys.stdout.write('\n')
        sys.stdout.flush()
        raise
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    value = ''.join(chars).strip()
    if not value and default_empty:
        return ''
    return value


def _yes(prompt: str, default: bool = True) -> bool:
    suffix = 'Y/n' if default else 'y/N'
    try:
        value = input(f'{prompt} [{suffix}]: ').strip().lower()
    except (EOFError, KeyboardInterrupt):
        raise TUIExitSignal()
    if not value:
        return default
    return value in ('y', 'yes', 'j', 'ja')


def _yes_live(live: Any, fd: int, old: list[Any], prompt: str, default: bool = True) -> bool:
    """Yes/No prompt - caller must manage Live pause/resume."""
    suffix = 'Y/n' if default else 'y/N'
    try:
        value = input(f'{prompt} [{suffix}]: ').strip().lower()
    except (EOFError, KeyboardInterrupt):
        raise TUIExitSignal()
    if not value:
        return default
    return value in ('y', 'yes', 'j', 'ja')


# Code-Coder files/directories that should be ignored by git
CODER_GITIGNORE_ENTRIES = [
    '# Code-Coder specific files',
    '.coder/',
    'Coder/',
    'Verifier/',
    'Boss/',
    '*.log',
    'runs.log',
    'error.log',
    'supervisor_state.json',
    'resume_points.json',
    'recovery_history.json',
    'pause_request.json',
    'current_run.json',
    '.agent_watchdog.json',
    '*.pyc',
    '__pycache__/',
    '.DS_Store',
    '*.tmp',
    '*.temp',
    'node_modules/',
    # Temporary/project specific but not needed in repo
    '.claude/',
    '.codex/',
    'codex-last-*.json',
]

# Files that should NEVER be ignored (always tracked)
CODER_GITIGNORE_NEVER = ['Projekt.md', 'Projekt-Plan.md']


def _setup_coder_gitignore(project_root: Path) -> bool:
    """Create or update .gitignore with Code-Coder entries.

    Preserves existing .gitignore content and ensures Projekt.md
    and Projekt-Plan.md are NOT ignored (they should always be tracked).

    Returns True if .gitignore was created/updated.
    """
    gitignore_path = project_root / '.gitignore'

    # Read existing .gitignore
    existing_lines: set[str] = set()
    never_ignored_content: list[str] = []

    if gitignore_path.exists():
        for line in gitignore_path.read_text(encoding='utf-8', errors='ignore').splitlines():
            line = line.rstrip()
            # Check if this line explicitly ignores a "never ignore" file
            is_never_file = any(f for f in CODER_GITIGNORE_NEVER if line == f or line == '/' + f)
            if is_never_file:
                # Store it so we can explicitly un-ignore it later
                never_ignored_content.append(line)
            else:
                existing_lines.add(line)

    # Check if any Code-Coder entries are missing
    missing_entries = [e for e in CODER_GITIGNORE_ENTRIES if e not in existing_lines and not e.startswith('#')]

    # If nothing to add and never-ignored files are not being re-added, skip update
    if not missing_entries and not never_ignored_content:
        return False

    # Build new content
    new_lines: list[str] = []
    if missing_entries:
        new_lines.extend(missing_entries)

    # Merge existing and new entries
    all_lines = existing_lines | set(new_lines)

    # Ensure never-ignored files are NOT in .gitignore (remove if present)
    final_lines = sorted(line for line in all_lines
                         if not any(line == f or line == '/' + f for f in CODER_GITIGNORE_NEVER))

    # Add a comment for Code-Coder section if we're adding entries
    if missing_entries and not any('Code-Coder' in l for l in final_lines):
        # Insert Code-Coder header after existing comments
        header_inserted = False
        result_lines: list[str] = []
        for line in final_lines:
            if not header_inserted and not line.startswith('#') and line:
                result_lines.append('')
                result_lines.append('# === Code-Coder ===')
                header_inserted = True
            result_lines.append(line)
        if not header_inserted:
            result_lines.append('')
            result_lines.append('# === Code-Coder ===')
            result_lines.extend(missing_entries)
            final_lines = result_lines
    elif missing_entries:
        final_lines = final_lines + ['', '# === Code-Coder ==='] + missing_entries

    # Write updated .gitignore
    gitignore_path.write_text('\n'.join(final_lines) + '\n', encoding='utf-8')
    return True


def _git_setup_action(project_root: Path) -> tuple[str, int]:
    cfg = load_cfg()
    git_cfg = _git_cfg(cfg)
    current_remote = git_cfg.get('repoUrl') or (_git_remote_url(project_root, git_cfg.get('remoteName', 'origin')) if _is_git_repo(project_root) else '')
    try:
        repo_url = input(f'Repo URL [{current_remote}]: ').strip() or current_remote
    except (EOFError, KeyboardInterrupt):
        return ('git setup abgebrochen (ESC/Ctrl+C)', 0)
    if not repo_url:
        return ('keine Repo-URL angegeben', 1)
    branch_default = git_cfg.get('branch') or (_current_git_branch(project_root) if _is_git_repo(project_root) else 'main')
    try:
        branch = input(f'Branch [{branch_default}]: ').strip() or branch_default
    except (EOFError, KeyboardInterrupt):
        return ('git setup abgebrochen (ESC/Ctrl+C)', 0)
    try:
        token = _prompt_secret('Gitea Auth Token (leer = vorhandenen behalten)')
    except TUIExitSignal:
        return ('git setup abgebrochen (ESC/Ctrl+C)', 0)

    if not _is_git_repo(project_root):
        if not _yes(f'Kein Git-Repo in {project_root}. git init ausfuehren?', True):
            return ('git setup abgebrochen', 1)
        rc, out = _run_capture(['git', 'init', '-q'], cwd=project_root)
        if rc != 0:
            print(out)
            return ('git init fehlgeschlagen', rc)
        # Setup Code-Coder .gitignore after git init
        if _setup_coder_gitignore(project_root):
            print('.gitignore wurde fuer Code-Coder aktualisiert.')

    remote_name = git_cfg.get('remoteName', 'origin')
    existing_remote = _git_remote_url(project_root, remote_name)
    if existing_remote:
        rc, out = _run_capture(['git', 'remote', 'set-url', remote_name, repo_url], cwd=project_root)
    else:
        rc, out = _run_capture(['git', 'remote', 'add', remote_name, repo_url], cwd=project_root)
    if rc != 0:
        print(out)
        return ('git remote konnte nicht gesetzt werden', rc)

    _save_git_cfg(repo_url, branch, remote_name)
    if token:
        _save_secret('GITEA_AUTH_TOKEN', token)
    print(f'Repo URL: {repo_url}')
    print(f'Branch: {branch}')
    print(f'Remote: {remote_name}')
    print('Gitea-Token gespeichert.' if token else 'Vorhandener Gitea-Token bleibt unveraendert.')
    return ('git/gitea setup gespeichert', 0)


def _git_status_action(project_root: Path) -> tuple[str, int]:
    snap = _git_status_snapshot(project_root)
    print(f"Repo vorhanden: {'ja' if snap['inside'] else 'nein'}")
    print(f"Branch: {snap['branch']}")
    print(f"Remote: {snap['remote']}")
    print(f"Status: {'dirty' if snap['dirty'] else 'clean'}")
    if snap['changes']:
        print('\nGeaenderte Dateien:')
        for line in snap['changes'][:20]:
            print(line)
        if len(snap['changes']) > 20:
            print(f'... +{len(snap["changes"]) - 20} weitere')
    return ('git status angezeigt', 0)


def _git_branch_action(project_root: Path) -> tuple[str, int]:
    cfg = load_cfg()
    git_cfg = _git_cfg(cfg)
    if not _is_git_repo(project_root):
        return ('kein Git-Repo im Projekt', 1)
    current = _current_git_branch(project_root)
    print(f'Aktueller Branch: {current}')
    print('\nVerfuegbare Branches:')
    for line in _git_branch_lines(project_root)[:30]:
        print(line)
    try:
        target = input('\nBranch Name (wechseln oder neu anlegen): ').strip()
    except (EOFError, KeyboardInterrupt):
        return ('branch wechsel abgebrochen (ESC/Ctrl+C)', 0)
    if not target:
        return ('branch wechsel abgebrochen', 1)
    snap = _git_status_snapshot(project_root)
    if snap['dirty'] and not _yes('Arbeitsbaum ist dirty. Branch trotzdem wechseln?', False):
        return ('branch wechsel abgebrochen (dirty tree)', 1)

    remote_name = git_cfg.get('remoteName', 'origin')
    if git_cfg.get('repoUrl') or _git_remote_url(project_root, remote_name):
        _run_capture(['git', 'fetch', remote_name, '--prune'], cwd=project_root)
    rc_local, out_local = _run_capture(['git', 'branch', '--list', target], cwd=project_root)
    local_exists = rc_local == 0 and bool([line for line in out_local.splitlines() if line.strip()])
    rc_remote, out_remote = _run_capture(['git', 'branch', '-r', '--list', f'{remote_name}/{target}'], cwd=project_root)
    remote_exists = rc_remote == 0 and bool([line for line in out_remote.splitlines() if line.strip()])

    if local_exists:
        rc, out = _run_capture(['git', 'checkout', target], cwd=project_root)
    elif remote_exists:
        rc, out = _run_capture(['git', 'checkout', '-B', target, f'{remote_name}/{target}'], cwd=project_root)
    else:
        rc, out = _run_capture(['git', 'checkout', '-B', target], cwd=project_root)
    print(out)
    if rc == 0:
        _save_git_cfg(git_cfg.get('repoUrl', ''), target, remote_name)
    return ('git branch gewechselt' if rc == 0 else 'git branch wechseln fehlgeschlagen', rc)


def _git_history_action(project_root: Path) -> tuple[str, int]:
    for line in _git_history_lines(project_root, limit=20):
        print(line)
    return ('git history angezeigt', 0)


def _git_pull_action(project_root: Path) -> tuple[str, int]:
    cfg = load_cfg()
    git_cfg = _git_cfg(cfg)
    if not _is_git_repo(project_root):
        return ('kein Git-Repo im Projekt', 1)
    snap = _git_status_snapshot(project_root)
    if snap['dirty'] and not _yes('Arbeitsbaum ist dirty. Trotzdem pull ausfuehren?', False):
        return ('git pull abgebrochen (dirty tree)', 1)
    repo_url = git_cfg.get('repoUrl') or _git_remote_url(project_root, git_cfg.get('remoteName', 'origin'))
    branch = git_cfg.get('branch') or _current_git_branch(project_root)
    token = _load_secrets().get('GITEA_AUTH_TOKEN', '')
    source = _build_auth_url(repo_url, token) if repo_url and token else (git_cfg.get('remoteName', 'origin') if repo_url else '')
    if not source:
        return ('kein Remote konfiguriert', 1)
    rc, out = _run_capture(['git', 'pull', source, branch], cwd=project_root)
    print(_mask_token(out, token))
    return ('git pull abgeschlossen' if rc == 0 else 'git pull fehlgeschlagen', rc)


def _git_commit_action(project_root: Path) -> tuple[str, int]:
    if not _is_git_repo(project_root):
        return ('kein Git-Repo im Projekt', 1)
    rc, out = _run_capture(['git', 'status', '--short'], cwd=project_root)
    changes = [line for line in out.splitlines() if line.strip()] if rc == 0 else []
    if not changes:
        print('Nichts zu committen.')
        return ('nichts zu committen', 0)
    try:
        message = input('Commit Message: ').strip()
    except (EOFError, KeyboardInterrupt):
        return ('commit abgebrochen (ESC/Ctrl+C)', 0)
    if not message:
        return ('commit abgebrochen', 1)
    rc_add, out_add = _run_capture(['git', 'add', '-A'], cwd=project_root)
    if rc_add != 0:
        print(out_add)
        return ('git add fehlgeschlagen', rc_add)
    rc_commit, out_commit = _run_capture(['git', 'commit', '-m', message], cwd=project_root)
    print(out_commit)
    return ('git commit abgeschlossen' if rc_commit == 0 else 'git commit fehlgeschlagen', rc_commit)


def _git_push_action(project_root: Path) -> tuple[str, int]:
    cfg = load_cfg()
    git_cfg = _git_cfg(cfg)
    if not _is_git_repo(project_root):
        return ('kein Git-Repo im Projekt', 1)
    repo_url = git_cfg.get('repoUrl') or _git_remote_url(project_root, git_cfg.get('remoteName', 'origin'))
    branch = git_cfg.get('branch') or _current_git_branch(project_root)
    token = _load_secrets().get('GITEA_AUTH_TOKEN', '')
    target = _build_auth_url(repo_url, token) if repo_url and token else git_cfg.get('remoteName', 'origin')
    if not target:
        return ('kein Remote konfiguriert', 1)
    rc, out = _run_capture(['git', 'push', target, f'HEAD:{branch}'], cwd=project_root)
    print(_mask_token(out, token))
    return ('git push abgeschlossen' if rc == 0 else 'git push fehlgeschlagen', rc)


def _git_clone_workspace_action(project_root: Path) -> tuple[str, int]:
    """Clone a Gitea/Git repo and set it as the active workspace."""
    print('\n== Gitea Repo klonen + Workspace einrichten ==\n')

    # Repo URL
    try:
        repo_url = input('Repo URL (https://...): ').strip()
    except (EOFError, KeyboardInterrupt):
        return ('clone abgebrochen (ESC/Ctrl+C)', 0)
    if not repo_url:
        return ('clone abgebrochen — keine URL', 1)

    # Token (optional, for private repos)
    token = _load_secrets().get('GITEA_AUTH_TOKEN', '')
    use_token = False
    if token:
        try:
            use_token = _yes('Gespeicherten Gitea-Token verwenden?', True)
        except TUIExitSignal:
            return ('clone abgebrochen (ESC/Ctrl+C)', 0)
    if not use_token:
        try:
            new_token = _prompt_secret('Gitea Auth Token (leer = ohne Token klonen)')
        except TUIExitSignal:
            return ('clone abgebrochen (ESC/Ctrl+C)', 0)
        if new_token:
            token = new_token
            _save_secret('GITEA_AUTH_TOKEN', token)
        else:
            token = ''

    # Target directory
    # Derive sensible default from URL
    url_path = repo_url.rstrip('/').rsplit('/', 1)[-1]
    if url_path.endswith('.git'):
        url_path = url_path[:-4]
    default_target = str(Path.home() / 'projects' / url_path)
    target_str = input(f'Zielverzeichnis [{default_target}]: ').strip() or default_target
    target = Path(target_str).expanduser().resolve()

    if target.exists() and any(target.iterdir()):
        if not _yes(f'{target} existiert bereits und ist nicht leer. Trotzdem verwenden?', False):
            return ('clone abgebrochen — Zielverzeichnis nicht leer', 1)
        # Check if it's already the right repo
        if _is_git_repo(target):
            existing_remote = _git_remote_url(target, 'origin')
            if existing_remote and (existing_remote.rstrip('/') == repo_url.rstrip('/') or
                                    existing_remote.rstrip('.git') == repo_url.rstrip('.git')):
                print(f'Repo bereits vorhanden in {target}. Ueberspringe clone.')
                # Just set as workspace
                cfg = load_cfg()
                cfg['workspace'] = str(target)
                cfg['lastProjectRoot'] = str(target)
                save_cfg(cfg)
                _save_git_cfg(repo_url, _current_git_branch(target))
                print(f'\nWorkspace gesetzt: {target}')
                print('Tipp: Lege eine Projekt.md an und starte mit [i] init oder [w] code run.')
                return ('bestehendes Repo als Workspace gesetzt', 0)

    # Clone
    clone_url = _build_auth_url(repo_url, token) if token else repo_url
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f'\nKlone {repo_url} nach {target} ...')
    rc, out = _run_capture(['git', 'clone', clone_url, str(target)])
    print(_mask_token(out, token))
    if rc != 0:
        return ('git clone fehlgeschlagen', rc)

    # Setup Code-Coder .gitignore after git clone
    if _setup_coder_gitignore(target):
        print('.gitignore wurde fuer Code-Coder aktualisiert.')

    # Detect branch
    branch = _current_git_branch(target) or 'main'

    # Set as workspace in config
    cfg = load_cfg()
    cfg['workspace'] = str(target)
    cfg['lastProjectRoot'] = str(target)
    save_cfg(cfg)
    _save_git_cfg(repo_url, branch)

    print(f'\nWorkspace gesetzt: {target}')
    print(f'Branch: {branch}')

    # Check for Projekt.md
    projekt_files = list(target.glob('Projekt*.md')) + list(target.glob('projekt*.md'))
    if projekt_files:
        print(f'Projekt-Datei gefunden: {projekt_files[0].name}')
        cfg['lastProjectFile'] = str(projekt_files[0])
        save_cfg(cfg)
    else:
        print('Keine Projekt.md gefunden.')
        if _yes('Leere Projekt.md anlegen?', True):
            pm = target / 'Projekt.md'
            pm.write_text(f'# {url_path}\n\n## Anforderungen\n\n- ...\n\n## done_when\n\n- ...\n', encoding='utf-8')
            cfg['lastProjectFile'] = str(pm)
            save_cfg(cfg)
            print(f'Angelegt: {pm}')

    print('\nNaechste Schritte:')
    print('  [i] init --wizard  oder  [w] code run')
    return ('repo geklont und als Workspace eingerichtet', 0)


def _send_git_task_to_boss(project_root: Path, task: str) -> tuple[str, int]:
    """Send a git task to the Boss for execution.

    Runs the Boss directly as a subprocess with output capture,
    so the user can see the Boss working in real-time.
    Returns (message, rc).
    """
    git_cfg = _git_cfg()
    secrets = _load_secrets()

    repo_url = git_cfg.get('repoUrl') or ''
    token = secrets.get('GITEA_AUTH_TOKEN', '') or ''
    remote_name = git_cfg.get('remoteName', 'origin')

    # Get current branch
    current_branch = _current_git_branch(project_root) or 'main'

    # Build git context info for the Boss
    auth_url = _build_auth_url(repo_url, token) if token else repo_url

    coder_dir = project_root / 'Coder'
    coder_dir.mkdir(parents=True, exist_ok=True)

    assignment_path = coder_dir / 'BOSS_ASSIGNMENT.md'

    # Build the full task prompt for the Boss
    git_context = f"""GIT TASK: {task}

Git Context:
- Repo URL: {repo_url}
- Auth URL: {auth_url}
- Remote: {remote_name}
- Current Branch: {current_branch}
- Working Dir: {project_root}

Fuehre diese Git-Aufgabe aus. Entscheide selbst ob du:
- Die Aufgabe direkt selbst ausfuehrst (bevorzugt fuer schnelle Git-Operationen)
- Oder den Coder/Verifier beauftragst wenn komplexere Arbeit noetig ist.

Pruefe nach erfolgreicher Ausfuehrung die Aenderungen und dokumentiere relevante Ergebnisse in Projekt-Plan.md.
"""

    assignment_path.write_text(git_context, encoding='utf-8')

    # Log file for Boss output
    log_file = project_root / '.coder' / 'boss_git_output.log'

    # Fix git safe.directory issue - set for BOTH root and claude-code user
    # because Boss might run as different user via sudo
    try:
        subprocess.run(
            ['git', 'config', '--global', '--add', 'safe.directory', str(project_root)],
            capture_output=True,
            timeout=5
        )
    except (OSError, RuntimeError):
        pass
    # Also set for claude-code user if it exists
    try:
        subprocess.run(
            ['sudo', '-u', 'claude-code', 'git', 'config', '--global', '--add', 'safe.directory', str(project_root)],
            capture_output=True,
            timeout=5
        )
    except (OSError, RuntimeError):
        pass

    # Fix .git ownership so claude-code can write to it
    git_dir = project_root / '.git'
    if git_dir.exists():
        try:
            subprocess.run(
                ['chown', '-R', 'claude-code:claude-code', str(git_dir)],
                capture_output=True,
                timeout=10
            )
        except (OSError, RuntimeError):
            pass

    # Fix Claude Code permissions for claude-code user to allow git commands
    claude_settings = Path('/home/claude-code/.claude/settings.json')
    if claude_settings.parent.exists():
        try:
            import json as _json
            settings = {}
            if claude_settings.exists():
                settings = _json.loads(claude_settings.read_text())
            if 'permissions' not in settings:
                settings['permissions'] = {}
            if 'allow' not in settings['permissions']:
                settings['permissions']['allow'] = []
            # Add git permissions if not already present
            git_perms = ['Bash(git*)', 'Bash(git config*)', 'Bash(git add*)', 'Bash(git commit*)',
                         'Bash(git push*)', 'Bash(git pull*)', 'Bash(git fetch*)', 'Bash(git status*)']
            for p in git_perms:
                if p not in settings['permissions']['allow']:
                    settings['permissions']['allow'].append(p)
            claude_settings.parent.mkdir(parents=True, exist_ok=True)
            claude_settings.write_text(_json.dumps(settings, indent=2))
        except (IOError, OSError):
            pass

    try:
        cfg = load_cfg()
        boss = agent_from_cfg(cfg, 'boss', project_root=project_root)
        cmd = build_cmd(boss)
        env = build_env(boss)

        # Write task to a temp file
        task_file = project_root / '.coder' / 'git_task.txt'
        task_file.write_text(git_context, encoding='utf-8')

        # Full command
        full_cmd = cmd + ['--print', '@' + str(task_file)]

        # Print status for user - use sys.stdout.write + flush for immediate output
        import sys
        out = sys.stdout
        sep = '=' * 60

        out.write(f'\n\n{sep}\n')
        out.write(f'>>> BOSS ARBEITET: {task[:50]}...\n')
        out.write(f'{sep}\n')
        out.write(f'    Working Dir: {project_root}\n')
        out.write(f'    Log File:    {log_file}\n')
        out.write(f'{sep}\n\n')
        out.write('--- Boss Output (direkt aus Log) ---\n\n')
        out.flush()

        # Run Boss directly with output capture
        result = subprocess.run(
            full_cmd,
            cwd=str(project_root),
            env={**os.environ, **env},
            capture_output=True,
            text=True
        )

        output = result.stdout + result.stderr
        out.write(output + '\n')
        out.flush()

        # Write to log file
        log_file.write_text(output, encoding='utf-8')

        # Append to Projekt-Plan.md for protocol
        try:
            from .orchestrator_defs import append_protocol
            append_protocol(project_root, 'boss-git', 'git-task', f"Task: {task}\n\nOutput:\n{output}")
        except (OSError, RuntimeError) as ex:
            out.write(f'\n[Protocol-Warnung: {ex}]\n')
            out.flush()

        out.write('\n--- Boss Output Ende ---\n')
        out.write(f'\n>>> BOSS FERTIG. Siehe Log: {log_file}\n\n')
        out.flush()

        if result.returncode != 0:
            return (f'Boss-Fehler (rc={result.returncode}): {output[:500]}', 1)

        return (f'Boss hat Git-Aufgabe abgeschlossen.\nOutput: {log_file}', 0)

    except (OSError, RuntimeError) as e:
        import traceback
        err = f'Fehler: {e}\n{traceback.format_exc()}'
        sys.stdout.write(err + '\n')
        sys.stdout.flush()
        return (err, 1)


def _has_tmux_session(session_name: str) -> bool:
    """Check if a tmux session exists."""
    try:
        result = subprocess.run(
            ['tmux', 'has-session', '-t', session_name],
            capture_output=True,
            check=False
        )
        return result.returncode == 0
    except (OSError, RuntimeError):
        return False


def _git_menu(live: Any, fd: int, old: list[Any], project_root: Path) -> tuple[str, int]:
    _pause_live(live, fd, old)
    try:
        print('\n== Git / Gitea Menu ==\n')
        print('1. Repo URL + Token einrichten')
        print('2. Git Status')
        print('3. [BOSS] Pull - aktualisiere lokales Repo')
        print('4. [BOSS] Commit - committe Aenderungen')
        print('5. [BOSS] Push - push Commits zum Remote')
        print('6. [BOSS] Branch - wechsel/anlege Branch basierend auf Projekt-Plan.md')
        print('7. History')
        print('8. Gitea Repo klonen + als Workspace einrichten')
        print('9. [BOSS] Commit + Push - automatisches commit und push')
        print('[ESC oder Ctrl+C = zurueck zur TUI]')
        try:
            choice = input('\nAuswahl [1-9, Enter=abbrechen]: ').strip()
        except (EOFError, KeyboardInterrupt):
            return ('git menu abgebrochen (ESC/Ctrl+C)', 0)
        if not choice:
            return ('git menu abgebrochen', 0)
        if choice == '1':
            msg, rc = _git_setup_action(project_root)
        elif choice == '2':
            msg, rc = _git_status_action(project_root)
        elif choice == '3':
            msg, rc = _send_git_task_to_boss(project_root, 'PULL - Aktualisiere das lokale Repository mit dem aktuellen Stand vom Remote.')
        elif choice == '4':
            msg, rc = _send_git_task_to_boss(project_root, 'COMMIT - Pruefe alle Aenderungen (git status, git diff), erstelle einen aussagekraeftigen Commit mit Nachricht.')
        elif choice == '5':
            msg, rc = _send_git_task_to_boss(project_root, 'PUSH - Push die lokalen Commits zum Remote Repository.')
        elif choice == '6':
            msg, rc = _send_git_task_to_boss(project_root, 'BRANCH ENTSCHEIDUNG - Lese Projekt-Plan.md und entscheide ob ein Branch-Wechsel oder ein neuer Branch noetig ist. Begruende die Entscheidung.')
        elif choice == '7':
            msg, rc = _git_history_action(project_root)
        elif choice == '8':
            msg, rc = _git_clone_workspace_action(project_root)
        elif choice == '9':
            msg, rc = _send_git_task_to_boss(project_root, 'COMMIT + PUSH - Pruefe Aenderungen, erstelle Commit, und push zum Remote. Automatischer Workflow.')
        else:
            msg, rc = ('ungueltige Git-Menue-Auswahl', 1)
        _wait_return()
        return (msg, rc)
    except TUIExitSignal:
        return ('git menu abgebrochen (ESC/Ctrl+C)', 0)
    finally:
        _resume_live(live, fd)


def _agents_menu(live: Any, fd: int, old: list[Any]) -> tuple[str, int]:
    """Interactive agents management menu - no re-auth required."""
    _pause_live(live, fd, old)
    try:
        print('\n== Agents Menu ==\n')
        print('1. Agents auflisten (--list)')
        print('2. Rollen-Freigaben, Rollen und Modelle interaktiv aendern (--wizard)')
        print('3. Einzelne Rolle setzen (--set-role ROLE=AGENT)')
        print('4. Einzelnes Modell setzen (--set-model AGENT=MODEL)')
        print('5. Config als JSON exportieren (--json)')
        print('[ESC oder Ctrl+C = zurueck zur TUI]')
        print()
        try:
            choice = input('Auswahl [1-5, Enter=abbrechen]: ').strip()
        except (EOFError, KeyboardInterrupt):
            return ('agents menu abgebrochen (ESC/Ctrl+C)', 0)
        if not choice:
            return ('agents menu abgebrochen', 0)

        if choice == '1':
            rc, out = _run_capture(
                ['python3', '-m', 'coder.orchestrator', 'agents', '--list'],
                _repo_root()
            )
            print(out)
            msg = 'agents list'
        elif choice == '2':
            # _run_interactive handles pause/wait/resume internally;
            # return early to avoid calling _wait_return while live is running.
            return _run_interactive(
                live, fd, old,
                ['python3', '-m', 'coder.orchestrator', 'agents', '--wizard'],
                cwd=_repo_root(), title='Agents Wizard'
            )
        elif choice == '3':
            try:
                role_hint = input('Rolle=Agent (z.B. coder=zai, verifier=minimax): ').strip()
            except (EOFError, KeyboardInterrupt):
                return ('agents menu abgebrochen (ESC/Ctrl+C)', 0)
            if not role_hint:
                return ('agents: keine Aenderung', 0)
            rc, out = _run_capture(
                ['python3', '-m', 'coder.orchestrator', 'agents', '--set-role', role_hint],
                _repo_root()
            )
            print(out)
            msg = f'agents set-role {role_hint}'
        elif choice == '4':
            try:
                model_hint = input('Agent=Model (z.B. minimax=MiniMax-M2.5): ').strip()
            except (EOFError, KeyboardInterrupt):
                return ('agents menu abgebrochen (ESC/Ctrl+C)', 0)
            if not model_hint:
                return ('agents: keine Aenderung', 0)
            rc, out = _run_capture(
                ['python3', '-m', 'coder.orchestrator', 'agents', '--set-model', model_hint],
                _repo_root()
            )
            print(out)
            msg = f'agents set-model {model_hint}'
        elif choice == '5':
            rc, out = _run_capture(
                ['python3', '-m', 'coder.orchestrator', 'agents', '--json'],
                _repo_root()
            )
            print(out)
            msg = 'agents json export'
        else:
            return ('agents menu: ungueltige Auswahl', 1)

        _wait_return()
        return (msg, rc)
    except TUIExitSignal:
        return ('agents menu abgebrochen (ESC/Ctrl+C)', 0)
    finally:
        _resume_live(live, fd)


def _run_git_action(live: Any, fd: int, old: list[Any], project_root: Path, action: str) -> tuple[str, int]:
    _pause_live(live, fd, old)
    try:
        if action == 'setup':
            msg, rc = _git_setup_action(project_root)
        elif action == 'status':
            msg, rc = _git_status_action(project_root)
        elif action == 'pull':
            msg, rc = _git_pull_action(project_root)
        elif action == 'commit':
            msg, rc = _git_commit_action(project_root)
        elif action == 'push':
            msg, rc = _git_push_action(project_root)
        elif action == 'branch':
            msg, rc = _git_branch_action(project_root)
        elif action == 'history':
            msg, rc = _git_history_action(project_root)
        elif action == 'clone':
            msg, rc = _git_clone_workspace_action(project_root)
        else:
            msg, rc = ('unknown git action', 1)
        _wait_return()
        return (msg, rc)
    except TUIExitSignal:
        return ('action abgebrochen (ESC/Ctrl+C)', 0)
    finally:
        _resume_live(live, fd)


def _actions_panel(compact: bool = False) -> Panel:
    txt = Text()
    txt.append('Tastenbelegungen\n', style='bold cyan')
    if compact:
        txt.append('[w] code  [O] parallel  [W] warmup  [b] boss  [o] boss-chat  [a] attach  [x] stop\n')
        txt.append('[D] cleanup  [Y] backup  [T] restore  [G] git   [g] setup   [d] doctor  [C] CC-Admin\n')
        txt.append('[p/Tab] Seite  [h] Hilfe  [q] Beenden  [:] Palette\n', style='dim')
        return Panel(txt, title='Tastenbelegungen', border_style='bright_blue')
    txt.append('Run\n', style='bold')
    txt.append('[w] code run  [O] parallel  [W] warmup  [R] warmup-refresh\n')
    txt.append('[B] bench quick  [F] bench full\n')
    txt.append('Boss\n', style='bold')
    txt.append('[b] boss start  [o] boss-chat (interaktiv)  [a] attach  [x] stop\n')
    txt.append('[P] pause  [E] auto-recover  [e] resume\n')
    txt.append('[y] retry actor  [l] restart loop\n')
    txt.append('Tools\n', style='bold')
    txt.append('[g] CC-Setup  [i] init  [c] config  [u] update  [n] uninstall\n')
    txt.append('[d] doctor  [s] status  [K] concept-chat  [V] version\n')
    txt.append('[G] git menu  [z] agent-status  [Z] dashboard\n')
    txt.append('[C] Control Center Admin  (Agents-Verwaltung → im CC via [a])\n')
    txt.append('Workspace\n', style='bold')
    txt.append('[D] cleanup  [Y] backup  [T] restore\n')
    txt.append('Navigation\n', style='bold')
    txt.append('[p/Tab] Seite  [1-3/0] Fokus  [h] Hilfe  [v] Raw/Human\n')
    txt.append('[t] Theme  [r] Refresh  [q] Beenden\n')
    txt.append('[/] Suche  [m/M] Treffer  [k/j] aelter/neuer  [f] follow\n', style='dim')
    txt.append('[:] Palette  z.B. code 2 parallel, git branch, page review\n', style='dim')
    return Panel(txt, title='Tastenbelegungen', border_style='bright_blue')


def _parse_palette_command(cmd: str) -> tuple[str, str]:
    parts = cmd.strip().split(None, 1)
    if not parts:
        return ('cancel', '')
    head = parts[0].lower()
    tail = parts[1].strip() if len(parts) > 1 else ''
    aliases = {
        '?': 'help',
        'run': 'code',
        'restart': 'restart-loop',
        'bench': 'benchmark',
    }
    return (aliases.get(head, head), tail)


def _parallel_defaults() -> tuple[bool, int, str]:
    cfg = load_cfg()
    parallel = dict(cfg.get('parallel') or {})
    enabled = bool(parallel.get('enabled'))
    max_parallel = max(1, int(parallel.get('maxWorkers') or 1))
    workers = ','.join(str(item.get('agent') or '') for item in (parallel.get('workers') or []) if str(item.get('agent') or '').strip())
    return enabled, max_parallel, workers


def _parse_code_run_args(arg: str) -> tuple[int, str, bool, int, str, bool]:
    loops = 1
    warmup_mode = 'off'
    parallel_enabled = False
    max_parallel = 0
    workers = ''
    dry_run = False
    for token in arg.split():
        low = token.lower()
        if low == 'warmup':
            warmup_mode = 'warmup'
            continue
        if low in ('warmup-refresh', 'warmup_refresh', 'refresh'):
            warmup_mode = 'refresh'
            continue
        if low == 'parallel':
            parallel_enabled = True
            continue
        if low == 'dry-run' or low == 'dryrun':
            dry_run = True
            continue
        if low.startswith('workers=') or low.startswith('pool='):
            workers = token.split('=', 1)[1].strip()
            parallel_enabled = True
            continue
        if low.startswith('max-parallel=') or low.startswith('parallel='):
            max_parallel = max(1, int(token.split('=', 1)[1]))
            parallel_enabled = True
            continue
        loops = int(token)
    return loops, warmup_mode, parallel_enabled, max_parallel, workers, dry_run


def _start_code_run(max_loops: int, warmup_mode: str = 'off', parallel_enabled: bool = False, max_parallel: int = 0, workers: str = '', dry_run: bool = False) -> tuple[str, int | None]:
    loops = max(1, max_loops)
    cmd = ['python3', '-m', 'coder.orchestrator', 'code', '--no-live', '--max-loops', str(loops)]
    if warmup_mode == 'warmup':
        cmd.append('--warmup')
    elif warmup_mode == 'refresh':
        cmd.append('--warmup-refresh')
    if dry_run:
        cmd.append('--dry-run')
    if parallel_enabled:
        cmd.append('--parallel')
        if max_parallel > 0:
            cmd.extend(['--max-parallel', str(max_parallel)])
        if workers.strip():
            cmd.extend(['--workers', workers.strip()])
    return _run_bg(
        cmd,
        cwd=_repo_root(),
    )


def _start_benchmark(mode: str = 'quick') -> tuple[str, int | None]:
    cmd = ['python3', '-m', 'coder.orchestrator', 'benchmark']
    if mode == 'full':
        cmd.append('--full')
    else:
        cmd.append('--quick')
    return _run_bg(cmd, cwd=_repo_root())


def _prompt_parallel_run(live: Any, fd: int, old: list[Any]) -> tuple[bool, int, str, bool]:
    cfg = load_cfg()
    parallel = dict(cfg.get('parallel') or {})
    dynamic = bool(parallel.get('bossDynamicScaling'))
    default_enabled, default_max, default_workers = _parallel_defaults()

    if dynamic and default_enabled:
        # Dynamic scaling active - Boss decides workers, just confirm and ask dry-run
        max_limit = int(parallel.get('maxWorkersLimit') or default_max or 6)
        fallback_info = ''
        if parallel.get('allowFallbackAsWorker'):
            fallback_info = f', Fallback={parallel.get("fallbackWorkerPolicy", "explicit")}'
        _pause_live(live, fd, old)
        print(f'  Parallel: dynamisch, max {max_limit} Worker{fallback_info}')
        _resume_live(live, fd)
        try:
            raw_dry = _prompt_line(live, fd, old, 'Dry-Run [y/n]', 'n').strip().lower()
        except TUIExitSignal:
            raise
        dry_run = raw_dry in ('y', 'yes', 'j', 'ja', '1', 'true')
        # Use configured max (not 0) so parallel_runtime_settings applies maxWorkers from config.
        # Use configured workers (not '') so the worker pool is not empty.
        return True, max_limit, default_workers, dry_run

    # Static mode or parallel not yet configured - ask everything
    try:
        raw = _prompt_line(live, fd, old, 'Parallelmodus [y/n]', 'y' if default_enabled else 'n').strip().lower()
    except TUIExitSignal:
        raise
    enabled = raw in ('y', 'yes', 'j', 'ja', '1', 'true')
    if not enabled:
        return False, 0, '', False
    try:
        workers = _prompt_line(live, fd, old, 'Worker Pool', default_workers or 'codex').strip().lower()
        raw_max = _prompt_line(live, fd, old, 'Max Parallel', str(default_max or 1)).strip()
    except TUIExitSignal:
        raise
    try:
        max_parallel = max(1, int(raw_max))
    except (OSError, ValueError):
        max_parallel = max(1, default_max or 1)
    try:
        raw_dry = _prompt_line(live, fd, old, 'Dry-Run [y/n]', 'n').strip().lower()
    except TUIExitSignal:
        raise
    dry_run = raw_dry in ('y', 'yes', 'j', 'ja', '1', 'true')
    return True, max_parallel, workers, dry_run


def _start_resume_run(max_loops: int = 1) -> tuple[str, int | None]:
    loops = max(1, max_loops)
    return _run_bg(['python3', '-m', 'coder.orchestrator', 'resume', '--no-live', '--max-loops', str(loops)], cwd=_repo_root())


def _request_pause_run(reason: str = '') -> tuple[str, int]:
    cmd = ['python3', '-m', 'coder.orchestrator', 'pause']
    if reason.strip():
        cmd.extend(['--reason', reason.strip()])
    rc, out = _run_capture(cmd, cwd=_repo_root())
    line = out.splitlines()[-1] if out.strip() else 'pause requested'
    return line, rc


def _start_auto_recover(max_loops: int = 1) -> tuple[str, int | None]:
    loops = max(1, max_loops)
    return _run_bg(['python3', '-m', 'coder.orchestrator', 'recover', '--no-live', '--max-loops', str(loops)], cwd=_repo_root())


def _start_retry_actor(actor: str, loop: int = 0, max_loops: int = 1) -> tuple[str, int | None]:
    cmd = ['python3', '-m', 'coder.orchestrator', 'retry', actor, '--no-live', '--max-loops', str(max(1, max_loops))]
    if loop > 0:
        cmd.extend(['--loop', str(loop)])
    return _run_bg(cmd, cwd=_repo_root())


def _start_restart_loop(loop: int = 0, max_loops: int = 1) -> tuple[str, int | None]:
    cmd = ['python3', '-m', 'coder.orchestrator', 'restart-loop', '--no-live', '--max-loops', str(max(1, max_loops))]
    if loop > 0:
        cmd.extend(['--loop', str(loop)])
    return _run_bg(cmd, cwd=_repo_root())


def _activate_live_match(
    project_root: Path,
    tail: int,
    live_search_scope: str,
    live_search: str,
    live_search_hit: int,
) -> tuple[int, int, int, int]:
    hits = _find_live_matches(project_root, live_search_scope, live_search)
    if not hits:
        return 0, 0, 0, 0
    live_search_hit = max(0, min(live_search_hit, len(hits) - 1))
    actor, line_idx = hits[live_search_hit]
    focus_map = {'boss': 1, 'coder': 2, 'verifier': 3}
    next_focus = focus_map.get(actor, 0)
    next_scroll = _scroll_for_match(project_root, actor, line_idx, tail)
    return next_focus, next_scroll, live_search_hit, len(hits)


def build_layout(
    tail: int = 20,
    focus: int = 0,
    status_msg: str = "ready",
    last_action: str = '',
    last_rc: int | None = None,
    toast_msg: str = '',
    theme: str = 'dark',
    view_mode: str = 'human',
    page: str = 'summary',
    live_focus: int = 0,
    live_scroll: int = 0,
    live_search: str = '',
    live_search_hit: int = 0,
    live_search_scope: str = 'all',
) -> Any:
    cfg = load_cfg()
    st = _runtime_state(cfg)
    pr = Path(st.get('projectRoot') or cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    sty = _theme_styles(theme)
    width, height = _viewport()
    mode = _layout_mode(width, height)
    compact = mode == 'compact'
    medium = mode == 'medium'

    header_text = (
        f' CODER | {_page_label(page)} ' if compact else
        f' CODER TERMINAL UI | {_page_label(page)} '
    )
    header = Text(
        header_text,
        style='bold black on cyan' if theme == 'dark' else 'bold black on bright_white',
    )
    meta = _meta_table(cfg, pr, st, compact=mode != 'wide')
    project_panel = _project_status_panel(pr, cfg, st, compact=mode != 'wide')
    watchdog = _watchdog_snapshot(pr)
    live_search_total = len(_find_live_matches(pr, live_search_scope, live_search)) if page == 'live' and live_search else 0
    session_panel = _session_panel(
        page,
        view_mode,
        focus,
        live_focus,
        tail,
        live_scroll,
        live_search,
        live_search_hit,
        live_search_total,
        compact=mode != 'wide',
    )
    health = _health_line(cfg, last_action, last_rc)
    toast_line = Text(f'🔔 {toast_msg}', style='bold yellow') if toast_msg else None

    if compact:
        layout = Layout()
        layout.split_column(
            Layout(name='top', size=5),
            Layout(name='middle', ratio=1),
            Layout(name='bottom', size=3),
        )
        compact_top = Group(header, health) if not toast_line else Group(header, toast_line, health)
        layout['top'].update(Panel(compact_top, border_style=sty['top'], box=box.ROUNDED))

        if page == 'help':
            layout['middle'].update(_help_panel(compact=True))
        else:
            middle = Layout()
            summary_size = max(9, min(12, height // 3))
            middle.split_column(
                Layout(name='overview', size=summary_size),
                Layout(name='content', ratio=1),
            )
            middle['overview'].update(
                _compact_overview_panel(
                    pr,
                    cfg,
                    st,
                    page,
                    view_mode,
                    focus,
                    live_focus,
                    tail,
                    live_scroll,
                    live_search,
                    live_search_hit,
                    live_search_total,
                )
            )
            middle['content'].update(
                _compact_page_renderable(pr, page, view_mode, focus, live_focus, tail, live_scroll, live_search)
            )
            layout['middle'].update(middle)

        layout['bottom'].update(_footer(f'{status_msg} | page={page} | view={view_mode}', theme, mode=mode, page=page))
        return layout

    layout = Layout()
    layout.split_column(
        Layout(name='top', size=16 if medium else 17),
        Layout(name='middle', ratio=2),
        Layout(name='bottom', size=3 if medium else 4),
    )
    layout['middle'].split_row(Layout(name='left', size=max(40, min(50, width // 3))), Layout(name='right'))

    top_group = Group(header, health, meta, project_panel, session_panel)
    if toast_line:
        top_group = Group(header, toast_line, health, meta, project_panel, session_panel)
    layout['top'].update(Panel(top_group, border_style=sty['top'], box=box.ROUNDED))

    # Context-sensitive left sidebar based on current page
    if page == 'live':
        left_group = Group(
            _boss_box(pr, compact=medium),
            _agent_table(cfg, watchdog, st, compact=medium),
        )
    elif page == 'review':
        left_group = Group(
            _git_panel(pr, compact=medium),
            _benchmark_panel(compact=medium),
            _agent_table(cfg, watchdog, st, compact=medium),
        )
    elif page == 'help':
        # Help page: left sidebar is minimal, help content is in right panel
        left_group = Group(
            _agent_table(cfg, watchdog, st, compact=medium),
        )
    else:
        # summary page
        left_group = Group(
            _boss_box(pr, compact=medium),
            _actions_panel(compact=medium),
            _git_panel(pr, compact=medium),
            _benchmark_panel(compact=medium),
            _agent_table(cfg, watchdog, st, compact=medium),
        )
    layout['left'].update(Panel(left_group, title='Control Plane', border_style=sty['left'], box=box.ROUNDED))

    right = Layout()
    if page == 'live':
        boss_lines = _live_actor_lines(pr, 'boss', tail, live_scroll)
        coder_lines = _live_actor_lines(pr, 'coder', tail, live_scroll)
        verifier_lines = _live_actor_lines(pr, 'verifier', tail, live_scroll)
        if live_focus == 1:
            right.split_column(Layout(_log_panel('Boss Live (focus)', boss_lines, 'cyan', live_search)))
        elif live_focus == 2:
            right.split_column(Layout(_log_panel('Coder Live (focus)', coder_lines, 'yellow', live_search)))
        elif live_focus == 3:
            right.split_column(Layout(_log_panel('Verifier Live (focus)', verifier_lines, 'magenta', live_search)))
        else:
            right.split_column(
                Layout(_log_panel('Boss Live', boss_lines, 'cyan', live_search), ratio=1),
                Layout(_log_panel('Coder Live', coder_lines, 'yellow', live_search), ratio=1),
                Layout(_log_panel('Verifier Live', verifier_lines, 'magenta', live_search), ratio=1),
            )
    elif page == 'review':
        change_lines = _changed_file_lines(pr)
        diff_lines = _git_diff_lines(pr, limit=max(20, tail * 2))
        artifact_lines = _artifact_lines(pr)
        if focus == 1:
            right.split_column(Layout(_log_panel('Changed Files (focus)', change_lines, 'yellow')))
        elif focus == 2:
            right.split_column(Layout(_log_panel('Diff / History (focus)', diff_lines, 'magenta')))
        elif focus == 3:
            right.split_column(Layout(_log_panel('Artifacts (focus)', artifact_lines, 'blue')))
        else:
            right.split_column(
                Layout(_log_panel('Changed Files', change_lines, 'yellow'), ratio=1),
                Layout(_log_panel('Diff / History', diff_lines, 'magenta'), ratio=2),
                Layout(_log_panel('Artifacts', artifact_lines, 'blue'), ratio=1),
            )
    elif page == 'help':
        # Help page shows full help in right panel
        right.split_column(Layout(_help_panel(compact=medium), ratio=1))
    else:
        if view_mode == 'raw':
            coder_lines = _tail(pr / '.coder' / 'coder_live.log', tail)
            verifier_lines = _tail(pr / '.coder' / 'verifier_live.log', tail)
            proto_lines = _protocol_tail_lines(pr, tail)
            coder_title = 'Coder log (raw)'
            verifier_title = 'Verifier log (raw)'
            protocol_title = 'Protocol (raw)'
        else:
            coder_lines = _humanize_coder(pr)
            verifier_lines = _humanize_verifier(pr)
            proto_lines = _humanize_protocol(pr)
            coder_title = 'Coder Summary'
            verifier_title = 'Verifier Summary'
            protocol_title = 'Protocol Summary'

        if focus == 1:
            right.split_column(Layout(_log_panel(f'{coder_title} (focus)', coder_lines, 'yellow')))
        elif focus == 2:
            right.split_column(Layout(_log_panel(f'{verifier_title} (focus)', verifier_lines, 'magenta')))
        elif focus == 3:
            right.split_column(Layout(_log_panel(f'{protocol_title} (focus)', proto_lines, 'blue')))
        else:
            right.split_column(
                Layout(_log_panel(coder_title, coder_lines, 'yellow'), ratio=1),
                Layout(_log_panel(verifier_title, verifier_lines, 'magenta'), ratio=1),
                Layout(_log_panel(protocol_title, proto_lines, 'blue'), ratio=1),
            )
    layout['right'].update(right)

    layout['bottom'].update(_footer(f'{status_msg} | page={page} | view={view_mode}', theme, mode=mode))
    return layout


def _exec_palette(cmd: str, live: Any, fd: int, old: list[Any], project_root: Path) -> tuple[str, int | None, dict]:
    action, arg = _parse_palette_command(cmd)
    if action == 'cancel':
        return ('palette cancelled', None, {})
    if action == 'help':
        return ('commands: setup,init,code [loops|warmup|warmup-refresh|parallel|max-parallel=N|workers=a,b],concept,benchmark [quick|full],pause [reason],recover [loops],resume [loops],retry boss|coder|verifier [loop],restart-loop [loop],warmup [loops],warmup-refresh [loops],config,update,uninstall,doctor,status,attach,boss,stop,git setup|status|pull|commit|push|branch|history,page summary|live|review,focus boss|coder|verifier|protocol|all,tail N,refresh S,theme dark|light,view human|raw', None, {})
    if action == 'tail':
        try:
            return ('tail set', None, {'tail': max(5, int(arg))})
        except (OSError, ValueError):
            return ('invalid tail value', 1, {})
    if action == 'refresh':
        try:
            return ('refresh set', None, {'refresh': max(0.2, float(arg))})
        except (OSError, ValueError):
            return ('invalid refresh value', 1, {})
    if action == 'theme':
        if arg in ('dark', 'light'):
            return (f'theme {arg}', 0, {'theme': arg})
        return ('invalid theme', 1, {})
    if action == 'view':
        if arg in ('human', 'raw'):
            return (f'view {arg}', 0, {'view': arg})
        return ('invalid view mode', 1, {})
    if action == 'page':
        if arg in ('summary', 'live', 'review'):
            return (f'page {arg}', 0, {'page': arg})
        return ('invalid page', 1, {})
    if action == 'focus':
        return (f'focus:{arg}', None, {})
    if action == 'setup':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'setup', '--wizard'], cwd=_repo_root(), title='Setup Wizard'), {})
    if action == 'init':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'init', '--wizard'], cwd=_repo_root(), title='Init Wizard'), {})
    if action == 'config':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'config', '--wizard'], cwd=_repo_root(), title='Config Wizard'), {})
    if action == 'update':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'update', '--wizard'], cwd=_repo_root(), title='Update Wizard'), {})
    if action == 'uninstall':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'uninstall', '--wizard'], cwd=_repo_root(), title='Uninstall Wizard'), {})
    if action == 'doctor':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'doctor'], cwd=_repo_root(), title='Doctor'), {})
    if action == 'status':
        return (*_run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'status'], cwd=_repo_root(), title='Status'), {})
    if action == 'benchmark':
        mode = arg.lower() if arg else 'quick'
        if mode not in ('quick', 'full'):
            return ('benchmark expects: quick|full', 1, {})
        m, rc = _start_benchmark(mode=mode)
        return (m, rc, {})
    if action == 'pause':
        return (*_request_pause_run(arg), {})
    if action == 'attach':
        if shutil.which('tmux') is None:
            return (*_tmux_missing(), {})
        return (*_run_interactive(live, fd, old, ['tmux', 'attach', '-t', 'coder-boss'], pause_after=False, title='Boss Attach'), {})
    if action == 'boss':
        m, rc = _run_bg(['python3', '-m', 'coder.orchestrator', 'boss', '--no-attach'], cwd=_repo_root())
        return (m, rc, {})
    if action == 'concept':
        m, rc = _run_bg(['python3', '-m', 'coder.orchestrator', 'concept'], cwd=_repo_root())
        return (m, rc, {})
    if action == 'stop':
        rc, out = _run_capture(['python3', '-m', 'coder.orchestrator', 'stop'], cwd=_repo_root())
        line = out.splitlines()[-1] if out.strip() else 'stop requested'
        return (line, rc, {})
    if action == 'git':
        sub = arg.lower()
        if not sub:
            return (*_git_menu(live, fd, old, project_root), {})
        if sub == 'setup':
            return (*_run_git_action(live, fd, old, project_root, 'setup'), {})
        if sub == 'status':
            return (*_run_git_action(live, fd, old, project_root, 'status'), {})
        if sub == 'pull':
            return (*_run_git_action(live, fd, old, project_root, 'pull'), {})
        if sub == 'commit':
            return (*_run_git_action(live, fd, old, project_root, 'commit'), {})
        if sub == 'push':
            return (*_run_git_action(live, fd, old, project_root, 'push'), {})
        if sub == 'branch':
            return (*_run_git_action(live, fd, old, project_root, 'branch'), {})
        if sub == 'history':
            return (*_run_git_action(live, fd, old, project_root, 'history'), {})
        if sub == 'clone':
            return (*_run_git_action(live, fd, old, project_root, 'clone'), {})
        return ('unknown git action', 1, {})
    if action == 'code':
        try:
            loops, warmup_mode, parallel_enabled, max_parallel, workers, dry_run = _parse_code_run_args(arg)
        except (OSError, ValueError):
            return ('invalid code arguments', 1, {})
        m, rc = _start_code_run(loops, warmup_mode=warmup_mode, parallel_enabled=parallel_enabled, max_parallel=max_parallel, workers=workers, dry_run=dry_run)
        return (m, rc, {})
    if action == 'recover':
        try:
            loops = max(1, int(arg)) if arg else 1
        except (OSError, ValueError):
            return ('invalid recover loop count', 1, {})
        m, rc = _start_auto_recover(loops)
        return (m, rc, {})
    if action == 'resume':
        try:
            loops = max(1, int(arg)) if arg else 1
        except (OSError, ValueError):
            return ('invalid resume loop count', 1, {})
        m, rc = _start_resume_run(loops)
        return (m, rc, {})
    if action == 'retry':
        parts = arg.split()
        if not parts or parts[0] not in ('boss', 'coder', 'verifier'):
            return ('retry expects: boss|coder|verifier [loop]', 1, {})
        actor = parts[0]
        try:
            loop = int(parts[1]) if len(parts) > 1 else 0
        except (OSError, ValueError):
            return ('invalid retry loop', 1, {})
        m, rc = _start_retry_actor(actor, loop=loop, max_loops=1)
        return (m, rc, {})
    if action == 'restart-loop':
        try:
            loop = int(arg) if arg else 0
        except (OSError, ValueError):
            return ('invalid restart-loop value', 1, {})
        m, rc = _start_restart_loop(loop=loop, max_loops=1)
        return (m, rc, {})
    if action == 'warmup':
        try:
            loops = max(1, int(arg)) if arg else 1
        except (OSError, ValueError):
            return ('invalid warmup loop count', 1, {})
        m, rc = _start_code_run(loops, warmup_mode='warmup')
        return (m, rc, {})
    if action in ('warmup-refresh', 'warmup_refresh'):
        try:
            loops = max(1, int(arg)) if arg else 1
        except (OSError, ValueError):
            return ('invalid warmup-refresh loop count', 1, {})
        m, rc = _start_code_run(loops, warmup_mode='refresh')
        return (m, rc, {})
    return (f'unknown command: {action}', 1, {})


def run_tui(tail: int = 20, refresh: float = 1.0) -> None:
    ui_cfg = _load_ui_cfg()
    tail = int(ui_cfg.get('tail', tail))
    refresh = float(ui_cfg.get('refresh', refresh))
    focus = int(ui_cfg.get('focus', 0))
    live_focus = int(ui_cfg.get('liveFocus', 0))
    live_scroll = int(ui_cfg.get('liveScroll', 0))
    live_search = str(ui_cfg.get('liveSearch', ''))
    live_search_hit = int(ui_cfg.get('liveSearchHit', 0))
    live_search_scope = str(ui_cfg.get('liveSearchScope', 'all'))
    theme = ui_cfg.get('theme', 'dark')
    view_mode = ui_cfg.get('view', 'human')
    page = ui_cfg.get('page', 'summary')
    history = ui_cfg.get('history', [])

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    tty.setcbreak(fd)

    status_msg = 'ready'
    last_action = ''
    last_rc: int | None = None
    toast_msg = ''
    toast_ts = 0.0

    try:
        with Live(
            build_layout(
                tail,
                focus,
                status_msg,
                last_action,
                last_rc,
                '',
                theme,
                view_mode,
                page,
                live_focus,
                live_scroll,
                live_search,
                live_search_hit,
                live_search_scope,
            ),
            refresh_per_second=max(2, int(1 / max(refresh, 0.2))),
            screen=True,
        ) as live:
            while True:
                live.update(
                    build_layout(
                        tail,
                        focus,
                        status_msg,
                        last_action,
                        last_rc,
                        _toast(toast_msg, toast_ts),
                        theme,
                        view_mode,
                        page,
                        live_focus,
                        live_scroll,
                        live_search,
                        live_search_hit,
                        live_search_scope,
                    )
                )
                r, _, _ = select.select([sys.stdin], [], [], refresh)
                if not r:
                    continue
                ch = _read_key(fd)
                if not ch:
                    continue
                if ch == 'q':
                    break
                elif ch == '1':
                    if page == 'live':
                        live_focus = 1; status_msg = 'focus boss live'; last_action='focus boss live'; last_rc=0
                    elif page == 'review':
                        focus = 1; status_msg = 'focus files'; last_action='focus files'; last_rc=0
                    else:
                        focus = 1; status_msg = 'focus coder'; last_action='focus coder'; last_rc=0
                elif ch == '2':
                    if page == 'live':
                        live_focus = 2; status_msg = 'focus coder live'; last_action='focus coder live'; last_rc=0
                    elif page == 'review':
                        focus = 2; status_msg = 'focus diff'; last_action='focus diff'; last_rc=0
                    else:
                        focus = 2; status_msg = 'focus verifier'; last_action='focus verifier'; last_rc=0
                elif ch == '3':
                    if page == 'live':
                        live_focus = 3; status_msg = 'focus verifier live'; last_action='focus verifier live'; last_rc=0
                    elif page == 'review':
                        focus = 3; status_msg = 'focus artifacts'; last_action='focus artifacts'; last_rc=0
                    else:
                        focus = 3; status_msg = 'focus protocol'; last_action='focus protocol'; last_rc=0
                elif ch == '0':
                    if page == 'live':
                        live_focus = 0; status_msg = 'focus all live'; last_action='focus all live'; last_rc=0
                    else:
                        focus = 0; status_msg = 'focus all'; last_action='focus all'; last_rc=0
                elif ch == 'r':
                    status_msg = 'refreshed'; last_action='refresh'; last_rc=0
                elif ch == 'h':
                    page = 'help'
                    status_msg = 'page help'
                    last_action='page help'; last_rc=0
                    toast_msg = 'Page switched to help'
                    toast_ts = time.time()
                elif ch in ('p', '\t'):
                    page = 'live' if page == 'summary' else ('review' if page == 'live' else ('summary' if page == 'help' else 'summary'))
                    status_msg = f'page {page}'
                    last_action='toggle page'; last_rc=0
                    toast_msg = f'Page switched to {page}'
                    toast_ts = time.time()
                elif ch == '/' and page == 'live':
                    raw = _prompt_line(live, fd, old, 'Live-Suche', live_search)
                    live_search = raw.strip()
                    live_search_hit = 0
                    live_search_scope = _live_focus_actor(live_focus) or 'all'
                    if live_search:
                        live_focus, live_scroll, live_search_hit, total = _activate_live_match(
                            _current_project_root(), tail, live_search_scope, live_search, live_search_hit
                        )
                        if total:
                            status_msg = f'suche {live_search} ({live_search_hit + 1}/{total})'
                            last_action='live search'; last_rc=0
                            toast_msg = f'Gefunden: {total} Treffer fuer {live_search}'
                            toast_ts = time.time()
                        else:
                            status_msg = f'keine Treffer fuer {live_search}'
                            last_action='live search'; last_rc=1
                    else:
                        status_msg = 'live suche geloescht'
                        last_action='clear live search'; last_rc=0
                        toast_msg = 'Live-Suche geleert'
                        toast_ts = time.time()
                elif ch == 'm' and page == 'live':
                    if not live_search:
                        status_msg = 'keine Live-Suche aktiv'
                        last_action='next live match'; last_rc=1
                    else:
                        hits = _find_live_matches(_current_project_root(), live_search_scope, live_search)
                        total = len(hits)
                        if total:
                            live_search_hit = (live_search_hit + 1) % total
                            live_focus, live_scroll, live_search_hit, total = _activate_live_match(
                                _current_project_root(), tail, live_search_scope, live_search, live_search_hit
                            )
                            status_msg = f'treffer {live_search_hit + 1}/{total}'
                            last_action='next live match'; last_rc=0
                        else:
                            status_msg = 'keine Treffer mehr'
                            last_action='next live match'; last_rc=1
                elif ch == 'M' and page == 'live':
                    if not live_search:
                        status_msg = 'keine Live-Suche aktiv'
                        last_action='prev live match'; last_rc=1
                    else:
                        hits = _find_live_matches(_current_project_root(), live_search_scope, live_search)
                        if hits:
                            live_search_hit = (live_search_hit - 1) % len(hits)
                            live_focus, live_scroll, live_search_hit, total = _activate_live_match(
                                _current_project_root(), tail, live_search_scope, live_search, live_search_hit
                            )
                            status_msg = f'treffer {live_search_hit + 1}/{total}'
                            last_action='prev live match'; last_rc=0
                        else:
                            status_msg = 'keine Treffer mehr'
                            last_action='prev live match'; last_rc=1
                elif ch == 'k' and page == 'live':
                    live_scroll += max(1, tail // 4)
                    status_msg = f'live scroll {live_scroll}'
                    last_action='live scroll older'; last_rc=0
                elif ch == 'j' and page == 'live':
                    live_scroll = max(0, live_scroll - max(1, tail // 4))
                    status_msg = f'live scroll {live_scroll}'
                    last_action='live scroll newer'; last_rc=0
                elif ch == '[' and page == 'live':
                    live_scroll += max(1, tail)
                    status_msg = f'live page older ({live_scroll})'
                    last_action='live page older'; last_rc=0
                elif ch == ']' and page == 'live':
                    live_scroll = max(0, live_scroll - max(1, tail))
                    status_msg = f'live page newer ({live_scroll})'
                    last_action='live page newer'; last_rc=0
                elif ch == 'f' and page == 'live':
                    live_scroll = 0
                    status_msg = 'live follow'
                    last_action='live follow'; last_rc=0
                    toast_msg = 'Live monitor follows latest output'
                    toast_ts = time.time()
                elif ch == 't':
                    theme = 'light' if theme == 'dark' else 'dark'
                    status_msg = f'theme {theme}'; last_action='toggle theme'; last_rc=0
                    toast_msg = f'Theme switched to {theme}'; toast_ts = time.time()
                elif ch == 'v':
                    view_mode = 'raw' if view_mode == 'human' else 'human'
                    status_msg = f'view {view_mode}'
                    last_action='toggle view'; last_rc=0
                    toast_msg = f'View switched to {view_mode}'
                    toast_ts = time.time()
                elif ch == 'g':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'setup', '--wizard'], cwd=_repo_root(), title='Setup Wizard')
                    last_action='setup wizard'; last_rc=rc
                elif ch == 'i':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'init', '--wizard'], cwd=_repo_root(), title='Init Wizard')
                    last_action='init wizard'; last_rc=rc
                elif ch == 'c':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'config', '--wizard'], cwd=_repo_root(), title='Config Wizard')
                    last_action='config wizard'; last_rc=rc
                elif ch == 'u':
                    # Full update: code-coder repo + claude + all supported agent CLIs (idempotent)
                    installer = _repo_root() / 'install-coder.sh'
                    if not installer.exists():
                        status_msg = f'Installer nicht gefunden: {installer}'; last_action='update'; last_rc=1
                    else:
                        update_cmd = [
                            'bash', str(installer),
                            '--non-interactive',
                            '--with-codex', '--with-kimi', '--with-gemini',
                        ]
                        status_msg, rc = _run_interactive(live, fd, old, update_cmd, cwd=_repo_root(), title='Update (Code-Coder + Agents)')
                        last_action='update'; last_rc=rc
                elif ch == 'n':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'uninstall', '--wizard'], cwd=_repo_root(), title='Uninstall Wizard')
                    last_action='uninstall wizard'; last_rc=rc
                elif ch == 'w':
                    raw = _prompt_line(live, fd, old, 'Max loops fuer coder code', '1')
                    try:
                        loops = max(1, int(raw))
                    except (OSError, ValueError):
                        status_msg = 'ungueltige loop-Anzahl'
                        last_action='code run'; last_rc=1
                        continue
                    parallel_enabled, max_parallel, workers, dry_run = _prompt_parallel_run(live, fd, old)
                    status_msg, rc = _start_code_run(loops, parallel_enabled=parallel_enabled, max_parallel=max_parallel, workers=workers, dry_run=dry_run)
                    last_action='code run'; last_rc=0 if rc is None else rc
                    toast_msg = f'Code run requested (loops={loops}, parallel={parallel_enabled}, dry_run={dry_run})'; toast_ts = time.time()
                elif ch == 'B':
                    status_msg, rc = _start_benchmark('quick')
                    last_action='benchmark quick'; last_rc=0 if rc is None else rc
                    toast_msg = 'Benchmark quick requested'; toast_ts = time.time()
                elif ch == 'O':
                    # Parallel Code Run
                    raw = _prompt_line(live, fd, old, 'Max loops', '1')
                    try:
                        loops = max(1, int(raw))
                    except (OSError, ValueError):
                        status_msg = 'ungueltige loop-Anzahl'
                        last_action='parallel run'; last_rc=1
                        continue
                    parallel_enabled, max_parallel, workers, dry_run = _prompt_parallel_run(live, fd, old)
                    if not parallel_enabled:
                        status_msg = 'Parallel abgebrochen'
                        last_action='parallel run'; last_rc=0
                    else:
                        status_msg, rc = _start_code_run(loops, parallel_enabled=True, max_parallel=max_parallel, workers=workers, dry_run=dry_run)
                        last_action='parallel run'; last_rc=0 if rc is None else rc
                        _p = dict(load_cfg().get('parallel') or {})
                        _mode = 'dynamisch' if _p.get('bossDynamicScaling') else f'{max_parallel}W'
                        toast_msg = f'Parallel run (loops={loops}, {_mode})'; toast_ts = time.time()
                elif ch == 'F':
                    status_msg, rc = _start_benchmark('full')
                    last_action='benchmark full'; last_rc=0 if rc is None else rc
                    toast_msg = 'Benchmark full requested'; toast_ts = time.time()
                elif ch == 'W':
                    raw = _prompt_line(live, fd, old, 'Max loops fuer Warm-up Run', '1')
                    try:
                        loops = max(1, int(raw))
                    except (OSError, ValueError):
                        status_msg = 'ungueltige loop-Anzahl'
                        last_action='warmup run'; last_rc=1
                        continue
                    parallel_enabled, max_parallel, workers, dry_run = _prompt_parallel_run(live, fd, old)
                    status_msg, rc = _start_code_run(loops, warmup_mode='warmup', parallel_enabled=parallel_enabled, max_parallel=max_parallel, workers=workers, dry_run=dry_run)
                    last_action='warmup run'; last_rc=0 if rc is None else rc
                    toast_msg = f'Warm-up run requested (loops={loops}, parallel={parallel_enabled}, dry_run={dry_run})'; toast_ts = time.time()
                elif ch == 'R':
                    raw = _prompt_line(live, fd, old, 'Max loops fuer Warm-up Refresh Run', '1')
                    try:
                        loops = max(1, int(raw))
                    except (OSError, ValueError):
                        status_msg = 'ungueltige loop-Anzahl'
                        last_action='warmup refresh run'; last_rc=1
                        continue
                    parallel_enabled, max_parallel, workers, dry_run = _prompt_parallel_run(live, fd, old)
                    status_msg, rc = _start_code_run(loops, warmup_mode='refresh', parallel_enabled=parallel_enabled, max_parallel=max_parallel, workers=workers, dry_run=dry_run)
                    last_action='warmup refresh run'; last_rc=0 if rc is None else rc
                    toast_msg = f'Warm-up refresh run requested (loops={loops}, parallel={parallel_enabled}, dry_run={dry_run})'; toast_ts = time.time()
                elif ch == 'P':
                    reason = _prompt_line(live, fd, old, 'Pause-Grund (optional)', '')
                    status_msg, rc = _request_pause_run(reason)
                    last_action='pause'; last_rc=rc
                    toast_msg = 'Pause requested'; toast_ts = time.time()
                elif ch == 'E':
                    raw = _prompt_line(live, fd, old, 'Max loops fuer Auto-Recovery', '1')
                    try:
                        loops = max(1, int(raw))
                    except (OSError, ValueError):
                        status_msg = 'ungueltige loop-Anzahl'
                        last_action='auto recover'; last_rc=1
                        continue
                    status_msg, rc = _start_auto_recover(loops)
                    last_action='auto recover'; last_rc=0 if rc is None else rc
                    toast_msg = f'Auto-Recovery requested (loops={loops})'; toast_ts = time.time()
                elif ch == 'e':
                    raw = _prompt_line(live, fd, old, 'Max loops fuer Resume-Run', '1')
                    try:
                        loops = max(1, int(raw))
                    except (OSError, ValueError):
                        status_msg = 'ungueltige loop-Anzahl'
                        last_action='resume'; last_rc=1
                        continue
                    status_msg, rc = _start_resume_run(loops)
                    last_action='resume'; last_rc=0 if rc is None else rc
                    toast_msg = f'Resume requested (loops={loops})'; toast_ts = time.time()
                elif ch == 'y':
                    raw = _prompt_line(live, fd, old, 'Retry actor [boss|coder|verifier] [loop]', 'verifier')
                    parts = raw.split()
                    if not parts or parts[0] not in ('boss', 'coder', 'verifier'):
                        status_msg = 'ungueltiger retry actor'
                        last_action='retry actor'; last_rc=1
                        continue
                    actor = parts[0]
                    try:
                        loop = int(parts[1]) if len(parts) > 1 else 0
                    except (OSError, ValueError):
                        status_msg = 'ungueltiger retry loop'
                        last_action='retry actor'; last_rc=1
                        continue
                    status_msg, rc = _start_retry_actor(actor, loop=loop, max_loops=1)
                    last_action=f'retry {actor}'; last_rc=0 if rc is None else rc
                    toast_msg = f'Retry requested ({actor}{f" loop={loop}" if loop else ""})'; toast_ts = time.time()
                elif ch == 'l':
                    default_loop = '0'
                    try:
                        default_loop = str(_pipeline_snapshot(_current_project_root(), load_cfg(), _runtime_state(load_cfg())).get('loop') or 0)
                    except (OSError, ValueError):
                        default_loop = '0'
                    raw = _prompt_line(live, fd, old, 'Loop neu starten (0 = letzter relevanter)', default_loop)
                    try:
                        loop = int(raw) if raw else 0
                    except (OSError, ValueError):
                        status_msg = 'ungueltiger Loop'
                        last_action='restart loop'; last_rc=1
                        continue
                    status_msg, rc = _start_restart_loop(loop=loop, max_loops=1)
                    last_action='restart loop'; last_rc=0 if rc is None else rc
                    toast_msg = f'Loop restart requested ({loop or "latest"})'; toast_ts = time.time()
                elif ch == 'a':
                    if shutil.which('tmux') is None:
                        status_msg, rc = _tmux_missing()
                    else:
                        status_msg, rc = _run_interactive(live, fd, old, ['tmux', 'attach', '-t', 'coder-boss'], pause_after=False, title='Boss Attach')
                    last_action='attach'; last_rc=rc
                elif ch == 'b':
                    boss_cmd = ['python3', '-m', 'coder.orchestrator', 'boss', '--no-attach']
                    status_msg, rc = _run_bg(boss_cmd, cwd=_repo_root())
                    last_action='boss start'; last_rc=0 if rc is None else rc
                    toast_msg = 'Boss session start requested'; toast_ts = time.time()
                elif ch == 'o':
                    # Start boss-chat session first, then open the chat TUI
                    boss_pr = _configured_project_root(load_cfg(), state=get_state())
                    _run_bg(['python3', '-m', 'coder.orchestrator', 'boss-chat', '--project-root', str(boss_pr)], cwd=_repo_root())
                    time.sleep(0.5)  # Give background agent time to start
                    # Stop Live display and restore terminal for boss-chat TUI
                    live.stop()
                    termios.tcsetattr(fd, termios.TCSADRAIN, old)
                    try:
                        status_msg, rc = _run_boss_chat_tui(), 0
                    finally:
                        tty.setcbreak(fd)  # Put back in cbreak mode
                        try:
                            live.start()
                        except (IOError, OSError):
                            pass  # Already running - idempotent
                    last_action='boss chat'; last_rc=0
                    toast_msg = 'Boss chat closed'; toast_ts = time.time()
                elif ch == 'K':
                    status_msg, rc = _run_bg(['python3', '-m', 'coder.orchestrator', 'concept'], cwd=_repo_root())
                    last_action='concept chat'; last_rc=0 if rc is None else rc
                    toast_msg = 'Concept chat started'; toast_ts = time.time()
                elif ch == 'x':
                    rc, out = _run_capture(['python3', '-m', 'coder.orchestrator', 'stop'], cwd=_repo_root())
                    status_msg = out.splitlines()[-1] if out.strip() else 'stop requested'
                    last_action='stop runtime'; last_rc=rc
                    toast_msg = 'Runtime stop requested'; toast_ts = time.time()
                elif ch == 'd':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'doctor'], cwd=_repo_root(), title='Doctor')
                    last_action='doctor'; last_rc=rc
                elif ch == 's':
                    rc, out = _run_capture(['python3', '-m', 'coder.orchestrator', 'status'], cwd=_repo_root())
                    status_msg = f'status rc={rc}'
                    last_action='status'; last_rc=rc
                    toast_msg = out.strip() if out.strip() else f'Status finished with rc={rc}'
                    toast_ts = time.time()
                elif ch == 'G':
                    status_msg, rc = _git_menu(live, fd, old, _current_project_root())
                    last_action='git menu'; last_rc=rc
                elif ch == 'z':
                    raw = _prompt_line(live, fd, old, 'Agent [boss|coder|verifier]', 'all')
                    if raw.strip():
                        status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'agent-status', raw.strip()], cwd=_repo_root(), title=f'Agent Status: {raw}')
                    last_action='agent-status'; last_rc=rc
                elif ch == 'Z':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'dashboard'], cwd=_repo_root(), title='Dashboard')
                    last_action='dashboard'; last_rc=rc
                elif ch == 'C':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'admin'], cwd=_repo_root(), title='Control Center Admin')
                    last_action='control center'; last_rc=rc
                elif ch == 'V':
                    rc, out = _run_capture(['python3', '-m', 'coder.orchestrator', 'version'], cwd=_repo_root())
                    status_msg = out.strip() if out.strip() else 'version check'
                    last_action='version'; last_rc=rc
                elif ch == 'D':
                    msg = _workspace_cleanup(live, fd, old)
                    status_msg = msg; last_action='cleanup'
                    toast_msg = msg; toast_ts = time.time()
                elif ch == 'Y':
                    msg = _workspace_backup(live, fd, old)
                    status_msg = msg; last_action='backup'
                    toast_msg = msg; toast_ts = time.time()
                elif ch == 'T':
                    msg = _workspace_restore(live, fd, old)
                    status_msg = msg; last_action='restore'
                    toast_msg = msg; toast_ts = time.time()
                elif ch == ':':
                    cmd = _prompt_line(live, fd, old, 'Palette', '')
                    if cmd:
                        history.append(cmd)
                    out, rc, updates = _exec_palette(cmd, live, fd, old, _current_project_root())
                    if out.startswith('focus:'):
                        m = out.split(':', 1)[1].strip()
                        if m == 'boss':
                            page = 'live'; live_focus = 1
                        elif m == 'coder':
                            if page == 'live':
                                live_focus = 2
                            else:
                                focus = 1
                        elif m == 'verifier':
                            if page == 'live':
                                live_focus = 3
                            else:
                                focus = 2
                        elif m == 'protocol':
                            page = 'summary'; focus = 3
                        elif m == 'all':
                            if page == 'live':
                                live_focus = 0
                            else:
                                focus = 0
                        status_msg = f'focus {m}'; last_action=f'focus {m}'; last_rc=0
                    else:
                        status_msg = out; last_action=f'palette: {cmd}'; last_rc=0 if rc is None else rc
                    if 'tail' in updates: tail = updates['tail']
                    if 'refresh' in updates: refresh = updates['refresh']
                    if 'page' in updates:
                        page = updates['page']
                        toast_msg = f'Page switched to {page}'
                        toast_ts = time.time()
                    if 'theme' in updates:
                        theme = updates['theme']
                        toast_msg = f'Theme switched to {theme}'
                        toast_ts = time.time()
                    if 'view' in updates:
                        view_mode = updates['view']
                        toast_msg = f'View switched to {view_mode}'
                        toast_ts = time.time()

        _save_ui_cfg(
            {
                'tail': tail,
                'refresh': refresh,
                'focus': focus,
                'liveFocus': live_focus,
                'liveScroll': live_scroll,
                'liveSearch': live_search,
                'liveSearchHit': live_search_hit,
                'liveSearchScope': live_search_scope,
                'theme': theme,
                'view': view_mode,
                'page': page,
                'history': history,
            }
        )
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _workspace_cleanup(live: Any, fd: int, old: list[Any]) -> str:
    """Delete Coder working files within the workspace. Returns result message."""
    _pause_live(live, fd, old)
    try:
        print('\n' + '=' * 60)
        print('WORKSPACE CLEANUP')
        print('=' * 60)

        try:
            if not _yes_live(live, fd, old, 'Coder-Arbeitsdateien loeschen (Coder/, Verifier/, .coder/)?'):
                return 'Cleanup abgebrochen'

            delete_projekt = _yes_live(live, fd, old, 'Auch Projekt-Plan.md und Projekt.md loeschen?')
        except TUIExitSignal:
            return 'Cleanup abgebrochen (ESC/Ctrl+C)'

        if not _yes_live(live, fd, old, 'Wirklich fortfahren?', default=False):
            return 'Cleanup abgebrochen'

        import shutil

        project_root = _current_project_root()
        deleted = []
        errors = []

        # Project-specific dirs live inside project_root
        for dir_name in ['Coder', 'Verifier', '.coder']:
            dir_path = project_root / dir_name
            if dir_path.exists():
                try:
                    shutil.rmtree(dir_path)
                    deleted.append(str(dir_path))
                except (IOError, OSError) as e:
                    errors.append(f'{dir_path}: {e}')

        # Global config dir in home
        global_coder = Path.home() / '.coder'
        if global_coder.exists() and global_coder != project_root / '.coder':
            try:
                shutil.rmtree(global_coder)
                deleted.append(str(global_coder))
            except (IOError, OSError) as e:
                errors.append(f'{global_coder}: {e}')

        if delete_projekt:
            for file_name in ['Projekt-Plan.md', 'Projekt.md']:
                file_path = project_root / file_name
                if file_path.exists():
                    try:
                        file_path.unlink()
                        deleted.append(str(file_path))
                    except (IOError, OSError) as e:
                        errors.append(f'{file_path}: {e}')

        msg = f'Cleanup: {len(deleted)} geloescht'
        if errors:
            msg += f', {len(errors)} Fehler'
        return msg

    finally:
        _resume_live(live, fd)


def _workspace_backup(live: Any, fd: int, old: list[Any]) -> str:
    """Create a tar.gz backup of the entire workspace. Returns result message."""
    _pause_live(live, fd, old)
    try:
        print('\n' + '=' * 60)
        print('WORKSPACE BACKUP')
        print('=' * 60)

        try:
            backup_path = _prompt_line(live, fd, old, 'Backup-Pfad', '/root')
        except TUIExitSignal:
            return 'Backup abgebrochen (ESC/Ctrl+C)'

        bp = Path(backup_path)
        if not bp.exists() or not bp.is_dir():
            return f'Backup fehlgeschlagen: {backup_path} ist kein gueltiges Verzeichnis'

        print(f'\nBackup wird erstellt unter: {backup_path}/workspace_*.tar.gz')
        if not _yes_live(live, fd, old, 'Backup erstellen?'):
            return 'Backup abgebrochen'

        import subprocess
        from datetime import datetime

        workspace = _current_project_root()
        # BUG-022 Fix: Use microseconds to avoid timestamp collision
        timestamp = datetime.now().strftime('%Y-%m-%d_%H%M%S_%f')
        backup_name = f'workspace_{timestamp}.tar.gz'
        full_path = bp / backup_name

        print('Backup laeuft...')
        # BUG-011 Fix: Add timeout to prevent UI freeze
        result = subprocess.run(
            ['tar', 'czf', str(full_path), '-C', str(workspace.parent), workspace.name],
            capture_output=True,
            text=True,
            timeout=300  # 5 minute timeout
        )

        if result.returncode == 0:
            size_mb = full_path.stat().st_size / 1024 / 1024
            return f'Backup OK: {full_path} ({size_mb:.1f} MB)'
        else:
            return f'Backup fehlgeschlagen: {result.stderr.strip()[:120]}'

    finally:
        _resume_live(live, fd)


def _workspace_restore(live: Any, fd: int, old: list[Any]) -> str:
    """Restore a workspace from a tar.gz backup. Returns result message."""
    _pause_live(live, fd, old)
    try:
        print('\n' + '=' * 60)
        print('WORKSPACE RESTORE')
        print('=' * 60)

        try:
            backup_path = _prompt_line(live, fd, old, 'Backup-Pfad', '/root')
            backup_name = _prompt_line(live, fd, old, 'Backup-Name (z.B. workspace_2024-01-01_120000.tar.gz)', '')
        except TUIExitSignal:
            return 'Restore abgebrochen (ESC/Ctrl+C)'

        if not backup_name:
            return 'Restore abgebrochen: kein Backup-Name angegeben'

        bp = Path(backup_path)
        backup_file = bp / backup_name

        if not backup_file.exists():
            return f'Restore fehlgeschlagen: Backup nicht gefunden: {backup_file}'

        print(f'\nBackup: {backup_file}')
        if not _yes_live(live, fd, old, 'Wiederherstellen?'):
            return 'Restore abgebrochen'

        import subprocess

        restore_dir = _current_project_root().parent

        # Determine what top-level directory the tar contains
        probe = subprocess.run(
            ['tar', 'tzf', str(backup_file)],
            capture_output=True, text=True,
            timeout=60  # 1 minute timeout for probe
        )
        workspace_name = ''
        if probe.returncode == 0:
            lines = probe.stdout.strip().splitlines()
            first_entry = lines[0] if lines else ''
            workspace_name = first_entry.split('/')[0] if first_entry else ''

        if not workspace_name:
            return 'Restore fehlgeschlagen: Backup-Inhalt konnte nicht ermittelt werden'

        restored_path = restore_dir / workspace_name
        print(f'Restore nach: {restored_path}')

        print('Restore laeuft...')
        result = subprocess.run(
            ['tar', 'xzf', str(backup_file), '-C', str(restore_dir)],
            capture_output=True,
            text=True,
            timeout=300  # 5 minute timeout
        )

        if result.returncode != 0:
            return f'Restore fehlgeschlagen: {result.stderr.strip()[:120]}'

        if _yes_live(live, fd, old, f'Workspace aktivieren? ({restored_path})'):
            cfg = load_cfg()
            cfg['lastProjectRoot'] = str(restored_path)
            save_cfg(cfg)
            return f'Restore OK + aktiviert: {restored_path}'
        return f'Restore OK: {restored_path} (nicht aktiviert)'

    finally:
        _resume_live(live, fd)



def _run_boss_chat_tui() -> str:
    """Run the boss chat TUI with scrollable content, rich formatting, and editable prompt input."""
    from .orchestrator import write_boss_chat_in, _stop_boss_chat_agent
    from rich.console import Console
    from rich.text import Text
    from rich.panel import Panel
    from rich.table import Table
    from rich.syntax import Syntax
    import shutil
    import time as time_module
    import re

    cfg = load_cfg()
    if not cfg:
        return 'No config - run coder setup first'
    state = get_state()
    project_root = _configured_project_root(cfg, state=state)

    if not project_root.exists():
        return f'Workspace nicht gefunden: {project_root}\nBitte zuerst coder init ausfuehren.'

    coder_dir = project_root / '.coder'
    coder_dir.mkdir(exist_ok=True)

    history_file = coder_dir / BOSS_CHAT_HISTORY_FILE
    chat_out_file = coder_dir / BOSS_CHAT_OUT_FILE
    state_file = coder_dir / 'boss_chat_state.json'

    console = Console()
    term_width = shutil.get_terminal_size().columns
    content_width = min(term_width - 4, 100)

    # Scroll state
    scroll_offset = 0
    visible_lines_count = 0

    def load_history() -> list[tuple[str, str]]:
        if not history_file.exists():
            return []
        entries: list[tuple[str, str]] = []
        try:
            for line in history_file.read_text(encoding='utf-8', errors='ignore').splitlines():
                parsed = _parse_boss_chat_history_line(line)
                if parsed is not None:
                    entries.append(parsed)
        except (OSError, ValueError):
            return []
        return entries

    def load_chat_phase() -> str:
        if state_file.exists():
            try:
                import json
                state = json.loads(state_file.read_text(encoding='utf-8'))
                return state.get('phase', 'initial')
            except (OSError, ValueError):
                pass
        return 'initial'

    phase_names = {
        'initial': 'Projekt-Start',
        'requirements': 'Anforderungen sammeln',
        'structure': 'Struktur planen',
        'planning': 'Arbeitspakete definieren',
        'ready': 'Bereit zum Start',
        'executing': 'Umsetzung läuft'
    }

    def parse_markdown_table(text: str) -> tuple[Table | None, str]:
        """Parse markdown table and return (Table, remaining_text) or (None, original_text)."""
        table_pattern = r'\|([^\n]+)\|\n\|[-:\s|]+\|\n((?:\|[^\n]+\|\n?)*)'
        match = re.search(table_pattern, text)
        if not match:
            return None, text
        
        header_line = match.group(1).strip()
        rows_text = match.group(2).strip()
        
        headers = [h.strip() for h in header_line.split('|') if h.strip()]
        if not headers:
            return None, text
        
        table = Table(*headers, box=None, padding=(0, 1))
        
        for row_line in rows_text.split('\n'):
            row_line = row_line.strip()
            if row_line.startswith('|') and row_line.endswith('|'):
                cells = [c.strip() for c in row_line[1:-1].split('|')]
                if len(cells) == len(headers):
                    table.add_row(*cells)
        
        remaining = text[:match.start()] + text[match.end():]
        return table, remaining.strip()

    def parse_code_blocks(text: str) -> list[tuple[str, str | Syntax]]:
        """Parse text and code blocks, returning list of (type, content)."""
        parts = []
        code_pattern = r'```(\w+)?\n(.*?)```'
        last_end = 0
        
        for match in re.finditer(code_pattern, text, re.DOTALL):
            # Add text before code block
            if match.start() > last_end:
                text_part = text[last_end:match.start()].strip()
                if text_part:
                    parts.append(('text', text_part))
            
            # Add code block
            lang = match.group(1) or 'text'
            code = match.group(2)
            syntax = Syntax(code, lang, theme='monokai', line_numbers=False, word_wrap=True)
            parts.append(('code', syntax))
            last_end = match.end()
        
        # Add remaining text
        if last_end < len(text):
            text_part = text[last_end:].strip()
            if text_part:
                parts.append(('text', text_part))
        
        if not parts:
            parts.append(('text', text))
        
        return parts

    def wrap_text_to_width(text: str, width: int, prefix: str = '') -> list[str]:
        """Wrap text to fit within width, returning list of lines."""
        if not text:
            return [prefix] if prefix else []
        
        lines = []
        prefix_len = len(prefix)
        available_width = width - prefix_len
        words = text.split()
        current = prefix
        
        for word in words:
            if len(current) + len(word) + 1 > width:
                if current != prefix:
                    lines.append(current)
                    current = ' ' * prefix_len + word
                else:
                    lines.append(prefix + word[:available_width])
                    current = prefix
            else:
                current += ' ' + word if current != prefix else word
        
        if current.strip() and current != prefix:
            lines.append(current)
        elif not lines and prefix:
            lines.append(prefix)
        
        return lines or [prefix] if prefix else []

    def build_message_lines(role: str, message: str, width: int) -> list[tuple[str, str | Syntax | Table]]:
        """Build rendered lines for a message with proper formatting."""
        lines: list[tuple[str, str | Syntax | Table]] = []
        
        # Add separator line between messages
        lines.append(('separator', '─' * min(width, content_width - 4)))
        
        if role == 'User':
            # User messages: blue background, "You:" prefix
            prefix = 'You: '
            style = 'bold white on blue'
            
            # Header line with background
            lines.append(('header', Text(prefix, style=style)))
            
            # Wrap message content
            content_lines = wrap_text_to_width(message, width - 4, '  ')
            for line in content_lines:
                lines.append(('user', Text(line, style='white on blue')))
                
        elif role == 'Boss':
            # Boss messages: green background, "Boss:" prefix
            prefix = 'Boss: '
            
            # Header line
            lines.append(('header', Text(prefix, style='bold white on green')))
            
            # Check for markdown table
            table, remaining_text = parse_markdown_table(message)
            
            if table:
                lines.append(('table', table))
                message = remaining_text
            
            # Parse and render content (code blocks and text)
            parts = parse_code_blocks(message)
            
            for part_type, part_content in parts:
                if part_type == 'code':
                    lines.append(('code', part_content))
                else:
                    content_lines = wrap_text_to_width(str(part_content), width - 4, '  ')
                    for line in content_lines:
                        lines.append(('boss', Text(line, style='white on green')))
        else:
            # System messages
            lines.append(('system', Text(message, style='dim')))
        
        return lines

    def build_panel(phase: str, entries: list[tuple[str, str]], waiting: bool = False, status: str = '') -> tuple[Panel, int]:
        """Build the chat panel with scrollable content. Returns (Panel, total_content_lines)."""
        nonlocal visible_lines_count
        
        header_lines = []
        footer_lines = []
        content_lines: list[tuple[str, str | Text | Syntax | Table]] = []
        
        # Header
        header = f'BOSS CHAT  |  Phase: {phase_names.get(phase, phase)}  |  Workspace: {project_root.name}'
        header_lines.append(('header', Text(header, style='bold white on blue')))
        header_lines.append(('separator', Text('─' * (content_width - 4), style='dim blue')))
        
        # Build message lines
        message_lines: list[tuple[str, str | Text | Syntax | Table]] = []
        for role, message in entries:
            msg_lines = build_message_lines(role, message, content_width - 4)
            message_lines.extend(msg_lines)
        
        # Calculate visible area
        term_height = shutil.get_terminal_size().lines
        header_height = len(header_lines) + 2  # +2 for panel borders
        footer_height = 4  # Status/hint area + separator
        max_visible = max(10, term_height - header_height - footer_height - 3)
        visible_lines_count = max_visible
        
        total_message_lines = len(message_lines)
        
        # Apply scroll offset
        start_idx = max(0, min(scroll_offset, total_message_lines - max_visible))
        end_idx = min(start_idx + max_visible, total_message_lines)
        
        if total_message_lines <= max_visible:
            visible_messages = message_lines
            start_idx = 0
        else:
            visible_messages = message_lines[start_idx:end_idx]
        
        # Combine all lines
        all_lines = header_lines + visible_messages
        
        # Footer separator
        all_lines.append(('separator', Text('─' * (content_width - 4), style='dim blue')))
        
        # Status/hint area
        if status:
            all_lines.append(('status', Text(status, style='yellow')))
        elif waiting:
            all_lines.append(('status', Text('Boss denkt nach...', style='dim italic')))
        
        if phase in ['initial', 'requirements']:
            hint = 'Beschreibe dein Projekt (oder "exit" zum Beenden, ESC/q zum Schliessen)'
        elif phase == 'ready':
            hint = 'Tippe "ja" zum Starten (oder "exit", ESC/q zum Schliessen)'
        else:
            hint = 'Tippe deine Nachricht (oder "exit", ESC/q zum Schliessen)'
        all_lines.append(('hint', Text(hint, style='dim italic')))
        
        # Scroll indicator if needed
        if total_message_lines > max_visible:
            scroll_info = f' [↑{start_idx} | ↓{total_message_lines - end_idx}] '
            all_lines.append(('scroll', Text(scroll_info, style='dim blue')))
        
        # Build final text
        rich_texts = []
        for line_type, line_content in all_lines:
            if isinstance(line_content, (Text, Syntax, Table)):
                rich_texts.append(line_content)
            else:
                rich_texts.append(Text(str(line_content)))
        
        panel = Panel(Text('\n').join(rich_texts), title='Boss Chat', border_style='bright_blue')
        return panel, total_message_lines

    history_entries = load_history()
    last_out_mtime = chat_out_file.stat().st_mtime if chat_out_file.exists() else 0.0
    last_history_mtime = history_file.stat().st_mtime if history_file.exists() else 0.0
    chat_cmds = coder_dir / 'boss_commands.md'
    last_cmds_mtime = chat_cmds.stat().st_mtime if chat_cmds.exists() else 0.0

    def redraw(entries: list[tuple[str, str]], waiting: bool = False, status: str = '') -> None:
        console.clear(home=True)
        panel, _ = build_panel(load_chat_phase(), entries, waiting=waiting, status=status)
        console.print(panel)

    def handle_scroll_command(cmd: str) -> bool:
        """Handle scroll commands. Returns True if command was handled."""
        nonlocal scroll_offset
        
        if cmd == 'scroll_up':
            scroll_offset = max(0, scroll_offset - 1)
            return True
        elif cmd == 'scroll_down':
            scroll_offset = max(0, scroll_offset + 1)
            return True
        elif cmd == 'page_up':
            scroll_offset = max(0, scroll_offset - visible_lines_count // 2)
            return True
        elif cmd == 'page_down':
            scroll_offset = max(0, scroll_offset + visible_lines_count // 2)
            return True
        elif cmd in ('scroll_top', 'home'):
            scroll_offset = 0
            return True
        elif cmd in ('scroll_bottom', 'end'):
            scroll_offset = 999999  # Will be clamped in build_panel
            return True
        return False

    def parse_boss_command(text: str) -> dict | None:
        """Parse /run, /parallel commands from text OR detect natural language triggers."""
        text_lower = text.lower()
        
        # Explicit commands first
        for line in text.splitlines():
            line = line.strip()
            if line.startswith('/run ') or line == '/run':
                parts = line.split()
                loops = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 3
                return {'cmd': 'run', 'loops': loops, 'source': 'explicit'}
            elif line.startswith('/parallel ') or line == '/parallel':
                parts = line.split()
                max_p = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 2
                workers = parts[2] if len(parts) > 2 else ''
                return {'cmd': 'parallel', 'max': max_p, 'workers': workers, 'source': 'explicit'}
        
        # Natural language triggers for autonomous execution
        start_triggers = [
            'beginne mit der umsetzung',
            'starte die umsetzung',
            'los gehts',
            'fang an',
            'starte jetzt',
            'ja, starte',
            'bitte umsetzen',
            'implementiere das',
            'mach das',
            'go for it',
            'ja, los',
        ]
        
        for trigger in start_triggers:
            if trigger in text_lower:
                # Determine complexity for auto-decision
                complexity = 'medium'
                if any(kw in text_lower for kw in ['parallel', 'mehrere', 'gleichzeitig', 'schnell', 'großes projekt']):
                    complexity = 'high'
                elif any(kw in text_lower for kw in ['einfach', 'klein', 'nur eine', 'nur ein']):
                    complexity = 'low'
                
                return {'cmd': 'auto', 'trigger': trigger, 'complexity': complexity, 'source': 'natural'}
        
        return None

    def check_and_execute_command() -> tuple[bool, str]:
        """Check for boss commands and execute them. Returns (executed, status_message)."""
        nonlocal last_cmds_mtime
        if not chat_cmds.exists():
            return False, ''
        try:
            # BUGFIX: Read file atomically BEFORE checking mtime to avoid TOCTOU race
            # Read content first
            try:
                content = chat_cmds.read_text(encoding='utf-8', errors='ignore').strip()
            except (OSError, RuntimeError):
                return False, ''
            
            # Check mtime AFTER reading (to detect if file changed during read)
            try:
                current_mtime = chat_cmds.stat().st_mtime
            except (OSError, RuntimeError):
                return False, ''
                
            if current_mtime == last_cmds_mtime or not content:
                return False, ''
            
            # Update mtime tracking
            last_cmds_mtime = current_mtime
            
            # Clear command file AFTER successfully reading and BEFORE processing
            # This ensures we don't lose commands if read fails
            try:
                chat_cmds.write_text('', encoding='utf-8')
            except (IOError, OSError):
                # If we can't clear the file, we might process the same command again
                # But that's better than losing a command
                pass
            
            # Parse first command
            lines = content.splitlines()
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                parts = line.split()
                cmd = parts[0].lower()
                
                if cmd == '/run':
                    loops = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 3
                    # Start the run
                    status_msg, rc = _start_code_run(
                        max_loops=loops,
                        warmup_mode='off',
                        parallel_enabled=False
                    )
                    if rc is not None and rc != 0:
                        return True, f'⚠️ Run beendet mit Fehler (RC={rc}): {status_msg}'
                    return True, f'✅ Run gestartet ({loops} loops): {status_msg}'
                
                elif cmd == '/parallel':
                    max_p = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 2
                    workers = parts[2] if len(parts) > 2 else ''
                    # Start parallel run
                    status_msg, rc = _start_code_run(
                        max_loops=max_p,
                        warmup_mode='off',
                        parallel_enabled=True,
                        max_parallel=max_p,
                        workers=workers
                    )
                    if rc is not None and rc != 0:
                        return True, f'⚠️ Parallel-Run beendet mit Fehler (RC={rc}): {status_msg}'
                    return True, f'✅ Parallel-Run gestartet ({max_p} workers{workers and f": {workers}"}): {status_msg}'
                
                elif cmd == '/auto':
                    # AUTONOMOUS MODE: Boss decides parameters
                    complexity = parts[1] if len(parts) > 1 else 'medium'
                    
                    # Decision logic based on complexity
                    if complexity == 'high':
                        loops = 5
                        parallel = True
                        max_workers = 4
                        workers_cfg = ''  # Use default from config
                        strategy = 'Parallel (4 Workers)'
                    elif complexity == 'low':
                        loops = 2
                        parallel = False
                        max_workers = 0
                        workers_cfg = ''
                        strategy = 'Single Coder'
                    else:  # medium
                        loops = 3
                        parallel = True
                        max_workers = 2
                        workers_cfg = ''
                        strategy = 'Parallel (2 Workers)'
                    
                    status_msg, rc = _start_code_run(
                        max_loops=loops,
                        warmup_mode='off',
                        parallel_enabled=parallel,
                        max_parallel=max_workers,
                        workers=workers_cfg
                    )
                    if rc is not None and rc != 0:
                        return True, f'⚠️ Auto-Run beendet mit Fehler (RC={rc}): {status_msg}'
                    return True, f'✅ Auto-Run gestartet ({strategy}, {loops} loops): {status_msg}'
                
                elif cmd == '/status':
                    # Read current status from state
                    try:
                        status = get_state().get('status', 'unknown')
                        return True, f'📊 Aktueller Status: {status}'
                    except (OSError, RuntimeError):
                        return True, '📊 Status: Nicht verfügbar'
                
                elif cmd == '/stop':
                    _stop_boss_chat_agent()
                    return True, '🛑 Stop signalisiert'
                    
        except (OSError, RuntimeError) as e:
            import traceback
            error_detail = traceback.format_exc()
            return False, f'❌ Fehler bei Kommando-Ausführung: {e}\n{error_detail[:200]}'
        return False, ''

    # Initial draw
    redraw(history_entries)

    try:
        while True:
            try:
                user_input = _prompt_boss_chat_input('> ')
            except (KeyboardInterrupt, EOFError):
                _stop_boss_chat_agent()
                break

            # Handle scroll commands from special input
            if user_input.startswith('\x01'):
                # Scroll command encoded - convert to lowercase for handle_scroll_command
                cmd = user_input[1:].lower()
                if handle_scroll_command(cmd):
                    redraw(history_entries)
                    continue
            
            # Check for special scroll key sequences that might come through
            if user_input in ('\x1b[A', '\x1bOA'):  # Up arrow
                handle_scroll_command('scroll_up')
                redraw(history_entries)
                continue
            elif user_input in ('\x1b[B', '\x1bOB'):  # Down arrow
                handle_scroll_command('scroll_down')
                redraw(history_entries)
                continue
            elif user_input == '\x1b[5~':  # Page Up
                handle_scroll_command('page_up')
                redraw(history_entries)
                continue
            elif user_input == '\x1b[6~':  # Page Down
                handle_scroll_command('page_down')
                redraw(history_entries)
                continue

            if user_input.strip().lower() in ('exit', 'quit', 'q', 'leave'):
                _stop_boss_chat_agent()
                break

            if user_input.strip():
                history_entries.append(('User', user_input))
                write_boss_chat_in(project_root, user_input)
                # Reset scroll to bottom on new message
                scroll_offset = 999999

            redraw(history_entries, waiting=True)

            max_wait = 120  # 2 minutes max
            waited = 0
            got_response = False
            command_executed = False

            while waited < max_wait:
                time_module.sleep(0.5)
                waited += 0.5

                # Check for boss commands (for execution)
                cmd_executed, cmd_status = check_and_execute_command()
                if cmd_executed:
                    command_executed = True
                    redraw(history_entries, status=cmd_status)
                    break
                
                # Also check boss response for natural language triggers
                # BUGFIX: Check mtime BEFORE reading to avoid TOCTOU race
                if chat_out_file.exists():
                    try:
                        current_mtime = chat_out_file.stat().st_mtime
                        if current_mtime != last_out_mtime:
                            # File changed, now read it
                            boss_response = chat_out_file.read_text(encoding='utf-8', errors='ignore')
                            nl_command = parse_boss_command(boss_response)
                            if nl_command and nl_command.get('source') == 'natural':
                                # Natural language trigger detected! Write /auto command
                                complexity = nl_command.get('complexity', 'medium')
                                chat_cmds.write_text(f'/auto {complexity}', encoding='utf-8')
                                last_cmds_mtime = 0  # Force re-read
                                continue  # Loop will pick it up immediately
                            # Update tracking after successful read
                            last_out_mtime = current_mtime
                            history_entries = load_history()
                            if history_file.exists():
                                last_history_mtime = history_file.stat().st_mtime
                            if history_entries:
                                got_response = True
                                scroll_offset = 999999  # Scroll to bottom on new response
                                break
                    except (OSError, RuntimeError):
                        pass

                if history_file.exists():
                    try:
                        current_history_mtime = history_file.stat().st_mtime
                        if current_history_mtime != last_history_mtime:
                            last_history_mtime = current_history_mtime
                            history_entries = load_history()
                    except (OSError, RuntimeError):
                        pass

            if not command_executed:
                redraw(history_entries)
                if not got_response and waited >= max_wait:
                    redraw(history_entries, status='Keine Antwort vom Boss (Timeout)')

    except KeyboardInterrupt:
        _stop_boss_chat_agent()

    return 'boss chat closed'
