from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from .git_view import _git_status_snapshot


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


def _humanize_artifact(data: dict, artifact_type: str) -> list[str]:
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
        for key in ('status', 'summary', 'goal', 'decision'):
            if data.get(key):
                rows.append(f'{key}: {_compact_text(str(data[key]), 100)}')
    return rows


def _loop_history_lines(project_root: Path, max_loops: int = 5) -> list[str]:
    coder_dir = project_root / '.coder'
    if not coder_dir.exists():
        return ['Kein .coder-Verzeichnis vorhanden.']
    rows: list[str] = []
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
    history = _loop_history_lines(project_root, max_loops=3)
    if history and history[0] != 'Keine Loop-Historie vorhanden.' and history[0] != 'Kein .coder-Verzeichnis vorhanden.':
        rows.append('--- Loop Timeline ---')
        rows.extend(history[:4])
        rows.append('')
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


def _humanize_coder(project_root: Path, tail_reader) -> list[str]:
    loop, data = _latest_artifact_json(project_root, 'coder_loop')
    if not data:
        return tail_reader(project_root / '.coder' / 'coder_live.log', 12)
    rows = [f'Loop {loop} | Status: {data.get("status", "-")}']
    if data.get('summary'):
        rows.append(_compact_text(str(data.get('summary')), 180))
    rows.extend(_short_list('Aenderungen', [str(x) for x in data.get('changes', [])], limit=5))
    rows.extend(_short_list('Tests', [str(x) for x in data.get('tests', [])], limit=3))
    notes = str(data.get('notes') or '').strip()
    if notes:
        rows.append(f'Hinweis: {_compact_text(notes, 180)}')
    return rows


def _humanize_verifier(project_root: Path, tail_reader) -> list[str]:
    loop, data = _latest_artifact_json(project_root, 'verifier_loop')
    if not data:
        return tail_reader(project_root / '.coder' / 'verifier_live.log', 12)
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
