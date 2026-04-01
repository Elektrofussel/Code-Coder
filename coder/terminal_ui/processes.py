from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import Dict, Optional

# Process registry for tracking background processes
# BUG-001 Fix: Track processes to prevent zombies
_process_registry: Dict[int, subprocess.Popen] = {}
_registry_lock = threading.Lock()


def _run_bg(cmd: list[str], cwd: Path | None = None, track: bool = True) -> tuple[str, int | None]:
    """Run a command in the background."""
    try:
        p = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        
        # BUG-001 Fix: Track process to prevent zombies
        if track:
            with _registry_lock:
                _process_registry[p.pid] = p
            
            def _wait_and_cleanup(pid: int, proc: subprocess.Popen) -> None:
                try:
                    proc.wait()
                except Exception:
                    pass
                finally:
                    with _registry_lock:
                        _process_registry.pop(pid, None)
            
            threading.Thread(
                target=_wait_and_cleanup,
                args=(p.pid, p),
                daemon=True
            ).start()
        
        return (f"started pid={p.pid}: {' '.join(cmd)}", None)
    except Exception as e:
        return (f"failed: {e}", 1)


def _run_capture(
    cmd: list[str], 
    cwd: Path | None = None,
    timeout: Optional[int] = None,
    close_fds: bool = True,
) -> tuple[int, str]:
    """Run a command and capture output."""
    try:
        # BUG-010 Fix: close_fds=True
        # BUG-012 Fix: timeout parameter
        p = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
            close_fds=close_fds,
        )
        return p.returncode, (p.stdout + '\n' + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return -1, f"Command timed out after {timeout}s"
    except Exception as e:
        return 1, str(e)


def register_process(pid: int, proc: subprocess.Popen) -> None:
    """Register a process in the registry for tracking."""
    with _registry_lock:
        _process_registry[pid] = proc


def unregister_process(pid: int) -> None:
    """Remove a process from the registry."""
    with _registry_lock:
        _process_registry.pop(pid, None)


def get_process(pid: int) -> subprocess.Popen | None:
    """Get a process from the registry."""
    with _registry_lock:
        return _process_registry.get(pid)


def list_processes() -> list[int]:
    """List all tracked process IDs."""
    with _registry_lock:
        return list(_process_registry.keys())
