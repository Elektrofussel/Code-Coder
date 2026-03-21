from __future__ import annotations

import json
import re
from pathlib import Path

from ..provider_matrix import agent_execution_mode

PROTOCOL_BASE = 'Projekt-Plan'
PROTOCOL_ROTATE_BYTES = 1_000_000


def protocol_paths(project_root: Path) -> list[Path]:
    paths: list[tuple[int, Path]] = []
    base = project_root / f'{PROTOCOL_BASE}.md'
    if base.exists():
        paths.append((1, base))
    pattern = re.compile(rf'^{re.escape(PROTOCOL_BASE)}-(\d+)\.md$')
    for path in project_root.glob(f'{PROTOCOL_BASE}-*.md'):
        match = pattern.match(path.name)
        if not match:
            continue
        paths.append((int(match.group(1)), path))
    return [path for _, path in sorted(paths, key=lambda item: item[0])]


def _next_protocol_path(project_root: Path, last: Path | None) -> Path:
    if last is None:
        return project_root / f'{PROTOCOL_BASE}.md'
    if last.name == f'{PROTOCOL_BASE}.md':
        return project_root / f'{PROTOCOL_BASE}-2.md'
    match = re.match(rf'^{re.escape(PROTOCOL_BASE)}-(\d+)\.md$', last.name)
    idx = int(match.group(1)) if match else 1
    return project_root / f'{PROTOCOL_BASE}-{idx + 1}.md'


def protocol_path(project_root: Path) -> Path:
    paths = protocol_paths(project_root)
    if not paths:
        return project_root / f'{PROTOCOL_BASE}.md'
    last = paths[-1]
    try:
        size = last.stat().st_size
    except Exception:
        size = 0
    if size >= PROTOCOL_ROTATE_BYTES:
        return _next_protocol_path(project_root, last)
    return last


def read_protocol(project_root: Path) -> str:
    parts: list[str] = []
    for path in protocol_paths(project_root):
        parts.append(path.read_text(encoding='utf-8', errors='ignore'))
    return ''.join(parts)


def protocol_excerpt(project_root: Path, limit: int = 8000) -> str:
    text = read_protocol(project_root)
    if not text:
        return '(leer)'
    return text[-limit:]


def _trim_text(text: str, limit: int) -> str:
    clean = (text or '').replace('\x00', '')
    if len(clean) <= limit:
        return clean
    return clean[:limit] + '\n...(gekürzt)...'


def _trim_tail_text(text: str, limit: int) -> str:
    clean = (text or '').replace('\x00', '')
    if len(clean) <= limit:
        return clean
    return '...(Dateiende, Anfang gekuerzt)...\n' + clean[-limit:]


def _trim_head_tail_text(text: str, limit: int) -> str:
    clean = (text or '').replace('\x00', '')
    if len(clean) <= limit:
        return clean
    head = max(240, limit // 3)
    tail = max(420, limit - head - 32)
    return clean[:head] + '\n...(Mitte gekuerzt)...\n' + clean[-tail:]


def _markdown_outline(text: str, limit: int = 600, max_lines: int = 14) -> str:
    lines: list[str] = []
    for raw in (text or '').replace('\x00', '').splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith('#') or line.startswith('- ') or line.startswith('* ') or re.match(r'^\d+\.', line):
            lines.append(line)
        if len(lines) >= max_lines:
            break
    if not lines:
        return _trim_text(text, limit)
    return _trim_text('\n'.join(lines), limit)


def _is_previewable_text_file(path: Path, sample_bytes: int = 4096) -> bool:
    try:
        data = path.read_bytes()[:sample_bytes]
    except Exception:
        return False
    if b'\x00' in data:
        return False
    try:
        data.decode('utf-8')
        return True
    except UnicodeDecodeError:
        try:
            data.decode('utf-8', errors='ignore')
            return True
        except Exception:
            return False


def _reference_repo_allowed_root(project_root: Path) -> Path | None:
    ref_root = reference_repo_root(project_root)
    if not ref_root:
        return None
    try:
        return ref_root.resolve()
    except Exception:
        return None


def _allowed_change_roots(project_root: Path) -> list[Path]:
    roots: list[Path] = []
    try:
        roots.append(project_root.resolve())
    except Exception:
        roots.append(project_root)
    ref_root = _reference_repo_allowed_root(project_root)
    if ref_root and ref_root not in roots:
        roots.append(ref_root)
    return roots


def _prefer_reference_repo_for_relative_path(project_root: Path, rel_path: str) -> bool:
    ref_root = _reference_repo_allowed_root(project_root)
    if not ref_root:
        return False
    rel = (rel_path or '').strip().lstrip('./')
    if not rel:
        return False
    top_level = rel.split('/', 1)[0]
    if top_level in {'coder', 'tests', 'docs', 'scripts'}:
        return True
    if rel in {'README.md', 'CHANGELOG.md', 'VERSION', 'install-coder.sh'}:
        return True
    return False


def _resolve_allowed_change_path(project_root: Path, raw_path: str) -> tuple[Path | None, str]:
    text = (raw_path or '').strip()
    if not text:
        return None, ''
    roots = _allowed_change_roots(project_root)
    project_resolved = roots[0]
    path_obj = Path(text)
    if path_obj.is_absolute():
        try:
            candidate = path_obj.resolve()
        except Exception:
            return None, text
        source_text = text
    else:
        rel = text.lstrip('./')
        base_root = project_resolved
        if _prefer_reference_repo_for_relative_path(project_root, rel):
            ref_root = _reference_repo_allowed_root(project_root)
            if ref_root:
                base_root = ref_root
        try:
            candidate = (base_root / rel).resolve()
        except Exception:
            return None, rel
        source_text = rel
    for root in roots:
        try:
            rel_path = candidate.relative_to(root)
        except ValueError:
            continue
        rel_text = str(rel_path)
        if any(part in {'.coder', '.git', 'Coder', 'Verifier', '.claude', '.codex'} for part in rel_path.parts):
            return None, str(candidate) if root != project_resolved else rel_text
        display = str(candidate) if root != project_resolved else rel_text
        return candidate, display
    return None, source_text


def _extract_focus_paths(project_root: Path, coder_json: dict | None) -> list[str]:
    if not coder_json:
        return []
    focus: list[str] = []
    for bucket in ('file_writes', 'file_patches', 'file_appends'):
        for item in coder_json.get(bucket) or []:
            if not isinstance(item, dict):
                continue
            candidate_path, candidate = _resolve_allowed_change_path(project_root, str(item.get('path') or ''))
            if not candidate_path or not candidate:
                continue
            if candidate not in focus:
                focus.append(candidate)
    for raw_file in coder_json.get('file_deletes') or []:
        candidate_path, candidate = _resolve_allowed_change_path(project_root, str(raw_file or ''))
        if not candidate_path or not candidate:
            continue
        if candidate not in focus:
            focus.append(candidate)
    for change in coder_json.get('changes') or []:
        if not isinstance(change, str):
            continue
        candidate = ''
        stripped = change.strip()
        match = re.search(r'(?:created|modified|deleted|updated|added)\s+([^\s,]+)', stripped, flags=re.I)
        if match:
            candidate = match.group(1)
        elif ':' in stripped:
            candidate = stripped.split(':', 1)[0].strip()
        else:
            generic = re.search(r'([A-Za-z0-9_./-]+\.[A-Za-z0-9_]+)', stripped)
            if generic:
                candidate = generic.group(1)
        if not candidate:
            continue
        path, rel_text = _resolve_allowed_change_path(project_root, candidate)
        if not path or not path.exists() or not path.is_file():
            continue
        if rel_text not in focus:
            focus.append(rel_text)
    return focus


def _extract_dispatch_focus_paths(project_root: Path, dispatch: dict) -> list[str]:
    texts: list[str] = [
        str(dispatch.get('goal') or ''),
        str(dispatch.get('coder_prompt') or ''),
    ]
    texts.extend(str(item) for item in (dispatch.get('verifier_focus') or []))
    texts.extend(str(item) for item in (dispatch.get('done_when') or []))
    combined = '\n'.join(texts)
    candidates = re.findall(r'(/?[A-Za-z0-9_./-]+\.[A-Za-z0-9_]+)', combined)
    focus: list[str] = []
    for candidate in candidates:
        path, rel_text = _resolve_allowed_change_path(project_root, candidate)
        if path and path.exists() and path.is_file() and rel_text not in focus:
            focus.append(rel_text)
    return focus


def _is_protocol_plan_file(path: str) -> bool:
    text = str(path or '').strip()
    return text == 'Projekt-Plan.md' or text.startswith('Projekt-Plan-')


def _is_protocol_append_only_review(project_root: Path, coder_json: dict | None) -> bool:
    if not isinstance(coder_json, dict):
        return False
    focus_paths = _extract_focus_paths(project_root, coder_json)
    if not focus_paths or not all(_is_protocol_plan_file(path) for path in focus_paths):
        return False
    if coder_json.get('mkdirs') or coder_json.get('file_writes') or coder_json.get('file_patches') or coder_json.get('file_deletes'):
        return False
    appends = coder_json.get('file_appends') or []
    return bool(appends)


def _protocol_append_preview(coder_json: dict | None, limit: int = 1200) -> str:
    if not isinstance(coder_json, dict):
        return '(kein append-only Protokollblock vorhanden)'
    blocks: list[str] = []
    for item in coder_json.get('file_appends') or []:
        if not isinstance(item, dict):
            continue
        path = str(item.get('path') or '').strip().lstrip('./')
        if not _is_protocol_plan_file(path):
            continue
        content = str(item.get('content') or '').strip()
        if not content:
            continue
        blocks.append(f"### {path}\n{content}")
    if not blocks:
        return '(kein append-only Protokollblock vorhanden)'
    return _trim_text('\n\n'.join(blocks), limit)


def _coder_dispatch_guidance(roles: dict) -> str:
    coder_name = str(roles.get('coder') or '').strip().lower()
    mode = agent_execution_mode(coder_name) if coder_name else ''
    if mode == 'api_structured_coder':
        return (
            "API-CODER-HINWEIS:\n"
            f"- Der aktive Coder `{coder_name}` arbeitet als strukturierter API-Coder ohne direkten Workspace-Zugriff.\n"
            "- Formuliere deshalb nur kleine, klar begrenzte Pakete.\n"
            "- Bevorzuge maximal 1 Kernmodul plus hoechstens 1 zugehoerige Testdatei in einem Loop.\n"
            "- Wenn ein groesseres Ziel ansteht, zerlege es in mehrere explizite Teilschritte statt ein breites Gesamtpaket zu dispatchen.\n"
            "- Fuer Textkorrekturen oder Protokolle: immer die konkrete Zieldatei und den relevanten Abschnitt benennen.\n"
            "- Fuer append-only Protokolle oder Logs: formuliere den Auftrag so, dass der Coder einen reinen Dateianhang liefern kann, statt historische Textbloecke zu patchen.\n\n"
        )
    return ''


def _protocol_dispatch_guidance() -> str:
    return (
        "APPEND-ONLY-PROTOKOLLHINWEIS:\n"
        "- `Projekt-Plan.md` und `Projekt-Plan-*.md` sind historische Protokolle und werden nicht bereinigt, umgeschrieben oder gekuerzt.\n"
        "- Wenn dort ein Widerspruch auftaucht, dispatch nur eine neue klarstellende Ergaenzung am Dateiende.\n"
        "- Niemals historische rohe Agent-Prompts, JSON-Bloecke oder alte Logeintraege umschreiben lassen.\n\n"
    )


def _api_coder_timeout(base_timeout: int, prompt: str) -> int:
    timeout = max(60, int(base_timeout or 60))
    prompt_text = prompt or ''
    lowered = prompt_text.lower()
    length = len(prompt_text)
    if (
        ('/opt/code-coder' in lowered or 'produkt-repo' in lowered or 'referenz-repo' in lowered)
        and ('src/' in lowered or 'tests/' in lowered or 'implementiere' in lowered or 'resolver-modul' in lowered)
    ):
        return max(timeout, 360)
    if length >= 4500:
        return max(timeout, 270)
    if length >= 3600:
        return max(timeout, 240)
    return timeout


def workspace_snapshot_text(project_root: Path, limit: int = 12, preview_bytes: int = 160, preferred_paths: list[str] | None = None) -> str:
    rows: list[str] = []
    skip_roots = {'.coder', 'Coder', 'Verifier', '.git', '.claude', '.codex', '__pycache__', '.pytest_cache', '.mypy_cache'}
    seen: set[str] = set()

    def add_path(path: Path) -> None:
        nonlocal rows
        try:
            rel = path.relative_to(project_root)
        except ValueError:
            return
        rel_text = str(rel)
        if rel_text in seen:
            return
        if not rel.parts or not path.is_file():
            return
        if any(part in skip_roots for part in rel.parts):
            return
        if path.suffix in {'.pyc', '.pyo', '.so', '.o', '.a', '.bin'}:
            return
        if not _is_previewable_text_file(path):
            return
        snippet = path.read_text(encoding='utf-8', errors='ignore')[:preview_bytes].replace('\n', '\\n')
        rows.append(f'- {rel} | {snippet}')
        seen.add(rel_text)

    for rel_text in preferred_paths or []:
        path = (project_root / rel_text).resolve()
        if path.exists():
            add_path(path)
        if len(rows) >= limit:
            break

    for path in sorted(project_root.rglob('*')):
        add_path(path)
        if len(rows) >= limit:
            break
    return '\n'.join(rows) if rows else '(keine Projektdateien gefunden)'


def _requirements_sources(project_root: Path) -> list[Path]:
    return [
        project_root / '.coder' / 'REQUIREMENTS.md',
        project_root / 'Projekt.md',
    ]


def _requirements_excerpt(project_root: Path, limit: int = 6000) -> str:
    parts: list[str] = []
    for path in _requirements_sources(project_root):
        if not path.exists() or not path.is_file():
            continue
        parts.append(path.read_text(encoding='utf-8', errors='ignore'))
    return _trim_text('\n\n'.join(parts), limit)


def _install_root() -> Path:
    preferred = Path('/opt/code-coder')
    if preferred.exists():
        return preferred
    return Path(__file__).resolve().parents[2]


def _resolved_install_root() -> Path:
    try:
        from .. import orchestrator as orchestrator_mod

        external = getattr(orchestrator_mod, '_install_root', None)
        if callable(external) and external is not _install_root:
            resolved = external()
            if isinstance(resolved, Path):
                return resolved
            return Path(str(resolved))
    except Exception:
        pass
    return _install_root()


def reference_repo_root(project_root: Path) -> Path | None:
    install_root = _resolved_install_root().resolve()
    try:
        if install_root == project_root.resolve():
            return None
    except Exception:
        return None
    text = _requirements_excerpt(project_root, limit=4000).lower()
    if 'code-coder' not in text:
        return None
    if not install_root.exists() or not (install_root / 'coder' / 'orchestrator.py').exists():
        return None
    return install_root


def reference_repo_context_text(project_root: Path, *, compact: bool = False) -> str:
    ref_root = reference_repo_root(project_root)
    if not ref_root:
        return ''
    preferred_paths = [
        'coder/orchestrator.py',
        'coder/adapters.py',
        'coder/tui.py',
        'coder/config.py',
        'README.md',
        'VERSION',
        'tests/test_orchestrator.py',
        'tests/test_adapters.py',
    ]
    snapshot = workspace_snapshot_text(
        ref_root,
        limit=6 if compact else 10,
        preview_bytes=90 if compact else 140,
        preferred_paths=preferred_paths,
    )
    lines = [
        f"Produkt-Repo: {ref_root}",
        "Nutze dieses Repo als bestehende Code-Coder-Codebasis fuer Produktanalyse und Erweiterungen.",
        "Die lokalen Workspace-Verzeichnisse `.coder/`, `Coder/` und `Verifier/` sind Orchestrierungs-/Laufzeit-Artefakte und kein Produktcode, sofern der Loop sie nicht explizit als Ziel nennt.",
        "Wenn du bestehende Module, Entrypoints, Tests, CLI/TUI oder Integrationspunkte beschreiben sollst, beziehe dich primaer auf das Produkt-Repo oben.",
        f"Repo-Snapshot:\n{snapshot}",
    ]
    return _trim_text('\n'.join(lines), 900 if compact else 1800)


def focused_file_status_text(project_root: Path, paths: list[str], limit: int = 8) -> str:
    if not paths:
        return '(keine Fokus-Dateien erkannt)'
    rows: list[str] = []
    for rel_text in paths[:limit]:
        path, display = _resolve_allowed_change_path(project_root, rel_text)
        if not path:
            continue
        if path.exists() and path.is_file():
            try:
                size = path.stat().st_size
            except Exception:
                size = 0
            rows.append(f'- {display} | exists=yes | size={size}')
        else:
            rows.append(f'- {display} | exists=no')
    return '\n'.join(rows) if rows else '(keine Fokus-Dateien erkannt)'


def _prefer_tail_focus_context(path: Path, content: str, per_file_chars: int) -> bool:
    name = path.name.lower()
    if name == 'projekt-plan.md' or name.startswith('projekt-plan-'):
        return True
    if name.endswith('.log') or name.endswith('.jsonl'):
        return True
    return len(content) > (per_file_chars * 2)


def _structured_focus_hints(project_root: Path, coder_json: dict | None, rel_text: str, *, compact: bool = False) -> str:
    if not isinstance(coder_json, dict):
        return ''
    rel = rel_text.strip()
    hints: list[str] = []
    for item in coder_json.get('file_patches') or []:
        if not isinstance(item, dict):
            continue
        _, path = _resolve_allowed_change_path(project_root, str(item.get('path') or ''))
        if path != rel:
            continue
        search = _trim_text(str(item.get('search') or ''), 180 if compact else 420)
        replace = _trim_text(str(item.get('replace') or ''), 180 if compact else 420)
        hints.append(
            "Patch-Vorhaben:\n"
            f"- search:\n{search}\n"
            f"- replace:\n{replace}"
        )
    for item in coder_json.get('file_writes') or []:
        if not isinstance(item, dict):
            continue
        _, path = _resolve_allowed_change_path(project_root, str(item.get('path') or ''))
        if path != rel:
            continue
        content = _trim_text(str(item.get('content') or ''), 220 if compact else 520)
        hints.append(
            "Write-Vorhaben:\n"
            f"- content:\n{content}"
        )
    if not hints:
        return ''
    return _trim_text('\n\n'.join(hints[:2]), 420 if compact else 900)


def focused_file_context_text(
    project_root: Path,
    paths: list[str],
    *,
    compact: bool = False,
    fallback_limit: int = 4,
    coder_json: dict | None = None,
) -> str:
    if not paths:
        return workspace_snapshot_text(
            project_root,
            limit=fallback_limit,
            preview_bytes=100 if compact else 160,
        )

    max_files = 2 if compact else 4
    max_chars = 2400 if compact else 7000
    per_file_chars = 900 if compact else 2200
    blocks: list[str] = []
    used = 0

    for rel_text in paths[:max_files]:
        path, display = _resolve_allowed_change_path(project_root, rel_text)
        if not path:
            continue
        if not path.exists() or not path.is_file():
            blocks.append(f"### {display}\n(fehlend)\n")
            continue
        if not _is_previewable_text_file(path):
            blocks.append(f"### {display}\n(nicht als Text vorschau-fähig)\n")
            continue
        content = path.read_text(encoding='utf-8', errors='ignore')
        if _prefer_tail_focus_context(path, content, per_file_chars):
            snippet = _trim_tail_text(content, per_file_chars)
        else:
            snippet = _trim_head_tail_text(content, per_file_chars)
        hint_text = _structured_focus_hints(project_root, coder_json, display, compact=compact)
        hint_block = f"HINWEIS ZUR GEPLANTEN AENDERUNG:\n{hint_text}\n\n" if hint_text else ''
        block = f"### {display}\n{hint_block}{snippet}\n"
        if used + len(block) > max_chars and blocks:
            break
        blocks.append(block)
        used += len(block)

    if len(paths) > max_files:
        rest = ', '.join(paths[max_files:max_files + 4])
        blocks.append(f"... weitere Fokus-Dateien: {rest}")
    return '\n'.join(blocks) if blocks else '(keine Fokus-Dateien lesbar)'


def compact_agent_output(parsed: dict | None, raw: str, limit: int = 1800) -> str:
    if parsed:
        return _trim_text(json.dumps(parsed, ensure_ascii=False, indent=2), limit)
    return _trim_text(raw, limit)
