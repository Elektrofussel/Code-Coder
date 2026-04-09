"""Workspace API routes for Code-Coder WebUI.

Provides file browser functionality for project directories.
"""

import mimetypes
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from flask import Blueprint, jsonify, request, send_file
from werkzeug.utils import secure_filename

from .. import config
from ..server import upload_rate_limit
from ..services.project_registry import get_registry

bp = Blueprint("workspace", __name__, url_prefix="/api/workspace")

# Maximum file size for reading content directly (5MB)
MAX_READ_SIZE = 5 * 1024 * 1024

# Binary file extensions that should not be displayed as text
BINARY_EXTENSIONS = {
    ".exe", ".dll", ".so", ".dylib", ".bin",
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".ico", ".svg",
    ".mp3", ".mp4", ".avi", ".mov", ".wmv", ".flv", ".webm",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".zip", ".tar", ".gz", ".bz2", ".7z", ".rar",
    ".pyc", ".pyo", ".class", ".o", ".obj", ".a", ".lib",
}


def get_project_path(project_id: str | None) -> Path | None:
    """Get the filesystem path for a project.
    
    Args:
        project_id: The project ID, or None for active project.
        
    Returns:
        Path to the project root, or None if not found.
    """
    registry = get_registry()
    
    if project_id:
        project = registry.get_project(project_id)
        if project is None:
            return None
        return Path(project["path"])
    else:
        # Get active project
        project = registry.get_active_project()
        if project is None:
            return None
        return Path(project["path"])


def is_path_within_sandbox(full_path: Path, project_path: Path) -> bool:
    """Check if a path is within the project sandbox.
    
    Args:
        full_path: The path to check.
        project_path: The project root path.
        
    Returns:
        True if path is within project root, False otherwise.
    """
    try:
        full_path = full_path.resolve()
        project_path = project_path.resolve()
        try:
            full_path.relative_to(project_path)
            return True
        except ValueError:
            return False
    except (OSError, ValueError):
        return False


def get_file_info(file_path: Path, project_path: Path) -> dict[str, Any]:
    """Get information about a file or directory.
    
    Args:
        file_path: Path to the file or directory.
        project_path: The project root path for relative path calculation.
        
    Returns:
        Dictionary with file metadata.
    """
    stat = file_path.stat()
    
    # Calculate relative path
    try:
        rel_path = str(file_path.relative_to(project_path))
    except ValueError:
        rel_path = file_path.name
    
    info = {
        "name": file_path.name,
        "path": rel_path,
        "type": "directory" if file_path.is_dir() else "file",
        "size": stat.st_size if file_path.is_file() else None,
        "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
        "created": datetime.fromtimestamp(stat.st_ctime).isoformat(),
    }
    
    if file_path.is_file():
        # Detect mime type
        mime_type, _ = mimetypes.guess_type(str(file_path))
        info["mime_type"] = mime_type or "application/octet-stream"
        
        # Check if binary
        ext = file_path.suffix.lower()
        info["is_binary"] = ext in BINARY_EXTENSIONS
    
    return info


def is_binary_file(file_path: Path) -> bool:
    """Check if a file is binary.
    
    Args:
        file_path: Path to the file.
        
    Returns:
        True if file appears to be binary.
    """
    ext = file_path.suffix.lower()
    if ext in BINARY_EXTENSIONS:
        return True
    
    # Check for null bytes in first 1024 bytes
    try:
        with open(file_path, "rb") as f:
            chunk = f.read(1024)
            if b"\x00" in chunk:
                return True
    except (IOError, OSError):
        return True
    
    return False


def list_directory(directory: Path, project_path: Path) -> list[dict[str, Any]]:
    """List contents of a directory.
    
    Args:
        directory: Path to the directory.
        project_path: The project root path.
        
    Returns:
        List of file/directory info dictionaries.
    """
    items = []
    
    try:
        for item in sorted(directory.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            # Skip hidden files
            if item.name.startswith("."):
                continue
            items.append(get_file_info(item, project_path))
    except (OSError, PermissionError):
        pass
    
    return items


def _write_new_file_content(file_path: Path, content: str) -> None:
    """Create a new text file with optional initial content."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with open(file_path, "w", encoding="utf-8") as handle:
        handle.write(content)


# ============================================
# Routes - Order matters! More specific first.
# ============================================

@bp.route("/rename", methods=["POST"])
def rename_item() -> Any:
    """Rename a file or directory.
    
    Request Body:
        old_path: Current path.
        new_path: New path.
        project: Project ID (optional).
        
    Returns:
        JSON response confirming rename.
    """
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    
    if "old_path" not in data or "new_path" not in data:
        return jsonify({
            "success": False,
            "error": "Missing required fields: old_path, new_path",
        }), 400
    
    project_id = data.get("project") or request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    old_full_path = project_path / data["old_path"]
    new_full_path = project_path / data["new_path"]
    
    if not is_path_within_sandbox(old_full_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: old_path outside project root",
        }), 403
    
    if not is_path_within_sandbox(new_full_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: new_path outside project root",
        }), 403
    
    if not old_full_path.exists():
        return jsonify({
            "success": False,
            "error": f"Path not found: {data['old_path']}",
        }), 404
    
    if new_full_path.exists():
        return jsonify({
            "success": False,
            "error": f"Destination already exists: {data['new_path']}",
        }), 409
    
    try:
        # Create parent directories if needed
        new_full_path.parent.mkdir(parents=True, exist_ok=True)
        old_full_path.rename(new_full_path)
        
        return jsonify({
            "success": True,
            "message": f"Renamed: {data['old_path']} -> {data['new_path']}",
            "data": get_file_info(new_full_path, project_path),
        })
    except (OSError, IOError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to rename: {e}",
        }), 500


@bp.route("/<path:file_path>/content", methods=["GET"])
def get_file_content(file_path: str) -> Any:
    """Get file content.
    
    Query Parameters:
        project: Project ID (optional).
        
    Args:
        file_path: Path to file.
        
    Returns:
        File content as text or error if binary.
    """
    project_id = request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    full_path = project_path / file_path
    
    if not is_path_within_sandbox(full_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: path outside project root",
        }), 403
    
    if not full_path.exists():
        return jsonify({
            "success": False,
            "error": f"File not found: {file_path}",
        }), 404
    
    if full_path.is_dir():
        return jsonify({
            "success": False,
            "error": "Cannot read content of a directory",
        }), 400
    
    # Check file size
    try:
        size = full_path.stat().st_size
        if size > MAX_READ_SIZE:
            return jsonify({
                "success": False,
                "error": f"File too large to read ({size} bytes). Use download instead.",
            }), 413
    except (OSError, IOError) as e:
        return jsonify({
            "success": False,
            "error": f"Cannot access file: {e}",
        }), 500
    
    # Check if binary
    if is_binary_file(full_path):
        return jsonify({
            "success": False,
            "error": "Cannot display binary file content",
            "is_binary": True,
        }), 400
    
    # Read file content
    try:
        with open(full_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        
        return jsonify({
            "success": True,
            "data": {
                "path": file_path,
                "content": content,
                "size": size,
                "encoding": "utf-8",
            },
        })
    except (IOError, OSError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to read file: {e}",
        }), 500


@bp.route("/<path:file_path>/upload", methods=["POST"])
@upload_rate_limit(max_uploads=10, window=60)
def upload_file(file_path: str) -> Any:
    """Upload a file.
    
    Query Parameters:
        project: Project ID (optional).
        
    Args:
        file_path: Directory path where file should be uploaded, or full file path.
        
    Request Body:
        file: The file to upload (multipart/form-data).
        filename: Optional filename override.
        
    Returns:
        JSON response confirming upload.
    """
    project_id = request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    if "file" not in request.files:
        return jsonify({
            "success": False,
            "error": "No file provided",
        }), 400
    
    uploaded_file = request.files["file"]
    if uploaded_file.filename == "":
        return jsonify({
            "success": False,
            "error": "Empty filename",
        }), 400
    
    # Determine target path
    filename_override = request.form.get("filename")
    filename = filename_override or secure_filename(uploaded_file.filename)
    
    full_path = project_path / file_path
    
    # If file_path points to an existing directory, upload into it
    if full_path.is_dir():
        target_path = full_path / filename
    else:
        # Use the provided path as the target filename
        target_path = full_path
    
    if not is_path_within_sandbox(target_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: path outside project root",
        }), 403
    
    # Create parent directories
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
    except (OSError, IOError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to create directories: {e}",
        }), 500
    
    # Check file size before saving
    uploaded_file.seek(0, 2)  # Seek to end of file
    file_size = uploaded_file.tell()  # Get current position (file size)
    uploaded_file.seek(0)  # Reset to beginning for saving
    
    if file_size > config.MAX_UPLOAD_SIZE:
        return jsonify({
            "success": False,
            "error": "File too large. Maximum size is 100MB.",
        }), 413
    
    # Save file
    try:
        uploaded_file.save(str(target_path))
        
        return jsonify({
            "success": True,
            "message": f"File uploaded: {target_path.name}",
            "data": get_file_info(target_path, project_path),
        }), 201
    except (OSError, IOError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to save file: {e}",
        }), 500


@bp.route("/<path:file_path>/download", methods=["GET"])
def download_file(file_path: str) -> Any:
    """Download a file.
    
    Query Parameters:
        project: Project ID (optional).
        as_attachment: If true, force download as attachment.
        
    Args:
        file_path: Path to file.
        
    Returns:
        File download response.
    """
    project_id = request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    full_path = project_path / file_path
    
    if not is_path_within_sandbox(full_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: path outside project root",
        }), 403
    
    if not full_path.exists():
        return jsonify({
            "success": False,
            "error": f"File not found: {file_path}",
        }), 404
    
    if full_path.is_dir():
        return jsonify({
            "success": False,
            "error": "Cannot download a directory directly",
        }), 400
    
    # Detect mime type
    mime_type, _ = mimetypes.guess_type(str(full_path))
    mime_type = mime_type or "application/octet-stream"
    
    as_attachment = request.args.get("as_attachment", "false").lower() == "true"
    
    try:
        return send_file(
            str(full_path),
            mimetype=mime_type,
            as_attachment=as_attachment,
            download_name=full_path.name,
        )
    except (OSError, IOError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to send file: {e}",
        }), 500


@bp.route("/<path:file_path>", methods=["GET"])
def get_path(file_path: str) -> Any:
    """List directory contents or get file info.
    
    Query Parameters:
        project: Project ID (optional).
        
    Args:
        file_path: Path to file or directory.
        
    Returns:
        JSON response with directory contents or file info.
    """
    project_id = request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    # Build full path
    full_path = project_path / file_path
    
    # Security check - ensure path is within project
    if not is_path_within_sandbox(full_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: path outside project root",
        }), 403
    
    if not full_path.exists():
        return jsonify({
            "success": False,
            "error": f"Path not found: {file_path}",
        }), 404
    
    if full_path.is_dir():
        # List directory contents
        items = list_directory(full_path, project_path)
        
        return jsonify({
            "success": True,
            "data": {
                "path": file_path,
                "items": items,
            },
        })
    else:
        # Return file info
        return jsonify({
            "success": True,
            "data": get_file_info(full_path, project_path),
        })


@bp.route("/<path:file_path>", methods=["PUT"])
def update_file(file_path: str) -> Any:
    """Update file content.
    
    Query Parameters:
        project: Project ID (optional).
        
    Args:
        file_path: Path to file.
        
    Request Body:
        content: New file content.
        
    Returns:
        JSON response confirming update.
    """
    project_id = request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    if "content" not in data:
        return jsonify({
            "success": False,
            "error": "Missing required field: content",
        }), 400
    
    full_path = project_path / file_path
    
    if not is_path_within_sandbox(full_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: path outside project root",
        }), 403
    
    if full_path.is_dir():
        return jsonify({
            "success": False,
            "error": "Cannot write to a directory",
        }), 400
    
    # Create parent directories if needed
    try:
        full_path.parent.mkdir(parents=True, exist_ok=True)
    except (OSError, IOError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to create parent directories: {e}",
        }), 500
    
    # Write file
    try:
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(data["content"])
        
        return jsonify({
            "success": True,
            "message": f"File updated: {file_path}",
            "data": get_file_info(full_path, project_path),
        })
    except (IOError, OSError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to write file: {e}",
        }), 500


@bp.route("/<path:file_path>", methods=["POST"])
def create_item(file_path: str) -> Any:
    """Create a new file or directory.
    
    Query Parameters:
        project: Project ID (optional).
        type: 'file' or 'directory' (default: 'file').
        
    Args:
        file_path: Path for the new item.
        
    Returns:
        JSON response confirming creation.
    """
    project_id = request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    item_type = request.args.get("type", "file")
    initial_content = ""
    if request.is_json:
        data = request.get_json(silent=True) or {}
        initial_content = str(data.get("content", ""))
    full_path = project_path / file_path
    
    if not is_path_within_sandbox(full_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: path outside project root",
        }), 403
    
    if full_path.exists():
        return jsonify({
            "success": False,
            "error": f"Path already exists: {file_path}",
        }), 409
    
    try:
        if item_type == "directory":
            full_path.mkdir(parents=True, exist_ok=False)
        else:
            _write_new_file_content(full_path, initial_content)
        
        return jsonify({
            "success": True,
            "message": f"{item_type.capitalize()} created: {file_path}",
            "data": get_file_info(full_path, project_path),
        }), 201
    except (OSError, IOError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to create {item_type}: {e}",
        }), 500


@bp.route("/<path:file_path>", methods=["DELETE"])
def delete_item(file_path: str) -> Any:
    """Delete a file or directory.
    
    Query Parameters:
        project: Project ID (optional).
        recursive: If true, delete directories recursively.
        
    Args:
        file_path: Path to delete.
        
    Returns:
        JSON response confirming deletion.
    """
    project_id = request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    recursive = request.args.get("recursive", "false").lower() == "true"
    full_path = project_path / file_path
    
    if not is_path_within_sandbox(full_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: path outside project root",
        }), 403
    
    if not full_path.exists():
        return jsonify({
            "success": False,
            "error": f"Path not found: {file_path}",
        }), 404
    
    # Prevent deleting the project root
    if full_path.resolve() == project_path.resolve():
        return jsonify({
            "success": False,
            "error": "Cannot delete project root directory",
        }), 403
    
    try:
        if full_path.is_dir():
            if recursive:
                shutil.rmtree(full_path)
            else:
                try:
                    full_path.rmdir()  # Only works if empty
                except OSError:
                    return jsonify({
                        "success": False,
                        "error": "Directory not empty. Use recursive=true to delete recursively.",
                    }), 409
        else:
            full_path.unlink()
        
        return jsonify({
            "success": True,
            "message": f"Deleted: {file_path}",
        })
    except (OSError, IOError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to delete: {e}",
        }), 500


@bp.route("", methods=["GET"])
def list_workspace_root() -> Any:
    """List root directory of workspace.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided).
        
    Returns:
        JSON response with directory contents.
    """
    project_id = request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    if not project_path.exists():
        return jsonify({
            "success": False,
            "error": "Project path does not exist",
        }), 404
    
    items = list_directory(project_path, project_path)
    
    return jsonify({
        "success": True,
        "data": {
            "path": "/",
            "items": items,
        },
    })


@bp.route("", methods=["POST"])
def create_item_root() -> Any:
    """Create a new file or directory at workspace root.
    
    Query Parameters:
        project: Project ID (optional).
        type: 'file' or 'directory' (default: 'file').
        name: Name for the new item (required when posting to root).
        
    Returns:
        JSON response confirming creation.
    """
    project_id = request.args.get("project")
    project_path = get_project_path(project_id)
    
    if project_path is None:
        return jsonify({
            "success": False,
            "error": "Project not found or no active project",
        }), 404
    
    item_type = request.args.get("type", "file")
    initial_content = ""
    
    # Get name from query params or JSON body
    name = request.args.get("name", "").strip()
    if not name and request.is_json:
        data = request.get_json() or {}
        name = data.get("name", "").strip()
        initial_content = str(data.get("content", ""))
    
    if not name:
        return jsonify({
            "success": False,
            "error": "Missing required parameter: name (provide via query param or JSON body)",
        }), 400
    
    # Sanitize name to prevent path traversal
    name = Path(name).name
    if not name or name == "." or name == "..":
        return jsonify({
            "success": False,
            "error": "Invalid name provided",
        }), 400
    
    full_path = project_path / name
    
    if not is_path_within_sandbox(full_path, project_path):
        return jsonify({
            "success": False,
            "error": "Access denied: path outside project root",
        }), 403
    
    if full_path.exists():
        return jsonify({
            "success": False,
            "error": f"Path already exists: {name}",
        }), 409
    
    try:
        if item_type == "directory":
            full_path.mkdir(parents=True, exist_ok=False)
        else:
            _write_new_file_content(full_path, initial_content)
        
        return jsonify({
            "success": True,
            "message": f"{item_type.capitalize()} created: {name}",
            "data": get_file_info(full_path, project_path),
        }), 201
    except (OSError, IOError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to create {item_type}: {e}",
        }), 500


@bp.route("/tree", methods=["GET"])
def get_workspace_tree() -> Any:
    """Get file tree for the active project.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided).
        depth: Maximum depth to traverse (default: 10, max: 20).
        
    Returns:
        JSON response with file tree.
    """
    try:
        project_id = request.args.get("project")
        project_path = get_project_path(project_id)
        
        if project_path is None:
            return jsonify({
                "success": False,
                "error": "Project not found or no active project",
            }), 404
        
        # Validate depth parameter
        try:
            max_depth = request.args.get("depth", 10, type=int)
        except (ValueError, TypeError):
            return jsonify({
                "success": False,
                "error": "Invalid depth parameter",
            }), 400
        
        if max_depth < 1:
            return jsonify({
                "success": False,
                "error": "depth must be >= 1",
            }), 400
        if max_depth > 20:
            return jsonify({
                "success": False,
                "error": "depth must be <= 20",
            }), 400
        
        # Track visited paths to prevent infinite loops from circular symlinks
        visited_paths: set[Path] = set()
        
        def build_tree(path: Path, current_depth: int = 0) -> dict[str, Any] | None:
            """Recursively build file tree."""
            # Resolve path to catch circular symlinks
            try:
                resolved_path = path.resolve()
            except (OSError, ValueError):
                return None
            
            # Prevent infinite loops from circular symlinks
            if resolved_path in visited_paths:
                return None
            
            if path.is_dir():
                visited_paths.add(resolved_path)
            
            info = {
                "name": path.name or "/",
                "path": str(path.relative_to(project_path)) if path != project_path else "/",
                "type": "directory" if path.is_dir() else "file",
            }
            
            if path.is_file():
                stat = path.stat()
                info["size"] = stat.st_size
                mime_type, _ = mimetypes.guess_type(str(path))
                info["mime_type"] = mime_type or "application/octet-stream"
            elif path.is_dir() and current_depth < max_depth:
                info["children"] = []
                try:
                    for item in sorted(path.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
                        # Skip hidden files and directories
                        if item.name.startswith("."):
                            continue
                        if not is_path_within_sandbox(item, project_path):
                            continue
                        try:
                            child = build_tree(item, current_depth + 1)
                            if child is not None:
                                info["children"].append(child)
                        except (OSError, PermissionError):
                            continue
                except (OSError, PermissionError):
                    pass
            
            return info
        
        tree = build_tree(project_path)
        
        if tree is None:
            return jsonify({
                "success": False,
                "error": "Failed to build tree",
            }), 500
        
        return jsonify({
            "success": True,
            "data": tree,
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/stats", methods=["GET"])
def get_workspace_stats() -> Any:
    """Get workspace statistics (files, size) for the active project.
    
    Query Parameters:
        project: Project ID (optional, uses active project if not provided).
        
    Returns:
        JSON response with workspace statistics.
    """
    try:
        project_id = request.args.get("project")
        project_path = get_project_path(project_id)
        
        if project_path is None:
            return jsonify({
                "success": False,
                "error": "Project not found or no active project",
            }), 404
        
        file_count = 0
        dir_count = 0
        total_size = 0
        file_types: dict[str, int] = {}
        largest_files: list[dict[str, Any]] = []
        
        def scan_directory(path: Path) -> None:
            nonlocal file_count, dir_count, total_size
            
            try:
                for item in path.iterdir():
                    # Skip hidden files and directories
                    if item.name.startswith("."):
                        continue
                    if not is_path_within_sandbox(item, project_path):
                        continue
                    
                    if item.is_file():
                        file_count += 1
                        try:
                            stat = item.stat()
                            size = stat.st_size
                            total_size += size
                            
                            # Track file types
                            ext = item.suffix.lower() or "(no extension)"
                            file_types[ext] = file_types.get(ext, 0) + 1
                            
                            # Track largest files
                            largest_files.append({
                                "name": item.name,
                                "path": str(item.relative_to(project_path)),
                                "size": size,
                            })
                        except (OSError, IOError):
                            continue
                    elif item.is_dir():
                        dir_count += 1
                        scan_directory(item)
            except (OSError, PermissionError):
                pass
        
        scan_directory(project_path)
        
        # Sort largest files by size (descending) and take top 10
        largest_files.sort(key=lambda x: x["size"], reverse=True)
        largest_files = largest_files[:10]
        
        # Sort file types by count (descending)
        sorted_file_types = dict(sorted(file_types.items(), key=lambda x: x[1], reverse=True)[:20])
        
        return jsonify({
            "success": True,
            "data": {
                "files": file_count,
                "directories": dir_count,
                "total_items": file_count + dir_count,
                "total_size": total_size,
                "total_size_human": _format_size(total_size),
                "file_types": sorted_file_types,
                "largest_files": largest_files,
            },
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


def _format_size(size_bytes: int) -> str:
    """Format byte size to human readable string."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} PB"
