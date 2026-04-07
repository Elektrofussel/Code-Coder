"""Projects API routes for Code-Coder WebUI."""

from typing import Any

from flask import Blueprint, jsonify, request

from ..services.project_registry import get_registry

bp = Blueprint("projects", __name__, url_prefix="/api/projects")


@bp.route("", methods=["GET"])
def list_projects() -> Any:
    """List all projects.
    
    Returns:
        JSON response with projects list and active project ID.
    """
    registry = get_registry()
    data = registry.list_projects_with_active()
    
    return jsonify({
        "success": True,
        "data": data,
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
    
    if not name or not isinstance(name, str):
        return jsonify({
            "success": False,
            "error": "Invalid project name",
        }), 400
    
    if not path or not isinstance(path, str):
        return jsonify({
            "success": False,
            "error": "Invalid project path",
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
        if not data["name"] or not isinstance(data["name"], str):
            return jsonify({
                "success": False,
                "error": "Invalid project name",
            }), 400
        updates["name"] = data["name"]
    
    if "path" in data:
        if not data["path"] or not isinstance(data["path"], str):
            return jsonify({
                "success": False,
                "error": "Invalid project path",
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
    """Clone a git repository as a new project.
    
    Request Body:
        - name: Project name
        - url: Git repository URL (GitHub, Gitea, etc.)
        - path: Local directory to clone into
        
    Returns:
        JSON response with created project.
    """
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json"
        }), 400
    
    data = request.get_json()
    name = data.get("name", "").strip()
    url = data.get("url", "").strip()
    path = data.get("path", "").strip()
    
    if not name:
        return jsonify({
            "success": False,
            "error": "Project name is required"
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
        
        # Clone the repository
        import subprocess
        result = subprocess.run(
            ["git", "clone", url, str(target_path)],
            capture_output=True,
            text=True,
            timeout=120
        )
        
        if result.returncode != 0:
            return jsonify({
                "success": False,
                "error": f"Git clone failed: {result.stderr}"
            }), 500
        
        # Create project in registry
        registry = get_registry()
        project = registry.add_project(name, str(target_path))
        
        return jsonify({
            "success": True,
            "message": f"Project cloned successfully from {url}",
            "data": project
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

