from __future__ import annotations
import os
import sys
import json
import getpass
import select
import termios
import tty
import subprocess
import time
import shutil
import re
from pathlib import Path
from datetime import datetime
from urllib.parse import quote, urlsplit, urlunsplit

from .benchmark import benchmark_status_for_doctor
from .config import get_state, load_cfg, save_cfg

try:
    from rich.console import Group
    from rich.layout import Layout
    from rich.live import Live
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich import box
except Exception as e:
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
    except Exception:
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
    try:
        p = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return (f"started pid={p.pid}: {' '.join(cmd)}", None)
    except Exception as e:
        return (f"failed: {e}", 1)


def _run_capture(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            check=False,
        )
        return p.returncode, (p.stdout + '\n' + p.stderr).strip()
    except Exception as e:
        return 1, str(e)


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
    data = cfg.get('git', {})
    return {
        'repoUrl': str(data.get('repoUrl', '')),
        'branch': str(data.get('branch', 'main')),
        'remoteName': str(data.get('remoteName', 'origin')),
    }


def _save_git_cfg(repo_url: str, branch: str, remote_name: str = 'origin') -> None:
    cfg = load_cfg()
    cfg['git'] = {
        'repoUrl': repo_url,
        'branch': branch,
        'remoteName': remote_name,
    }
    save_cfg(cfg)


def _is_git_repo(project_root: Path) -> bool:
    rc, out = _run_capture(['git', 'rev-parse', '--is-inside-work-tree'], cwd=project_root)
    return rc == 0 and out.splitlines()[-1:].count('true') == 1


def _current_git_branch(project_root: Path) -> str:
    rc, out = _run_capture(['git', 'rev-parse', '--abbrev-ref', 'HEAD'], cwd=project_root)
    if rc == 0 and out.strip():
        return out.splitlines()[-1].strip()
    return 'main'


def _git_remote_url(project_root: Path, remote_name: str = 'origin') -> str:
    rc, out = _run_capture(['git', 'remote', 'get-url', remote_name], cwd=project_root)
    if rc == 0 and out.strip():
        return out.splitlines()[-1].strip()
    return ''


def _build_auth_url(repo_url: str, token: str) -> str:
    if not repo_url or not token:
        return repo_url
    parts = urlsplit(repo_url)
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        return repo_url
    netloc = parts.netloc.split('@', 1)[-1]
    auth_netloc = f'oauth2:{quote(token, safe="")}@{netloc}'
    return urlunsplit((parts.scheme, auth_netloc, parts.path, parts.query, parts.fragment))


def _mask_token(text: str, token: str) -> str:
    if not token:
        return text
    return text.replace(token, '***')


def _git_status_snapshot(project_root: Path) -> dict:
    cfg = load_cfg()
    git_cfg = _git_cfg(cfg)
    inside = _is_git_repo(project_root)
    branch = _current_git_branch(project_root) if inside else '-'
    remote = git_cfg.get('repoUrl') or (_git_remote_url(project_root, git_cfg.get('remoteName', 'origin')) if inside else '')
    rc, out = _run_capture(['git', 'status', '--short'], cwd=project_root) if inside else (1, '')
    changes = [line for line in out.splitlines() if line.strip()] if rc == 0 else []
    return {
        'inside': inside,
        'branch': branch,
        'remote': remote or '-',
        'dirty': bool(changes),
        'changes': changes,
    }


def _git_history_lines(project_root: Path, limit: int = 12) -> list[str]:
    if not _is_git_repo(project_root):
        return ['Kein Git-Repo im Projekt.']
    rc, out = _run_capture(['git', 'log', '--oneline', '--decorate', f'-n{limit}'], cwd=project_root)
    lines = [line for line in out.splitlines() if line.strip()] if rc == 0 else []
    return lines or ['Keine Commit-Historie vorhanden.']


def _git_branch_lines(project_root: Path) -> list[str]:
    if not _is_git_repo(project_root):
        return ['Kein Git-Repo im Projekt.']
    rc, out = _run_capture(['git', 'branch', '--all', '--no-color'], cwd=project_root)
    lines = [line.rstrip() for line in out.splitlines() if line.strip()] if rc == 0 else []
    return lines or ['Keine Branches gefunden.']


def _git_diff_lines(project_root: Path, limit: int = 80, mode: str = 'full') -> list[str]:
    if not _is_git_repo(project_root):
        return ['Kein Git-Repo im Projekt.']

    if mode == 'full':
        # Show actual unified diff content
        sections: list[str] = []
        for label, cmd in (
            ('Unstaged Changes', ['git', 'diff', '--no-color', '-U3']),
            ('Staged Changes', ['git', 'diff', '--cached', '--no-color', '-U3']),
        ):
            rc, out = _run_capture(cmd, cwd=project_root)
            if rc == 0 and out.strip():
                sections.append(f'--- {label} ---')
                formatted = _format_diff_output(out, limit=max(10, limit // 2))
                sections.extend(formatted)
                sections.append('')
        if sections:
            return sections[:limit]
        # Fall back to git show --stat if no diffs
        rc, out = _run_capture(['git', 'show', '--stat', '--oneline', '--no-color', '-1'], cwd=project_root)
        lines = [line for line in out.splitlines() if line.strip()] if rc == 0 else []
        return lines[:limit] or ['Kein Diff vorhanden.']

    # stat mode (backward compatible)
    sections = []
    for label, cmd in (
        ('Unstaged Diff', ['git', 'diff', '--stat', '--no-color']),
        ('Staged Diff', ['git', 'diff', '--cached', '--stat', '--no-color']),
    ):
        rc, out = _run_capture(cmd, cwd=project_root)
        lines = [line for line in out.splitlines() if line.strip()] if rc == 0 else []
        if lines:
            sections.append(label)
            sections.extend(lines[: max(3, limit // 3)])
            sections.append('')
    if sections:
        return sections[:limit]
    rc, out = _run_capture(['git', 'show', '--stat', '--oneline', '--no-color', '-1'], cwd=project_root)
    lines = [line for line in out.splitlines() if line.strip()] if rc == 0 else []
    return lines[:limit] or ['Kein Diff vorhanden.']


def _artifact_lines(project_root: Path, limit: int = 14) -> list[str]:
    coder_dir = project_root / '.coder'
    if not coder_dir.exists():
        return ['Kein .coder-Verzeichnis vorhanden.']
    paths = [
        path for path in sorted(coder_dir.glob('*'), key=lambda p: p.stat().st_mtime, reverse=True)
        if path.is_file() and path.name != 'current_run.json'
    ]
    rows: list[str] = []
    meta = _json_file(coder_dir / 'current_run.json') or {}
    if meta.get('runId'):
        rows.append(f"Current run: {meta['runId']}")
    # Show loop history timeline
    history = _loop_history_lines(project_root, max_loops=3)
    if history and history[0] != 'Keine Loop-Historie vorhanden.' and history[0] != 'Kein .coder-Verzeichnis vorhanden.':
        rows.append('--- Loop Timeline ---')
        rows.extend(history[:4])
        rows.append('')
    # Show artifact content summaries
    artifact_types = {
        'boss_dispatch': 'boss_dispatch',
        'coder_loop': 'coder_loop',
        'verifier_loop': 'verifier_loop',
        'boss_review': 'boss_review',
    }
    artifact_pattern = re.compile(r'^(boss_dispatch|coder_loop|verifier_loop|boss_review)_(\d+)\.json$')
    shown_artifacts: set[str] = set()
    for path in paths[: max(0, (limit - len(rows)) * 2)]:
        if len(rows) >= limit:
            break
        match = artifact_pattern.match(path.name)
        if match:
            artifact_type = match.group(1)
            loop_num = match.group(2)
            key = f'{artifact_type}_{loop_num}'
            if key in shown_artifacts:
                continue
            shown_artifacts.add(key)
            data = _json_file(path)
            if data:
                timestamp = datetime.fromtimestamp(path.stat().st_mtime).strftime('%H:%M:%S')
                rows.append(f'{artifact_type} #{loop_num} ({timestamp}):')
                summary_lines = _humanize_artifact(data, artifact_type)
                for sline in summary_lines[:2]:
                    rows.append(f'  {sline}')
            else:
                rows.append(f'{path.name} | {datetime.fromtimestamp(path.stat().st_mtime).strftime("%H:%M:%S")}')
        else:
            rows.append(f'{path.name} | {datetime.fromtimestamp(path.stat().st_mtime).strftime("%H:%M:%S")}')
    return rows or ['Keine Artefakte gefunden.']


def _changed_file_lines(project_root: Path, limit: int = 12) -> list[str]:
    coder_dir = project_root / '.coder'
    rows: list[str] = []
    # Show last 3 loops of changes
    if coder_dir.exists():
        pattern = re.compile(r'^coder_loop_(\d+)\.json$')
        loop_nums: list[int] = []
        for path in coder_dir.iterdir():
            match = pattern.match(path.name)
            if match:
                loop_nums.append(int(match.group(1)))
        loop_nums.sort(reverse=True)
        for loop_num in loop_nums[:3]:
            data = _json_file(coder_dir / f'coder_loop_{loop_num}.json')
            if not data or not data.get('changes'):
                continue
            changes = data.get('changes', [])
            # Classify changes
            created: list[str] = []
            modified: list[str] = []
            other: list[str] = []
            for item in changes:
                item_str = str(item)
                low = item_str.lower()
                if 'creat' in low or 'add' in low or 'new' in low:
                    created.append(item_str.split('/')[-1].split('\\')[-1][:40])
                elif 'modif' in low or 'updat' in low or 'chang' in low or 'edit' in low:
                    modified.append(item_str.split('/')[-1].split('\\')[-1][:40])
                else:
                    other.append(item_str.split('/')[-1].split('\\')[-1][:40])
            parts: list[str] = []
            if created:
                parts.append(f'created {", ".join(created[:3])}')
            if modified:
                parts.append(f'modified {", ".join(modified[:3])}')
            if other:
                parts.append(f'{", ".join(other[:3])}')
            summary = ', '.join(parts) if parts else f'{len(changes)} Aenderungen'
            rows.append(f'Loop {loop_num}: {_compact_text(summary, 100)}')
            if len(rows) >= limit - 2:
                break
    # If no loop data, fall back to latest or git status
    if not rows:
        loop, data = _latest_artifact_json(project_root, 'coder_loop')
        if data and data.get('changes'):
            rows = [f'Letzter Loop: {loop}']
            rows.extend(f'- {_compact_text(str(item), 120)}' for item in data.get('changes', [])[:limit])
            return rows
        snap = _git_status_snapshot(project_root)
        if snap['changes']:
            return snap['changes'][:limit]
        return ['Keine geaenderten Dateien erkannt.']
    return rows


def _watchdog_file(project_root: Path) -> Path:
    return project_root / '.coder' / 'agent_watchdog.json'


def _load_watchdog(project_root: Path) -> dict:
    path = _watchdog_file(project_root)
    if not path.exists():
        return {'actors': {}, 'lastRecovery': '', 'updatedAt': ''}
    try:
        data = json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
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
        except Exception:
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
    except Exception:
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
                except Exception:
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
    try:
        return json.loads(path.read_text(encoding='utf-8', errors='ignore'))
    except Exception:
        return None


def _latest_artifact_json(project_root: Path, stem: str) -> tuple[int, dict | None]:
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
            latest_data = _json_file(path)
    return latest_loop, latest_data


def _extract_json_block(text: str) -> dict | None:
    raw = text.strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except Exception:
        pass
    match = re.search(r'\{.*\}', raw, flags=re.S)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except Exception:
        return None


def _compact_text(value: str, limit: int = 220) -> str:
    text = ' '.join(value.split())
    if len(text) <= limit:
        return text
    return text[: limit - 3] + '...'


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
        except Exception:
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
    except Exception:
        pass

    return lines


def _format_diff_output(raw_diff: str, limit: int = 80) -> list[str]:
    """Format raw unified diff output for display."""
    lines: list[str] = []
    for raw_line in raw_diff.splitlines():
        if len(lines) >= limit:
            lines.append(f'... ({len(raw_diff.splitlines()) - limit} weitere Zeilen)')
            break
        # Truncate long lines
        display = raw_line[:120] + ('...' if len(raw_line) > 120 else '')
        lines.append(display)
    return lines


def _humanize_artifact(data: dict, artifact_type: str) -> list[str]:
    """Convert JSON artifact data to human-readable list of strings."""
    rows: list[str] = []
    if artifact_type == 'boss_dispatch':
        goal = _compact_text(str(data.get('goal', '-')), 100)
        status = str(data.get('status', '-'))
        rows.append(f'Goal: {goal}, Status: {status}')
        if data.get('tasks'):
            rows.append(f'Tasks: {len(data["tasks"])}')
    elif artifact_type == 'coder_loop':
        status = str(data.get('status', '-'))
        changes = len(data.get('changes', []))
        tests = len(data.get('tests', []))
        rows.append(f'Status: {status}, Changes: {changes}, Tests: {tests}')
        if data.get('summary'):
            rows.append(f'  {_compact_text(str(data["summary"]), 100)}')
    elif artifact_type == 'verifier_loop':
        status = str(data.get('status', '-'))
        risk = str(data.get('risk_level', '-'))
        fixes = len(data.get('must_fix', []))
        rows.append(f'Status: {status}, Risk: {risk}, Fixes: {fixes}')
        if data.get('summary'):
            rows.append(f'  {_compact_text(str(data["summary"]), 100)}')
    elif artifact_type == 'boss_review':
        decision = _compact_text(str(data.get('decision', '-')), 80)
        status = str(data.get('status', '-'))
        rows.append(f'Decision: {decision}, Status: {status}')
        if data.get('next_goal'):
            rows.append(f'  Next: {_compact_text(str(data["next_goal"]), 100)}')
    else:
        # Generic fallback
        for key in ('status', 'summary', 'goal', 'decision'):
            if data.get(key):
                rows.append(f'{key}: {_compact_text(str(data[key]), 100)}')
    return rows


def _loop_history_lines(project_root: Path, max_loops: int = 5) -> list[str]:
    """Show a timeline of what happened in each loop."""
    coder_dir = project_root / '.coder'
    if not coder_dir.exists():
        return ['Kein .coder-Verzeichnis vorhanden.']
    rows: list[str] = []
    # Find all loop numbers
    loop_numbers: set[int] = set()
    pattern = re.compile(r'^(boss_dispatch|coder_loop|verifier_loop|boss_review)_(\d+)\.json$')
    for path in coder_dir.iterdir():
        match = pattern.match(path.name)
        if match:
            loop_numbers.add(int(match.group(2)))
    if not loop_numbers:
        return ['Keine Loop-Historie vorhanden.']
    for loop_num in sorted(loop_numbers)[-max_loops:]:
        steps: list[str] = []
        dispatch = _json_file(coder_dir / f'boss_dispatch_{loop_num}.json')
        if dispatch:
            steps.append('Boss dispatched')
        coder = _json_file(coder_dir / f'coder_loop_{loop_num}.json')
        if coder:
            coder_status = str(coder.get('status', ''))
            steps.append(f'Coder {coder_status}' if coder_status else 'Coder implemented')
        verifier = _json_file(coder_dir / f'verifier_loop_{loop_num}.json')
        if verifier:
            verifier_status = str(verifier.get('status', ''))
            steps.append(f'Verifier {verifier_status}' if verifier_status else 'Verifier checked')
        review = _json_file(coder_dir / f'boss_review_{loop_num}.json')
        if review:
            review_status = str(review.get('status', ''))
            steps.append(f'Boss {review_status}' if review_status else 'Boss reviewed')
        timeline = ' -> '.join(steps) if steps else 'keine Daten'
        rows.append(f'Loop {loop_num}: {timeline}')
    return rows


def _short_list(title: str, items: list[str], limit: int = 4) -> list[str]:
    rows = [title]
    if not items:
        rows.append('- keine')
        return rows
    for item in items[:limit]:
        rows.append(f'- {_compact_text(str(item), 140)}')
    if len(items) > limit:
        rows.append(f'- ... +{len(items) - limit} weitere')
    return rows


def _protocol_paths(project_root: Path) -> list[Path]:
    paths: list[tuple[int, Path]] = []
    base = project_root / 'Projekt-Plan.md'
    if base.exists():
        paths.append((1, base))
    pattern = re.compile(r'^Projekt-Plan-(\d+)\.md$')
    for path in project_root.glob('Projekt-Plan-*.md'):
        match = pattern.match(path.name)
        if not match:
            continue
        paths.append((int(match.group(1)), path))
    return [path for _, path in sorted(paths, key=lambda item: item[0])]


def _protocol_text(project_root: Path) -> str:
    parts = [path.read_text(encoding='utf-8', errors='ignore') for path in _protocol_paths(project_root)]
    return ''.join(parts)


def _protocol_tail_lines(project_root: Path, n: int = 12) -> list[str]:
    text = _protocol_text(project_root)
    if not text:
        return [f"(missing) {project_root / 'Projekt-Plan.md'}"]
    return text.splitlines()[-n:]


def _latest_protocol_entries(project_root: Path, limit: int = 4) -> list[tuple[str, str, str]]:
    text = _protocol_text(project_root)
    if not text:
        return []
    pattern = re.compile(r'^## \[(.*?)\]\s+([^|]+)\|\s*(.+)$', flags=re.M)
    matches = list(pattern.finditer(text))
    entries: list[tuple[str, str, str]] = []
    for idx, match in enumerate(matches):
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        actor = match.group(2).strip()
        action = match.group(3).strip()
        payload = _extract_json_block(body)
        if payload:
            summary = payload.get('summary') or payload.get('decision') or payload.get('goal') or json.dumps(payload, ensure_ascii=False)
        else:
            first_lines = [line.strip() for line in body.splitlines() if line.strip()]
            summary = first_lines[0] if first_lines else ''
        entries.append((actor, action, _compact_text(summary, 160)))
    return entries[-limit:]


def _humanize_coder(project_root: Path) -> list[str]:
    loop, data = _latest_artifact_json(project_root, 'coder_loop')
    if not data:
        return _tail(project_root / '.coder' / 'coder_live.log', 12)
    rows = [f'Loop {loop} | Status: {data.get("status", "-")}']
    if data.get('summary'):
        rows.append(_compact_text(str(data.get('summary')), 180))
    rows.extend(_short_list('Aenderungen', [str(x) for x in data.get('changes', [])], limit=5))
    rows.extend(_short_list('Tests', [str(x) for x in data.get('tests', [])], limit=3))
    notes = str(data.get('notes') or '').strip()
    if notes:
        rows.append(f'Hinweis: {_compact_text(notes, 180)}')
    return rows


def _humanize_verifier(project_root: Path) -> list[str]:
    loop, data = _latest_artifact_json(project_root, 'verifier_loop')
    if not data:
        return _tail(project_root / '.coder' / 'verifier_live.log', 12)
    rows = [f'Loop {loop} | Status: {data.get("status", "-")} | Risiko: {data.get("risk_level", "-")}']
    if data.get('summary'):
        rows.append(_compact_text(str(data.get('summary')), 180))
    rows.extend(_short_list('Pflicht-Fixes', [str(x) for x in data.get('must_fix', [])], limit=4))
    rows.extend(_short_list('Findings', [str(x) for x in data.get('findings', [])], limit=4))
    return rows


def _humanize_protocol(project_root: Path) -> list[str]:
    entries = _latest_protocol_entries(project_root, limit=5)
    if not entries:
        return _protocol_tail_lines(project_root, 12)
    rows: list[str] = []
    for actor, action, summary in entries:
        rows.append(f'{actor} | {action}')
        if summary:
            rows.append(f'  {_compact_text(summary, 160)}')
    return rows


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


def _project_status_panel(project_root: Path, cfg: dict, state: dict) -> Panel:
    snap = _pipeline_snapshot(project_root, cfg, state)
    watchdog = _watchdog_snapshot(project_root)
    support = {'label': '-', 'status': '-'}
    parallel = {'enabled': False, 'workers': [], 'taskQueue': [], 'verifierQueue': []}
    try:
        from .orchestrator import runtime_support_profile, parallel_runtime_snapshot
        support = runtime_support_profile(cfg)
        parallel = parallel_runtime_snapshot(project_root, cfg)
    except Exception:
        pass
    txt = Text()
    txt.append('Projektstatus\n', style='bold cyan')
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
) -> Panel:
    txt = Text()
    txt.append('UI Session\n', style='bold cyan')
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


def _git_panel(project_root: Path) -> Panel:
    snap = _git_status_snapshot(project_root)
    txt = Text()
    txt.append('Git / Gitea\n', style='bold cyan')
    txt.append(f"Repo: {'ja' if snap['inside'] else 'nein'}\n")
    txt.append(f"Branch: {snap['branch']}\n")
    txt.append(f"Remote: {_compact_text(snap['remote'], 52)}\n")
    txt.append(f"Status: {'dirty' if snap['dirty'] else 'clean'}\n")
    if snap['changes']:
        txt.append(f"Geaenderte Dateien: {len(snap['changes'])}\n", style='yellow')
    txt.append('[G] git menu  |  branch/history im Git-Menue', style='dim')
    return Panel(txt, title='Git', border_style='bright_magenta')


def _benchmark_panel() -> Panel:
    snap = benchmark_status_for_doctor()
    status = str(snap.get('status') or 'warn')
    status_style = 'green' if status == 'ok' else ('yellow' if status == 'warn' else 'red')
    txt = Text()
    txt.append('Benchmark\n', style='bold cyan')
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


def _agent_table(cfg: dict, watchdog: dict | None = None, state: dict | None = None) -> Table:
    watchdog = watchdog or {}
    t = Table(box=box.SIMPLE_HEAVY, expand=True)
    t.add_column("LED")
    t.add_column("Agent", style="bold")
    t.add_column("Cmd")
    t.add_column("Avail")
    t.add_column("OAuth")
    t.add_column("Role")
    t.add_column("Status")
    roles = cfg.get("roles", {})
    role_map = {roles.get("boss"): "boss", roles.get("coder"): "coder", roles.get("verifier"): "verifier"}
    fallback = cfg.get("fallbacks", {}).get("coder")
    if fallback:
        role_map.setdefault(fallback, "coder-fallback")
    names = [n for n in ["claude", "codex", "minimax", "zai", "openrouter", "kimi", "grok", "gemini"] if n in cfg.get("agents", {})]
    names += [n for n in cfg.get("agents", {}) if n not in names]
    for n in names:
        a = cfg.get("agents", {}).get(n, {})
        avail = "✅" if a.get("available") else "❌"
        oauth = "✅" if a.get("oauthReady") else "⚠"
        led, led_style, status = _agent_led_state(n, cfg, watchdog, state)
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


def _boss_box(project_root: Path) -> Panel:
    tmux_running = shutil.which('tmux') is not None and os.system('tmux has-session -t coder-boss >/dev/null 2>&1') == 0
    txt = Text()
    txt.append('Session: ', style='bold')
    txt.append('RUNNING\n' if tmux_running else 'STOPPED\n', style='green' if tmux_running else 'red')
    txt.append('attach: [a]  start: [b]  stop run/boss: [x]\n', style='dim')
    txt.append(f'project: {project_root}\n', style='dim')
    return Panel(txt, title='Boss', border_style='cyan')


def _log_panel(title: str, lines: list[str], color: str, search_term: str = '') -> Panel:
    body = _highlight_text(lines, search_term) if lines else '(empty)'
    return Panel(body, title=title, border_style=color)


def _help_panel() -> Panel:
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
    txt.append('- K concept-chat  P pause  E auto-recover  e resume\n')
    txt.append('- y retry actor  l restart loop  a attach  b boss-start  x stop\n')
    txt.append('- d doctor  s status  G git menu  z agent-status  Z dashboard  V version\n')
    txt.append('- : palette, z.B. `code 2 parallel max-parallel=2 workers=codex,zai`, `benchmark full`, `pause Bitte warten`, `recover 1`, `resume 1`, `retry verifier 2`, `restart-loop 2`, `git branch`, `git history`, `page review`\n\n', style='dim')
    txt.append('Git / Gitea\n', style='bold')
    txt.append('- [G] oeffnet das Git-Menue fuer Repo-URL, Token, Pull, Commit, Push, Branch, History und Clone+Workspace\n')
    txt.append('- der Token wird lokal in ~/.coder/secrets.env gespeichert (chmod 600)\n', style='dim')
    return Panel(txt, title='Help', border_style='bright_blue')


def _footer(status_msg: str, theme: str) -> Panel:
    line = Text()
    line.append('[g]setup [i]init [c]config [u]update [n]uninstall | [K]concept | [w]code [O]parallel [W]warmup [R]warmup-refresh | [B]bench [F]bench-full | [G]git [z]agent [Z]dash [V]ver', style='bold')
    line.append('\n[P]pause [E]auto-recover [e]resume | [y]retry [l]restart | [a]attach [b]boss-start [x]stop | [d]doctor [s]status | [t]theme [v]view | [p/tab]page | [q]quit', style='dim')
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
        elif support_status == 'experimental':
            line.append('  [EXPERIMENTAL]', style='bold red')
    except Exception:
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


def _meta_table(cfg: dict, project_root: Path, state: dict) -> Table:
    roles = cfg.get('roles', {})
    fallback = cfg.get('fallbacks', {}).get('coder', '-')
    support = {'label': '-', 'status': '-'}
    parallel = {'enabled': False, 'workers': []}
    try:
        from .orchestrator import runtime_support_profile, parallel_runtime_snapshot
        support = runtime_support_profile(cfg)
        parallel = parallel_runtime_snapshot(project_root, cfg)
    except Exception:
        pass
    t = Table(box=box.MINIMAL, show_header=False, expand=True)
    t.add_column('Key', style='bold', no_wrap=True, width=10)
    t.add_column('Value', overflow='fold')
    t.add_row('Project', str(project_root))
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
        if worker_summary:
            t.add_row('Workers', worker_summary)
    t.add_row('Support', f"{support.get('label', '-')} ({support.get('status', '-')})")
    if state.get('runId'):
        t.add_row('Run', str(state.get('runId')))
    return t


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
    except Exception:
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
    except Exception:
        return get_state()


def _pause_live(live, fd: int, old) -> None:
    live.stop()
    termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _resume_live(live, fd: int) -> None:
    tty.setcbreak(fd)
    live.start()


def _wait_return(prompt: str = 'Enter druecken fuer Rueckkehr zur TUI...') -> None:
    try:
        input(f'\n{prompt}')
    except EOFError:
        pass


def _prompt_line(live, fd: int, old, prompt: str, default: str = '') -> str:
    _pause_live(live, fd, old)
    try:
        suffix = f' [{default}]' if default else ''
        value = input(f'{prompt}{suffix}: ').strip()
        return value or default
    finally:
        _resume_live(live, fd)


def _run_interactive(live, fd: int, old, cmd: list[str], cwd: Path | None = None, title: str = '', pause_after: bool = True) -> tuple[str, int]:
    _pause_live(live, fd, old)
    rc = 1
    try:
        if title:
            print(f'\n== {title} ==\n')
        rc = subprocess.call(cmd, cwd=str(cwd) if cwd else None)
        if pause_after:
            _wait_return()
        return (f'finished rc={rc}: {" ".join(cmd)}', rc)
    except Exception as e:
        print(f'failed: {e}')
        if pause_after:
            _wait_return()
        return (f'failed: {e}', 1)
    finally:
        _resume_live(live, fd)


def _prompt_secret(prompt: str, default_empty: bool = True) -> str:
    try:
        value = getpass.getpass(f'{prompt}: ').strip()
    except Exception:
        value = input(f'{prompt}: ').strip()
    if not value and default_empty:
        return ''
    return value


def _yes(prompt: str, default: bool = True) -> bool:
    suffix = 'Y/n' if default else 'y/N'
    value = input(f'{prompt} [{suffix}]: ').strip().lower()
    if not value:
        return default
    return value in ('y', 'yes', 'j', 'ja')


def _git_setup_action(project_root: Path) -> tuple[str, int]:
    cfg = load_cfg()
    git_cfg = _git_cfg(cfg)
    current_remote = git_cfg.get('repoUrl') or (_git_remote_url(project_root, git_cfg.get('remoteName', 'origin')) if _is_git_repo(project_root) else '')
    repo_url = input(f'Repo URL [{current_remote}]: ').strip() or current_remote
    if not repo_url:
        return ('keine Repo-URL angegeben', 1)
    branch_default = git_cfg.get('branch') or (_current_git_branch(project_root) if _is_git_repo(project_root) else 'main')
    branch = input(f'Branch [{branch_default}]: ').strip() or branch_default
    token = _prompt_secret('Gitea Auth Token (leer = vorhandenen behalten)')

    if not _is_git_repo(project_root):
        if not _yes(f'Kein Git-Repo in {project_root}. git init ausfuehren?', True):
            return ('git setup abgebrochen', 1)
        rc, out = _run_capture(['git', 'init', '-q'], cwd=project_root)
        if rc != 0:
            print(out)
            return ('git init fehlgeschlagen', rc)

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
    target = input('\nBranch Name (wechseln oder neu anlegen): ').strip()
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
    message = input('Commit Message: ').strip()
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
    repo_url = input('Repo URL (https://...): ').strip()
    if not repo_url:
        return ('clone abgebrochen — keine URL', 1)

    # Token (optional, for private repos)
    token = _load_secrets().get('GITEA_AUTH_TOKEN', '')
    use_token = False
    if token:
        use_token = _yes('Gespeicherten Gitea-Token verwenden?', True)
    if not use_token:
        new_token = _prompt_secret('Gitea Auth Token (leer = ohne Token klonen)')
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


def _git_menu(live, fd: int, old, project_root: Path) -> tuple[str, int]:
    _pause_live(live, fd, old)
    try:
        print('\n== Git / Gitea Menu ==\n')
        print('1. Repo URL + Token einrichten')
        print('2. Git Status')
        print('3. Pull')
        print('4. Commit')
        print('5. Push')
        print('6. Branch wechseln / anlegen')
        print('7. History')
        print('8. Gitea Repo klonen + als Workspace einrichten')
        choice = input('\nAuswahl [1-8, Enter=abbrechen]: ').strip()
        if not choice:
            return ('git menu abgebrochen', 0)
        if choice == '1':
            msg, rc = _git_setup_action(project_root)
        elif choice == '2':
            msg, rc = _git_status_action(project_root)
        elif choice == '3':
            msg, rc = _git_pull_action(project_root)
        elif choice == '4':
            msg, rc = _git_commit_action(project_root)
        elif choice == '5':
            msg, rc = _git_push_action(project_root)
        elif choice == '6':
            msg, rc = _git_branch_action(project_root)
        elif choice == '7':
            msg, rc = _git_history_action(project_root)
        elif choice == '8':
            msg, rc = _git_clone_workspace_action(project_root)
        else:
            msg, rc = ('ungueltige Git-Menue-Auswahl', 1)
        _wait_return()
        return (msg, rc)
    finally:
        _resume_live(live, fd)


def _run_git_action(live, fd: int, old, project_root: Path, action: str) -> tuple[str, int]:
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
    finally:
        _resume_live(live, fd)


def _actions_panel() -> Panel:
    txt = Text()
    txt.append('Project Actions\n', style='bold cyan')
    txt.append('[g] control center setup  [i] init wizard  [w] code run (voller Loop)\n')
    txt.append('[B] benchmark quick  [F] benchmark full\n')
    txt.append('[W] erster Run mit Warm-up  [R] Warm-up refresh + Run\n')
    txt.append('[P] pause request  [E] auto-recover  [e] resume safe point\n')
    txt.append('[y] retry actor  [l] restart loop\n')
    txt.append('[c] config wizard [u] update wizard [n] uninstall wizard\n')
    txt.append('[b] boss start (nur Boss)  [a] boss attach   [x] stop run/boss\n')
    txt.append('[d] doctor        [s] status        [G] git menu\n')
    txt.append('[p/tab] page      [v] human/raw     [:] palette\n', style='dim')
    txt.append('git: setup / status / pull / commit / push / branch / history / clone\n', style='dim')
    txt.append('parallel: per [w]/[W]/[R] Dialog oder `code ... parallel ...` via palette\n', style='dim')
    txt.append('dry-run: `--dry-run` CLI-Flag oder `dry-run` in Palette hinzufuegen\n', style='dim')
    txt.append('benchmark: quick / full / json via palette', style='dim')
    return Panel(txt, title='Actions', border_style='bright_blue')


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


def _prompt_parallel_run(live, fd: int, old) -> tuple[bool, int, str, bool]:
    default_enabled, default_max, default_workers = _parallel_defaults()
    raw = _prompt_line(live, fd, old, 'Parallelmodus [y/n]', 'y' if default_enabled else 'n').strip().lower()
    enabled = raw in ('y', 'yes', 'j', 'ja', '1', 'true')
    if not enabled:
        return False, 0, '', False
    workers = _prompt_line(live, fd, old, 'Worker Pool', default_workers or 'codex').strip().lower()
    raw_max = _prompt_line(live, fd, old, 'Max Parallel', str(default_max or 1)).strip()
    try:
        max_parallel = max(1, int(raw_max))
    except Exception:
        max_parallel = max(1, default_max or 1)
    # Prompt for dry-run mode
    raw_dry = _prompt_line(live, fd, old, 'Dry-Run [y/n]', 'n').strip().lower()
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
    show_help: bool = False,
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
):
    cfg = load_cfg()
    st = _runtime_state(cfg)
    pr = Path(st.get('projectRoot') or cfg.get('lastProjectRoot') or cfg.get('workspace', '/root')).expanduser().resolve()
    sty = _theme_styles(theme)
    width, height = _viewport()
    compact = width < 140 or height < 34

    layout = Layout()
    layout.split_column(
        Layout(name='top', size=20 if compact else 17),
        Layout(name='middle', ratio=2),
        Layout(name='bottom', size=4),
    )
    if compact:
        layout['middle'].split_column(Layout(name='left', size=23), Layout(name='right', ratio=2))
    else:
        layout['middle'].split_row(Layout(name='left', size=max(46, min(60, width // 3))), Layout(name='right'))

    header = Text(
        f' CODER TERMINAL UI | {_page_label(page)} ',
        style='bold black on cyan' if theme == 'dark' else 'bold black on bright_white',
    )
    meta = _meta_table(cfg, pr, st)
    project_panel = _project_status_panel(pr, cfg, st)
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
    )

    top_group = Group(header, _health_line(cfg, last_action, last_rc), meta, project_panel, session_panel)
    if toast_msg:
        top_group = Group(
            header,
            Text(f'🔔 {toast_msg}', style='bold yellow'),
            _health_line(cfg, last_action, last_rc),
            meta,
            project_panel,
            session_panel,
        )
    layout['top'].update(Panel(top_group, border_style=sty['top'], box=box.ROUNDED))

    left_group = Group(_boss_box(pr), _actions_panel(), _git_panel(pr), _benchmark_panel(), _agent_table(cfg, watchdog, st))
    if show_help:
        left_group = Group(_boss_box(pr), _actions_panel(), _git_panel(pr), _benchmark_panel(), _help_panel(), _agent_table(cfg, watchdog, st))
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

    layout['bottom'].update(_footer(f'{status_msg} | page={page} | view={view_mode}', theme))
    return layout


def _exec_palette(cmd: str, live, fd: int, old, project_root: Path) -> tuple[str, int | None, dict]:
    action, arg = _parse_palette_command(cmd)
    if action == 'cancel':
        return ('palette cancelled', None, {})
    if action == 'help':
        return ('commands: setup,init,code [loops|warmup|warmup-refresh|parallel|max-parallel=N|workers=a,b],concept,benchmark [quick|full],pause [reason],recover [loops],resume [loops],retry boss|coder|verifier [loop],restart-loop [loop],warmup [loops],warmup-refresh [loops],config,update,uninstall,doctor,status,attach,boss,stop,git setup|status|pull|commit|push|branch|history,page summary|live|review,focus boss|coder|verifier|protocol|all,tail N,refresh S,theme dark|light,view human|raw', None, {})
    if action == 'tail':
        try:
            return ('tail set', None, {'tail': max(5, int(arg))})
        except Exception:
            return ('invalid tail value', 1, {})
    if action == 'refresh':
        try:
            return ('refresh set', None, {'refresh': max(0.2, float(arg))})
        except Exception:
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
        except Exception:
            return ('invalid code arguments', 1, {})
        m, rc = _start_code_run(loops, warmup_mode=warmup_mode, parallel_enabled=parallel_enabled, max_parallel=max_parallel, workers=workers, dry_run=dry_run)
        return (m, rc, {})
    if action == 'recover':
        try:
            loops = max(1, int(arg)) if arg else 1
        except Exception:
            return ('invalid recover loop count', 1, {})
        m, rc = _start_auto_recover(loops)
        return (m, rc, {})
    if action == 'resume':
        try:
            loops = max(1, int(arg)) if arg else 1
        except Exception:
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
        except Exception:
            return ('invalid retry loop', 1, {})
        m, rc = _start_retry_actor(actor, loop=loop, max_loops=1)
        return (m, rc, {})
    if action == 'restart-loop':
        try:
            loop = int(arg) if arg else 0
        except Exception:
            return ('invalid restart-loop value', 1, {})
        m, rc = _start_restart_loop(loop=loop, max_loops=1)
        return (m, rc, {})
    if action == 'warmup':
        try:
            loops = max(1, int(arg)) if arg else 1
        except Exception:
            return ('invalid warmup loop count', 1, {})
        m, rc = _start_code_run(loops, warmup_mode='warmup')
        return (m, rc, {})
    if action in ('warmup-refresh', 'warmup_refresh'):
        try:
            loops = max(1, int(arg)) if arg else 1
        except Exception:
            return ('invalid warmup-refresh loop count', 1, {})
        m, rc = _start_code_run(loops, warmup_mode='refresh')
        return (m, rc, {})
    return (f'unknown command: {action}', 1, {})


def run_tui(tail: int = 20, refresh: float = 1.0):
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
    show_help = False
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
                show_help,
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
                        show_help,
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
                    show_help = not show_help
                    status_msg = 'help ' + ('shown' if show_help else 'hidden')
                    last_action='toggle help'; last_rc=0
                elif ch in ('p', '\t'):
                    page = 'live' if page == 'summary' else ('review' if page == 'live' else 'summary')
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
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'update', '--wizard'], cwd=_repo_root(), title='Update Wizard')
                    last_action='update wizard'; last_rc=rc
                elif ch == 'n':
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'uninstall', '--wizard'], cwd=_repo_root(), title='Uninstall Wizard')
                    last_action='uninstall wizard'; last_rc=rc
                elif ch == 'w':
                    raw = _prompt_line(live, fd, old, 'Max loops fuer coder code', '1')
                    try:
                        loops = max(1, int(raw))
                    except Exception:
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
                    # Parallel Code Run - quick start with defaults
                    raw = _prompt_line(live, fd, old, 'Max loops', '1')
                    try:
                        loops = max(1, int(raw))
                    except Exception:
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
                        toast_msg = f'Parallel run (loops={loops}, workers={workers})'; toast_ts = time.time()
                elif ch == 'F':
                    status_msg, rc = _start_benchmark('full')
                    last_action='benchmark full'; last_rc=0 if rc is None else rc
                    toast_msg = 'Benchmark full requested'; toast_ts = time.time()
                elif ch == 'W':
                    raw = _prompt_line(live, fd, old, 'Max loops fuer Warm-up Run', '1')
                    try:
                        loops = max(1, int(raw))
                    except Exception:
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
                    except Exception:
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
                    except Exception:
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
                    except Exception:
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
                    except Exception:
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
                    except Exception:
                        default_loop = '0'
                    raw = _prompt_line(live, fd, old, 'Loop neu starten (0 = letzter relevanter)', default_loop)
                    try:
                        loop = int(raw) if raw else 0
                    except Exception:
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
                    status_msg, rc = _run_interactive(live, fd, old, ['python3', '-m', 'coder.orchestrator', 'status'], cwd=_repo_root(), title='Status')
                    last_action='status'; last_rc=rc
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
                elif ch == 'V':
                    rc, out = _run_capture(['python3', '-m', 'coder.orchestrator', 'version'], cwd=_repo_root())
                    status_msg = out.strip() if out.strip() else 'version check'
                    last_action='version'; last_rc=rc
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
