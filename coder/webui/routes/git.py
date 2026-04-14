"""Git API routes for Code-Coder WebUI.

Provides endpoints for git operations like status, commit, push, pull, etc.
Uses subprocess to execute git commands safely.
"""

import os
import shlex
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from flask import Blueprint, jsonify, request

from ..services.project_registry import get_registry

bp = Blueprint("git", __name__, url_prefix="/api/git")


def _parse_branch_output(output: str) -> tuple[list[dict[str, Any]], str]:
    """Parse ``git for-each-ref`` output into API branch objects."""
    branches: list[dict[str, Any]] = []
    current_branch = ""

    for line in output.strip().splitlines():
        if not line:
            continue

        full_ref, short_name, upstream, current_marker = (line.split("\t") + ["", "", "", ""])[:4]
        full_ref = full_ref.strip()
        short_name = short_name.strip()
        upstream = upstream.strip()
        is_current = current_marker.strip() == "*"
        is_remote = full_ref.startswith("refs/remotes/")

        # Skip synthetic remote HEAD aliases like origin/HEAD -> origin/main
        if is_remote and short_name.endswith("/HEAD"):
            continue

        branch_info = {
            "name": short_name,
            "current": is_current and not is_remote,
            "remote": is_remote,
        }
        if upstream:
            branch_info["upstream"] = upstream

        branches.append(branch_info)

        if branch_info["current"]:
            current_branch = short_name

    return branches, current_branch


def _get_project_path(project_id: str | None = None) -> Path | None:
    """Get the filesystem path for a project.
    
    Args:
        project_id: The project ID. If None, uses the active project.
        
    Returns:
        Path to the project directory or None if not found.
    """
    registry = get_registry()
    
    if project_id:
        project = registry.get_project(project_id)
    else:
        project = registry.get_active_project()
    
    if not project:
        return None
    
    return Path(project["path"])


def _get_project(project_id: str | None = None) -> dict[str, Any] | None:
    """Return the requested project or the active project."""
    registry = get_registry()
    if project_id:
        return registry.get_project(project_id)
    return registry.get_active_project()


def _empty_git_payload(reason: str, project: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a consistent empty-state payload for read-only git endpoints."""
    project_data = None
    if project:
        project_data = {
            "id": project.get("id"),
            "name": project.get("name"),
            "path": project.get("path"),
        }

    return {
        "available": False,
        "reason": reason,
        "project": project_data,
        "branch": "",
        "ahead": 0,
        "behind": 0,
        "modified": [],
        "staged": [],
        "untracked": [],
        "renamed": [],
        "deleted": [],
        "isClean": True,
        "isGitRepo": False,
        "branches": [],
        "current": "",
        "commits": [],
        "count": 0,
    }


def _is_git_repo(path: Path) -> bool:
    """Check if a directory is a git repository.
    
    Args:
        path: Directory path to check.
        
    Returns:
        True if the directory is a git repository.
    """
    rc, _, _ = _run_git_command(path, ["rev-parse", "--git-dir"], check=False)
    return rc == 0


def _run_git_command(
    path: Path,
    args: list[str],
    check: bool = True,
    env: dict[str, str] | None = None
) -> tuple[int, str, str]:
    """Run a git command in the specified directory.
    
    Args:
        path: Working directory for the git command.
        args: List of git command arguments (without 'git').
        check: Whether to raise exception on non-zero exit.
        env: Optional environment variables to set for the command.
        
    Returns:
        Tuple of (returncode, stdout, stderr).
    """
    cmd = ["git"] + args
    
    # Merge env with current environment
    run_env = os.environ.copy()
    if env:
        run_env.update(env)
    
    try:
        result = subprocess.run(
            cmd,
            cwd=str(path),
            capture_output=True,
            text=True,
            check=False,
            env=run_env,
        )
        
        if check and result.returncode != 0:
            return result.returncode, result.stdout, result.stderr
        
        return result.returncode, result.stdout, result.stderr
    except FileNotFoundError:
        return 127, "", "git command not found"
    except Exception as e:
        return 1, "", str(e)


def _safe_stash_ref(ref: str) -> str:
    """Validate a git stash ref such as ``stash@{0}``."""
    if not ref or not isinstance(ref, str):
        raise ValueError("Invalid stash ref")
    ref = ref.replace("\x00", "").replace("\n", "").replace("\r", "").strip()
    if not re.fullmatch(r"stash@\{\d+\}", ref):
        raise ValueError("Invalid stash ref")
    return ref


def _parse_stash_entries(output: str) -> list[dict[str, Any]]:
    """Parse stash list output into API objects."""
    entries: list[dict[str, Any]] = []
    for line in output.splitlines():
        if not line:
            continue
        ref, timestamp, message = (line.split("|", 2) + ["", "", ""])[:3]
        entries.append({
            "ref": ref.strip(),
            "timestamp": int(timestamp.strip()) if timestamp.strip().isdigit() else 0,
            "message": message.strip(),
        })
    return entries


def _find_ssh_key() -> str | None:
    """Find available SSH key in ~/.ssh/.
    
    Returns:
        Path to SSH key file or None if not found.
    """
    ssh_dir = Path.home() / ".ssh"
    if not ssh_dir.exists():
        return None
    
    # Common SSH key names
    key_names = ["id_ed25519", "id_rsa", "id_ecdsa", "id_dsa"]
    
    for key_name in key_names:
        key_path = ssh_dir / key_name
        if key_path.exists() and key_path.is_file():
            return str(key_path)
    
    return None


def _setup_git_auth(
    repo_url: str,
    env: dict[str, str],
    auth_token: str | None = None,
    auth_username: str | None = None,
    auth_password: str | None = None,
    ssh_key_path: str | None = None
) -> tuple[dict[str, str], str]:
    """Setup git authentication based on URL.
    
    Supports:
    - SSH keys (id_rsa, id_ed25519, etc.)
    - Personal Access Tokens via parameter or env vars
    - Username/Password via parameters or env vars
    
    Args:
        repo_url: The repository URL.
        env: Environment dictionary to update.
        auth_token: Optional personal access token.
        auth_username: Optional username for basic auth.
        auth_password: Optional password for basic auth.
        ssh_key_path: Optional path to SSH private key.
        
    Returns:
        Tuple of (updated env dict, possibly modified repo URL).
    """
    # Check if SSH URL
    if repo_url.startswith("git@"):
        # Use provided SSH key or find one
        ssh_key = ssh_key_path or _find_ssh_key()
        if ssh_key:
            if not Path(ssh_key).is_file():
                raise ValueError(f"SSH key not found or not a file: {ssh_key}")
            env["GIT_SSH_COMMAND"] = f"ssh -i {shlex.quote(ssh_key)} -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null"
    
    # Check if HTTPS URL
    elif repo_url.startswith("https://"):
        # Priority: provided token > provided username/password > env vars
        parsed = urlparse(repo_url)
        host = parsed.netloc
        
        # Check for token
        token = auth_token
        if not token:
            # Try env vars based on host
            if "github.com" in host:
                token = os.getenv("GITHUB_TOKEN")
            elif "gitlab.com" in host:
                token = os.getenv("GITLAB_TOKEN")
            elif "bitbucket.org" in host:
                token = os.getenv("BITBUCKET_TOKEN")
            else:
                token = os.getenv("GIT_TOKEN") or os.getenv("GITLAB_TOKEN") or os.getenv("GITHUB_TOKEN")
        
        if token:
            # Modify URL to include token as username
            repo_url = repo_url.replace("https://", f"https://{token}@")
        
        # Check for username/password
        elif auth_username and auth_password:
            # URL-encode credentials if needed
            from urllib.parse import quote
            username = quote(auth_username, safe='')
            password = quote(auth_password, safe='')
            repo_url = repo_url.replace("https://", f"https://{username}:{password}@")
        
        # Try env vars for username/password
        elif not auth_token:
            git_user = os.getenv("GIT_USERNAME")
            git_pass = os.getenv("GIT_PASSWORD")
            if git_user and git_pass:
                from urllib.parse import quote
                username = quote(git_user, safe='')
                password = quote(git_pass, safe='')
                repo_url = repo_url.replace("https://", f"https://{username}:{password}@")
    
    return env, repo_url


import re


def _safe_filename(filename: str) -> str:
    """Sanitize a filename to prevent command injection.
    
    Args:
        filename: The filename to sanitize.
        
    Returns:
        Sanitized filename.
        
    Raises:
        ValueError: If filename contains invalid characters.
    """
    if not filename or not isinstance(filename, str):
        raise ValueError("Invalid filename: must be a non-empty string")
    
    # Remove any null bytes and newlines
    filename = filename.replace("\x00", "").replace("\n", "").replace("\r", "")
    
    # Prevent path traversal
    if ".." in filename:
        raise ValueError("Invalid filename: path traversal detected")
    
    # Block shell-special characters and absolute paths
    # Only allow: alphanumeric, underscore, hyphen, dot, slash
    if not re.match(r'^[a-zA-Z0-9_\-\.\/]+$', filename):
        raise ValueError("Invalid filename: contains forbidden characters")
    
    # Prevent absolute paths
    if filename.startswith('/'):
        raise ValueError("Invalid filename: absolute paths not allowed")
    
    return filename


def _safe_git_ref(ref: str) -> str:
    """Sanitize git reference (branch/tag name).
    
    Args:
        ref: The git reference to sanitize.
        
    Returns:
        Sanitized git reference.
        
    Raises:
        ValueError: If ref contains invalid characters.
    """
    if not ref or not isinstance(ref, str):
        raise ValueError("Invalid git reference: empty or not a string")
    
    # Remove null bytes and newlines
    ref = ref.replace("\x00", "").replace("\n", "").replace("\r", "")
    
    # Prevent path traversal
    if ".." in ref:
        raise ValueError("Invalid git reference: path traversal detected")
    
    # Only allow alphanumeric, underscore, hyphen, dot, slash
    if not re.match(r'^[a-zA-Z0-9_\-\.\/]+$', ref):
        raise ValueError("Invalid git reference: contains forbidden characters")
    
    # Prevent absolute paths
    if ref.startswith('/'):
        raise ValueError("Invalid git reference: absolute paths not allowed")
    
    return ref


@bp.route("/status", methods=["GET"])
def get_status() -> Any:
    """Get git status for a project.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Returns:
        JSON response with git status information.
    """
    project_id = request.args.get("project")
    project = _get_project(project_id)
    project_path = Path(project["path"]) if project else None
    
    if not project_path:
        return jsonify({
            "success": True,
            "data": _empty_git_payload("no_project"),
        })
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": True,
            "data": _empty_git_payload("not_git_repo", project=project),
        })
    
    # Get porcelain status
    rc, stdout, stderr = _run_git_command(
        project_path,
        ["status", "--porcelain", "-b", "--untracked-files=all"],
        check=False
    )
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to get git status",
        }), 500
    
    # Parse status output
    modified = []
    staged = []
    untracked = []
    renamed = []
    deleted = []
    branch = ""
    ahead = 0
    behind = 0
    
    for line in stdout.split("\n"):
        if not line:
            continue
        
        # Parse branch info from first line
        if line.startswith("## "):
            branch_info = line[3:].strip()
            if "..." in branch_info:
                branch = branch_info.split("...")[0]
                # Parse ahead/behind
                if "[" in branch_info:
                    stats = branch_info[branch_info.find("[") + 1:branch_info.find("]")]
                    for stat in stats.split(", "):
                        stat = stat.strip()
                        if stat.startswith("ahead "):
                            try:
                                ahead = int(stat[6:])
                            except ValueError:
                                pass
                        elif stat.startswith("behind "):
                            try:
                                behind = int(stat[7:])
                            except ValueError:
                                pass
            else:
                branch = branch_info
            continue
        
        # Parse file status
        if len(line) >= 2:
            index_status = line[0]
            worktree_status = line[1]
            filename = line[3:] if len(line) > 3 else ""
            
            # Handle renamed files (format: R old -> new)
            if index_status == "R" or worktree_status == "R":
                if " -> " in filename:
                    filename = filename.split(" -> ")[1]
                renamed.append(filename)
            elif index_status in ("M", "A", "D", "R", "C"):
                staged.append(filename)
            elif worktree_status in ("M", "D"):
                modified.append(filename)
            elif index_status == "?" or worktree_status == "?":
                untracked.append(filename)
    
    # Get current branch name more reliably
    rc2, branch_stdout, _ = _run_git_command(
        project_path,
        ["branch", "--show-current"],
        check=False
    )
    if rc2 == 0 and branch_stdout.strip():
        branch = branch_stdout.strip()
    
    return jsonify({
        "success": True,
        "data": {
            "branch": branch,
            "ahead": ahead,
            "behind": behind,
            "modified": modified,
            "staged": staged,
            "untracked": untracked,
            "renamed": renamed,
            "deleted": deleted,
            "isClean": not (modified or staged or untracked or renamed or deleted),
            "available": True,
            "reason": None,
            "project": {
                "id": project.get("id"),
                "name": project.get("name"),
                "path": project.get("path"),
            },
            "isGitRepo": True,
        },
    })


@bp.route("/branches", methods=["GET"])
def get_branches() -> Any:
    """List all branches for a project.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Returns:
        JSON response with list of branches.
    """
    project_id = request.args.get("project")
    project = _get_project(project_id)
    project_path = Path(project["path"]) if project else None
    
    if not project_path:
        return jsonify({
            "success": True,
            "data": _empty_git_payload("no_project"),
        })
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": True,
            "data": _empty_git_payload("not_git_repo", project=project),
        })
    
    rc, stdout, stderr = _run_git_command(
        project_path,
        [
            "for-each-ref",
            "--format=%(refname)\t%(refname:short)\t%(upstream:short)\t%(HEAD)",
            "refs/heads",
            "refs/remotes",
        ],
        check=False
    )
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to get branches",
        }), 500
    
    branches, current_branch = _parse_branch_output(stdout)
    
    return jsonify({
        "success": True,
        "data": {
            "available": True,
            "reason": None,
            "project": {
                "id": project.get("id"),
                "name": project.get("name"),
                "path": project.get("path"),
            },
            "isGitRepo": True,
            "branches": branches,
            "current": current_branch,
        },
    })


@bp.route("/branch", methods=["GET"])
def get_current_branch() -> Any:
    """Get the current branch name.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Returns:
        JSON response with current branch name.
    """
    project_id = request.args.get("project")
    project = _get_project(project_id)
    project_path = Path(project["path"]) if project else None
    
    if not project_path:
        return jsonify({
            "success": True,
            "data": _empty_git_payload("no_project"),
        })
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": True,
            "data": _empty_git_payload("not_git_repo", project=project),
        })
    
    rc, stdout, stderr = _run_git_command(
        project_path,
        ["branch", "--show-current"],
        check=False
    )
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to get current branch",
        }), 500
    
    return jsonify({
        "success": True,
        "data": {
            "available": True,
            "reason": None,
            "project": {
                "id": project.get("id"),
                "name": project.get("name"),
                "path": project.get("path"),
            },
            "isGitRepo": True,
            "branch": stdout.strip(),
        },
    })


@bp.route("/branch", methods=["POST"])
def create_branch() -> Any:
    """Create a new branch.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Request Body:
        name: Branch name
        from: (optional) Base branch/commit
        checkout: (optional) Whether to checkout the new branch (default: false)
        
    Returns:
        JSON response confirming branch creation.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    branch_name = data.get("name", "").strip()
    base = data.get("from", "").strip()
    checkout = data.get("checkout", False)
    
    if not branch_name:
        return jsonify({
            "success": False,
            "error": "Branch name is required",
        }), 400
    
    try:
        _safe_git_ref(branch_name)
        if base:
            _safe_git_ref(base)
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 400
    
    # Build git command
    cmd = ["checkout", "-b", branch_name] if checkout else ["branch", branch_name]
    if base and not checkout:
        cmd.extend([base])
    elif base and checkout:
        cmd = ["checkout", "-b", branch_name, base]
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to create branch",
        }), 400
    
    return jsonify({
        "success": True,
        "message": f"Branch '{branch_name}' created successfully",
        "data": {
            "name": branch_name,
            "checkedOut": checkout,
        },
    })


@bp.route("/log", methods=["GET"])
def get_log() -> Any:
    """Get commit history for a project.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        limit: Maximum number of commits (default: 20)
        skip: Number of commits to skip (default: 0)
        branch: Branch to show log for (optional)
        
    Returns:
        JSON response with commit history.
    """
    project_id = request.args.get("project")
    project = _get_project(project_id)
    project_path = Path(project["path"]) if project else None
    
    if not project_path:
        return jsonify({
            "success": True,
            "data": _empty_git_payload("no_project"),
        })
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": True,
            "data": _empty_git_payload("not_git_repo", project=project),
        })
    
    limit = request.args.get("limit", "20")
    skip = request.args.get("skip", "0")
    branch = request.args.get("branch", "")
    
    try:
        limit_num = int(limit)
        skip_num = int(skip)
    except ValueError:
        return jsonify({
            "success": False,
            "error": "Invalid limit or skip parameter",
        }), 400
    
    # Build format string for parseable output
    format_str = "%H|%an|%ae|%at|%s"
    cmd = [
        "log",
        f"--max-count={limit_num}",
        f"--skip={skip_num}",
        f"--pretty=format:{format_str}",
        "--date=unix",
    ]
    
    if branch:
        try:
            _safe_git_ref(branch)
            cmd.append(branch)
        except ValueError as e:
            return jsonify({
                "success": False,
                "error": str(e),
            }), 400
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to get commit log",
        }), 500
    
    commits = []
    for line in stdout.strip().split("\n"):
        if not line or "|" not in line:
            continue
        
        parts = line.split("|", 4)
        if len(parts) < 5:
            continue
        
        hash_val, author, email, timestamp, message = parts
        
        commits.append({
            "hash": hash_val,
            "shortHash": hash_val[:7],
            "author": author,
            "email": email,
            "timestamp": int(timestamp) if timestamp.isdigit() else 0,
            "message": message,
        })
    
    return jsonify({
        "success": True,
        "data": {
            "available": True,
            "reason": None,
            "project": {
                "id": project.get("id"),
                "name": project.get("name"),
                "path": project.get("path"),
            },
            "isGitRepo": True,
            "commits": commits,
            "count": len(commits),
        },
    })


@bp.route("/diff", methods=["GET"])
def get_diff() -> Any:
    """Get diff for modified files.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        path: Specific file path (optional, shows all changes if not provided)
        staged: Whether to show staged changes (default: false)
        
    Returns:
        JSON response with diff output.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    file_path = request.args.get("path", "")
    staged = request.args.get("staged", "false").lower() == "true"
    
    cmd = ["diff"]
    if staged:
        cmd.append("--staged")
    if file_path:
        try:
            _safe_filename(file_path)
            cmd.extend(["--", file_path])
        except ValueError as e:
            return jsonify({
                "success": False,
                "error": str(e),
            }), 400
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    if rc != 0 and rc != 1:  # rc=1 means differences found (normal)
        return jsonify({
            "success": False,
            "error": stderr or "Failed to get diff",
        }), 500
    
    # Parse diff into structured format
    diff_files = []
    current_file = None
    current_hunks = []
    current_lines = []
    
    for line in stdout.split("\n"):
        if line.startswith("diff --git"):
            # Save previous file
            if current_file and current_lines:
                current_hunks.append({"lines": current_lines})
                current_file["hunks"] = current_hunks
                diff_files.append(current_file)
            
            # Start new file
            current_file = {
                "oldFile": "",
                "newFile": "",
                "hunks": [],
            }
            current_hunks = []
            current_lines = []
        elif line.startswith("--- "):
            if current_file:
                current_file["oldFile"] = line[4:].replace("a/", "", 1) if line[4:].startswith("a/") else line[4:]
        elif line.startswith("+++ "):
            if current_file:
                current_file["newFile"] = line[4:].replace("b/", "", 1) if line[4:].startswith("b/") else line[4:]
        elif line.startswith("@@"):
            # Save previous hunk
            if current_lines:
                current_hunks.append({"lines": current_lines})
                current_lines = []
            
            # Parse hunk header
            if current_file is not None:
                current_lines.append({
                    "type": "hunk",
                    "content": line,
                })
        elif line:
            if current_file is not None:
                line_type = "context"
                if line.startswith("+"):
                    line_type = "addition"
                elif line.startswith("-"):
                    line_type = "deletion"
                
                current_lines.append({
                    "type": line_type,
                    "content": line,
                })
    
    # Save last file
    if current_file and current_lines:
        current_hunks.append({"lines": current_lines})
        current_file["hunks"] = current_hunks
        diff_files.append(current_file)
    
    return jsonify({
        "success": True,
        "data": {
            "raw": stdout,
            "files": diff_files,
        },
    })


@bp.route("/stash", methods=["GET"])
def list_stashes() -> Any:
    """List git stash entries for the active or requested project."""
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)

    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404

    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400

    limit = request.args.get("limit", "20")
    try:
        limit_num = max(1, min(int(limit), 100))
    except ValueError:
        return jsonify({
            "success": False,
            "error": "Invalid limit parameter",
        }), 400

    rc, stdout, stderr = _run_git_command(
        project_path,
        ["stash", "list", f"--max-count={limit_num}", "--pretty=format:%gd|%ct|%s"],
        check=False,
    )
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to list stashes",
        }), 500

    return jsonify({
        "success": True,
        "data": {
            "stashes": _parse_stash_entries(stdout),
        },
    })


@bp.route("/stash/show", methods=["GET"])
def show_stash() -> Any:
    """Show a stash diff/stat payload."""
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)

    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404

    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400

    ref = request.args.get("ref", "stash@{0}")
    try:
        safe_ref = _safe_stash_ref(ref)
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 400

    rc, stdout, stderr = _run_git_command(
        project_path,
        ["stash", "show", "--stat", "--patch", safe_ref],
        check=False,
    )
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to show stash",
        }), 400

    return jsonify({
        "success": True,
        "data": {
            "ref": safe_ref,
            "diff": stdout,
        },
    })


@bp.route("/stash/apply", methods=["POST"])
def apply_stash() -> Any:
    """Apply a stash entry and optionally drop it."""
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)

    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404

    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400

    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400

    data = request.get_json()
    try:
        safe_ref = _safe_stash_ref(data.get("ref", "stash@{0}"))
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 400

    drop_after_apply = bool(data.get("drop", False))
    rc, stdout, stderr = _run_git_command(
        project_path,
        ["stash", "apply", "--index", safe_ref],
        check=False,
    )
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to apply stash",
        }), 400

    drop_result = None
    if drop_after_apply:
        drop_rc, drop_stdout, drop_stderr = _run_git_command(
            project_path,
            ["stash", "drop", safe_ref],
            check=False,
        )
        drop_result = {
            "success": drop_rc == 0,
            "output": drop_stdout.strip(),
            "error": drop_stderr.strip(),
        }

    return jsonify({
        "success": True,
        "message": f"Applied {safe_ref}",
        "data": {
            "ref": safe_ref,
            "output": stdout.strip(),
            "dropResult": drop_result,
        },
    })


@bp.route("/stash/drop", methods=["POST"])
def drop_stash() -> Any:
    """Drop a stash entry."""
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)

    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404

    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400

    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400

    data = request.get_json()
    try:
        safe_ref = _safe_stash_ref(data.get("ref", ""))
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 400

    rc, stdout, stderr = _run_git_command(
        project_path,
        ["stash", "drop", safe_ref],
        check=False,
    )
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to drop stash",
        }), 400

    return jsonify({
        "success": True,
        "message": f"Dropped {safe_ref}",
        "data": {
            "ref": safe_ref,
            "output": stdout.strip(),
        },
    })


@bp.route("/stage", methods=["POST"])
def stage_files() -> Any:
    """Stage files for commit.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Request Body:
        files: List of file paths to stage (empty list stages all)
        
    Returns:
        JSON response confirming staging.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    files = data.get("files", [])
    
    if files:
        # Stage specific files
        try:
            safe_files = [_safe_filename(f) for f in files]
        except ValueError as e:
            return jsonify({
                "success": False,
                "error": str(e),
            }), 400
        
        cmd = ["add"] + safe_files
    else:
        # Stage all changes
        cmd = ["add", "."]
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to stage files",
        }), 500
    
    return jsonify({
        "success": True,
        "message": f"{'All files' if not files else str(len(files)) + ' file(s)'} staged successfully",
        "data": {
            "staged": len(files) if files else "all",
        },
    })


@bp.route("/unstage", methods=["POST"])
def unstage_files() -> Any:
    """Unstage files.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Request Body:
        files: List of file paths to unstage (empty list unstages all)
        
    Returns:
        JSON response confirming unstaging.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    files = data.get("files", [])
    
    if files:
        # Unstage specific files
        try:
            safe_files = [_safe_filename(f) for f in files]
        except ValueError as e:
            return jsonify({
                "success": False,
                "error": str(e),
            }), 400
        
        cmd = ["reset", "HEAD"] + safe_files
    else:
        # Unstage all
        cmd = ["reset", "HEAD"]
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to unstage files",
        }), 500
    
    return jsonify({
        "success": True,
        "message": f"{'All files' if not files else str(len(files)) + ' file(s)'} unstaged successfully",
        "data": {
            "unstaged": len(files) if files else "all",
        },
    })


@bp.route("/commit", methods=["POST"])
def create_commit() -> Any:
    """Create a commit.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Request Body:
        message: Commit message
        files: (optional) List of specific files to commit
        amend: (optional) Whether to amend the last commit (default: false)
        
    Returns:
        JSON response confirming commit.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    message = data.get("message", "").strip()
    files = data.get("files", [])
    amend = data.get("amend", False)
    
    if not message and not amend:
        return jsonify({
            "success": False,
            "error": "Commit message is required",
        }), 400
    
    # Stage specific files if provided
    if files:
        try:
            safe_files = [_safe_filename(f) for f in files]
        except ValueError as e:
            return jsonify({
                "success": False,
                "error": str(e),
            }), 400
        
        rc, _, stderr = _run_git_command(project_path, ["add"] + safe_files, check=False)
        if rc != 0:
            return jsonify({
                "success": False,
                "error": f"Failed to stage files: {stderr}",
            }), 500
    
    # Create commit
    cmd = ["commit", "-m", message]
    if amend:
        cmd.append("--amend")
        if not message:
            cmd.append("--no-edit")
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to create commit",
        }), 400
    
    # Get the commit hash
    rc2, hash_stdout, _ = _run_git_command(
        project_path,
        ["rev-parse", "HEAD"],
        check=False
    )
    commit_hash = hash_stdout.strip() if rc2 == 0 else ""
    
    return jsonify({
        "success": True,
        "message": "Commit created successfully",
        "data": {
            "hash": commit_hash,
            "shortHash": commit_hash[:7] if commit_hash else "",
            "amended": amend,
        },
    })


@bp.route("/push", methods=["POST"])
def push() -> Any:
    """Push commits to remote.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Request Body:
        remote: Remote name (default: origin)
        branch: Branch name (default: current branch)
        force: Whether to force push (default: false)
        
    Returns:
        JSON response confirming push.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    data = request.get_json() or {}
    remote = data.get("remote", "origin")
    branch = data.get("branch", "")
    force = data.get("force", False)
    
    cmd = ["push", remote]
    
    if branch:
        try:
            _safe_git_ref(branch)
            cmd.append(branch)
        except ValueError as e:
            return jsonify({
                "success": False,
                "error": str(e),
            }), 400
    
    if force:
        cmd.append("--force-with-lease")
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    # Check for common errors
    error_msg = stderr.lower()
    if "no upstream" in error_msg or "upstream" in error_msg and "set" in error_msg:
        # Try to set upstream
        rc2, stdout2, stderr2 = _run_git_command(
            project_path,
            ["push", "-u", remote, branch or "HEAD"],
            check=False
        )
        if rc2 == 0:
            return jsonify({
                "success": True,
                "message": "Pushed and set upstream successfully",
                "data": {"upstreamSet": True},
            })
        rc, stdout, stderr = rc2, stdout2, stderr2
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to push",
        }), 400
    
    return jsonify({
        "success": True,
        "message": "Pushed successfully",
        "data": {
            "remote": remote,
            "branch": branch,
        },
    })


@bp.route("/pull", methods=["POST"])
def pull() -> Any:
    """Pull changes from remote.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Request Body:
        remote: Remote name (default: origin)
        branch: Branch name (default: current branch)
        rebase: Whether to rebase instead of merge (default: false)
        
    Returns:
        JSON response confirming pull.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    data = request.get_json() or {}
    remote = data.get("remote", "origin")
    branch = data.get("branch", "")
    rebase = data.get("rebase", False)
    
    cmd = ["pull", remote]
    
    if branch:
        try:
            _safe_git_ref(branch)
            cmd.append(branch)
        except ValueError as e:
            return jsonify({
                "success": False,
                "error": str(e),
            }), 400
    
    if rebase:
        cmd.append("--rebase")
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to pull",
        }), 400
    
    return jsonify({
        "success": True,
        "message": "Pulled successfully",
        "data": {
            "remote": remote,
            "branch": branch,
            "output": stdout,
        },
    })


@bp.route("/checkout", methods=["POST"])
def checkout() -> Any:
    """Checkout/switch to a branch.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Request Body:
        branch: Branch name to checkout
        create: Whether to create the branch if it doesn't exist (default: false)
        
    Returns:
        JSON response confirming checkout.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    branch_name = data.get("branch", "").strip()
    create = data.get("create", False)
    
    if not branch_name:
        return jsonify({
            "success": False,
            "error": "Branch name is required",
        }), 400
    
    try:
        _safe_git_ref(branch_name)
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 400
    
    cmd = ["checkout"]
    if create:
        cmd.append("-b")
    cmd.append(branch_name)
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to checkout branch",
        }), 400
    
    return jsonify({
        "success": True,
        "message": f"Switched to branch '{branch_name}'",
        "data": {
            "branch": branch_name,
            "created": create,
        },
    })


@bp.route("/merge", methods=["POST"])
def merge() -> Any:
    """Merge a branch into the current branch.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Request Body:
        branch: Branch name to merge
        no_ff: Whether to create a merge commit even if fast-forward is possible
        
    Returns:
        JSON response confirming merge.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    branch_name = data.get("branch", "").strip()
    no_ff = data.get("no_ff", False)
    
    if not branch_name:
        return jsonify({
            "success": False,
            "error": "Branch name is required",
        }), 400
    
    try:
        _safe_git_ref(branch_name)
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 400
    
    cmd = ["merge", branch_name]
    if no_ff:
        cmd.append("--no-ff")
    
    rc, stdout, stderr = _run_git_command(project_path, cmd, check=False)
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to merge branch",
        }), 400
    
    return jsonify({
        "success": True,
        "message": f"Merged branch '{branch_name}'",
        "data": {
            "branch": branch_name,
            "output": stdout,
        },
    })


@bp.route("/clone", methods=["POST"])
def clone() -> Any:
    """Clone a repository with optional authentication.
    
    Request Body:
        url: Repository URL to clone
        path: Local directory to clone into
        branch: (optional) Branch to checkout after cloning
        depth: (optional) Create a shallow clone with specified depth
        auth: (optional) Authentication object with:
            - token: Personal access token
            - username: Username for basic auth
            - password: Password for basic auth
            - sshKeyPath: Path to SSH private key
        
    Returns:
        JSON response confirming clone.
    """
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    url = data.get("url", "").strip()
    path = data.get("path", "").strip()
    branch = data.get("branch", "").strip()
    depth = data.get("depth")
    auth = data.get("auth", {})
    
    if not url:
        return jsonify({
            "success": False,
            "error": "Repository URL is required",
        }), 400
    
    if not path:
        return jsonify({
            "success": False,
            "error": "Target path is required",
        }), 400
    
    # Validate URL (basic check)
    if not (url.startswith("http://") or url.startswith("https://") or 
            url.startswith("git@") or url.startswith("git://")):
        return jsonify({
            "success": False,
            "error": "Invalid repository URL",
        }), 400
    
    # Validate path against allowed directories (same rules as projects)
    from .projects import _validate_project_path_input
    is_valid, error_msg = _validate_project_path_input(path)
    if not is_valid:
        return jsonify({
            "success": False,
            "error": error_msg,
        }), 400
    
    # Resolve and validate path
    try:
        target_path = Path(path).expanduser().resolve()
        target_path.parent.mkdir(parents=True, exist_ok=True)
    except (OSError, ValueError) as e:
        return jsonify({
            "success": False,
            "error": f"Invalid path: {e}",
        }), 400
    
    # Setup authentication
    env: dict[str, str] = {}
    token = auth.get("token") if isinstance(auth, dict) else None
    username = auth.get("username") if isinstance(auth, dict) else None
    password = auth.get("password") if isinstance(auth, dict) else None
    ssh_key = auth.get("sshKeyPath") if isinstance(auth, dict) else None
    
    env, url = _setup_git_auth(url, env, token, username, password, ssh_key)
    
    cmd = ["clone", url, str(target_path)]
    
    if branch:
        cmd.extend(["--branch", branch, "--single-branch"])
    
    if depth and isinstance(depth, int) and depth > 0:
        cmd.extend(["--depth", str(depth)])
    
    rc, stdout, stderr = _run_git_command(Path.cwd(), cmd, check=False, env=env)
    
    if rc != 0:
        # Sanitize error message to avoid leaking credentials
        error_msg = stderr or "Failed to clone repository"
        if token and token in error_msg:
            error_msg = error_msg.replace(token, "***")
        return jsonify({
            "success": False,
            "error": error_msg,
        }), 400
    
    return jsonify({
        "success": True,
        "message": "Repository cloned successfully",
        "data": {
            "url": data.get("url", "").strip(),  # Return original URL
            "path": str(target_path),
            "branch": branch or "default",
            "authUsed": bool(token or (username and password) or ssh_key or _find_ssh_key()),
        },
    })


@bp.route("/remote", methods=["GET"])
def get_remotes() -> Any:
    """Get list of remotes.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided)
        
    Returns:
        JSON response with list of remotes.
    """
    project_id = request.args.get("project")
    project_path = _get_project_path(project_id)
    
    if not project_path:
        return jsonify({
            "success": False,
            "error": "Project not found",
        }), 404
    
    if not _is_git_repo(project_path):
        return jsonify({
            "success": False,
            "error": "Not a git repository",
        }), 400
    
    rc, stdout, stderr = _run_git_command(
        project_path,
        ["remote", "-v"],
        check=False
    )
    
    if rc != 0:
        return jsonify({
            "success": False,
            "error": stderr or "Failed to get remotes",
        }), 500
    
    remotes = {}
    for line in stdout.strip().split("\n"):
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 3:
            name = parts[0]
            url = parts[1]
            remote_type = "fetch" if "(fetch)" in line else "push"
            
            if name not in remotes:
                remotes[name] = {"name": name}
            remotes[name][remote_type] = url
    
    return jsonify({
        "success": True,
        "data": {
            "remotes": list(remotes.values()),
        },
    })


@bp.route("/auth-test", methods=["POST"])
def test_git_auth() -> Any:
    """Test if git authentication works for a repository.
    
    Request Body:
        url: Repository URL to test
        auth: (optional) Authentication object with:
            - token: Personal access token
            - username: Username for basic auth
            - password: Password for basic auth
            - sshKeyPath: Path to SSH private key
        
    Returns:
        JSON response with auth test result.
    """
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    url = data.get("url", "").strip()
    auth = data.get("auth", {})
    
    if not url:
        return jsonify({
            "success": False,
            "error": "Repository URL is required",
        }), 400
    
    # Validate URL
    if not (url.startswith("http://") or url.startswith("https://") or 
            url.startswith("git@") or url.startswith("git://")):
        return jsonify({
            "success": False,
            "error": "Invalid repository URL",
        }), 400
    
    # Setup authentication
    env: dict[str, str] = {}
    token = auth.get("token") if isinstance(auth, dict) else None
    username = auth.get("username") if isinstance(auth, dict) else None
    password = auth.get("password") if isinstance(auth, dict) else None
    ssh_key = auth.get("sshKeyPath") if isinstance(auth, dict) else None
    
    env, url = _setup_git_auth(url, env, token, username, password, ssh_key)
    
    # Try ls-remote to test auth without cloning
    cmd = ["ls-remote", "--heads", url]
    
    rc, stdout, stderr = _run_git_command(Path.cwd(), cmd, check=False, env=env)
    
    # Determine auth method used
    auth_method = "none"
    if ssh_key or (url.startswith("git@") and _find_ssh_key()):
        auth_method = "ssh_key"
    elif token:
        auth_method = "token"
    elif username and password:
        auth_method = "basic_auth"
    elif os.getenv("GITHUB_TOKEN") or os.getenv("GITLAB_TOKEN") or os.getenv("GIT_TOKEN"):
        auth_method = "env_token"
    
    if rc != 0:
        error_msg = stderr or "Authentication failed"
        # Sanitize error message
        if token and token in error_msg:
            error_msg = error_msg.replace(token, "***")
        if password and password in error_msg:
            error_msg = error_msg.replace(password, "***")
        
        return jsonify({
            "success": False,
            "error": error_msg,
            "data": {
                "url": data.get("url", "").strip(),
                "authMethod": auth_method,
                "authenticated": False,
            },
        }), 401
    
    return jsonify({
        "success": True,
        "message": "Authentication successful",
        "data": {
            "url": data.get("url", "").strip(),
            "authMethod": auth_method,
            "authenticated": True,
            "branches": len(stdout.strip().split("\n")) if stdout.strip() else 0,
        },
    })
