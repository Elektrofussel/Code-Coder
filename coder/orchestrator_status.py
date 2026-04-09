"""Orchestrator status model and transitions.

This module defines the canonical orchestrator states and transitions
for consistent use across the CLI, WebUI Dashboard, and Supervisor.
"""

from __future__ import annotations

from enum import Enum, auto
from typing import Any


class OrchestratorState(str, Enum):
    """Canonical orchestrator states.
    
    These states represent the full lifecycle of an orchestrator run:
    
    - idle: No active run, ready to start
    - starting: Run is being initialized (before first loop)
    - running: Normal execution in progress
    - stopping: Stop requested, waiting for graceful shutdown
    - paused: Run was paused and can be resumed
    - resumeable: Run was interrupted (crash/stop) and can be recovered
    - recovering: Automatic recovery in progress
    - failed: Run failed and requires manual intervention
    - completed: Run completed successfully
    """
    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    PAUSED = "paused"
    RESUMABLE = "resumeable"
    RECOVERING = "recovering"
    FAILED = "failed"
    COMPLETED = "completed"


# Terminal states - no automatic transitions from these
TERMINAL_STATES = {
    OrchestratorState.FAILED,
    OrchestratorState.COMPLETED,
}

# States where the run can be actively controlled (stop/pause)
CONTROLLABLE_STATES = {
    OrchestratorState.STARTING,
    OrchestratorState.RUNNING,
    OrchestratorState.RECOVERING,
}

# States indicating an active process
ACTIVE_STATES = {
    OrchestratorState.STARTING,
    OrchestratorState.RUNNING,
    OrchestratorState.STOPPING,
    OrchestratorState.RECOVERING,
}

# States from which resume is possible
RESUMABLE_STATES = {
    OrchestratorState.PAUSED,
    OrchestratorState.RESUMABLE,
}

# States indicating a problem that may need attention
PROBLEM_STATES = {
    OrchestratorState.STOPPING,
    OrchestratorState.PAUSED,
    OrchestratorState.RESUMABLE,
    OrchestratorState.RECOVERING,
    OrchestratorState.FAILED,
}


def normalize_state(status: str | None) -> OrchestratorState:
    """Normalize a status string to a canonical OrchestratorState.
    
    Args:
        status: Raw status string from various sources
        
    Returns:
        Canonical OrchestratorState enum value
    """
    if not status:
        return OrchestratorState.IDLE
    
    status_lower = str(status).strip().lower()
    
    # Direct mappings
    mapping = {
        "idle": OrchestratorState.IDLE,
        "starting": OrchestratorState.STARTING,
        "warmup": OrchestratorState.STARTING,
        "running": OrchestratorState.RUNNING,
        "dispatch": OrchestratorState.RUNNING,
        "stopping": OrchestratorState.STOPPING,
        "paused": OrchestratorState.PAUSED,
        "pause": OrchestratorState.PAUSED,
        "resumeable": OrchestratorState.RESUMABLE,
        "resumable": OrchestratorState.RESUMABLE,
        "recovering": OrchestratorState.RECOVERING,
        "retrying": OrchestratorState.RECOVERING,
        "failed": OrchestratorState.FAILED,
        "error": OrchestratorState.FAILED,
        "blocked": OrchestratorState.FAILED,
        "completed": OrchestratorState.COMPLETED,
        "finished": OrchestratorState.COMPLETED,
        "done": OrchestratorState.COMPLETED,
        "stopped": OrchestratorState.IDLE,  # Terminal -> idle
    }
    
    return mapping.get(status_lower, OrchestratorState.IDLE)


def is_valid_transition(from_state: OrchestratorState, to_state: OrchestratorState) -> bool:
    """Check if a state transition is valid.
    
    Args:
        from_state: Current state
        to_state: Desired new state
        
    Returns:
        True if the transition is valid
    """
    # Same state is always valid
    if from_state == to_state:
        return True
    
    # From terminal states, only explicit reset to idle is valid
    if from_state in TERMINAL_STATES and to_state != OrchestratorState.IDLE:
        return False
    
    # Define valid transitions
    valid_transitions = {
        OrchestratorState.IDLE: {
            OrchestratorState.STARTING,
        },
        OrchestratorState.STARTING: {
            OrchestratorState.RUNNING,
            OrchestratorState.STOPPING,
            OrchestratorState.FAILED,
            OrchestratorState.IDLE,
        },
        OrchestratorState.RUNNING: {
            OrchestratorState.STOPPING,
            OrchestratorState.PAUSED,
            OrchestratorState.RESUMABLE,
            OrchestratorState.RECOVERING,
            OrchestratorState.FAILED,
            OrchestratorState.COMPLETED,
        },
        OrchestratorState.STOPPING: {
            OrchestratorState.IDLE,
            OrchestratorState.RESUMABLE,
            OrchestratorState.FAILED,
        },
        OrchestratorState.PAUSED: {
            OrchestratorState.RUNNING,  # Resume
            OrchestratorState.STOPPING,
            OrchestratorState.RESUMABLE,
        },
        OrchestratorState.RESUMABLE: {
            OrchestratorState.RECOVERING,
            OrchestratorState.STARTING,  # Fresh start
            OrchestratorState.IDLE,  # Abandoned
        },
        OrchestratorState.RECOVERING: {
            OrchestratorState.RUNNING,
            OrchestratorState.STOPPING,
            OrchestratorState.FAILED,
            OrchestratorState.RESUMABLE,  # Recovery failed
        },
        OrchestratorState.FAILED: {
            OrchestratorState.IDLE,  # Reset
            OrchestratorState.RECOVERING,  # Manual retry
        },
        OrchestratorState.COMPLETED: {
            OrchestratorState.IDLE,  # Reset for new run
        },
    }
    
    allowed = valid_transitions.get(from_state, set())
    return to_state in allowed


def get_state_metadata(state: OrchestratorState) -> dict[str, Any]:
    """Get metadata for a state for UI display.
    
    Args:
        state: The orchestrator state
        
    Returns:
        Dictionary with display metadata
    """
    metadata = {
        OrchestratorState.IDLE: {
            "label": "Bereit",
            "color": "gray",
            "icon": "circle",
            "description": "Kein aktiver Lauf",
            "canStart": True,
            "canStop": False,
            "canPause": False,
            "canResume": False,
        },
        OrchestratorState.STARTING: {
            "label": "Startet",
            "color": "blue",
            "icon": "loader",
            "description": "Initialisierung läuft",
            "canStart": False,
            "canStop": True,
            "canPause": False,
            "canResume": False,
        },
        OrchestratorState.RUNNING: {
            "label": "Aktiv",
            "color": "green",
            "icon": "play",
            "description": "Ausführung läuft",
            "canStart": False,
            "canStop": True,
            "canPause": True,
            "canResume": False,
        },
        OrchestratorState.STOPPING: {
            "label": "Stoppt",
            "color": "orange",
            "icon": "square",
            "description": "Wird gestoppt",
            "canStart": False,
            "canStop": False,
            "canPause": False,
            "canResume": False,
        },
        OrchestratorState.PAUSED: {
            "label": "Pausiert",
            "color": "yellow",
            "icon": "pause",
            "description": "Pausiert - kann fortgesetzt werden",
            "canStart": False,
            "canStop": True,
            "canPause": False,
            "canResume": True,
        },
        OrchestratorState.RESUMABLE: {
            "label": "Wiederherstellbar",
            "color": "purple",
            "icon": "refresh-cw",
            "description": "Unterbrochen - Recovery möglich",
            "canStart": False,
            "canStop": False,
            "canPause": False,
            "canResume": True,
        },
        OrchestratorState.RECOVERING: {
            "label": "Recovery",
            "color": "cyan",
            "icon": "activity",
            "description": "Automatische Wiederherstellung",
            "canStart": False,
            "canStop": True,
            "canPause": False,
            "canResume": False,
        },
        OrchestratorState.FAILED: {
            "label": "Fehlgeschlagen",
            "color": "red",
            "icon": "x-circle",
            "description": "Lauf fehlgeschlagen",
            "canStart": True,
            "canStop": False,
            "canPause": False,
            "canResume": True,
        },
        OrchestratorState.COMPLETED: {
            "label": "Abgeschlossen",
            "color": "green",
            "icon": "check-circle",
            "description": "Lauf erfolgreich abgeschlossen",
            "canStart": True,
            "canStop": False,
            "canPause": False,
            "canResume": False,
        },
    }
    
    return metadata.get(state, metadata[OrchestratorState.IDLE])


def determine_state_from_runtime(
    run_meta: dict[str, Any] | None,
    supervisor_state: dict[str, Any] | None,
    has_active_process: bool = False,
) -> OrchestratorState:
    """Determine the canonical state from runtime information.
    
    Args:
        run_meta: Current run metadata
        supervisor_state: Supervisor state dictionary
        has_active_process: Whether there's a known active process
        
    Returns:
        Canonical OrchestratorState
    """
    run_meta = run_meta or {}
    supervisor_state = supervisor_state or {}
    
    # Check explicit status first
    run_status = str(run_meta.get("status") or "").lower()
    supervisor_status = str((supervisor_state.get("state") or {}).get("status") or "").lower()
    
    # Direct state mappings
    if run_status == "paused" or supervisor_status == "paused":
        return OrchestratorState.PAUSED
    
    if run_status == "completed" or run_status == "finished" or supervisor_status == "finished":
        return OrchestratorState.COMPLETED
    
    if run_status == "failed" or run_status == "error" or supervisor_status == "failed":
        return OrchestratorState.FAILED
    
    # Check for recovery indicators
    resume = supervisor_state.get("resume") or {}
    if resume.get("resumeable"):
        if supervisor_status == "recovering" or run_status == "recovering":
            return OrchestratorState.RECOVERING
        return OrchestratorState.RESUMABLE
    
    # Check for stopping
    if run_status == "stopping" or supervisor_status == "stopping":
        return OrchestratorState.STOPPING
    
    # Check for active process
    if has_active_process:
        if run_status == "starting" or supervisor_status == "starting" or supervisor_status == "warmup":
            return OrchestratorState.STARTING
        return OrchestratorState.RUNNING
    
    # Check supervisor actors for running state
    actors = supervisor_state.get("actors") or {}
    for actor_state in actors.values():
        actor_status = str(actor_state.get("status") or "").lower()
        if actor_status in ("running", "dispatch", "warmup"):
            return OrchestratorState.RUNNING
        if actor_status == "starting":
            return OrchestratorState.STARTING
    
    # Default to idle
    return OrchestratorState.IDLE
