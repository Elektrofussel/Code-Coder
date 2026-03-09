from __future__ import annotations
import shlex
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CLAUDE_MODEL = 'claude-opus-4-6'


@dataclass
class AgentSpec:
    name: str
    cmd: str
    yolo_flags: str = ''
    model: str = ''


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


def flag_list(flags: str) -> list[str]:
    return shlex.split(flags) if flags else []


def build_cmd(agent: AgentSpec) -> list[str]:
    import os
    flags = flag_list(agent.yolo_flags)
    model = agent.model or (DEFAULT_CLAUDE_MODEL if agent.name == 'claude' else '')
    # Claude Code blocks --dangerously-skip-permissions when running as root
    if os.geteuid() == 0 and agent.name == 'claude' and '--dangerously-skip-permissions' in flags:
        flags = [f for f in flags if f != '--dangerously-skip-permissions']
        print(f"[adapter] root detected: removed --dangerously-skip-permissions from {agent.name}")
    cmd = [agent.cmd]
    if model:
        cmd.extend(['--model', model])
    return cmd + flags


def run_agent(agent: AgentSpec, prompt: str, workdir: Path, timeout: int = 600) -> str:
    prefix = build_cmd(agent)
    variants = [
        prefix + ['exec', prompt],
        prefix + ['run', prompt],
        prefix + ['-p', prompt],
        prefix + [prompt],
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
