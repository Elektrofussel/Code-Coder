from __future__ import annotations

import json
import re


def _extract_balanced_object(text: str) -> str | None:
    depth = 0
    in_string = False
    escape = False
    start: int | None = None
    for idx, ch in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif ch == '\\':
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == '{':
            if depth == 0:
                start = idx
            depth += 1
        elif ch == '}':
            if depth == 0:
                continue
            depth -= 1
            if depth == 0 and start is not None:
                return text[start : idx + 1]
    return None


def _repair_jsonish(text: str) -> str:
    out: list[str] = []
    in_string = False
    escape = False
    for ch in text:
        if in_string:
            if escape:
                out.append(ch)
                escape = False
                continue
            if ch == '\\':
                out.append(ch)
                escape = True
                continue
            if ch == '"':
                out.append(ch)
                in_string = False
                continue
            if ch == '\n':
                out.append('\\n')
                continue
            if ch == '\r':
                out.append('\\r')
                continue
            if ch == '\t':
                out.append('\\t')
                continue
            if ch == '\x00':
                continue
            out.append(ch)
            continue
        if ch == '"':
            in_string = True
        out.append(ch)
    return ''.join(out)


def extract_json(text: str) -> dict | None:
    candidates: list[str] = []
    fenced = re.search(r"```json\s*(.*?)```", text, flags=re.S | re.I)
    if fenced and fenced.group(1).strip():
        candidates.append(fenced.group(1).strip())
    stripped = text.strip()
    if stripped:
        candidates.append(stripped)
    balanced = _extract_balanced_object(stripped)
    if balanced:
        candidates.append(balanced)
    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        variants = [candidate]
        candidate_balanced = _extract_balanced_object(candidate)
        if candidate_balanced and candidate_balanced not in variants:
            variants.append(candidate_balanced)
        repaired = _repair_jsonish(candidate)
        if repaired not in variants:
            variants.append(repaired)
        if candidate_balanced:
            repaired_balanced = _repair_jsonish(candidate_balanced)
            if repaired_balanced not in variants:
                variants.append(repaired_balanced)
        for variant in variants:
            try:
                return json.loads(variant)
            except (json.JSONDecodeError, ValueError, TypeError):
                continue
    return None
