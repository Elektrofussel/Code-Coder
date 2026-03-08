from __future__ import annotations
import re
from pathlib import Path


def slugify(name: str) -> str:
    s = name.strip().lower()
    s = re.sub(r'\.[a-z0-9]+$', '', s)
    s = re.sub(r'[^a-z0-9]+', '-', s).strip('-')
    return s or 'projekt'


def create_project_tree(base_root: Path, project_file: Path, project_name_override: str | None = None) -> dict:
    project_name = slugify(project_name_override) if project_name_override else slugify(project_file.name)
    root = base_root / project_name
    coder_dir = root / 'Coder'
    verifier_dir = root / 'Verifier'
    root.mkdir(parents=True, exist_ok=True)
    coder_dir.mkdir(parents=True, exist_ok=True)
    verifier_dir.mkdir(parents=True, exist_ok=True)
    return {
        'projectRoot': root,
        'coderDir': coder_dir,
        'verifierDir': verifier_dir,
        'slug': project_name,
    }
