from __future__ import annotations

from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit

from ..config import load_cfg, save_cfg
from .processes import _run_capture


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


def _format_diff_output(raw_diff: str, limit: int = 80) -> list[str]:
    lines: list[str] = []
    for raw_line in raw_diff.splitlines():
        if len(lines) >= limit:
            lines.append(f'... ({len(raw_diff.splitlines()) - limit} weitere Zeilen)')
            break
        display = raw_line[:120] + ('...' if len(raw_line) > 120 else '')
        lines.append(display)
    return lines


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
        rc, out = _run_capture(['git', 'show', '--stat', '--oneline', '--no-color', '-1'], cwd=project_root)
        lines = [line for line in out.splitlines() if line.strip()] if rc == 0 else []
        return lines[:limit] or ['Kein Diff vorhanden.']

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

