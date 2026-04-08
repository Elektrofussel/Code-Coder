"""Updates API routes for Code-Coder WebUI.

Provides endpoints for checking and installing updates for code-coder,
agents, and the WebUI itself.
"""

from __future__ import annotations

import json
import os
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
        
        # Get latest tag
        returncode, stdout, stderr = _run_command(
            ["git", "describe", "--tags", "--abbrev=0", f"origin/{update_branch}"],
            cwd=REPO_PATH,
            timeout=30,
        )
        
        if returncode == 0 and stdout.strip():
            remote_version = stdout.strip().lstrip("v")
        else:
            # Fallback: check origin/main VERSION file
            returncode, stdout, stderr = _run_command(
                ["git", "show", f"origin/{update_branch}:VERSION"],
                cwd=REPO_PATH,
                timeout=30,
            )
            remote_version = stdout.strip() if returncode == 0 else None
        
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
        _, status_output, _ = _run_command(
            ["git", "status", "--porcelain"],
            cwd=REPO_PATH,
            timeout=30,
        )
        has_local_changes = bool(status_output.strip())
        
        return {
            "remote_version": remote_version or "unknown",
            "local_version": APP_VERSION,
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
                version_match = re.search(r'(\d+\.\d+\.?\d*)', version)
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
            version_match = re.search(r'(\d+\.\d+\.?\d*)', version)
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
            "command": f"pip install -U {agent_name}",
            "package": agent_name,
        }
    elif cmd.startswith("npm") or agent_name in ("codex", "gemini"):
        return {
            "method": "npm",
            "command": f"npm install -g {agent_name}",
            "package": agent_name,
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
            "repo_path": str(REPO_PATH),
            "install_script_available": INSTALL_SCRIPT.exists(),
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
    if UPDATE_LOCK_FILE.exists():
        yield emit("error", "Another update is already in progress.")
        return
    UPDATE_LOCK_FILE.write_text(json.dumps({"pid": os.getpid(), "started_at": time.time()}))
    
    try:
        yield emit("status", "Starting update process...")
        update_branch = _get_update_branch()
        
        # Check local changes
        _, status_output, _ = _run_command(
            ["git", "status", "--porcelain"],
            cwd=REPO_PATH,
            timeout=30,
        )
        has_local_changes = bool(status_output.strip())
        
        if has_local_changes and not force:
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
        
        yield emit("status", f"Using {method} update method on branch {update_branch}...")
        
        if method == "script":
            # Run install script in a narrow mode to avoid unrelated mutations.
            yield emit("progress", "Running install script...", percent=10)
            
            env_vars = {"NON_INTERACTIVE": "1", "CODER_BRANCH": update_branch}
            
            try:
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
                    for line in process.stdout:
                        line = line.strip()
                        if line:
                            yield emit("output", line)
                    
                    process.wait(timeout=900)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    yield emit("error", "Installation timed out after 15 minutes")
                    return
                
                if process.returncode == 0:
                    yield emit("success", "Update completed successfully. Restart the WebUI to apply changes.", 
                              percent=100, needs_restart=True)
                else:
                    yield emit("error", f"Update failed with code {process.returncode}")
                    
            except Exception as e:
                yield emit("error", f"Failed to run install script: {str(e)}")
                
        else:
            yield emit("progress", "Fetching from remote...", percent=20)
            rc, out, err = _run_command(
                ["git", "fetch", "--tags", "origin"],
                cwd=REPO_PATH,
                timeout=120,
            )
            if rc != 0:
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
                    yield emit("error", f"Failed to stash changes: {err}")
                    return
            
            yield emit("progress", "Pulling updates...", percent=50)
            rc, out, err = _run_command(
                ["git", "pull", "--ff-only", "origin", update_branch],
                cwd=REPO_PATH,
                timeout=300,
            )
            
            if rc != 0:
                yield emit("error", f"Git pull failed: {err}")
                return
            
            if out.strip():
                yield emit("output", out.strip())
            
            yield emit("progress", "Reinstalling package...", percent=75)
            rc, out, err = _run_command(
                ["python3", "-m", "pip", "install", "-e", "."],
                cwd=REPO_PATH,
                timeout=900,
            )
            
            if rc != 0:
                yield emit("error", f"Package install failed: {err}")
                return
            
            yield emit("output", "Package reinstalled successfully")
            yield emit("progress", "Update files installed. WebUI restart required to apply changes.", percent=95)
            yield emit("success", "Update completed. Restart the WebUI to apply changes.", percent=100, needs_restart=True)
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
        cmd = ["pip", "install", "-U", install_info["package"]]
    elif install_info["method"] == "npm":
        cmd = ["npm", "install", "-g", install_info["package"]]
    else:
        yield emit("error", "Unsupported installation method")
        return
    
    yield emit("progress", f"Running: {' '.join(cmd)}", percent=30)
    
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        
        output_lines = []
        try:
            for line in process.stdout:
                line = line.strip()
                if line:
                    output_lines.append(line)
                    yield emit("output", line)
            
            process.wait(timeout=300)  # 5 minute timeout for agent install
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
            yield emit("error", f"Installation failed with code {process.returncode}")
            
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
