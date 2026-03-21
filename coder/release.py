from __future__ import annotations

from pathlib import Path

try:
    APP_VERSION = (Path(__file__).resolve().parents[1] / 'VERSION').read_text(
        encoding='utf-8',
        errors='ignore',
    ).strip() or '0.0.0'
except Exception:
    APP_VERSION = '0.0.0'
CONFIG_VERSION = 2
STATE_VERSION = 1


def version_tuple(value: str) -> tuple[int, int, int]:
    raw = (value or '0.0.0').strip().split('.')
    parts = []
    for item in raw[:3]:
        try:
            parts.append(int(item))
        except Exception:
            parts.append(0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def is_prerelease(version: str) -> bool:
    return any(token in (version or '').lower() for token in ('alpha', 'beta', 'rc'))
