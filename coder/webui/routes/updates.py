"""Updates API routes for Code-Coder WebUI.

Provides endpoints for checking and installing updates for code-coder,
agents, and the WebUI itself.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Generator

from flask import Blueprint, jsonify, request, Response

from ...release import APP_VERSION, version_tuple
from ...provider_matrix import AGENT_CATALOG
from ...config import load_cfg
from .. import config as webui_config
from ..server import sse_stream

bp = Blueprint("updates", __name__, url_prefix="/api/updates")

def _find_repo_root() -> Path:
    """Find the actual git repo root by walking up from __file__."""
    # Check env var override first
    if env_path := os.environ.get("CODER_REPO_PATH"):
        p = Path(env_path)
        if p.is_dir():
            return p
    # Walk up looking for .git or install-coder.sh marker
    candidate = Path(__file__).resolve()
    for _ in range(8):
        candidate = candidate.parent
        if (candidate / ".git").exists() or (candidate / "install-coder.sh").exists():
            return candidate
    # Fallback: parents[4] of this file
    return Path(__file__).resolve().parents[4]


# Path to this repository
REPO_PATH = _find_repo_root()
INSTALL_SCRIPT = REPO_PATH / "install-coder.sh"
UPDATE_LOCK_FILE = webui_config.DATA_DIR / "update.lock"
LAST_UPDATE_FILE = webui_config.DATA_DIR / "last_update.json"
RELEASE_ARTIFACTS_DIR = webui_config.DATA_DIR / "releases"
UPDATE_LOCK_MAX_AGE_SECONDS = 1800
IGNORED_LOCAL_CHANGE_PATHS = {
    ".webui_installed",
}

# Transaction state management
_transaction_state: dict[str, Any] = {}


def _ensure_release_artifacts_dir() -> None:
    """Ensure the release artifacts directory exists."""
    RELEASE_ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)


def _get_update_branch() -> str:
    """Return the currently checked out branch, defaulting to ``main``."""
    rc, stdout, _ = _run_command(
        ["git", "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=REPO_PATH,
        timeout=15,
    )
    branch = stdout.strip() if rc == 0 else ""
    if not branch or branch == "HEAD":
        return "main"
    return branch


def _get_current_head() -> str:
    """Return the current HEAD commit SHA or an empty string on failure."""
    rc, stdout, _ = _run_command(
        ["git", "rev-parse", "HEAD"],
        cwd=REPO_PATH,
        timeout=15,
    )
    return stdout.strip() if rc == 0 else ""


def _get_commit_info(commit: str) -> dict[str, Any]:
    """Get detailed info about a commit."""
    rc, stdout, _ = _run_command(
        ["git", "show", "--format=%H|%ci|%s", "--no-patch", commit],
        cwd=REPO_PATH,
        timeout=15,
    )
    if rc != 0 or not stdout.strip():
        return {"commit": commit, "error": "Failed to get commit info"}
    
    parts = stdout.strip().split("|", 2)
    return {
        "commit": parts[0] if len(parts) > 0 else commit,
        "date": parts[1] if len(parts) > 1 else "",
        "subject": parts[2] if len(parts) > 2 else "",
    }


def _get_commit_diff_stat(commit1: str, commit2: str) -> dict[str, Any]:
    """Get diff statistics between two commits."""
    rc, stdout, _ = _run_command(
        ["git", "diff", "--stat", commit1, commit2],
        cwd=REPO_PATH,
        timeout=30,
    )
    if rc != 0:
        return {"error": "Failed to get diff stat"}
    
    lines = stdout.strip().split("\n")
    files_changed = len([l for l in lines if "|" in l])
    
    # Parse summary line (last line)
    summary = lines[-1] if lines else ""
    insertions = 0
    deletions = 0
    
    if "insertion" in summary:
        import re
        match = re.search(r'(\d+) insertion', summary)
        if match:
            insertions = int(match.group(1))
    if "deletion" in summary:
        import re
        match = re.search(r'(\d+) deletion', summary)
        if match:
            deletions = int(match.group(1))
    
    return {
        "files_changed": files_changed,
        "insertions": insertions,
        "deletions": deletions,
        "summary": summary,
    }


def _write_last_update_state(state: dict[str, Any]) -> None:
    """Persist the latest update state for diagnostics and rollback hints."""
    LAST_UPDATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    LAST_UPDATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True))


def _read_last_update_state() -> dict[str, Any] | None:
    """Return the persisted update state if present."""
    if not LAST_UPDATE_FILE.exists():
        return None
    try:
        return json.loads(LAST_UPDATE_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        return {
            "status": "unknown",
            "error": f"Failed to parse {LAST_UPDATE_FILE.name}",
        }


def _read_update_lock() -> dict[str, Any] | None:
    """Return the current update lock payload if it exists."""
    if not UPDATE_LOCK_FILE.exists():
        return None
    try:
        return json.loads(UPDATE_LOCK_FILE.read_text())
    except (json.JSONDecodeError, OSError):
        return {"status": "invalid"}


def _pid_is_alive(pid: int) -> bool:
    """Check whether a process is still alive."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _clear_stale_update_lock() -> dict[str, Any] | None:
    """Remove an abandoned update lock and return the stale payload."""
    lock_data = _read_update_lock()
    if not lock_data:
        return None

    pid = lock_data.get("pid")
    started_at = float(lock_data.get("started_at", 0) or 0)
    age = time.time() - started_at if started_at else UPDATE_LOCK_MAX_AGE_SECONDS + 1
    pid_alive = isinstance(pid, int) and _pid_is_alive(pid)

    if lock_data.get("status") == "invalid" or not pid_alive or age > UPDATE_LOCK_MAX_AGE_SECONDS:
        UPDATE_LOCK_FILE.unlink(missing_ok=True)
        return {
            "pid": pid,
            "started_at": started_at,
            "age_seconds": int(age),
            "pid_alive": pid_alive,
        }

    return None


def _get_stash_details(stash_ref: str) -> dict[str, Any]:
    """Get detailed information about a stash."""
    # Get stash show (file list)
    rc, files_stdout, _ = _run_command(
        ["git", "stash", "show", "--name-only", stash_ref],
        cwd=REPO_PATH,
        timeout=15,
    )
    files = [f.strip() for f in files_stdout.split("\n") if f.strip()] if rc == 0 else []
    
    # Get stash stat (changes summary)
    rc, stat_stdout, _ = _run_command(
        ["git", "stash", "show", stash_ref],
        cwd=REPO_PATH,
        timeout=15,
    )
    stat = stat_stdout.strip() if rc == 0 else ""
    
    return {
        "ref": stash_ref,
        "files": files,
        "file_count": len(files),
        "stat": stat,
    }


def _get_stash_diff(stash_ref: str) -> str:
    """Get the diff content of a stash."""
    rc, stdout, stderr = _run_command(
        ["git", "stash", "show", "-p", stash_ref],
        cwd=REPO_PATH,
        timeout=30,
    )
    if rc != 0:
        return f"Error: {stderr}"
    return stdout


def _get_recent_stashes(limit: int = 10) -> list[dict[str, Any]]:
    """Return recent git stash entries for maintenance visibility."""
    rc, stdout, _ = _run_command(
        ["git", "stash", "list", f"--max-count={limit}", "--pretty=format:%gd|%ct|%s"],
        cwd=REPO_PATH,
        timeout=30,
    )
    if rc != 0:
        return []

    stashes: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        if not line or "|" not in line:
            continue
        parts = line.split("|", 2)
        ref = parts[0].strip() if len(parts) > 0 else ""
        timestamp = parts[1].strip() if len(parts) > 1 else ""
        message = parts[2].strip() if len(parts) > 2 else ""
        
        stash_info = {
            "ref": ref,
            "timestamp": timestamp,
            "message": message,
            "is_update_stash": message.startswith("webui-update-"),
        }
        
        # Add details for update stashes
        if stash_info["is_update_stash"]:
            stash_info["details"] = _get_stash_details(ref)
        
        stashes.append(stash_info)
    
    return stashes


def _compare_stashes(stash1: str, stash2: str) -> dict[str, Any]:
    """Compare two stashes and show differences."""
    details1 = _get_stash_details(stash1)
    details2 = _get_stash_details(stash2)
    
    files1 = set(details1.get("files", []))
    files2 = set(details2.get("files", []))
    
    return {
        "stash1": stash1,
        "stash2": stash2,
        "files_only_in_stash1": list(files1 - files2),
        "files_only_in_stash2": list(files2 - files1),
        "files_in_both": list(files1 & files2),
        "stash1_file_count": len(files1),
        "stash2_file_count": len(files2),
    }


def _has_meaningful_local_changes() -> bool:
    """Return whether the checkout has meaningful local git changes.

    Installer/runtime marker files inside the repo should not make the WebUI
    appear dirty or block updates on an otherwise clean host.
    """
    _, status_output, _ = _run_command(
        ["git", "status", "--porcelain"],
        cwd=REPO_PATH,
        timeout=30,
    )
    for raw_line in status_output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        path = line[3:] if len(line) > 3 else line
        if " -> " in path:
            path = path.split(" -> ", 1)[1]
        if path in IGNORED_LOCAL_CHANGE_PATHS:
            continue
        return True
    return False


def _get_deploy_drift() -> dict[str, Any]:
    """Analyze deploy drift between current state and remote."""
    branch = _get_update_branch()
    head = _get_current_head()
    
    # Get commits that are local-only (not on remote)
    rc, local_commits, _ = _run_command(
        ["git", "log", f"origin/{branch}..HEAD", "--oneline"],
        cwd=REPO_PATH,
        timeout=15,
    )
    
    # Get commits that are remote-only (not local)
    rc2, remote_commits, _ = _run_command(
        ["git", "log", f"HEAD..origin/{branch}", "--oneline"],
        cwd=REPO_PATH,
        timeout=15,
    )
    
    # Check for uncommitted changes
    has_uncommitted = _has_meaningful_local_changes()
    
    # Get untracked files
    rc3, untracked, _ = _run_command(
        ["git", "ls-files", "--others", "--exclude-standard"],
        cwd=REPO_PATH,
        timeout=15,
    )
    untracked_files = [f.strip() for f in untracked.split("\n") if f.strip()] if rc3 == 0 else []
    
    local_commits_list = [c.strip() for c in local_commits.split("\n") if c.strip()] if rc == 0 else []
    remote_commits_list = [c.strip() for c in remote_commits.split("\n") if c.strip()] if rc2 == 0 else []
    
    return {
        "current_branch": branch,
        "current_commit": head,
        "current_commit_info": _get_commit_info(head),
        "commits_ahead": len(local_commits_list),
        "commits_behind": len(remote_commits_list),
        "local_commits": local_commits_list[:20],  # Limit to 20
        "remote_commits": remote_commits_list[:20],  # Limit to 20
        "has_uncommitted_changes": has_uncommitted,
        "untracked_files": untracked_files[:50],  # Limit to 50
        "untracked_file_count": len(untracked_files),
        "is_drifted": len(local_commits_list) > 0 or has_uncommitted or len(untracked_files) > 0,
    }


def _get_projects_file_summary() -> dict[str, Any]:
    """Summarize the persisted project registry file."""
    projects_file = webui_config.PROJECTS_FILE
    summary: dict[str, Any] = {
        "path": str(projects_file),
        "exists": projects_file.exists(),
    }
    if not projects_file.exists():
        summary.update({"project_count": 0, "active_project_id": None})
        return summary

    try:
        data = json.loads(projects_file.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        summary["error"] = str(exc)
        return summary

    projects = data.get("projects", [])
    summary.update({
        "project_count": len(projects),
        "active_project_id": data.get("activeProjectId"),
        "size_bytes": projects_file.stat().st_size,
    })
    return summary


def _build_maintenance_snapshot() -> dict[str, Any]:
    """Build maintenance metadata for stashes and persisted workspace data."""
    stashes = _get_recent_stashes()
    update_lock = _read_update_lock()
    drift = _get_deploy_drift()
    return {
        "recent_stashes": stashes,
        "stash_count": len(stashes),
        "update_lock": update_lock,
        "deploy_drift": drift,
        "projects_file": _get_projects_file_summary(),
    }


def _get_latest_stash_ref() -> str | None:
    """Return the newest stash ref for the repo checkout."""
    rc, stdout, _ = _run_command(
        ["git", "stash", "list", "--max-count=1", "--pretty=format:%gd"],
        cwd=REPO_PATH,
        timeout=30,
    )
    if rc != 0 or not stdout.strip():
        return None
    return stdout.strip().splitlines()[0].strip()


def _restore_update_state(pre_update_commit: str, stash_ref: str | None) -> dict[str, Any]:
    """Attempt to restore the checkout after a failed update."""
    result: dict[str, Any] = {
        "rolled_back": False,
        "restored_stash": False,
        "stash_ref": stash_ref,
    }

    current_head = _get_current_head()
    if pre_update_commit and current_head and current_head != pre_update_commit:
        rc, stdout, stderr = _run_command(
            ["git", "reset", "--hard", pre_update_commit],
            cwd=REPO_PATH,
            timeout=120,
        )
        result["rolled_back"] = rc == 0
        result["rollback_output"] = (stdout or stderr).strip()

    if stash_ref:
        rc, stdout, stderr = _run_command(
            ["git", "stash", "apply", "--index", stash_ref],
            cwd=REPO_PATH,
            timeout=120,
        )
        result["restored_stash"] = rc == 0
        result["stash_restore_output"] = (stdout or stderr).strip()

    return result


def _prune_update_stashes(keep: int = 3) -> dict[str, Any]:
    """Drop older update-created stash entries while keeping the newest ones."""
    rc, stdout, stderr = _run_command(
        ["git", "stash", "list", "--pretty=format:%gd|%s"],
        cwd=REPO_PATH,
        timeout=30,
    )
    if rc != 0:
        return {
            "success": False,
            "error": stderr or "Failed to list stashes",
            "dropped": [],
            "kept": [],
        }

    update_entries: list[tuple[str, str]] = []
    for line in stdout.splitlines():
        if "|" not in line:
            continue
        ref, message = (line.split("|", 1) + ["", ""])[:2]
        if message.strip().startswith("webui-update-"):
            update_entries.append((ref.strip(), message.strip()))

    kept = [ref for ref, _ in update_entries[:keep]]
    to_drop = [ref for ref, _ in update_entries[keep:]]
    dropped: list[str] = []
    errors: list[dict[str, str]] = []

    for ref in reversed(to_drop):
        drop_rc, drop_stdout, drop_stderr = _run_command(
            ["git", "stash", "drop", ref],
            cwd=REPO_PATH,
            timeout=30,
        )
        if drop_rc == 0:
            dropped.append(ref)
        else:
            errors.append({
                "ref": ref,
                "error": (drop_stderr or drop_stdout).strip(),
            })

    return {
        "success": not errors,
        "dropped": dropped,
        "kept": kept,
        "errors": errors,
    }


def _delete_stash(stash_ref: str) -> dict[str, Any]:
    """Delete a specific stash."""
    rc, stdout, stderr = _run_command(
        ["git", "stash", "drop", stash_ref],
        cwd=REPO_PATH,
        timeout=30,
    )
    if rc == 0:
        return {"success": True, "message": f"Stash {stash_ref} deleted"}
    return {"success": False, "error": stderr or stdout}


def _get_unmerged_files() -> list[str]:
    """Get list of files with unmerged paths (merge conflicts)."""
    rc, stdout, _ = _run_command(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=U"],
        cwd=REPO_PATH,
        timeout=30,
    )
    if rc == 0 and stdout.strip():
        return [f.strip() for f in stdout.strip().split("\n") if f.strip()]
    return []


def _apply_stash(stash_ref: str, delete_after: bool = False) -> dict[str, Any]:
    """Apply a stash to the working directory."""
    # Check for unmerged paths first - these would cause "could not write index" error
    unmerged_files = _get_unmerged_files()
    if unmerged_files:
        # Reset unmerged files to resolve the conflict state
        for file_path in unmerged_files:
            _run_command(
                ["git", "reset", "HEAD", "--", file_path],
                cwd=REPO_PATH,
                timeout=30,
            )
        # Also discard any local changes in these files
        _run_command(
            ["git", "checkout", "--"] + unmerged_files,
            cwd=REPO_PATH,
            timeout=30,
        )
    
    rc, stdout, stderr = _run_command(
        ["git", "stash", "apply", stash_ref],
        cwd=REPO_PATH,
        timeout=60,
    )
    if rc != 0:
        return {"success": False, "error": stderr or stdout}
    
    result = {
        "success": True,
        "message": f"Stash {stash_ref} applied",
        "output": stdout.strip(),
    }
    
    if delete_after:
        drop_result = _delete_stash(stash_ref)
        result["deleted"] = drop_result["success"]
    
    return result


def _create_release_artifact(version: str, commit: str) -> dict[str, Any]:
    """Create a release artifact (git archive) for rollback."""
    _ensure_release_artifacts_dir()
    
    artifact_name = f"code-coder-{version}-{commit[:8]}.tar.gz"
    artifact_path = RELEASE_ARTIFACTS_DIR / artifact_name
    
    rc, stdout, stderr = _run_command(
        ["git", "archive", "--format=tar.gz", "-o", str(artifact_path), commit],
        cwd=REPO_PATH,
        timeout=60,
    )
    
    if rc == 0:
        return {
            "success": True,
            "path": str(artifact_path),
            "name": artifact_name,
            "size_bytes": artifact_path.stat().st_size if artifact_path.exists() else 0,
        }
    return {"success": False, "error": stderr or stdout}


def _list_release_artifacts() -> list[dict[str, Any]]:
    """List available release artifacts."""
    _ensure_release_artifacts_dir()
    
    artifacts = []
    for artifact in sorted(RELEASE_ARTIFACTS_DIR.glob("code-coder-*.tar.gz"), reverse=True):
        stat = artifact.stat()
        artifacts.append({
            "name": artifact.name,
            "path": str(artifact),
            "size_bytes": stat.st_size,
            "created": stat.st_mtime,
        })
    
    return artifacts


def _run_command(
    cmd: list[str],
    cwd: Path | None = None,
    check: bool = False,
    timeout: int | None = 120,
) -> tuple[int, str, str]:
    """Run a shell command safely.
    
    Args:
        cmd: Command and arguments as a list.
        cwd: Working directory for the command.
        check: Whether to raise exception on non-zero exit.
        
    Returns:
        Tuple of (returncode, stdout, stderr).
    """
    try:
        result = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            check=check,
            timeout=timeout,
        )
        return result.returncode, result.stdout, result.stderr
    except FileNotFoundError:
        return 127, "", f"Command not found: {cmd[0]}"
    except subprocess.TimeoutExpired as e:
        return 124, e.stdout or "", e.stderr or f"Command timed out after {timeout}s"
    except Exception as e:
        return 1, "", str(e)


def _get_git_remote_version() -> dict[str, Any]:
    """Check git remote for latest version information.
    
    Returns:
        Dictionary with version info from remote.
    """
    try:
        update_branch = _get_update_branch()

        # Fetch from remote without changing local state
        _, _, _ = _run_command(
            ["git", "fetch", "--tags", "origin"],
            cwd=REPO_PATH,
            timeout=120,
        )
        
        # Prefer the VERSION file on the tracked branch. Tags can be stale or
        # unrelated to the current release line on long-lived deployments.
        returncode, stdout, stderr = _run_command(
            ["git", "show", f"origin/{update_branch}:VERSION"],
            cwd=REPO_PATH,
            timeout=30,
        )
        remote_version = stdout.strip() if returncode == 0 and stdout.strip() else None

        if not remote_version:
            # Fallback to the latest reachable tag only if VERSION cannot be read.
            returncode, stdout, stderr = _run_command(
                ["git", "describe", "--tags", "--abbrev=0", f"origin/{update_branch}"],
                cwd=REPO_PATH,
                timeout=30,
            )
            remote_version = stdout.strip().lstrip("v") if returncode == 0 and stdout.strip() else None
        
        # Check for commits behind
        _, behind_output, _ = _run_command(
            ["git", "rev-list", f"HEAD..origin/{update_branch}", "--count"],
            cwd=REPO_PATH,
            timeout=30,
        )
        commits_behind = 0
        try:
            commits_behind = int(behind_output.strip())
        except (ValueError, TypeError):
            pass
        
        # Check if there are local changes
        has_local_changes = _has_meaningful_local_changes()
        
        return {
            "remote_version": remote_version or "unknown",
            "local_version": APP_VERSION,
            "branch": update_branch,
            "commits_behind": commits_behind,
            "has_local_changes": has_local_changes,
            "update_available": _is_update_available(remote_version, APP_VERSION, commits_behind),
        }
    except Exception as e:
        return {
            "error": str(e),
            "remote_version": "unknown",
            "local_version": APP_VERSION,
            "update_available": False,
        }


def _is_update_available(remote: str | None, local: str, commits_behind: int) -> bool:
    """Determine if an update is available.
    
    Args:
        remote: Remote version string.
        local: Local version string.
        commits_behind: Number of commits behind remote.
        
    Returns:
        True if an update is available.
    """
    if not remote or remote == "unknown":
        return commits_behind > 0
    
    try:
        remote_t = version_tuple(remote)
        local_t = version_tuple(local)
        return remote_t > local_t or (remote_t == local_t and commits_behind > 0)
    except Exception:
        return commits_behind > 0


def _get_agent_version(agent_name: str) -> dict[str, Any]:
    """Get installed version info for an agent.

    Args:
        agent_name: Name of the agent (e.g., 'claude', 'kimi', 'codex').

    Returns:
        Dictionary with version info.
    """
    import re
    import shutil

    catalog = AGENT_CATALOG.get(agent_name)
    
    # Wrapper/Provider-based agents: check if base binary exists
    # These agents use environment variables to configure the provider
    if catalog and catalog.provider_base_url:
        base_cmd = catalog.default_cmd
        # For Python-based wrappers
        if base_cmd in ("python3", "python"):
            # Check if the main script/wrapper exists
            if shutil.which("claude"):  # Most wrappers use claude as base
                return {
                    "installed": True,
                    "version": f"wrapper (via claude)",
                    "latest": None,
                    "update_available": False,
                }
            return {
                "installed": False,
                "version": None,
                "latest": None,
            }
        # For CLI-based wrappers (like minimax using claude)
        if shutil.which(base_cmd):
            # Get version of base command
            version_cmd = [base_cmd, "--version"]
            returncode, stdout, stderr = _run_command(version_cmd)
            if returncode == 0:
                version = stdout.strip() or stderr.strip()
                version_match = re.search(r'(\d+\.\d+(?:\.\d+)?)', version)
                parsed_version = version_match.group(1) if version_match else "installed"
                return {
                    "installed": True,
                    "version": f"{parsed_version} (wrapper)",
                    "latest": None,
                    "update_available": False,
                }
            return {
                "installed": True,
                "version": "wrapper",
                "latest": None,
                "update_available": False,
            }

    # Agents with a standard CLI --version flag
    version_cmd_map = {
        "claude": ["claude", "--version"],
        "kimi": ["kimi", "--version"],
        "codex": ["codex", "--version"],
        "gemini": ["gemini", "--version"],
        "aider": ["aider", "--version"],
    }

    cmd = version_cmd_map.get(agent_name)
    if cmd:
        returncode, stdout, stderr = _run_command(cmd)
        if returncode == 0:
            version = stdout.strip() or stderr.strip()
            version_match = re.search(r'(\d+\.\d+(?:\.\d+)?)', version)
            parsed_version = version_match.group(1) if version_match else (version[:50] or "installed")
            return {
                "installed": True,
                "version": parsed_version,
                "latest": None,
                "update_available": False,
            }

    # Check for wrapper scripts
    wrapper_scripts = {
        "minimax": ["claude-minimax", "claude-mm"],
        "openrouter": ["openrouter", "claude-openrouter"],
        "zai": ["claude-zai", "zai"],
    }
    
    candidates = wrapper_scripts.get(agent_name, [])
    for binary in candidates:
        if shutil.which(binary):
            return {
                "installed": True,
                "version": "wrapper",
                "latest": None,
                "update_available": False,
            }

    return {
        "installed": False,
        "version": None,
        "latest": None,
    }


def _get_agent_install_method(agent_name: str) -> dict[str, Any]:
    """Get installation method for an agent.
    
    Args:
        agent_name: Name of the agent.
        
    Returns:
        Dictionary with installation method info.
    """
    catalog = AGENT_CATALOG.get(agent_name)
    if not catalog:
        return {"method": "unknown", "command": None, "note": "Agent not in catalog"}
    
    cmd = catalog.default_cmd
    
    # Wrapper/Provider-based agents (minimax, zai, openrouter, grok)
    # These use environment variables and base CLI tools
    if catalog.provider_base_url:
        base_cmd = catalog.default_cmd
        if base_cmd == "claude":
            return {
                "method": "npm",
                "command": "npm install -g @anthropic-ai/claude-code",
                "package": "@anthropic-ai/claude-code",
                "note": f"{agent_name} uses claude with provider configuration",
            }
        elif base_cmd in ("python3", "python", "codex"):
            return {
                "method": "npm",
                "command": "npm install -g @anthropic-ai/claude-code",
                "package": "@anthropic-ai/claude-code",
                "note": f"{agent_name} uses claude-code with API configuration",
            }
    
    if cmd.startswith("pip") or agent_name == "kimi":
        return {
            "method": "pip",
            "command": "python3 -m pip install -U --break-system-packages kimi-cli",
            "package": "kimi-cli",
        }
    elif cmd.startswith("npm") or agent_name in ("codex", "gemini"):
        package = {
            "codex": "@openai/codex",
            "gemini": "@google/gemini-cli",
        }.get(agent_name, agent_name)
        return {
            "method": "npm",
            "command": f"npm install -g {package}",
            "package": package,
        }
    elif agent_name == "claude":
        return {
            "method": "npm",
            "command": "npm install -g @anthropic-ai/claude-code",
            "package": "@anthropic-ai/claude-code",
        }
    else:
        return {
            "method": "unknown",
            "command": None,
            "note": "Installation method not defined for this agent",
        }


@bp.route("/check", methods=["GET"])
def check_updates() -> Any:
    """Check for code-coder updates.
    
    Returns:
        JSON response with update status.
    """
    try:
        git_info = _get_git_remote_version()
        
        data = {
            "current_version": APP_VERSION,
            "remote_version": git_info.get("remote_version", "unknown"),
            "update_available": git_info.get("update_available", False),
            "commits_behind": git_info.get("commits_behind", 0),
            "has_local_changes": git_info.get("has_local_changes", False),
            "branch": git_info.get("branch", _get_update_branch()),
            "repo_path": str(REPO_PATH),
            "install_script_available": INSTALL_SCRIPT.exists(),
            "maintenance": _build_maintenance_snapshot(),
            "last_update": _read_last_update_state(),
            "release_artifacts": _list_release_artifacts(),
        }
        
        if "error" in git_info:
            data["error"] = git_info["error"]
        
        return jsonify({
            "success": True,
            "data": data,
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


def _install_generator(
    method: str = "auto",
    force: bool = False
) -> Generator[str, None, None]:
    """Generator for installation progress updates.
    
    Args:
        method: Installation method ('auto', 'git', or 'script').
        force: Whether to force update even with local changes.
        
    Yields:
        JSON-encoded progress events.
    """
    import time
    
    def emit(event_type: str, message: str, **kwargs):
        data = {"type": event_type, "message": message, **kwargs}
        return json.dumps(data)

    UPDATE_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    stale_lock = _clear_stale_update_lock()
    if stale_lock:
        _write_last_update_state({
            "status": "recovered_stale_lock",
            "finished_at": time.time(),
            "stale_lock": stale_lock,
        })
    if UPDATE_LOCK_FILE.exists():
        yield emit("error", "Another update is already in progress.")
        return
    UPDATE_LOCK_FILE.write_text(json.dumps({"pid": os.getpid(), "started_at": time.time()}))
    
    # Transaction tracking
    transaction_id = f"txn-{int(time.time())}"
    pre_update_commit = _get_current_head()
    stash_ref: str | None = None
    
    try:
        yield emit("status", f"Starting update process... [Transaction: {transaction_id}]")
        update_branch = _get_update_branch()
        update_state: dict[str, Any] = {
            "status": "running",
            "method": method,
            "force": force,
            "branch": update_branch,
            "repo_path": str(REPO_PATH),
            "started_at": time.time(),
            "pre_update_commit": pre_update_commit,
            "transaction_id": transaction_id,
        }
        _write_last_update_state(update_state)
        
        # Create release artifact for rollback
        yield emit("progress", "Creating release artifact for potential rollback...", percent=5)
        artifact = _create_release_artifact(APP_VERSION, pre_update_commit)
        if artifact["success"]:
            update_state["release_artifact"] = artifact
            yield emit("output", f"Release artifact created: {artifact['name']}")
        
        # Check local changes
        has_local_changes = _has_meaningful_local_changes()
        
        if has_local_changes and not force:
            update_state.update({
                "status": "blocked",
                "finished_at": time.time(),
                "error": "Local changes detected",
            })
            _write_last_update_state(update_state)
            yield emit("error", 
                       "Local changes detected. Use force=true to override.",
                       requires_force=True)
            return
        
        # Determine installation method
        if method == "auto":
            if INSTALL_SCRIPT.exists():
                method = "script"
            else:
                method = "git"
            update_state["method"] = method
            _write_last_update_state(update_state)
        
        yield emit("status", f"Using {method} update method on branch {update_branch}...")
        
        if method == "script":
            # Run install script in a narrow mode to avoid unrelated mutations.
            yield emit("progress", "Running install script...", percent=10)
            
            env_vars = {"NON_INTERACTIVE": "1", "CODER_BRANCH": update_branch}
            
            process = subprocess.Popen(
                [
                    "bash",
                    str(INSTALL_SCRIPT),
                    "--non-interactive",
                    "--code-coder-only",
                    "--skip-system-deps",
                ],
                cwd=str(REPO_PATH),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env={**os.environ, **env_vars},
            )
            try:
                try:
                    for line in process.stdout:
                        line = line.strip()
                        if line:
                            yield emit("output", line)
                    
                    process.wait(timeout=900)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    # Attempt rollback on timeout
                    rollback = _restore_update_state(pre_update_commit, stash_ref)
                    update_state.update({
                        "status": "failed",
                        "finished_at": time.time(),
                        "error": "Installation timed out after 15 minutes",
                        "rollback": rollback,
                    })
                    _write_last_update_state(update_state)
                    yield emit("error", "Installation timed out after 15 minutes", rollback=rollback)
                    return
                
                if process.returncode == 0:
                    update_state.update({
                        "status": "completed",
                        "finished_at": time.time(),
                        "post_update_commit": _get_current_head(),
                    })
                    _write_last_update_state(update_state)
                    yield emit("success", "Update completed successfully. Restart the WebUI to apply changes.", 
                              percent=100, needs_restart=True, transaction_id=transaction_id)
                else:
                    rollback = _restore_update_state(pre_update_commit, stash_ref)
                    update_state.update({
                        "status": "failed",
                        "finished_at": time.time(),
                        "error": f"Install script exited with code {process.returncode}",
                        "rollback": rollback,
                    })
                    _write_last_update_state(update_state)
                    yield emit("error", f"Update failed with code {process.returncode}", rollback=rollback)
                    
            except Exception as e:
                rollback = _restore_update_state(pre_update_commit, stash_ref)
                update_state.update({
                    "status": "failed",
                    "finished_at": time.time(),
                    "error": str(e),
                    "rollback": rollback,
                })
                _write_last_update_state(update_state)
                yield emit("error", f"Failed to run install script: {str(e)}", rollback=rollback)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                
        else:
            yield emit("progress", "Fetching from remote...", percent=20)
            rc, out, err = _run_command(
                ["git", "fetch", "--tags", "origin"],
                cwd=REPO_PATH,
                timeout=120,
            )
            if rc != 0:
                update_state.update({
                    "status": "failed",
                    "finished_at": time.time(),
                    "error": f"Git fetch failed: {err}",
                })
                _write_last_update_state(update_state)
                yield emit("error", f"Git fetch failed: {err}")
                return
            
            # Stash local changes if any
            if has_local_changes:
                yield emit("progress", "Stashing local changes...", percent=30)
                rc, _, err = _run_command(
                    ["git", "stash", "push", "--include-untracked", "-m", f"webui-update-{int(time.time())}"],
                    cwd=REPO_PATH,
                    timeout=120,
                )
                if rc != 0:
                    update_state.update({
                        "status": "failed",
                        "finished_at": time.time(),
                        "error": f"Failed to stash changes: {err}",
                    })
                    _write_last_update_state(update_state)
                    yield emit("error", f"Failed to stash changes: {err}")
                    return
                stash_ref = _get_latest_stash_ref() or "stash@{0}"
                update_state["stash_ref"] = stash_ref
                _write_last_update_state(update_state)
                yield emit("output", f"Local changes stashed as {stash_ref}")
            
            yield emit("progress", "Pulling updates...", percent=50)
            rc, out, err = _run_command(
                ["git", "pull", "--ff-only", "origin", update_branch],
                cwd=REPO_PATH,
                timeout=300,
            )
            
            if rc != 0:
                rollback = _restore_update_state(pre_update_commit, stash_ref)
                update_state.update({
                    "status": "failed",
                    "finished_at": time.time(),
                    "error": f"Git pull failed: {err}",
                    "rollback": rollback,
                })
                _write_last_update_state(update_state)
                yield emit("error", f"Git pull failed: {err}", rollback=rollback)
                return
            
            if out.strip():
                yield emit("output", out.strip())
            update_state["post_pull_commit"] = _get_current_head()
            _write_last_update_state(update_state)
            
            yield emit("progress", "Reinstalling package...", percent=75)
            rc, out, err = _run_command(
                ["python3", "-m", "pip", "install", "-e", "."],
                cwd=REPO_PATH,
                timeout=900,
            )
            
            if rc != 0:
                rollback = _restore_update_state(pre_update_commit, stash_ref)
                update_state.update({
                    "status": "failed",
                    "finished_at": time.time(),
                    "error": f"Package install failed: {err}",
                    "rollback": rollback,
                })
                _write_last_update_state(update_state)
                yield emit("error", f"Package install failed: {err}", rollback=rollback)
                return
            
            yield emit("output", "Package reinstalled successfully")
            yield emit("progress", "Update files installed. WebUI restart required to apply changes.", percent=95)
            update_state.update({
                "status": "completed",
                "finished_at": time.time(),
                "post_update_commit": _get_current_head(),
            })
            _write_last_update_state(update_state)
            yield emit("success", "Update completed. Restart the WebUI to apply changes.", percent=100, needs_restart=True, transaction_id=transaction_id)
    except Exception as e:
        rollback = _restore_update_state(pre_update_commit, locals().get("stash_ref"))
        _write_last_update_state({
            "status": "failed",
            "method": method,
            "force": force,
            "branch": _get_update_branch(),
            "repo_path": str(REPO_PATH),
            "finished_at": time.time(),
            "error": str(e),
            "rollback": rollback,
            "transaction_id": transaction_id,
        })
        yield emit("error", f"Update failed: {str(e)}", rollback=rollback)
    finally:
        UPDATE_LOCK_FILE.unlink(missing_ok=True)


@bp.route("/restart", methods=["POST"])
def restart_webui() -> Any:
    """Restart the WebUI service manually.
    
    Returns:
        JSON response confirming restart.
    """
    try:
        rc, out, err = _run_command(
            ["systemctl", "restart", "coder-webui.service"],
        )
        
        if rc != 0:
            return jsonify({
                "success": False,
                "error": f"Failed to restart service: {err}",
            }), 500
        
        return jsonify({
            "success": True,
            "message": "WebUI service restarted successfully",
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/install", methods=["POST"])
def install_update() -> Any:
    """Install code-coder update.
    
    Request Body:
        - method: Installation method ('auto', 'git', or 'script')
        - force: Whether to force update even with local changes
        
    Returns:
        SSE stream of progress events.
    """
    try:
        data = request.get_json() or {}
        method = data.get("method", "auto")
        force = data.get("force", False)
        
        return sse_stream(_install_generator(method, force))
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/maintenance", methods=["GET"])
def get_update_maintenance() -> Any:
    """Return maintenance metadata for update troubleshooting."""
    return jsonify({
        "success": True,
        "data": {
            "repo_path": str(REPO_PATH),
            "branch": _get_update_branch(),
            "current_commit": _get_current_head(),
            "current_commit_info": _get_commit_info(_get_current_head()),
            "maintenance": _build_maintenance_snapshot(),
            "last_update": _read_last_update_state(),
            "release_artifacts": _list_release_artifacts(),
            "artifacts_dir": str(RELEASE_ARTIFACTS_DIR),
        },
    })


@bp.route("/maintenance/stashes", methods=["GET"])
def list_stashes() -> Any:
    """List all stashes with optional filtering."""
    limit = request.args.get('limit', 20, type=int)
    only_update_stashes = request.args.get('only_update_stashes', 'false').lower() in ('true', '1', 'yes')
    
    stashes = _get_recent_stashes(limit=limit)
    
    if only_update_stashes:
        stashes = [s for s in stashes if s.get("is_update_stash", False)]
    
    return jsonify({
        "success": True,
        "data": {
            "stashes": stashes,
            "total": len(stashes),
            "update_stash_count": sum(1 for s in stashes if s.get("is_update_stash", False)),
        },
    })


@bp.route("/maintenance/stashes/<stash_ref>", methods=["GET"])
def get_stash_detail(stash_ref: str) -> Any:
    """Get detailed information about a specific stash."""
    # Decode URL-encoded stash ref
    import urllib.parse
    stash_ref = urllib.parse.unquote(stash_ref)
    
    details = _get_stash_details(stash_ref)
    
    if "error" in details:
        return jsonify({
            "success": False,
            "error": details["error"],
        }), 404
    
    # Also get the diff
    diff = _get_stash_diff(stash_ref)
    details["diff"] = diff
    
    return jsonify({
        "success": True,
        "data": details,
    })


@bp.route("/maintenance/stashes/compare", methods=["POST"])
def compare_stashes_endpoint() -> Any:
    """Compare two stashes."""
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json() or {}
    stash1 = data.get("stash1")
    stash2 = data.get("stash2")
    
    if not stash1 or not stash2:
        return jsonify({
            "success": False,
            "error": "Both stash1 and stash2 are required",
        }), 400
    
    comparison = _compare_stashes(stash1, stash2)
    
    return jsonify({
        "success": True,
        "data": comparison,
    })


@bp.route("/maintenance/stashes/apply", methods=["POST"])
def apply_stash_endpoint() -> Any:
    """Apply a stash to the working directory."""
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json() or {}
    stash_ref = data.get("stash_ref")
    delete_after = data.get("delete_after", False)
    
    if not stash_ref:
        return jsonify({
            "success": False,
            "error": "stash_ref is required",
        }), 400
    
    result = _apply_stash(stash_ref, delete_after=delete_after)
    
    if result["success"]:
        return jsonify({
            "success": True,
            "data": result,
        })
    else:
        return jsonify({
            "success": False,
            "error": result.get("error", "Failed to apply stash"),
        }), 400


@bp.route("/maintenance/stashes/delete", methods=["POST"])
def delete_stash_endpoint() -> Any:
    """Delete a specific stash."""
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json() or {}
    stash_ref = data.get("stash_ref")
    
    if not stash_ref:
        return jsonify({
            "success": False,
            "error": "stash_ref is required",
        }), 400
    
    result = _delete_stash(stash_ref)
    
    if result["success"]:
        return jsonify({
            "success": True,
            "data": result,
        })
    else:
        return jsonify({
            "success": False,
            "error": result.get("error", "Failed to delete stash"),
        }), 400


@bp.route("/maintenance/drift", methods=["GET"])
def get_deploy_drift_endpoint() -> Any:
    """Get detailed deploy drift information."""
    drift = _get_deploy_drift()
    
    # Add comparison between current and origin
    if drift.get("commits_behind", 0) > 0:
        diff_stat = _get_commit_diff_stat(_get_current_head(), f"origin/{_get_update_branch()}")
        drift["diff_stat"] = diff_stat
    
    return jsonify({
        "success": True,
        "data": drift,
    })


@bp.route("/maintenance/cleanup", methods=["POST"])
def cleanup_update_maintenance() -> Any:
    """Perform conservative maintenance cleanup tasks."""
    data = request.get_json() or {}
    keep_stashes = max(0, min(int(data.get("keep_update_stashes", 3)), 50))
    prune_update_stashes = bool(data.get("prune_update_stashes", False))
    cleanup_projects = bool(data.get("cleanup_projects", False))
    cleanup_artifacts = bool(data.get("cleanup_artifacts", False))
    keep_artifacts = max(1, min(int(data.get("keep_artifacts", 5)), 20))

    result: dict[str, Any] = {
        "repo_path": str(REPO_PATH),
        "actions": [],
    }

    if prune_update_stashes:
        result["stash_cleanup"] = _prune_update_stashes(keep=keep_stashes)
        result["actions"].append("prune_update_stashes")

    if cleanup_projects:
        from ..services.project_registry import get_registry

        result["project_cleanup"] = get_registry().cleanup_persisted_projects()
        result["actions"].append("cleanup_projects")
    
    if cleanup_artifacts:
        artifacts = _list_release_artifacts()
        to_delete = artifacts[keep_artifacts:]
        deleted = []
        errors = []
        for artifact in to_delete:
            try:
                Path(artifact["path"]).unlink()
                deleted.append(artifact["name"])
            except Exception as e:
                errors.append({"name": artifact["name"], "error": str(e)})
        result["artifact_cleanup"] = {
            "deleted": deleted,
            "errors": errors,
            "kept": [a["name"] for a in artifacts[:keep_artifacts]],
        }
        result["actions"].append("cleanup_artifacts")

    result["maintenance"] = _build_maintenance_snapshot()
    result["last_update"] = _read_last_update_state()

    return jsonify({
        "success": True,
        "data": result,
    })


@bp.route("/rollback", methods=["POST"])
def rollback_last_update() -> Any:
    """Roll back to the last recorded pre-update commit and re-apply stashed changes."""
    state = _read_last_update_state() or {}
    pre_update_commit = state.get("pre_update_commit")
    stash_ref = state.get("stash_ref")

    if not pre_update_commit:
        return jsonify({
            "success": False,
            "error": "No recorded pre-update commit available for rollback",
        }), 400

    rollback = _restore_update_state(pre_update_commit, stash_ref)
    state.update({
        "status": "rolled_back",
        "finished_at": time.time(),
        "rollback": rollback,
    })
    _write_last_update_state(state)

    return jsonify({
        "success": True,
        "message": "Rollback attempted",
        "data": {
            "pre_update_commit": pre_update_commit,
            "stash_ref": stash_ref,
            "rollback": rollback,
        },
    })


@bp.route("/rollback/release", methods=["POST"])
def rollback_to_release() -> Any:
    """Rollback to a specific release artifact or commit."""
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json() or {}
    commit = data.get("commit")
    artifact_name = data.get("artifact_name")
    
    if not commit and not artifact_name:
        return jsonify({
            "success": False,
            "error": "Either commit or artifact_name is required",
        }), 400
    
    if artifact_name:
        # Use artifact for rollback
        artifact_path = RELEASE_ARTIFACTS_DIR / artifact_name
        if not artifact_path.exists():
            return jsonify({
                "success": False,
                "error": f"Artifact not found: {artifact_name}",
            }), 404
        
        # Extract artifact
        rc, stdout, stderr = _run_command(
            ["tar", "-xzf", str(artifact_path), "-C", str(REPO_PATH)],
            cwd=REPO_PATH,
            timeout=60,
        )
        if rc != 0:
            return jsonify({
                "success": False,
                "error": f"Failed to extract artifact: {stderr}",
            }), 500
        
        return jsonify({
            "success": True,
            "message": f"Rolled back using artifact: {artifact_name}",
            "data": {"artifact": artifact_name},
        })
    else:
        # Use git reset to commit
        rollback = _restore_update_state(commit, None)
        
        return jsonify({
            "success": rollback["rolled_back"],
            "message": "Rollback attempted" if rollback["rolled_back"] else "Rollback failed",
            "data": rollback,
        })


@bp.route("/agents", methods=["GET"])
def check_agent_updates() -> Any:
    """Check for agent updates.
    
    Returns:
        JSON response with agent update status.
    """
    try:
        cfg = load_cfg()
        configured_agents = cfg.get("agents", {})
        
        agents = []
        for name in AGENT_CATALOG:
            version_info = _get_agent_version(name)
            install_info = _get_agent_install_method(name)
            is_configured = name in configured_agents
            
            agents.append({
                "name": name,
                "display_name": getattr(AGENT_CATALOG[name], 'name', name),
                "installed": version_info["installed"],
                "version": version_info["version"],
                "latest": version_info.get("latest"),
                "update_available": bool(version_info.get("update_available")),
                "configured": is_configured,
                "install_method": install_info["method"],
                "install_command": install_info.get("command"),
                "package": install_info.get("package"),
                "note": install_info.get("note", ""),
            })
        
        return jsonify({
            "success": True,
            "data": {
                "agents": agents,
                "total": len(agents),
                "installed": sum(1 for a in agents if a["installed"]),
                "configured": sum(1 for a in agents if a["configured"]),
            },
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


def _install_agent_generator(agent_name: str) -> Generator[str, None, None]:
    """Generator for agent installation progress.
    
    Args:
        agent_name: Name of the agent to install.
        
    Yields:
        JSON-encoded progress events.
    """
    import time
    
    def emit(event_type: str, message: str, **kwargs):
        data = {"type": event_type, "message": message, **kwargs}
        return json.dumps(data)
    
    catalog = AGENT_CATALOG.get(agent_name)
    install_info = _get_agent_install_method(agent_name)
    
    if install_info["method"] == "unknown":
        yield emit("error", f"Unknown installation method for {agent_name}")
        return
    
    # Handle wrapper/provider-based agents
    if catalog and catalog.provider_base_url:
        yield emit("status", f"Setting up {agent_name}...")
        yield emit("info", f"{agent_name} is a provider-based agent that uses {catalog.default_cmd}", percent=10)
        
        # Check if base CLI is already installed
        version_info = _get_agent_version(agent_name)
        if version_info["installed"]:
            yield emit("success", 
                      f"{agent_name} is ready to use! It uses {catalog.default_cmd} with provider configuration.",
                      percent=100, already_installed=True)
            return
        
        # Need to install base CLI
        yield emit("progress", f"Installing base CLI {catalog.default_cmd}...", percent=20)
        # Fall through to install base CLI
    
    yield emit("status", f"Installing {agent_name}...")
    yield emit("progress", f"Using {install_info['method']}...", percent=10)
    
    # Build command
    if install_info["method"] == "pip":
        py_cmd = next((p for p in ("python3.13", "python3.12", "python3") if shutil.which(p)), None) or "python3"
        # Use --ignore-installed to handle Debian system packages without RECORD file
        cmd = [py_cmd, "-m", "pip", "install", "-U", "--break-system-packages", "--ignore-installed", install_info["package"]]
    elif install_info["method"] == "npm":
        cmd = ["npm", "install", "-g", install_info["package"]]
    else:
        yield emit("error", "Unsupported installation method")
        return
    
    yield emit("progress", f"Running: {' '.join(cmd)}", percent=30)
    
    try:
        # Set PYTHONUNBUFFERED to ensure pip outputs immediately
        env = os.environ.copy()
        env['PYTHONUNBUFFERED'] = '1'
        
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,  # Line buffered
            env=env,
        )
        
        output_lines = []
        last_activity = time.time()
        KEEPALIVE_INTERVAL = 5.0  # Send keepalive every 5 seconds
        
        try:
            # Use select for non-blocking read with timeout
            import select
            
            while process.poll() is None:
                # Check if there's data to read (with timeout)
                readable, _, _ = select.select([process.stdout], [], [], KEEPALIVE_INTERVAL)
                
                if readable:
                    line = process.stdout.readline()
                    if line:
                        line = line.strip()
                        if line:
                            output_lines.append(line)
                            yield emit("output", line)
                        last_activity = time.time()
                else:
                    # No data available - send keepalive to prevent timeout
                    elapsed = time.time() - last_activity
                    if elapsed >= KEEPALIVE_INTERVAL:
                        yield emit("keepalive", f"Installation in progress... ({int(elapsed)}s)")
                        last_activity = time.time()
            
            # Read any remaining output
            for line in process.stdout:
                line = line.strip()
                if line:
                    output_lines.append(line)
                    yield emit("output", line)
                    
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            yield emit("error", f"Installation of {agent_name} timed out after 5 minutes")
            return
        
        if process.returncode == 0:
            # Check version after install
            version_info = _get_agent_version(agent_name)
            yield emit("success", f"{agent_name} installed successfully!",
                      percent=100, version=version_info.get("version"))
        else:
            tail = " | ".join(output_lines[-5:]) if output_lines else ""
            message = f"Installation failed with code {process.returncode}"
            if tail:
                message = f"{message}: {tail}"
            yield emit("error", message, returncode=process.returncode)
            
    except Exception as e:
        yield emit("error", f"Installation failed: {str(e)}")


@bp.route("/agents/install", methods=["POST"])
def install_agent() -> Any:
    """Install or update an agent.
    
    Request Body:
        - agent: Name of the agent to install (required)
        
    Returns:
        SSE stream of progress events.
    """
    try:
        data = request.get_json() or {}
        agent_name = data.get("agent")
        
        if not agent_name:
            return jsonify({
                "success": False,
                "error": "Missing required field: agent",
            }), 400
        
        if agent_name not in AGENT_CATALOG:
            return jsonify({
                "success": False,
                "error": f"Unknown agent: {agent_name}",
            }), 400
        
        return sse_stream(_install_agent_generator(agent_name))
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


def _check_process_running() -> bool:
    """Check if WebUI process is running via pgrep."""
    rc, stdout, _ = _run_command(["pgrep", "-f", "coder.webui.server"])
    return rc == 0 and stdout.strip()


def _check_port_listening() -> bool:
    """Check if port 8080 is being listened on."""
    rc, _, _ = _run_command(["ss", "-tlnp"])
    return rc == 0


def _check_port_8080() -> tuple[bool, str]:
    """Check if port 8080 is listening and return the process info."""
    rc, stdout, _ = _run_command(["ss", "-tlnp", "sport", ":8080"])
    if rc == 0 and stdout.strip():
        # Parse output to get process info
        lines = stdout.strip().split('\n')
        for line in lines:
            if ':8080' in line:
                return True, line.strip()
    return False, ""


def _check_http_health() -> bool:
    """Check if WebUI responds to HTTP health check."""
    try:
        import urllib.request
        import socket
        # Try localhost:8080/api/health with short timeout
        req = urllib.request.Request(
            "http://127.0.0.1:8080/api/health",
            method="GET"
        )
        with urllib.request.urlopen(req, timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


@bp.route("/webui", methods=["GET"])
def check_webui_status() -> Any:
    """Check WebUI installation status.
    
    Returns:
        JSON response with WebUI status.
    """
    try:
        from .. import __version__ as webui_version
        
        # Check systemd service status first (more reliable than PID file)
        rc, stdout, _ = _run_command(["systemctl", "is-active", "coder-webui.service"])
        is_running_systemd = rc == 0
        
        # Check if running via PID file (from config)
        from ..config import PID_FILE
        webui_pid_file = PID_FILE
        is_running_pidfile = False
        process_info = None
        
        if webui_pid_file.exists():
            try:
                pid = int(webui_pid_file.read_text().strip())
                import os
                if os.path.exists(f"/proc/{pid}"):
                    is_running_pidfile = True
                    process_info = {"pid": pid, "status": "running"}
                else:
                    process_info = {"pid": pid, "status": "stale"}
            except (ValueError, FileNotFoundError):
                pass
        
        # Check if process is running via pgrep (for manual start)
        is_running_process = _check_process_running()
        
        # Check if port 8080 is listening
        is_port_listening, port_info = _check_port_8080()
        
        # Check HTTP health endpoint
        is_http_healthy = _check_http_health()
        
        # Combined running status: systemd OR pidfile OR process OR port OR http
        is_running = (
            is_running_systemd or 
            is_running_pidfile or 
            is_running_process or 
            is_port_listening or
            is_http_healthy
        )
        
        # Get process info from systemd if available
        if is_running_systemd:
            rc, stdout, _ = _run_command(["systemctl", "show", "coder-webui.service", "--property=MainPID", "--value"])
            try:
                systemd_pid = int(stdout.strip())
                if systemd_pid > 0:
                    process_info = {"pid": systemd_pid, "status": "running (systemd)"}
            except (ValueError, TypeError):
                pass
        elif is_running_process and not process_info:
            # Get PID from pgrep
            rc, stdout, _ = _run_command(["pgrep", "-f", "coder.webui.server"])
            if rc == 0 and stdout.strip():
                try:
                    pid = int(stdout.strip().split('\n')[0])
                    process_info = {"pid": pid, "status": "running (manual)"}
                except (ValueError, IndexError):
                    process_info = {"status": "running (manual)"}
        elif is_port_listening and not process_info:
            process_info = {"status": "running (port 8080)", "port_info": port_info}
        elif is_http_healthy and not process_info:
            process_info = {"status": "running (http health)"}
        
        # Check dependencies
        deps_status = {}
        for pkg in ["flask", "flask_cors"]:
            try:
                __import__(pkg)
                deps_status[pkg] = "ok"
            except ImportError:
                deps_status[pkg] = "missing"
        
        data = {
            "installed": True,
            "version": webui_version,
            "running": is_running,
            "running_systemd": is_running_systemd,
            "running_pidfile": is_running_pidfile,
            "running_process": is_running_process,
            "running_port": is_port_listening,
            "running_http": is_http_healthy,
            "process": process_info,
            "dependencies": deps_status,
            "pid_file": str(webui_pid_file),
        }
        
        return jsonify({
            "success": True,
            "data": data,
        })
    except ImportError as e:
        return jsonify({
            "success": True,
            "data": {
                "installed": False,
                "error": str(e),
            },
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/status", methods=["GET"])
def get_update_status() -> Any:
    """Get overall update status for code-coder and agents.
    
    Returns:
        JSON response with update status.
    """
    try:
        # Get code-coder update info
        git_info = _get_git_remote_version()
        
        # Get agent versions
        cfg = load_cfg()
        configured_agents = cfg.get("agents", {})
        
        agent_updates = []
        for name in AGENT_CATALOG:
            version_info = _get_agent_version(name)
            is_configured = name in configured_agents
            
            agent_updates.append({
                "name": name,
                "installed": version_info["installed"],
                "version": version_info["version"],
                "configured": is_configured,
            })
        
        data = {
            "code_coder": {
                "current_version": APP_VERSION,
                "remote_version": git_info.get("remote_version", "unknown"),
                "update_available": git_info.get("update_available", False),
                "commits_behind": git_info.get("commits_behind", 0),
                "has_local_changes": git_info.get("has_local_changes", False),
            },
            "agents": {
                "total": len(agent_updates),
                "installed": sum(1 for a in agent_updates if a["installed"]),
                "configured": sum(1 for a in agent_updates if a["configured"]),
                "details": agent_updates,
            },
        }
        
        if "error" in git_info:
            data["code_coder"]["error"] = git_info["error"]
        
        return jsonify({
            "success": True,
            "data": data,
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500
