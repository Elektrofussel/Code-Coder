"""M1.2: Hard JSON Schema Validation for Boss/Coder/Verifier outputs."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class OutputVerdict(Enum):
    ACCEPTED = "accepted"
    NORMALIZED = "normalized"
    REJECTED = "rejected"


class ErrorClass(Enum):
    INVALID_OUTPUT = "invalid_output"
    TIMEOUT = "timeout"
    PROVIDER_ERROR = "provider_error"
    PARTIAL_SUCCESS = "partial_success"
    UNSAFE_RESULT = "unsafe_result"
    PARSE_FAILURE = "parse_failure"


@dataclass
class ValidationResult:
    verdict: OutputVerdict
    error_class: ErrorClass | None = None
    issues: list[str] = field(default_factory=list)
    normalized: dict | None = None
    raw_input: str = ""


# ---------------------------------------------------------------------------
# Stage schemas: required fields, types, valid statuses
# ---------------------------------------------------------------------------

STAGE_SCHEMAS: dict[str, dict[str, Any]] = {
    "init": {
        "required": {
            "summary": str,
            "structure": list,
            "plan_steps": list,
        },
        "optional": ["project_name", "init_commands"],
        "valid_statuses": None,  # init has no status field
    },
    "dispatch": {
        "required": {
            "status": str,
            "summary": str,
        },
        "conditional": {
            "dispatch": ["goal", "coder_prompt", "done_when"],
        },
        "valid_statuses": {"dispatch", "done", "blocked"},
    },
    "coder": {
        "required": {
            "status": str,
            "summary": str,
        },
        "valid_statuses": {"implemented", "partial_success", "blocked"},
        "file_fields": ["file_writes", "file_patches", "file_appends", "file_deletes", "mkdirs"],
    },
    "verifier": {
        "required": {
            "status": str,
            "summary": str,
            "risk_level": str,
        },
        "valid_statuses": {"accepted", "needs_fix", "blocked"},
        "valid_risk_levels": {"low", "medium", "high"},
    },
    "review": {
        "required": {
            "status": str,
        },
        "valid_statuses": {"done", "continue", "blocked"},
    },
}


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------

def _norm_text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    s = str(value).strip()
    return s if s else default


def _norm_list(value: Any) -> list:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def _normalize_payload(stage: str, data: dict, loop: int = 0) -> dict:
    """Normalize a parsed payload to canonical form (mirrors normalize_stage_payload)."""
    out = dict(data)

    if stage == "init":
        out["summary"] = _norm_text(out.get("summary"))
        out["project_name"] = _norm_text(out.get("project_name"))
        out["structure"] = _norm_list(out.get("structure"))
        plan_steps: list[dict] = []
        for item in out.get("plan_steps") or []:
            if isinstance(item, dict):
                plan_steps.append({
                    "id": _norm_text(item.get("id") or f"S{len(plan_steps) + 1}", f"S{len(plan_steps) + 1}"),
                    "title": _norm_text(item.get("title")),
                    "goal": _norm_text(item.get("goal")),
                })
            else:
                title = _norm_text(item)
                if title:
                    plan_steps.append({"id": f"S{len(plan_steps) + 1}", "title": title, "goal": ""})
        out["plan_steps"] = [p for p in plan_steps if p.get("title")]
        out["init_commands"] = _norm_list(out.get("init_commands"))
        return out

    if stage == "dispatch":
        out["loop"] = int(out.get("loop") or loop or 0)
        status = _norm_text(out.get("status")).lower()
        if status == "accepted":
            status = "done"
        out["status"] = status
        out["summary"] = _norm_text(out.get("summary"))
        out["goal"] = _norm_text(out.get("goal"))
        out["coder_prompt"] = _norm_text(out.get("coder_prompt"))
        out["verifier_focus"] = _norm_list(out.get("verifier_focus"))
        out["done_when"] = _norm_list(out.get("done_when"))
        out["notes"] = _norm_text(out.get("notes"))
        # Dynamic scaling fields (intelligent parallel)
        rw = out.get("requested_workers")
        if rw is not None:
            try:
                out["requested_workers"] = max(1, int(rw))
            except (TypeError, ValueError):
                out.pop("requested_workers", None)
        rv = out.get("requested_verifiers")
        if rv is not None:
            try:
                out["requested_verifiers"] = max(1, int(rv))
            except (TypeError, ValueError):
                out.pop("requested_verifiers", None)
        if out.get("use_fallback_agents") is not None:
            out["use_fallback_agents"] = bool(out["use_fallback_agents"])
        wa = out.get("worker_assignment")
        if isinstance(wa, list):
            normalized_wa = []
            for item in wa:
                if isinstance(item, dict) and _norm_text(item.get("agent")):
                    normalized_wa.append({
                        "agent": _norm_text(item["agent"]).lower(),
                        "count": max(1, int(item.get("count") or 1)),
                    })
            out["worker_assignment"] = normalized_wa if normalized_wa else None
            if not normalized_wa:
                out.pop("worker_assignment", None)
        return out

    if stage == "coder":
        out["loop"] = int(out.get("loop") or loop or 0)
        status = _norm_text(out.get("status")).lower()
        if status == "partial":
            status = "partial_success"
        out["status"] = status
        out["changes"] = _norm_list(out.get("changes"))
        out["tests"] = _norm_list(out.get("tests"))
        out["summary"] = _norm_text(out.get("summary"))
        out["notes"] = _norm_text(out.get("notes"))
        out["mkdirs"] = _norm_list(out.get("mkdirs"))
        file_writes = []
        for item in out.get("file_writes") or []:
            if isinstance(item, dict) and _norm_text(item.get("path")):
                file_writes.append({"path": _norm_text(item["path"]), "content": str(item.get("content") or "")})
        out["file_writes"] = file_writes
        file_patches = []
        for item in out.get("file_patches") or []:
            if isinstance(item, dict):
                path = _norm_text(item.get("path"))
                search = str(item.get("search") or "")
                if path and search:
                    file_patches.append({"path": path, "search": search, "replace": str(item.get("replace") or "")})
        out["file_patches"] = file_patches
        file_appends = []
        for item in out.get("file_appends") or []:
            if isinstance(item, dict):
                path = _norm_text(item.get("path"))
                content = str(item.get("content") or "")
                if path and content:
                    file_appends.append({"path": path, "content": content})
        out["file_appends"] = file_appends
        out["file_deletes"] = _norm_list(out.get("file_deletes"))
        return out

    if stage == "verifier":
        out["loop"] = int(out.get("loop") or loop or 0)
        out["status"] = _norm_text(out.get("status")).lower()
        out["must_fix"] = _norm_list(out.get("must_fix"))
        out["findings"] = _norm_list(out.get("findings"))
        out["risk_level"] = _norm_text(out.get("risk_level"), "medium").lower()
        out["summary"] = _norm_text(out.get("summary"))
        return out

    if stage == "review":
        out["loop"] = int(out.get("loop") or loop or 0)
        out["status"] = _norm_text(out.get("status")).lower()
        decision = _norm_text(out.get("decision"))
        summary = _norm_text(out.get("summary"))
        out["summary"] = summary
        out["decision"] = decision or summary
        out["changes_required"] = _norm_list(out.get("changes_required"))
        out["next_goal"] = _norm_text(out.get("next_goal"))
        out["notes"] = _norm_text(out.get("notes"))
        return out

    return out


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _validate_fields(stage: str, payload: dict) -> list[str]:
    """Validate required fields and statuses (mirrors validate_stage_payload)."""
    schema = STAGE_SCHEMAS.get(stage)
    if not schema:
        return []
    issues: list[str] = []

    if stage == "init":
        if not payload.get("summary"):
            issues.append("summary missing")
        if not isinstance(payload.get("structure"), list):
            issues.append("structure invalid")
        if not isinstance(payload.get("plan_steps"), list):
            issues.append("plan_steps invalid")
        return issues

    if stage == "dispatch":
        status = str(payload.get("status") or "").lower()
        if status not in ("dispatch", "done", "blocked"):
            issues.append(f"status invalid={status}")
        if status == "dispatch":
            has_parallel = bool(payload.get("coding_tasks"))
            if not payload.get("goal"):
                issues.append("goal missing")
            if not payload.get("coder_prompt") and not has_parallel:
                issues.append("coder_prompt missing")
            if not payload.get("done_when") and not has_parallel:
                issues.append("done_when missing")
            # Validate dynamic scaling fields if present
            rw = payload.get("requested_workers")
            if rw is not None and (not isinstance(rw, int) or rw < 1):
                issues.append("requested_workers must be int >= 1")
            rv = payload.get("requested_verifiers")
            if rv is not None and (not isinstance(rv, int) or rv < 1):
                issues.append("requested_verifiers must be int >= 1")
            ufa = payload.get("use_fallback_agents")
            if ufa is not None and not isinstance(ufa, bool):
                issues.append("use_fallback_agents must be bool")
            wa = payload.get("worker_assignment")
            if wa is not None:
                if not isinstance(wa, list):
                    issues.append("worker_assignment must be list")
                else:
                    for item in wa:
                        if not isinstance(item, dict) or not item.get("agent"):
                            issues.append("worker_assignment entry must have agent field")
                            break
        if not payload.get("summary"):
            issues.append("summary missing")
        return issues

    if stage == "coder":
        status = str(payload.get("status") or "").lower()
        if status not in ("implemented", "partial_success", "blocked"):
            issues.append(f"status invalid={status}")
        structured = bool(
            payload.get("mkdirs") or payload.get("file_writes")
            or payload.get("file_patches") or payload.get("file_appends")
            or payload.get("file_deletes")
        )
        if status == "implemented" and not (payload.get("changes") or structured or payload.get("tests")):
            issues.append("implemented without changes")
        for item in payload.get("file_writes") or []:
            if not isinstance(item, dict) or not item.get("path"):
                issues.append("file_writes invalid")
                break
        for item in payload.get("file_patches") or []:
            if not isinstance(item, dict) or not item.get("path") or not item.get("search"):
                issues.append("file_patches invalid")
                break
        for item in payload.get("file_appends") or []:
            if not isinstance(item, dict) or not item.get("path") or not str(item.get("content") or ""):
                issues.append("file_appends invalid")
                break
        return issues

    if stage == "verifier":
        status = str(payload.get("status") or "").lower()
        if status not in ("accepted", "needs_fix", "blocked"):
            issues.append(f"status invalid={status}")
        if str(payload.get("risk_level") or "").lower() not in ("low", "medium", "high"):
            issues.append(f"risk_level invalid={payload.get('risk_level')}")
        if not payload.get("summary"):
            issues.append("summary missing")
        return issues

    if stage == "review":
        status = str(payload.get("status") or "").lower()
        if status not in ("done", "continue", "blocked"):
            issues.append(f"status invalid={status}")
        if not payload.get("decision") and not payload.get("summary"):
            issues.append("decision missing")
        return issues

    return issues


# ---------------------------------------------------------------------------
# classify_error – replaces _failure_kind()
# ---------------------------------------------------------------------------

def classify_error(detail: str, parsed: dict | None = None) -> ErrorClass:
    """Classify an error based on detail text and optional parsed payload."""
    if parsed and str(parsed.get("status", "")).lower() == "blocked":
        return ErrorClass.INVALID_OUTPUT
    low = str(detail or "").lower()
    if "timed out" in low or "timeout" in low:
        return ErrorClass.TIMEOUT
    if "kein parsebares json" in low or "no parseable json" in low or "parsebares json" in low:
        return ErrorClass.PARSE_FAILURE
    if "http=" in low or "unauthorized" in low or "forbidden" in low or "missing api key" in low:
        return ErrorClass.PROVIDER_ERROR
    return ErrorClass.INVALID_OUTPUT


# ---------------------------------------------------------------------------
# is_safe_payload – path traversal & dangerous path checks
# ---------------------------------------------------------------------------

_DANGEROUS_PATHS = frozenset({
    "/", "/etc", "/etc/passwd", "/etc/shadow",
    "/bin", "/sbin", "/usr", "/usr/bin", "/usr/sbin",
    "/boot", "/dev", "/proc", "/sys",
})


def is_safe_payload(stage: str, payload: dict, project_root: str | None = None) -> list[str]:
    """Check for path traversal and dangerous paths. Returns list of issues (empty = safe)."""
    issues: list[str] = []
    if stage != "coder":
        return issues

    def _check_path(p: str, field_name: str) -> None:
        if ".." in p.split(os.sep) or "../" in p:
            issues.append(f"{field_name}: path traversal in '{p}'")
        if project_root and os.path.isabs(p):
            from pathlib import Path as _Path
            try:
                resolved = _Path(p).resolve()
                root = _Path(project_root).resolve()
                resolved.relative_to(root)
            except ValueError:
                issues.append(f"{field_name}: path outside project root '{p}'")
        clean = os.path.normpath(p) if os.path.isabs(p) else p
        if clean in _DANGEROUS_PATHS:
            issues.append(f"{field_name}: dangerous path '{p}'")

    for item in payload.get("file_writes") or []:
        if isinstance(item, dict) and item.get("path"):
            _check_path(str(item["path"]), "file_writes")

    for item in payload.get("file_patches") or []:
        if isinstance(item, dict) and item.get("path"):
            _check_path(str(item["path"]), "file_patches")

    for item in payload.get("file_appends") or []:
        if isinstance(item, dict) and item.get("path"):
            _check_path(str(item["path"]), "file_appends")

    for p in payload.get("file_deletes") or []:
        p_str = str(p).strip()
        if p_str:
            _check_path(p_str, "file_deletes")

    return issues


# ---------------------------------------------------------------------------
# validate_output – main entry point
# ---------------------------------------------------------------------------

from .json_utils import extract_json

def validate_output(stage: str, raw_text: str, loop: int = 0) -> ValidationResult:
    """Extract JSON from raw text, normalize, validate, and return a ValidationResult."""
    parsed = extract_json(raw_text)
    if parsed is None:
        return ValidationResult(
            verdict=OutputVerdict.REJECTED,
            error_class=ErrorClass.PARSE_FAILURE,
            issues=["no parseable json"],
            normalized=None,
            raw_input=raw_text,
        )

    # Normalize
    normalized = _normalize_payload(stage, parsed, loop=loop)
    if normalized is None:
        return ValidationResult(
            verdict=OutputVerdict.REJECTED,
            error_class=ErrorClass.INVALID_OUTPUT,
            issues=["normalization failed"],
            normalized=None,
            raw_input=raw_text,
        )

    # Check if normalization changed anything
    was_normalized = normalized != parsed

    # Validate
    issues = _validate_fields(stage, normalized)

    # Safety check for coder stage
    safety_issues = is_safe_payload(stage, normalized)
    if safety_issues:
        issues.extend(safety_issues)
        return ValidationResult(
            verdict=OutputVerdict.REJECTED,
            error_class=ErrorClass.UNSAFE_RESULT,
            issues=issues,
            normalized=normalized,
            raw_input=raw_text,
        )

    if issues:
        return ValidationResult(
            verdict=OutputVerdict.REJECTED,
            error_class=ErrorClass.INVALID_OUTPUT,
            issues=issues,
            normalized=normalized,
            raw_input=raw_text,
        )

    verdict = OutputVerdict.NORMALIZED if was_normalized else OutputVerdict.ACCEPTED
    return ValidationResult(
        verdict=verdict,
        error_class=None,
        issues=[],
        normalized=normalized,
        raw_input=raw_text,
    )
