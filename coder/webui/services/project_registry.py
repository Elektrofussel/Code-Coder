"""Project Registry Service for managing multiple projects in Code-Coder WebUI.

This module provides thread-safe project management with persistence to JSON.
"""

from __future__ import annotations

import html
import json
import os
import re
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class Project:
    """Represents a single project with metadata."""

    id: str  # noqa: A003
    name: str
    path: str
    root: str
    last_accessed: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    is_active: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Convert project to dictionary for JSON serialization.
        
        HTML escapes the name to prevent XSS attacks from persisted data.
        """
        return {
            "id": self.id,
            "name": html.escape(self.name),  # XSS protection
            "path": self.path,
            "root": self.root,
            "lastAccessed": self.last_accessed,
            "isActive": self.is_active,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Project:
        """Create a Project instance from a dictionary."""
        return cls(
            id=data["id"],
            name=data["name"],
            path=data["path"],
            root=data["root"],
            last_accessed=data.get("lastAccessed", datetime.now(timezone.utc).isoformat()),
            is_active=data.get("isActive", False),
        )


class ProjectRegistry:
    """Thread-safe registry for managing multiple projects.
    
    Projects are persisted to ~/.coder/webui/projects.json.
    """

    _instance: ProjectRegistry | None = None
    _lock: threading.Lock = threading.Lock()
    STORAGE_SCHEMA_VERSION = 1

    def __new__(cls) -> ProjectRegistry:
        """Singleton pattern to ensure single registry instance."""
        current_pid = os.getpid()
        if cls._instance is None or getattr(cls._instance, "_pid", None) != current_pid:
            with cls._lock:
                if cls._instance is None or getattr(cls._instance, "_pid", None) != current_pid:
                    cls._instance = super().__new__(cls)
                    cls._instance._pid = current_pid
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        """Initialize the registry."""
        if self._initialized:
            return

        self._projects: dict[str, Project] = {}
        self._active_project_id: str | None = None
        self._data_lock: threading.RLock = threading.RLock()
        self._pid = os.getpid()
        # Import config for configurable paths
        from ..config import PROJECTS_FILE
        self._storage_path: Path = PROJECTS_FILE
        self._initialized = True

        self._load()

    def _load(self) -> None:
        """Load projects from storage file.
        
        Handles missing or corrupted files gracefully.
        """
        if not self._storage_path.exists():
            self._projects = {}
            self._active_project_id = None
            return

        try:
            with open(self._storage_path, encoding="utf-8") as f:
                data = json.load(f)

            self._projects = {}
            changed = False
            schema_version = data.get("schemaVersion", 0)
            if schema_version != self.STORAGE_SCHEMA_VERSION:
                changed = True

            for proj_data in data.get("projects", []):
                try:
                    project = Project.from_dict(proj_data)
                    sanitized = self._sanitize_loaded_project(project)
                    if sanitized is None:
                        changed = True
                        continue
                    self._projects[sanitized.id] = sanitized
                    if sanitized.name != project.name or sanitized.path != project.path or sanitized.root != project.root:
                        changed = True
                except (KeyError, TypeError):
                    # Skip invalid project entries
                    changed = True
                    continue

            self._active_project_id = data.get("activeProjectId")
            # Validate that active project exists
            if self._active_project_id and self._active_project_id not in self._projects:
                self._active_project_id = None
                changed = True

            if changed:
                self._save()

        except (json.JSONDecodeError, OSError):
            # Handle corrupted or unreadable files gracefully
            self._projects = {}
            self._active_project_id = None

    def _save(self) -> None:
        """Save projects to storage file.
        
        Creates parent directories if they don't exist.
        """
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "schemaVersion": self.STORAGE_SCHEMA_VERSION,
            "projects": [proj.to_dict() for proj in self._projects.values()],
            "activeProjectId": self._active_project_id,
        }

        with open(self._storage_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)

    def _generate_id(self) -> str:
        """Generate a unique project ID."""
        return str(uuid.uuid4())

    def _validate_path(self, path: str) -> bool:
        """Validate that a project path exists and is a directory."""
        try:
            return Path(path).expanduser().resolve().is_dir()
        except (OSError, ValueError):
            return False

    def _normalize_path(self, path: str) -> str:
        """Normalize a path to absolute, resolved form."""
        return str(Path(path).expanduser().resolve())

    def _sanitize_name(self, name: str) -> str:
        """Sanitize project name to prevent XSS.
        
        Removes HTML tags and only allows safe characters:
        letters, numbers, spaces, hyphens, and underscores.
        
        Args:
            name: The raw project name.
            
        Returns:
            Sanitized project name (max 100 chars).
            
        Raises:
            ValueError: If name contains invalid characters after sanitization
                       or if name becomes empty.
        """
        if not name or not name.strip():
            raise ValueError("Project name cannot be empty")
        
        # Remove HTML tags
        sanitized = re.sub(r'<[^>]+>', '', name)
        # Only allow safe characters: letters, numbers, spaces, hyphens, underscores
        sanitized = re.sub(r'[^\w\s\-_]', '', sanitized)
        # Limit length to 100 characters
        sanitized = sanitized[:100].strip()
        
        if not sanitized:
            raise ValueError("Project name contains only invalid characters")
        
        return sanitized

    def _sanitize_loaded_project(self, project: Project) -> Project | None:
        """Validate and normalize a project loaded from disk.

        Returns None when the persisted entry is no longer safe or usable.
        """
        try:
            sanitized_name = self._sanitize_name(project.name)
            is_valid, normalized_path = self._validate_path_secure(project.path)
            if not is_valid:
                return None
            if not Path(normalized_path).is_dir():
                return None

            project.name = sanitized_name
            project.path = normalized_path
            project.root = normalized_path
            project.is_active = bool(project.is_active)
            return project
        except ValueError:
            return None

    def _validate_path_secure(self, path: str) -> tuple[bool, str]:
        """Validate path is safe and allowed.
        
        Checks for:
        - Path traversal attempts (..)
        - Allowed base directories (/home, /tmp, /opt, /var, /workspace)
        - Sensitive directories (/etc, /root, etc.)
        
        Args:
            path: The path to validate.
            
        Returns:
            Tuple of (is_valid, error_message_or_resolved_path).
        """
        try:
            resolved = Path(path).expanduser().resolve()
            resolved_str = str(resolved)
            
            # Check for path traversal (.. after resolution should not escape allowed dirs)
            # We check the original path for '..' sequences
            if '..' in path:
                return False, "Path traversal not allowed"
            
            # Check allowed base directories
            allowed_bases = ['/home', '/tmp', '/opt', '/var', '/workspace']
            is_allowed = any(resolved_str.startswith(base) for base in allowed_bases)
            
            if not is_allowed:
                return False, f"Path must be in allowed directories: {allowed_bases}"
            
            # Additional check for sensitive directories
            sensitive_dirs = ['/etc', '/root', '/bin', '/sbin', '/lib', '/lib64', 
                             '/usr/bin', '/usr/sbin', '/boot', '/sys', '/proc', '/dev']
            if any(resolved_str.startswith(s) for s in sensitive_dirs):
                return False, "Path cannot be in a sensitive system directory"
            
            return True, resolved_str
        except (OSError, ValueError) as e:
            return False, str(e)

    def list_projects(self) -> list[dict[str, Any]]:
        """Return all projects as a list of dictionaries.
        
        Returns:
            List of project dictionaries, sorted by last accessed time (most recent first).
        """
        with self._data_lock:
            projects = sorted(
                self._projects.values(),
                key=lambda p: p.last_accessed,
                reverse=True,
            )
            return [proj.to_dict() for proj in projects]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        """Get a single project by ID.
        
        Args:
            project_id: The unique project ID.
            
        Returns:
            Project dictionary or None if not found.
        """
        with self._data_lock:
            project = self._projects.get(project_id)
            return project.to_dict() if project else None

    def add_project(self, name: str, path: str) -> dict[str, Any]:
        """Add a new project to the registry.
        
        Args:
            name: Display name for the project.
            path: Filesystem path to the project root.
            
        Returns:
            The newly created project dictionary.
            
        Raises:
            ValueError: If the path does not exist, is invalid, or name is invalid.
        """
        # Sanitize project name to prevent XSS
        sanitized_name = self._sanitize_name(name)

        # Validate path security (prevents path traversal)
        is_valid, result = self._validate_path_secure(path)
        if not is_valid:
            raise ValueError(f"Invalid project path: {result}")
        
        # Check if path exists and is a directory
        if not Path(result).is_dir():
            # Auto-create the directory if it doesn't exist
            try:
                Path(result).mkdir(parents=True, exist_ok=True)
            except (OSError, PermissionError) as e:
                raise ValueError(f"Cannot create project directory: {e}")

        normalized_path = result

        with self._data_lock:
            # Check if project with same path already exists
            for existing in self._projects.values():
                if existing.path == normalized_path:
                    existing.name = sanitized_name
                    existing.last_accessed = datetime.now(timezone.utc).isoformat()
                    self._save()
                    return existing.to_dict()

            project_id = self._generate_id()
            project = Project(
                id=project_id,
                name=sanitized_name,
                path=normalized_path,
                root=normalized_path,
                last_accessed=datetime.now(timezone.utc).isoformat(),
                is_active=False,
            )

            self._projects[project_id] = project
            self._save()

            return project.to_dict()

    def update_project(self, project_id: str, **kwargs: Any) -> dict[str, Any] | None:
        """Update project metadata.
        
        Args:
            project_id: The unique project ID.
            **kwargs: Fields to update (name, path).
            
        Returns:
            Updated project dictionary or None if not found.
            
        Raises:
            ValueError: If the new path does not exist or is invalid.
        """
        with self._data_lock:
            project = self._projects.get(project_id)
            if not project:
                return None

            if "name" in kwargs:
                # Sanitize project name to prevent XSS
                sanitized_name = self._sanitize_name(kwargs["name"])
                project.name = sanitized_name

            if "path" in kwargs:
                new_path = kwargs["path"]
                # Validate path security (prevents path traversal)
                is_valid, result = self._validate_path_secure(new_path)
                if not is_valid:
                    raise ValueError(f"Invalid project path: {result}")
                
                # Check if path exists and is a directory
                if not Path(result).is_dir():
                    raise ValueError(f"Project path does not exist or is not a directory: {new_path}")
                
                project.path = result
                project.root = result

            project.last_accessed = datetime.now(timezone.utc).isoformat()
            self._save()

            return project.to_dict()

    def remove_project(self, project_id: str) -> bool:
        """Remove a project from the registry.
        
        Args:
            project_id: The unique project ID.
            
        Returns:
            True if project was removed, False if not found.
        """
        with self._data_lock:
            if project_id not in self._projects:
                return False

            del self._projects[project_id]

            if self._active_project_id == project_id:
                self._active_project_id = None

            self._save()
            return True

    def set_active_project(self, project_id: str | None) -> bool:
        """Set the active project.
        
        Args:
            project_id: The unique project ID, or None to clear active project.
            
        Returns:
            True if active project was set, False if project not found.
        """
        with self._data_lock:
            if project_id is None:
                # Clear active project
                if self._active_project_id:
                    old_active = self._projects.get(self._active_project_id)
                    if old_active:
                        old_active.is_active = False
                self._active_project_id = None
                self._save()
                return True

            if project_id not in self._projects:
                return False

            # Deactivate current active project
            if self._active_project_id and self._active_project_id != project_id:
                old_active = self._projects.get(self._active_project_id)
                if old_active:
                    old_active.is_active = False

            # Activate new project
            self._active_project_id = project_id
            new_active = self._projects[project_id]
            new_active.is_active = True
            new_active.last_accessed = datetime.now(timezone.utc).isoformat()

            self._save()
            return True

    def get_active_project(self) -> dict[str, Any] | None:
        """Get the currently active project.
        
        Returns:
            Active project dictionary or None if no active project.
        """
        with self._data_lock:
            if not self._active_project_id:
                return None
            project = self._projects.get(self._active_project_id)
            return project.to_dict() if project else None

    def get_active_project_id(self) -> str | None:
        """Get the currently active project ID.
        
        Returns:
            Active project ID or None if no active project.
        """
        with self._data_lock:
            return self._active_project_id

    def get_storage_path(self) -> Path:
        """Get the storage file path.
        
        Returns:
            Path to the projects.json file.
        """
        return self._storage_path

    def create_project(self, name: str, path: str) -> dict[str, Any]:
        """Alias for add_project for API compatibility.
        
        Args:
            name: Display name for the project.
            path: Filesystem path to the project root.
            
        Returns:
            The newly created project dictionary.
        """
        return self.add_project(name, path)

    def delete_project(self, project_id: str) -> bool:
        """Alias for remove_project for API compatibility.
        
        Args:
            project_id: The unique project ID.
            
        Returns:
            True if project was deleted, False if not found.
        """
        return self.remove_project(project_id)

    def list_projects_with_active(self) -> dict[str, Any]:
        """Return all projects with active project ID.
        
        Returns:
            Dictionary with projects list and activeProjectId.
        """
        with self._data_lock:
            projects = sorted(
                self._projects.values(),
                key=lambda p: p.last_accessed,
                reverse=True,
            )
            return {
                "schemaVersion": self.STORAGE_SCHEMA_VERSION,
                "projects": [proj.to_dict() for proj in projects],
                "activeProjectId": self._active_project_id,
            }

    def cleanup_persisted_projects(self) -> dict[str, Any]:
        """Reload, sanitize, and persist the registry, returning a summary."""
        with self._data_lock:
            before_count = len(self._projects)
            before_active = self._active_project_id
            self._load()
            after_count = len(self._projects)
            after_active = self._active_project_id
            return {
                "before_count": before_count,
                "after_count": after_count,
                "removed_count": max(before_count - after_count, 0),
                "active_project_changed": before_active != after_active,
                "storage_path": str(self._storage_path),
                "schema_version": self.STORAGE_SCHEMA_VERSION,
            }

    def get_chat_history(self, project_id: str) -> list[dict[str, Any]]:
        """Get chat history for a project.
        
        Args:
            project_id: The unique project ID.
            
        Returns:
            List of chat messages with timestamp, role, and content.
        """
        chat_file = self._get_chat_file_path(project_id)
        messages = []
        
        if chat_file.exists():
            try:
                with open(chat_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line:
                            try:
                                msg = json.loads(line)
                                messages.append(msg)
                            except json.JSONDecodeError:
                                continue
            except (IOError, OSError):
                pass
        
        return messages

    def save_chat_message(self, project_id: str, role: str, content: str) -> dict[str, Any] | None:
        """Save a chat message for a project.
        
        Args:
            project_id: The unique project ID.
            role: Message role (user/assistant).
            content: Message content.
            
        Returns:
            The saved message or None if project not found.
        """
        # Verify project exists
        with self._data_lock:
            if project_id not in self._projects:
                return None

        message = {
            "timestamp": time.time(),
            "role": role,
            "content": content,
        }
        
        chat_file = self._get_chat_file_path(project_id)
        chat_file.parent.mkdir(parents=True, exist_ok=True)
        
        try:
            with open(chat_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(message, ensure_ascii=False) + "\n")
            return message
        except (IOError, OSError):
            return None

    def _get_chat_file_path(self, project_id: str) -> Path:
        """Get the chat history file path for a project.
        
        Args:
            project_id: The unique project ID.
            
        Returns:
            Path to the chat history JSONL file.
        """
        # Import config for configurable paths
        from ..config import CHAT_HISTORY_DIR
        return CHAT_HISTORY_DIR / f"{project_id}.jsonl"


# Convenience functions for direct use
def get_registry() -> ProjectRegistry:
    """Get the singleton ProjectRegistry instance."""
    return ProjectRegistry()


def list_projects() -> list[dict[str, Any]]:
    """Return all projects."""
    return get_registry().list_projects()


def get_project(project_id: str) -> dict[str, Any] | None:
    """Get a single project by ID."""
    return get_registry().get_project(project_id)


def add_project(name: str, path: str) -> dict[str, Any]:
    """Add a new project."""
    return get_registry().add_project(name, path)


def update_project(project_id: str, **kwargs: Any) -> dict[str, Any] | None:
    """Update project metadata."""
    return get_registry().update_project(project_id, **kwargs)


def remove_project(project_id: str) -> bool:
    """Remove a project."""
    return get_registry().remove_project(project_id)


def set_active_project(project_id: str | None) -> bool:
    """Set the active project."""
    return get_registry().set_active_project(project_id)


def get_active_project() -> dict[str, Any] | None:
    """Get the currently active project."""
    return get_registry().get_active_project()
