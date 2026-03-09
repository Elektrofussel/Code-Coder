from __future__ import annotations
import os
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
    profile: str = ''
    provider_base_url: str = ''
    provider_key_source: str = ''
    provider_env_key: str = ''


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
    flags = flag_list(agent.yolo_flags)
    model = agent.model or (DEFAULT_CLAUDE_MODEL if agent.name == 'claude' else '')
    # Legacy Codex flag: map the old shorthand to real non-interactive write-capable flags.
    if agent.name in ('codex', 'zai') and '--yolo' in flags:
        expanded: list[str] = []
        for flag in flags:
            if flag == '--yolo':
                expanded.extend(['-a', 'never', '-s', 'danger-full-access'])
            else:
                expanded.append(flag)
        flags = expanded
    # Claude Code blocks --dangerously-skip-permissions when running as root
    if os.geteuid() == 0 and agent.name == 'claude' and '--dangerously-skip-permissions' in flags:
        flags = [f for f in flags if f != '--dangerously-skip-permissions']
        print(f"[adapter] root detected: removed --dangerously-skip-permissions from {agent.name}")
    cmd = [agent.cmd]
    if agent.profile:
        cmd.extend(['--profile', agent.profile])
    if model:
        cmd.extend(['--model', model])
    return cmd + flags


def _load_env_file(path: str) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path:
        return env
    p = Path(path).expanduser()
    if not p.exists():
        return env
    for line in p.read_text(encoding='utf-8', errors='ignore').splitlines():
        s = line.strip()
        if not s or s.startswith('#') or '=' not in s:
            continue
        key, value = s.split('=', 1)
        env[key.strip()] = value.strip()
    return env


def build_env(agent: AgentSpec) -> dict[str, str]:
    env = os.environ.copy()
    secrets = _load_env_file(agent.provider_key_source)
    if agent.name == 'minimax':
        base_url = agent.provider_base_url or secrets.get('MINIMAX_BASE_URL', '')
        api_key = secrets.get('MINIMAX_API_KEY', '')
        model = agent.model or 'MiniMax-M2.1'

        if base_url:
            env['ANTHROPIC_BASE_URL'] = base_url
        if api_key:
            env['ANTHROPIC_API_KEY'] = api_key
        if model:
            env['ANTHROPIC_MODEL'] = model
            env['ANTHROPIC_DEFAULT_OPUS_MODEL'] = model
            env['ANTHROPIC_DEFAULT_SONNET_MODEL'] = model
            env['ANTHROPIC_DEFAULT_HAIKU_MODEL'] = model
        return env

    if agent.provider_env_key:
        api_key = secrets.get(agent.provider_env_key, '')
        if api_key:
            env[agent.provider_env_key] = api_key
    return env


def run_agent(agent: AgentSpec, prompt: str, workdir: Path, timeout: int = 600) -> str:
    prefix = build_cmd(agent)
    env = build_env(agent)
    if agent.name in ('claude', 'minimax'):
        variants = [
            prefix + ['-p', prompt],
            prefix + ['--print', prompt],
            prefix + [prompt],
        ]
    elif agent.name in ('codex', 'zai'):
        variants = [
            prefix + ['exec', prompt],
            prefix + [prompt],
        ]
    else:
        variants = [
            prefix + ['exec', prompt],
            prefix + ['run', prompt],
            prefix + ['-p', prompt],
            prefix + [prompt],
        ]
    last_err = None
    for cmd in variants:
        try:
            p = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True, timeout=timeout, env=env)
            if p.returncode == 0 and (p.stdout.strip() or p.stderr.strip()):
                return (p.stdout + '\n' + p.stderr).strip()
            last_err = f"rc={p.returncode} {p.stderr[-400:]}"
        except Exception as e:
            last_err = str(e)
    raise RuntimeError(f"Agent {agent.name} failed: {last_err}")
