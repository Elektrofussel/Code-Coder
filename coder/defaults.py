"""Centralized default values for Code-Coder configuration.

All default constants used across parallel.py, orchestrator.py, config.py,
and other modules are defined here to ensure consistency and single-source
of truth for configuration defaults.
"""
from __future__ import annotations

# ---------------------------------------------------------------------------
# Parallel execution defaults
# ---------------------------------------------------------------------------

WORKER_THREAD_TIMEOUT: int = 600
"""Default timeout (seconds) per worker thread before it is treated as blocked."""

DEFAULT_KEEP_RUNS: int = 5
"""How many past run directories to keep in .coder/parallel/runs/ before pruning."""

DEFAULT_VERIFIER_PRIORITY_ENABLED: bool = False
"""Whether verifier priority queue is enabled by default."""

DEFAULT_VERIFIER_MAX_RETRIES: int = 3
"""Maximum retries for a verifier task."""

DEFAULT_VERIFIER_RETRY_BACKOFF: int = 5
"""Seconds between verifier retries."""

DEFAULT_MAX_WORKERS_LIMIT: int = 6
"""Hard ceiling for parallel workers the Boss can request."""

DEFAULT_VERIFIER_BACKLOG_THRESHOLD: int = 2
"""Threshold for verifier backlog before throttling parallel workers."""

# ---------------------------------------------------------------------------
# Watchdog defaults
# ---------------------------------------------------------------------------

WATCHDOG_GRACE_SECONDS: int = 30
"""Grace period after timeout before marking a process as stale."""

WATCHDOG_STARTING_SECONDS: int = 3
"""Seconds after start in which a process is considered 'starting' (not slow)."""

WATCHDOG_SLOW_RATIO: float = 0.6
"""Fraction of timeout after which a process is considered 'slow'."""

WATCHDOG_SLOW_MIN_SECONDS: int = 20
"""Minimum seconds before a process is considered 'slow' regardless of ratio."""

# ---------------------------------------------------------------------------
# Protocol / state management defaults
# ---------------------------------------------------------------------------

PROTOCOL_ROTATE_BYTES: int = 1_000_000
"""Maximum size of a protocol file before rotation."""

RECOVERY_HISTORY_LIMIT: int = 60
"""Maximum recovery history events to retain."""

RESUME_CHECKPOINT_LIMIT: int = 60
"""Maximum resume checkpoints to retain."""

INLINE_AUTO_RECOVERY_LIMIT: int = 1
"""Maximum inline auto-recovery attempts per loop."""

# ---------------------------------------------------------------------------
# Cleanup defaults
# ---------------------------------------------------------------------------

CLEANUP_GRACE_PERIOD_SECONDS: int = 3600
"""Grace period (seconds) before a parallel run directory can be deleted.
Prevents race conditions where a running worker's workspace is cleaned up."""

# ---------------------------------------------------------------------------
# Role defaults
# ---------------------------------------------------------------------------

DEFAULT_ROLES: dict[str, str] = {
    'boss': 'claude',
    'coder': 'codex',
    'verifier': 'minimax',
}
"""Default role assignments for new configurations."""

# ---------------------------------------------------------------------------
# Workspace defaults
# ---------------------------------------------------------------------------

DEFAULT_WORKSPACE_DIRNAME: str = 'code-coder-workspace'
"""Default workspace directory name under user home."""
