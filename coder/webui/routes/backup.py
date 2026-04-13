"""Backup and restore endpoints."""
import io
import json
import os
import shutil
import tarfile
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from flask import Blueprint, jsonify, request, send_file
from werkzeug.utils import secure_filename

from .. import config
from ..server import upload_rate_limit
from ..services.project_registry import get_registry

bp = Blueprint("backup", __name__, url_prefix="/api/backup")
DATA_DIR = getattr(config, "DATA_DIR", Path.home() / ".coder" / "webui")
PROJECTS_FILE = getattr(config, "PROJECTS_FILE", DATA_DIR / "projects.json")
CHAT_HISTORY_DIR = getattr(config, "CHAT_HISTORY_DIR", DATA_DIR / "chat_history")


def _get_backup_dir():
    """Get or create backup directory."""
    backup_dir = DATA_DIR / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    return backup_dir


def _is_within_directory(base_dir: Path, target: Path) -> bool:
    """Return True if target resolves inside base_dir."""
    try:
        base_resolved = base_dir.resolve()
        target_resolved = target.resolve()
    except OSError:
        return False
    return str(target_resolved).startswith(str(base_resolved) + os.sep) or target_resolved == base_resolved


def _extract_zip_safely(archive_path: Path, extract_dir: Path) -> None:
    """Extract a ZIP archive while blocking path traversal."""
    with zipfile.ZipFile(archive_path, 'r') as zf:
        for member in zf.infolist():
            destination = extract_dir / member.filename
            if not _is_within_directory(extract_dir, destination):
                raise ValueError(f"Unsafe archive entry: {member.filename}")
        zf.extractall(extract_dir)


def _extract_tar_safely(archive_path: Path, extract_dir: Path) -> None:
    """Extract a TAR archive while blocking path traversal."""
    with tarfile.open(archive_path, 'r:gz') as tf:
        for member in tf.getmembers():
            destination = extract_dir / member.name
            if not _is_within_directory(extract_dir, destination):
                raise ValueError(f"Unsafe archive entry: {member.name}")
        tf.extractall(extract_dir)


@bp.route("/export", methods=["POST"])
def export_backup():
    """Create and download a backup of all data.
    
    Request body (optional):
    {
        "include_projects": true,      # Include project metadata
        "include_chat": true,          # Include chat history
        "include_settings": true,      # Include settings
        "include_workspaces": [],      # List of workspace paths to include (or [] for none)
        "format": "zip"                # "zip" or "tar.gz"
    }
    
    Returns:
        Binary file download (application/octet-stream)
    """
    data = request.get_json() or {}
    
    include_projects = data.get("include_projects", True)
    include_chat = data.get("include_chat", True)
    include_settings = data.get("include_settings", True)
    include_workspaces = data.get("include_workspaces", [])
    format_type = data.get("format", "zip")
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"coder_backup_{timestamp}"
    
    # Create temp file for archive
    suffix = ".zip" if format_type == "zip" else ".tar.gz"
    temp_file = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    
    try:
        if format_type == "zip":
            archive_cm = zipfile.ZipFile(temp_file, 'w', zipfile.ZIP_DEFLATED)
        else:
            archive_cm = tarfile.open(temp_file.name, 'w:gz')

        with archive_cm as archive:
            backup_data = {
                "version": "1.0",
                "exported_at": datetime.now().isoformat(),
                "projects": [],
                "chat_sessions": [],
                "settings": {}
            }

            # Add projects
            if include_projects and PROJECTS_FILE.exists():
                registry = get_registry()
                projects_data = registry.list_projects_with_active()
                backup_data["projects"] = projects_data.get("projects", [])
                backup_data["active_project_id"] = projects_data.get("activeProjectId")

            # Add chat history
            if include_chat and CHAT_HISTORY_DIR.exists():
                for chat_file in CHAT_HISTORY_DIR.glob("*.jsonl"):
                    try:
                        with open(chat_file, encoding="utf-8") as f:
                            lines = f.readlines()
                            messages = []
                            for line in lines:
                                line = line.strip()
                                if line:
                                    try:
                                        messages.append(json.loads(line))
                                    except json.JSONDecodeError:
                                        continue
                            if messages:
                                backup_data["chat_sessions"].append({
                                    "project_id": chat_file.stem,
                                    "messages": messages
                                })
                    except (IOError, OSError):
                        pass

            # Add settings (secret key excluded for security)
            if include_settings:
                settings = {}
                settings["data_dir"] = str(DATA_DIR)
                settings["exported_at"] = datetime.now().isoformat()
                backup_data["settings"] = settings

            # Write metadata JSON
            metadata_json = json.dumps(backup_data, indent=2)
            if format_type == "zip":
                archive.writestr("metadata.json", metadata_json)
            else:
                data_bytes = metadata_json.encode('utf-8')
                info = tarfile.TarInfo(name="metadata.json")
                info.size = len(data_bytes)
                archive.addfile(info, io.BytesIO(data_bytes))

            # Add workspace files if requested
            for workspace_path in include_workspaces:
                ws_path = Path(workspace_path)
                if ws_path.exists() and ws_path.is_dir():
                    # Recursively add files
                    for file_path in ws_path.rglob("*"):
                        if file_path.is_file():
                            arcname = f"workspaces/{ws_path.name}/{file_path.relative_to(ws_path)}"
                            if format_type == "zip":
                                archive.write(file_path, arcname)
                            else:
                                archive.add(file_path, arcname)

        temp_file.close()
        
        return send_file(
            temp_file.name,
            mimetype='application/octet-stream',
            as_attachment=True,
            download_name=f"{filename}{suffix}"
        )
        
    except Exception as e:
        try:
            os.unlink(temp_file.name)
        except (OSError, FileNotFoundError):
            pass
        return jsonify({"success": False, "error": str(e)}), 500


@bp.route("/import", methods=["POST"])
@upload_rate_limit(max_uploads=10, window=60)
def import_backup():
    """Import data from a backup file.
    
    Expects multipart/form-data with:
    - file: The backup archive (.zip or .tar.gz)
    - merge_strategy: "merge" or "replace" (default: merge)
    
    Returns:
    {
        "success": true,
        "data": {
            "projects_imported": 5,
            "chat_sessions_imported": 10,
            "settings_imported": true
        }
    }
    """
    if 'file' not in request.files:
        return jsonify({
            "success": False,
            "error": "No file provided"
        }), 400
    
    file = request.files['file']
    if file.filename == '':
        return jsonify({
            "success": False,
            "error": "No file selected"
        }), 400

    safe_name = secure_filename(file.filename)
    if not safe_name:
        return jsonify({
            "success": False,
            "error": "Invalid filename"
        }), 400
    
    merge_strategy = request.form.get('merge_strategy', 'merge')
    
    # Check file extension
    filename = file.filename.lower()
    is_zip = filename.endswith('.zip')
    is_tar_gz = filename.endswith('.tar.gz') or filename.endswith('.tgz')
    
    if not (is_zip or is_tar_gz):
        return jsonify({
            "success": False,
            "error": "Invalid file format. Expected .zip or .tar.gz"
        }), 400
    
    temp_dir = None
    try:
        # Create temp directory for extraction
        temp_dir = tempfile.mkdtemp()
        archive_path = Path(temp_dir) / "backup" / safe_name
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        file.save(archive_path)

        if archive_path.stat().st_size > config.MAX_UPLOAD_SIZE:
            return jsonify({
                "success": False,
                "error": "Backup archive exceeds maximum upload size"
            }), 413
        
        # Extract archive
        extract_dir = Path(temp_dir) / "extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)
        
        if is_zip:
            _extract_zip_safely(archive_path, extract_dir)
        else:
            _extract_tar_safely(archive_path, extract_dir)
        
        # Read metadata
        metadata_path = extract_dir / "metadata.json"
        if not metadata_path.exists():
            return jsonify({
                "success": False,
                "error": "Invalid backup: metadata.json not found"
            }), 400
        
        with open(metadata_path, encoding="utf-8") as f:
            backup_data = json.load(f)
        
        registry = get_registry()
        stats = {
            "projects_imported": 0,
            "chat_sessions_imported": 0,
            "settings_imported": False
        }
        
        # Handle replace strategy: clear existing data
        if merge_strategy == "replace":
            # Remove all existing projects
            for project in registry.list_projects():
                registry.remove_project(project["id"])
        
        # Import projects
        projects = backup_data.get("projects", [])
        for project_data in projects:
            try:
                # Check if project with same path already exists
                existing = None
                for p in registry.list_projects():
                    if p.get("path") == project_data.get("path"):
                        existing = p
                        break
                
                if existing and merge_strategy == "merge":
                    # Update existing project
                    registry.update_project(existing["id"], name=project_data.get("name", existing["name"]))
                else:
                    # Create new project
                    registry.add_project(
                        name=project_data.get("name", "Imported Project"),
                        path=project_data.get("path", str(DATA_DIR / "imported"))
                    )
                    stats["projects_imported"] += 1
            except (ValueError, KeyError):
                continue
        
        # Restore active project if specified
        active_project_id = backup_data.get("active_project_id")
        if active_project_id:
            # Try to find project with matching path
            for project in registry.list_projects():
                if project.get("id") == active_project_id:
                    registry.set_active_project(active_project_id)
                    break
        
        # Import chat sessions
        chat_sessions = backup_data.get("chat_sessions", [])
        for session in chat_sessions:
            project_id = session.get("project_id")
            messages = session.get("messages", [])
            
            # Find matching project by path lookup or use new ID
            target_project_id = None
            for project in registry.list_projects():
                if project.get("id") == project_id:
                    target_project_id = project_id
                    break
            
            if target_project_id and messages:
                chat_file = CHAT_HISTORY_DIR / f"{target_project_id}.jsonl"
                CHAT_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
                
                with open(chat_file, "a", encoding="utf-8") as f:
                    for msg in messages:
                        f.write(json.dumps(msg, ensure_ascii=False) + "\n")
                
                stats["chat_sessions_imported"] += 1
        
        # Import settings (excluding sensitive data)
        settings = backup_data.get("settings", {})
        if settings:
            stats["settings_imported"] = True
        
        return jsonify({
            "success": True,
            "data": stats
        })
        
    except zipfile.BadZipFile:
        return jsonify({
            "success": False,
            "error": "Invalid ZIP file"
        }), 400
    except tarfile.TarError:
        return jsonify({
            "success": False,
            "error": "Invalid TAR archive"
        }), 400
    except ValueError as e:
        return jsonify({
            "success": False,
            "error": str(e)
        }), 400
    except json.JSONDecodeError as e:
        return jsonify({
            "success": False,
            "error": f"Invalid metadata.json: {str(e)}"
        }), 400
    except Exception as e:
        return jsonify({
            "success": False,
            "error": f"Import failed: {str(e)}"
        }), 500
    finally:
        if temp_dir:
            try:
                shutil.rmtree(temp_dir, ignore_errors=True)
            except (OSError, PermissionError):
                pass


@bp.route("/list", methods=["GET"])
def list_backups():
    """List available backups on server."""
    backup_dir = _get_backup_dir()
    backups = []
    
    for backup_file in backup_dir.glob("*"):
        if backup_file.suffix in ['.zip', '.gz'] or backup_file.name.endswith('.tar.gz'):
            stat = backup_file.stat()
            backups.append({
                "filename": backup_file.name,
                "size": stat.st_size,
                "created": datetime.fromtimestamp(stat.st_mtime).isoformat()
            })
    
    backups.sort(key=lambda x: x["created"], reverse=True)
    return jsonify({"success": True, "data": backups})


@bp.route("/auto", methods=["POST"])
def create_auto_backup():
    """Create a backup and save to server.
    
    Request body (optional):
    {
        "include_projects": true,      # Include project metadata
        "include_chat": true,          # Include chat history
        "include_settings": true,      # Include settings
        "format": "zip",               # "zip" or "tar.gz"
        "keep_count": 10               # Number of backups to keep (default: 10)
    }
    
    Returns:
    {
        "success": true,
        "data": {
            "filename": "coder_backup_20240115_120000.zip",
            "size": 12345,
            "created": "2024-01-15T12:00:00"
        }
    }
    """
    data = request.get_json() or {}
    
    include_projects = data.get("include_projects", True)
    include_chat = data.get("include_chat", True)
    include_settings = data.get("include_settings", True)
    format_type = data.get("format", "zip")
    keep_count = data.get("keep_count", 10)
    
    backup_dir = _get_backup_dir()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"coder_backup_{timestamp}"
    suffix = ".zip" if format_type == "zip" else ".tar.gz"
    backup_path = backup_dir / f"{filename}{suffix}"
    
    try:
        if format_type == "zip":
            archive_cm = zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED)
        else:
            archive_cm = tarfile.open(backup_path, 'w:gz')

        with archive_cm as archive:
            backup_data = {
                "version": "1.0",
                "exported_at": datetime.now().isoformat(),
                "projects": [],
                "chat_sessions": [],
                "settings": {}
            }

            # Add projects
            if include_projects and PROJECTS_FILE.exists():
                registry = get_registry()
                projects_data = registry.list_projects_with_active()
                backup_data["projects"] = projects_data.get("projects", [])
                backup_data["active_project_id"] = projects_data.get("activeProjectId")

            # Add chat history
            if include_chat and CHAT_HISTORY_DIR.exists():
                for chat_file in CHAT_HISTORY_DIR.glob("*.jsonl"):
                    try:
                        with open(chat_file, encoding="utf-8") as f:
                            lines = f.readlines()
                            messages = []
                            for line in lines:
                                line = line.strip()
                                if line:
                                    try:
                                        messages.append(json.loads(line))
                                    except json.JSONDecodeError:
                                        continue
                            if messages:
                                backup_data["chat_sessions"].append({
                                    "project_id": chat_file.stem,
                                    "messages": messages
                                })
                    except (IOError, OSError):
                        pass

            # Add settings
            if include_settings:
                settings = {
                    "data_dir": str(DATA_DIR),
                    "exported_at": datetime.now().isoformat()
                }
                backup_data["settings"] = settings

            # Write metadata JSON
            metadata_json = json.dumps(backup_data, indent=2)
            if format_type == "zip":
                archive.writestr("metadata.json", metadata_json)
            else:
                data_bytes = metadata_json.encode('utf-8')
                info = tarfile.TarInfo(name="metadata.json")
                info.size = len(data_bytes)
                archive.addfile(info, io.BytesIO(data_bytes))
        
        # Clean up old backups
        _cleanup_old_backups(backup_dir, keep_count)
        
        stat = backup_path.stat()
        return jsonify({
            "success": True,
            "data": {
                "filename": backup_path.name,
                "size": stat.st_size,
                "created": datetime.fromtimestamp(stat.st_mtime).isoformat()
            }
        })
        
    except Exception as e:
        # Clean up partial backup
        if backup_path.exists():
            try:
                backup_path.unlink()
            except (OSError, PermissionError):
                pass
        return jsonify({"success": False, "error": str(e)}), 500


def _cleanup_old_backups(backup_dir: Path, keep_count: int):
    """Remove old backups, keeping only the most recent ones."""
    backups = []
    for backup_file in backup_dir.glob("*"):
        if backup_file.suffix in ['.zip', '.gz'] or backup_file.name.endswith('.tar.gz'):
            try:
                stat = backup_file.stat()
                backups.append((backup_file, stat.st_mtime))
            except (OSError, FileNotFoundError):
                continue
    
    # Sort by modification time (newest first)
    backups.sort(key=lambda x: x[1], reverse=True)
    
    # Remove excess backups
    for backup_file, _ in backups[keep_count:]:
        try:
            backup_file.unlink()
        except (OSError, PermissionError):
            pass


@bp.route("/download/<filename>", methods=["GET"])
def download_backup(filename):
    """Download a specific backup file from the server.
    
    Args:
        filename: Name of the backup file
        
    Returns:
        Binary file download
    """
    # Security: Prevent directory traversal
    if '..' in filename or '/' in filename or '\\' in filename:
        return jsonify({
            "success": False,
            "error": "Invalid filename"
        }), 400
    
    backup_dir = _get_backup_dir()
    backup_path = backup_dir / filename
    
    # Verify file is within backup directory
    try:
        backup_path.resolve().relative_to(backup_dir.resolve())
    except ValueError:
        return jsonify({
            "success": False,
            "error": "Access denied"
        }), 403
    
    if not backup_path.exists():
        return jsonify({
            "success": False,
            "error": "Backup not found"
        }), 404
    
    return send_file(
        backup_path,
        mimetype='application/octet-stream',
        as_attachment=True,
        download_name=filename
    )


@bp.route("/delete/<filename>", methods=["DELETE"])
def delete_backup(filename):
    """Delete a specific backup file from the server.
    
    Args:
        filename: Name of the backup file
        
    Returns:
    {
        "success": true,
        "message": "Backup deleted successfully"
    }
    """
    # Security: Prevent directory traversal
    if '..' in filename or '/' in filename or '\\' in filename:
        return jsonify({
            "success": False,
            "error": "Invalid filename"
        }), 400
    
    backup_dir = _get_backup_dir()
    backup_path = backup_dir / filename
    
    # Verify file is within backup directory
    try:
        backup_path.resolve().relative_to(backup_dir.resolve())
    except ValueError:
        return jsonify({
            "success": False,
            "error": "Access denied"
        }), 403
    
    if not backup_path.exists():
        return jsonify({
            "success": False,
            "error": "Backup not found"
        }), 404
    
    try:
        backup_path.unlink()
        return jsonify({
            "success": True,
            "message": f"Backup {filename} deleted successfully"
        })
    except (OSError, PermissionError) as e:
        return jsonify({
            "success": False,
            "error": f"Failed to delete backup: {str(e)}"
        }), 500
