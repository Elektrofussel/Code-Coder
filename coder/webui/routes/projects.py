"""Projects API routes for Code-Coder WebUI."""

import re
import shlex
from pathlib import Path
from typing import Any

from flask import Blueprint, jsonify, request

from ..services.project_registry import get_registry

bp = Blueprint("projects", __name__, url_prefix="/api/projects")


def _validate_project_name_input(name: str) -> tuple[bool, str]:
    """Validate project name input before passing to registry.
    
    Args:
        name: The project name to validate.
        
    Returns:
        Tuple of (is_valid, error_message).
    """
    if not name or not isinstance(name, str):
        return False, "Project name is required"
    
    if not name.strip():
        return False, "Project name cannot be empty"
    
    # Check for HTML tags
    if re.search(r'<[^>]+>', name):
        return False, "Project name cannot contain HTML tags"
    
    # Check for allowed characters (letters, numbers, spaces, hyphens, underscores)
    if re.search(r'[^\w\s\-_]', name):
        return False, "Project name can only contain letters, numbers, spaces, hyphens, and underscores"
    
    if len(name) > 100:
        return False, "Project name cannot exceed 100 characters"
    
    return True, ""


def _validate_project_path_input(path: str) -> tuple[bool, str]:
    """Validate project path input before passing to registry.
    
    Args:
        path: The project path to validate.
        
    Returns:
        Tuple of (is_valid, error_message).
    """
    if not path or not isinstance(path, str):
        return False, "Project path is required"
    
    # Check for path traversal
    if '..' in path:
        return False, "Path traversal not allowed"
    
    # Check allowed base directories
    allowed_bases = ['/home', '/tmp', '/opt', '/var', '/workspace']
    if not any(path.startswith(base) for base in allowed_bases):
        return False, f"Path must be in allowed directories: {allowed_bases}"
    
    return True, ""


@bp.route("", methods=["GET"])
def list_projects() -> Any:
    """List all projects with pagination.
    
    Query Parameters:
        page: Page number (default: 1)
        per_page: Items per page (default: 20, max: 100)
    
    Returns:
        JSON response with projects list, active project ID, and pagination info.
    """
    registry = get_registry()
    
    # Pagination parameters
    try:
        page = request.args.get('page', 1, type=int)
        per_page = request.args.get('per_page', 20, type=int)
    except (ValueError, TypeError):
        return jsonify({
            "success": False,
            "error": "Invalid pagination parameters",
        }), 400
    
    # Validate pagination - return error for invalid values instead of silent correction
    if page < 1:
        return jsonify({
            "success": False,
            "error": "Page must be >= 1",
        }), 400
    if per_page < 1:
        return jsonify({
            "success": False,
            "error": "per_page must be >= 1",
        }), 400
    if per_page > 100:
        return jsonify({
            "success": False,
            "error": "per_page must be <= 100",
        }), 400
    
    all_projects = registry.list_projects()
    total = len(all_projects)
    
    # Slice for pagination
    start = (page - 1) * per_page
    end = start + per_page
    projects = all_projects[start:end]
    
    return jsonify({
        "success": True,
        "data": {
            "projects": projects,
            "activeProjectId": registry.get_active_project_id(),
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total": total,
                "pages": max(1, (total + per_page - 1) // per_page)
            }
        },
    })


@bp.route("/active", methods=["GET"])
def get_active_project() -> Any:
    """Get the currently active project.
    
    Returns:
        JSON response with active project details.
    """
    registry = get_registry()
    active = registry.get_active_project()
    
    if active is None:
        return jsonify({
            "success": False,
            "error": "No active project",
        }), 404
    
    return jsonify({
        "success": True,
        "data": active,
    })


@bp.route("", methods=["POST"])
def create_project() -> Any:
    """Create a new project.
    
    Request Body:
        - name: Project name
        - path: Project path
        
    Returns:
        JSON response with created project details.
    """
    registry = get_registry()
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    
    if not data or "name" not in data or "path" not in data:
        return jsonify({
            "success": False,
            "error": "Missing required fields: name and path",
        }), 400
    
    name = data["name"]
    path = data["path"]
    
    # Validate project name input
    is_valid, error_msg = _validate_project_name_input(name)
    if not is_valid:
        return jsonify({
            "success": False,
            "error": error_msg,
        }), 400
    
    # Validate project path input
    is_valid, error_msg = _validate_project_path_input(path)
    if not is_valid:
        return jsonify({
            "success": False,
            "error": error_msg,
        }), 400
    
    try:
        project = registry.create_project(name, path)
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 400
    
    # Set as active if it's the first project
    if len(registry.list_projects()) == 1:
        registry.set_active_project(project["id"])
    
    return jsonify({
        "success": True,
        "data": project,
    }), 201


@bp.route("/<project_id>", methods=["GET"])
def get_project(project_id: str) -> Any:
    """Get project details.
    
    Args:
        project_id: The project ID.
        
    Returns:
        JSON response with project details.
    """
    registry = get_registry()
    project = registry.get_project(project_id)
    
    if project is None:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    return jsonify({
        "success": True,
        "data": project,
    })


@bp.route("/<project_id>", methods=["PUT"])
def update_project(project_id: str) -> Any:
    """Update a project.
    
    Args:
        project_id: The project ID.
        
    Request Body:
        - name: (optional) New project name
        - path: (optional) New project path
        
    Returns:
        JSON response with updated project details.
    """
    registry = get_registry()
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    
    if not data:
        return jsonify({
            "success": False,
            "error": "No update data provided",
        }), 400
    
    updates: dict[str, Any] = {}
    
    if "name" in data:
        # Validate project name input
        is_valid, error_msg = _validate_project_name_input(data["name"])
        if not is_valid:
            return jsonify({
                "success": False,
                "error": error_msg,
            }), 400
        updates["name"] = data["name"]
    
    if "path" in data:
        # Validate project path input
        is_valid, error_msg = _validate_project_path_input(data["path"])
        if not is_valid:
            return jsonify({
                "success": False,
                "error": error_msg,
            }), 400
        updates["path"] = data["path"]
    
    if not updates:
        return jsonify({
            "success": False,
            "error": "No valid fields to update",
        }), 400
    
    try:
        project = registry.update_project(project_id, **updates)
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 400
    
    if project is None:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    return jsonify({
        "success": True,
        "data": project,
    })


@bp.route("/<project_id>", methods=["DELETE"])
def delete_project(project_id: str) -> Any:
    """Delete a project.
    
    Args:
        project_id: The project ID.
        
    Returns:
        JSON response confirming deletion.
    """
    registry = get_registry()
    deleted = registry.delete_project(project_id)
    
    if not deleted:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    return jsonify({
        "success": True,
        "message": f"Project {project_id} deleted successfully",
    })


@bp.route("/<project_id>/switch", methods=["POST"])
def switch_project(project_id: str) -> Any:
    """Switch to a project (set as active).
    
    Args:
        project_id: The project ID.
        
    Returns:
        JSON response confirming the switch.
    """
    registry = get_registry()
    switched = registry.set_active_project(project_id)
    
    if not switched:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    return jsonify({
        "success": True,
        "message": f"Switched to project {project_id}",
        "data": {"activeProjectId": project_id},
    })


@bp.route("/activate", methods=["POST"])
def activate_project() -> Any:
    """Activate a project by ID (POST method for frontend compatibility).
    
    Request Body:
        - projectId: The project ID to activate
        
    Returns:
        JSON response confirming activation.
    """
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    project_id = data.get("projectId")
    
    if not project_id:
        return jsonify({
            "success": False,
            "error": "Missing required field: projectId",
        }), 400
    
    registry = get_registry()
    switched = registry.set_active_project(project_id)
    
    if not switched:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    return jsonify({
        "success": True,
        "message": f"Activated project {project_id}",
        "data": {"activeProjectId": project_id},
    })


@bp.route("/<project_id>/chat", methods=["GET"])
def get_chat_history(project_id: str) -> Any:
    """Get chat history for a project.
    
    Args:
        project_id: The project ID.
        
    Returns:
        JSON response with chat messages.
    """
    registry = get_registry()
    
    # Verify project exists
    if registry.get_project(project_id) is None:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    messages = registry.get_chat_history(project_id)
    
    return jsonify({
        "success": True,
        "data": {"messages": messages},
    })


@bp.route("/<project_id>/chat", methods=["POST"])
def save_chat_message(project_id: str) -> Any:
    """Save a chat message for a project.
    
    Args:
        project_id: The project ID.
        
    Request Body:
        - role: Message role (user/assistant)
        - content: Message content
        
    Returns:
        JSON response with saved message.
    """
    registry = get_registry()
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    
    if not data or "role" not in data or "content" not in data:
        return jsonify({
            "success": False,
            "error": "Missing required fields: role and content",
        }), 400
    
    role = data["role"]
    content = data["content"]
    
    if role not in ("user", "assistant"):
        return jsonify({
            "success": False,
            "error": "Invalid role. Must be 'user' or 'assistant'",
        }), 400
    
    if not isinstance(content, str):
        return jsonify({
            "success": False,
            "error": "Invalid content. Must be a string",
        }), 400
    
    message = registry.save_chat_message(project_id, role, content)
    
    if message is None:
        return jsonify({
            "success": False,
            "error": f"Project not found: {project_id}",
        }), 404
    
    return jsonify({
        "success": True,
        "data": message,
    })


@bp.route("/clone", methods=["POST"])
def clone_project() -> Any:
    """Clone a git repository as a new project with optional authentication.
    
    Request Body:
        - name: Project name
        - url: Git repository URL (GitHub, Gitea, etc.)
        - path: Local directory to clone into
        - auth: (optional) Authentication object with:
            - token: Personal access token
            - username: Username for basic auth
            - password: Password for basic auth
            - sshKeyPath: Path to SSH private key
        
    Returns:
        JSON response with created project.
    """
    import os
    from urllib.parse import quote, urlparse
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json"
        }), 400
    
    data = request.get_json()
    name = data.get("name", "").strip()
    url = data.get("url", "").strip()
    path = data.get("path", "").strip()
    auth = data.get("auth", {})
    set_active = data.get("set_active", True)
    
    # Validate project name input
    is_valid, error_msg = _validate_project_name_input(name)
    if not is_valid:
        return jsonify({
            "success": False,
            "error": error_msg,
        }), 400
    
    if not url:
        return jsonify({
            "success": False,
            "error": "Repository URL is required"
        }), 400
        
    if not path:
        return jsonify({
            "success": False,
            "error": "Local path is required"
        }), 400
    
    # Validate project path input
    is_valid, error_msg = _validate_project_path_input(path)
    if not is_valid:
        return jsonify({
            "success": False,
            "error": error_msg,
        }), 400
    
    # Validate URL (basic check for git URLs)
    if not (url.startswith("http://") or url.startswith("https://") or url.startswith("git@")):
        return jsonify({
            "success": False,
            "error": "Invalid git repository URL"
        }), 400
    
    target_path = Path(path)
    
    # Check if directory already exists
    if target_path.exists():
        return jsonify({
            "success": False,
            "error": f"Directory already exists: {path}"
        }), 409
    
    try:
        # Create parent directory
        target_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Setup authentication
        env = os.environ.copy()
        original_url = url
        token = auth.get("token") if isinstance(auth, dict) else None
        username = auth.get("username") if isinstance(auth, dict) else None
        password = auth.get("password") if isinstance(auth, dict) else None
        ssh_key = auth.get("sshKeyPath") if isinstance(auth, dict) else None
        
        # SSH authentication
        if url.startswith("git@"):
            # Use provided SSH key or find one
            if ssh_key:
                if not Path(ssh_key).is_file():
                    return jsonify({
                        "success": False,
                        "error": f"SSH key not found or not a file: {ssh_key}"
                    }), 400
                env["GIT_SSH_COMMAND"] = f"ssh -i {shlex.quote(ssh_key)} -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null"
            else:
                # Try to find SSH key
                ssh_dir = Path.home() / ".ssh"
                if ssh_dir.exists():
                    for key_name in ["id_ed25519", "id_rsa", "id_ecdsa"]:
                        key_path = ssh_dir / key_name
                        if key_path.exists():
                            env["GIT_SSH_COMMAND"] = f"ssh -i {key_path} -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null"
                            break
        
        # HTTPS authentication
        elif url.startswith("https://"):
            if token:
                # Use token as username
                url = url.replace("https://", f"https://{token}@")
            elif username and password:
                # Use basic auth
                user = quote(username, safe='')
                pwd = quote(password, safe='')
                url = url.replace("https://", f"https://{user}:{pwd}@")
            else:
                # Try env vars
                env_token = os.getenv("GITHUB_TOKEN") or os.getenv("GITLAB_TOKEN") or os.getenv("GIT_TOKEN")
                if env_token:
                    url = url.replace("https://", f"https://{env_token}@")
                else:
                    env_user = os.getenv("GIT_USERNAME")
                    env_pass = os.getenv("GIT_PASSWORD")
                    if env_user and env_pass:
                        user = quote(env_user, safe='')
                        pwd = quote(env_pass, safe='')
                        url = url.replace("https://", f"https://{user}:{pwd}@")
        
        # Clone the repository
        import subprocess
        result = subprocess.run(
            ["git", "clone", url, str(target_path)],
            capture_output=True,
            text=True,
            timeout=120,
            env=env
        )
        
        if result.returncode != 0:
            error_msg = result.stderr
            # Sanitize error to avoid leaking credentials
            if token and token in error_msg:
                error_msg = error_msg.replace(token, "***")
            if password and password in error_msg:
                error_msg = error_msg.replace(password, "***")
            return jsonify({
                "success": False,
                "error": f"Git clone failed: {error_msg}"
            }), 500
        
        # Create project in registry
        registry = get_registry()
        project = registry.add_project(name, str(target_path))
        if set_active:
            registry.set_active_project(project["id"])
            project = registry.get_project(project["id"]) or project
        
        return jsonify({
            "success": True,
            "message": f"Project cloned successfully from {original_url}",
            "data": project,
            "activeProjectId": registry.get_active_project_id(),
        }), 201
        
    except subprocess.TimeoutExpired:
        return jsonify({
            "success": False,
            "error": "Git clone timed out (120s). Repository may be too large."
        }), 504
    except Exception as e:
        return jsonify({
            "success": False,
            "error": f"Failed to clone project: {str(e)}"
        }), 500
