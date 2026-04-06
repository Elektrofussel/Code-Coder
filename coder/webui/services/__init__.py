"""WebUI services for Code-Coder.

This module provides backend services for the Code-Coder WebUI,
including project management, configuration, and state persistence.
"""

from .project_registry import (
    Project,
    ProjectRegistry,
    add_project,
    get_active_project,
    get_project,
    get_registry,
    list_projects,
    remove_project,
    set_active_project,
    update_project,
)

__all__ = [
    # Classes
    "Project",
    "ProjectRegistry",
    # Convenience functions
    "get_registry",
    "list_projects",
    "get_project",
    "add_project",
    "update_project",
    "remove_project",
    "set_active_project",
    "get_active_project",
]
