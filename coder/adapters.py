from __future__ import annotations
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class AgentSpec:
    name: str
    cmd: str


def is_available(cmd: str) -> bool:
    return bool(shutil.which(cmd))


def login_hint(agent: str, cmd: str) -> str:
    if agent == 'claude':
        return f"{cmd} login"
    if agent == 'codex':
        return f"{cmd} auth login"
    if agent == 'minimax':
        return f"{cmd} login"
    return f"{cmd} --help"


def run_agent(agent: AgentSpec, prompt: str, workdir: Path, timeout: int = 600) -> str:
    # best-effort noninteractive calls; can be adapted per CLI differences
    variants = [
        [agent.cmd, 'exec', prompt],
        [agent.cmd, 'run', prompt],
        [agent.cmd, '-p', prompt],
        [agent.cmd, prompt],
    ]
    last_err = None
    for cmd in variants:
        try:
            p = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True, timeout=timeout)
            if p.returncode == 0 and (p.stdout.strip() or p.stderr.strip()):
                return (p.stdout + '\n' + p.stderr).strip()
            last_err = f"rc={p.returncode} {p.stderr[-400:]}"
        except Exception as e:
            last_err = str(e)
    raise RuntimeError(f"Agent {agent.name} failed: {last_err}")
