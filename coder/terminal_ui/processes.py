from __future__ import annotations

import subprocess
from pathlib import Path


def _run_bg(cmd: list[str], cwd: Path | None = None) -> tuple[str, int | None]:
    try:
        p = subprocess.Popen(
            cmd,
            cwd=str(cwd) if cwd else None,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return (f"started pid={p.pid}: {' '.join(cmd)}", None)
    except Exception as e:
        return (f"failed: {e}", 1)


def _run_capture(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            check=False,
        )
        return p.returncode, (p.stdout + '\n' + p.stderr).strip()
    except Exception as e:
        return 1, str(e)

