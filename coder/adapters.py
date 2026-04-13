from __future__ import annotations
import logging
import multiprocessing
import os
import re
import shlex
import shutil
import subprocess
import json
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)
from typing import Protocol, runtime_checkable

from .provider_matrix import DEFAULT_CLAUDE_MODEL, agent_default_model

CLAUDE_WRAPPER_MARKER = 'CODE_CODER_CLAUDE_WRAPPER'
_CMD_PATH_CACHE_TTL_SECONDS = 300
_cmd_path_cache: dict[str, tuple[float, str | None]] = {}


@dataclass(frozen=True)
class AgentCapabilities:
    """What capabilities an agent has."""
    has_workspace: bool          # Can modify files in a workdir
    accepts_stdin: bool          # Can receive prompt via stdin
    returns_structured: bool     # Returns JSON directly (API agents)
    supports_output_file: bool   # Can write output to a file (codex -o)
    needs_provider_env: bool     # Requires provider env vars
    execution_mode: str          # 'cli_workspace' | 'api_structured_coder' | 'api_json_agent' | 'review_provider'


@dataclass
class AgentSpec:
    name: str
    cmd: str
    execution_mode: str = ''
    yolo_flags: str = ''
    model: str = ''
    profile: str = ''
    provider_base_url: str = ''
    provider_key_source: str = ''
    provider_env_key: str = ''
    permission_mode: str = ''
    append_system_prompt: str = ''
    append_system_prompt_file: str = ''
    system_prompt: str = ''
    system_prompt_file: str = ''
    output_format: str = ''
    setting_sources: str = ''
    settings: str = ''
    include_partial_messages: bool = False
    allow_dangerously_skip_permissions: bool = False
    allowed_tools: str = ''
    tools: str = ''
    cc_provider_id: str = ''
    cc_subscription_id: str = ''
    cc_credential_ref: str = ''


def is_available(cmd: str) -> bool:
    return _resolve_cmd_path(cmd) is not None


def check_agent_health(cmd: str) -> dict:
    """Check if agent is actually responsive via version check.
    
    Args:
        cmd: The command to check (e.g., 'claude', 'kimi')
        
    Returns:
        Dictionary with status, latency_ms, and version info:
        {"status": "online"|"offline", "latency_ms": int|None, "version": str|None}
    """
    import time
    
    # First check if command exists
    if not is_available(cmd):
        return {"status": "offline", "latency_ms": None, "version": None}
    
    start = time.time()
    try:
        # Try to get version (fast operation)
        result = subprocess.run(
            [cmd, "--version"],
            capture_output=True,
            text=True,
            timeout=5
        )
        latency = int((time.time() - start) * 1000)
        
        if result.returncode == 0:
            version = result.stdout.strip()[:50] if result.stdout.strip() else "unknown"
            return {
                "status": "online",
                "latency_ms": latency,
                "version": version
            }
    except subprocess.TimeoutExpired:
        return {"status": "offline", "latency_ms": None, "version": None}
    except (FileNotFoundError, PermissionError, OSError):
        pass
    
    return {"status": "offline", "latency_ms": None, "version": None}


def _resolve_cmd_path(cmd: str) -> str | None:
    now = time.time()
    cached = _cmd_path_cache.get(cmd)
    if cached and (now - cached[0]) < _CMD_PATH_CACHE_TTL_SECONDS:
        return cached[1]

    resolved = shutil.which(cmd)
    if resolved:
        _cmd_path_cache[cmd] = (now, resolved)
        return resolved
    candidate = Path(cmd).expanduser()
    if candidate.exists() and os.access(candidate, os.X_OK):
        resolved = str(candidate)
        _cmd_path_cache[cmd] = (now, resolved)
        return resolved
    _cmd_path_cache[cmd] = (now, None)
    return None


def _is_code_coder_claude_wrapper(cmd: str) -> bool:
    resolved = _resolve_cmd_path(cmd)
    if not resolved:
        return False
    try:
        return CLAUDE_WRAPPER_MARKER in Path(resolved).read_text(encoding='utf-8', errors='ignore')
    except Exception:
        return False


def detect_claude_runner_user(cmd: str) -> str:
    resolved = _resolve_cmd_path(cmd)
    if not resolved:
        return ''
    try:
        text = Path(resolved).read_text(encoding='utf-8', errors='ignore')
    except Exception:
        return ''
    if CLAUDE_WRAPPER_MARKER not in text:
        return ''
    for pattern in (
        r"sudo\s+-n\s+-H\s+-u\s+([A-Za-z0-9._-]+)",
        r"export USER=([A-Za-z0-9._-]+)",
        r"export USER=.*?([A-Za-z0-9._-]+)",
    ):
        match = re.search(pattern, text)
        if match:
            return str(match.group(1) or '').strip().strip('"').strip("'")
    return ''


def claude_runs_as_root(cmd: str) -> bool:
    return os.geteuid() == 0 and not _is_code_coder_claude_wrapper(cmd)


def login_hint(agent: str, cmd: str) -> str:
    if agent == 'claude':
        return f"{cmd} login"
    if agent == 'codex':
        return f"{cmd} auth login"
    if agent == 'minimax':
        return f"{cmd} login"
    if agent == 'kimi':
        return f"{cmd} login"
    if agent == 'gemini':
        return f"{cmd}  # OAuth beim ersten Start"
    return f"{cmd} --help"


def flag_list(flags: str) -> list[str]:
    return shlex.split(flags) if flags else []


def build_cmd(agent: AgentSpec) -> list[str]:
    flags = flag_list(agent.yolo_flags)
    model = agent.model or (DEFAULT_CLAUDE_MODEL if agent.name == 'claude' else '')
    permission_mode = agent.permission_mode
    claude_as_root = agent.name == 'claude' and claude_runs_as_root(agent.cmd)
    if claude_as_root:
        if '--dangerously-skip-permissions' in flags:
            flags = [f for f in flags if f != '--dangerously-skip-permissions']
        if permission_mode == 'bypassPermissions':
            permission_mode = 'acceptEdits'
    # Legacy Codex flag: map the old shorthand to real non-interactive write-capable flags.
    if agent.name in ('codex', 'zai') and '--yolo' in flags:
        expanded: list[str] = []
        for flag in flags:
            if flag == '--yolo':
                expanded.extend(['-a', 'never', '-s', 'danger-full-access'])
            else:
                expanded.append(flag)
        flags = expanded
    if agent.name == 'codex' and '-a' in flags and '-s' in flags:
        try:
            approval_idx = flags.index('-a')
            sandbox_idx = flags.index('-s')
            approval_value = flags[approval_idx + 1]
            sandbox_value = flags[sandbox_idx + 1]
            if approval_value == 'never' and sandbox_value == 'danger-full-access':
                filtered: list[str] = []
                skip = {approval_idx, approval_idx + 1, sandbox_idx, sandbox_idx + 1}
                for idx, flag in enumerate(flags):
                    if idx not in skip:
                        filtered.append(flag)
                flags = ['--dangerously-bypass-approvals-and-sandbox'] + filtered
        except (IndexError, ValueError, TypeError):
            pass
    cmd = [agent.cmd]
    # Skip --profile for kimi: its CLI doesn't have this flag
    if agent.profile and agent.name != 'kimi':
        cmd.extend(['--profile', agent.profile])
    # Skip --model for MiniMax: it uses ANTHROPIC_MODEL env var which the CLI
    # validates differently. MiniMax models (MiniMax-M2.7 etc.) are not recognized
    # by the CLI's --model validation but work via env var.
    # Skip --model for kimi: the kimi CLI uses model names like "kimi-for-coding"
    # not "kimi-k2-5" - let it use its default model from config instead.
    if model and agent.name not in ('minimax', 'kimi'):
        cmd.extend(['--model', model])
    if permission_mode:
        cmd.extend(['--permission-mode', permission_mode])
    if agent.allow_dangerously_skip_permissions and not claude_as_root:
        cmd.append('--allow-dangerously-skip-permissions')
    if agent.setting_sources:
        cmd.extend(['--setting-sources', agent.setting_sources])
    if agent.settings:
        cmd.extend(['--settings', agent.settings])
    if agent.allowed_tools:
        cmd.extend(['--allowedTools', agent.allowed_tools])
    if agent.tools:
        cmd.extend(['--tools', agent.tools])
    if agent.system_prompt:
        cmd.extend(['--system-prompt', agent.system_prompt])
    if agent.system_prompt_file and Path(agent.system_prompt_file).exists():
        cmd.extend(['--system-prompt-file', agent.system_prompt_file])
    if agent.append_system_prompt:
        cmd.extend(['--append-system-prompt', agent.append_system_prompt])
    if agent.append_system_prompt_file and Path(agent.append_system_prompt_file).exists():
        cmd.extend(['--append-system-prompt-file', agent.append_system_prompt_file])
    if agent.output_format:
        cmd.extend(['--output-format', agent.output_format])
    if agent.include_partial_messages:
        cmd.append('--include-partial-messages')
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


def _load_control_center_secret(agent: AgentSpec) -> str:
    credential_ref = str(agent.cc_credential_ref or '').strip()
    subscription_id = str(agent.cc_subscription_id or '').strip()
    provider_id = str(agent.cc_provider_id or '').strip()
    if not (credential_ref or subscription_id or provider_id):
        return ''
    try:
        from .control_center.credentials import get_credential_store

        store = get_credential_store()
        credential = None
        if credential_ref:
            credential = store.get_secret(credential_ref)
        if credential is None and subscription_id:
            credential = store.get_by_subscription(subscription_id)
        if credential is None and provider_id:
            provider_creds = [c for c in store.get_by_provider(provider_id) if c.is_set()]
            if len(provider_creds) == 1:
                credential = provider_creds[0]
        if credential and credential.is_set():
            return credential.secret_value
    except (ImportError, RuntimeError, KeyError, OSError) as exc:
        logger.debug("credential_resolve_fallback: %s", exc)
        return ''
    return ''


def build_env(agent: AgentSpec) -> dict[str, str]:
    env = os.environ.copy()
    secrets = _load_env_file(agent.provider_key_source)
    cc_secret = _load_control_center_secret(agent)
    # Check for minimax by name or profile (supports both agent.name and agent.profile)
    if agent.name == 'minimax' or agent.profile == 'minimax':
        base_url = (
            agent.provider_base_url
            or env.get('ANTHROPIC_BASE_URL', '')
            or env.get('MINIMAX_BASE_URL', '')
            or secrets.get('ANTHROPIC_BASE_URL', '')
            or secrets.get('MINIMAX_BASE_URL', '')
        )
        api_key = (
            env.get('ANTHROPIC_API_KEY', '')
            or env.get('MINIMAX_API_KEY', '')
            or secrets.get('ANTHROPIC_API_KEY', '')
            or secrets.get('MINIMAX_API_KEY', '')
            or cc_secret
        )
        model = agent.model or agent_default_model('minimax')

        if base_url:
            env['ANTHROPIC_BASE_URL'] = base_url
            env['MINIMAX_BASE_URL'] = base_url
        if api_key:
            env['ANTHROPIC_API_KEY'] = api_key
            env['ANTHROPIC_AUTH_TOKEN'] = api_key
            env['MINIMAX_API_KEY'] = api_key
        if model:
            env['ANTHROPIC_MODEL'] = model
            env['ANTHROPIC_DEFAULT_OPUS_MODEL'] = model
            env['ANTHROPIC_DEFAULT_SONNET_MODEL'] = model
            env['ANTHROPIC_DEFAULT_HAIKU_MODEL'] = model
        return env

    if agent.provider_env_key:
        api_key = env.get(agent.provider_env_key, '') or secrets.get(agent.provider_env_key, '') or cc_secret
        if api_key:
            env[agent.provider_env_key] = api_key

    # For claude (or other CC-managed agents without provider_env_key),
    # set ANTHROPIC_API_KEY from CC credentials if available
    if not agent.provider_env_key and cc_secret and agent.name == 'claude':
        env['ANTHROPIC_API_KEY'] = cc_secret

    # OAuth CLI agents (kimi, gemini) store credentials in $HOME/.kimi or $HOME/.gemini.
    # When running as root, credentials may reside under a different user (e.g. claude-code).
    # Set HOME so the CLI finds its cached OAuth tokens.
    if agent.name in ('kimi', 'gemini') and os.geteuid() == 0:
        runner_user = os.environ.get('CODER_CLAUDE_RUNNER_USER', 'claude-code')
        if runner_user:
            import pwd
            try:
                pw = pwd.getpwnam(runner_user)
                env['HOME'] = pw.pw_dir
            except KeyError:
                pass

    return env


def _sanitize_prompt(prompt: str) -> str:
    return prompt.replace('\x00', '')


def _compact_error_text(exc: Exception, fallback_timeout: int = 0) -> str:
    if isinstance(exc, subprocess.TimeoutExpired):
        timeout = int(exc.timeout or fallback_timeout or 0)
        return f'timed out after {timeout} seconds'
    text = str(exc).replace('\x00', '')
    if len(text) > 800:
        text = text[:800] + '...'
    return text


def capabilities_for_agent(agent: AgentSpec) -> AgentCapabilities:
    """Return AgentCapabilities based on agent's execution_mode, profile, or name."""
    # First check explicit execution_mode
    mode = agent.execution_mode

    # If no execution_mode, try to infer from profile or name using catalog
    if not mode:
        from .provider_matrix import agent_execution_mode, AGENT_CATALOG
        # Check profile first (e.g., profile='zai'), then name
        lookup = agent.profile or agent.name
        if lookup in AGENT_CATALOG:
            mode = agent_execution_mode(lookup)

    return AgentCapabilities(
        has_workspace=(mode == 'cli_workspace'),
        accepts_stdin=True,
        returns_structured=(mode in ('api_structured_coder', 'api_json_agent')),
        supports_output_file=(mode == 'cli_workspace'),
        needs_provider_env=bool(agent.provider_env_key or agent.provider_base_url),
        execution_mode=mode or 'cli_workspace',
    )


def run_agent(agent: AgentSpec, prompt: str, workdir: Path, timeout: int = 600) -> str:
    """Unified agent execution - delegates based on execution_mode or agent name."""
    prompt = _sanitize_prompt(prompt)

    # Backward compatibility: check agent name first for known agents
    if agent.name == 'zai':
        return run_zai_agent(agent, prompt, timeout)

    caps = capabilities_for_agent(agent)

    # Dispatch based on execution mode
    if caps.returns_structured:
        # API-based agents (openrouter, grok, etc.)
        return run_openai_compatible_agent(agent, prompt, timeout)

    if agent.name == 'codex':
        # Codex has special output file handling
        return run_codex_agent(agent, prompt, workdir, timeout)

    # Default: CLI workspace agents (claude, minimax via claude CLI)
    return _run_cli_agent(agent, prompt, workdir, timeout)


def _run_cli_agent(agent: AgentSpec, prompt: str, workdir: Path, timeout: int = 600) -> str:
    """Run a CLI-based agent (claude, kimi, gemini, minimax)."""
    prefix = build_cmd(agent)
    env = build_env(agent)
    if agent.name == 'kimi':
        # kimi: --quiet = --print --output-format text --final-message-only
        # -p is the prompt flag, NOT the print-mode flag
        variants = [
            prefix + ['--quiet', '-p', prompt],
        ]
    elif agent.name == 'gemini':
        # gemini: -p/--prompt is already non-interactive (headless) mode
        variants = [
            prefix + ['-p', prompt, '--yolo'],
        ]
    else:
        # claude, minimax: -p or --print for non-interactive mode
        variants = [
            prefix + ['-p', prompt],
            prefix + ['--print', prompt],
        ]
    last_err = None
    for cmd in variants:
        try:
            p = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True, timeout=timeout, env=env)
            if p.returncode == 0 and (p.stdout.strip() or p.stderr.strip()):
                return (p.stdout + '\n' + p.stderr).strip()
            detail = (p.stdout or p.stderr or '')[:400].rstrip()
            last_err = f"rc={p.returncode} {detail}"
        except subprocess.TimeoutExpired as e:
            last_err = _compact_error_text(e, timeout)
        except Exception as e:
            last_err = _compact_error_text(e, timeout)
    raise RuntimeError(f"Agent {agent.name} failed: {last_err}")


def _is_project_file(path: Path, workdir: Path) -> bool:
    try:
        rel = path.relative_to(workdir)
    except ValueError:
        return False
    parts = rel.parts
    if not parts:
        return False
    if parts[0] in ('.coder', 'Coder', 'Verifier', '.git', '.claude', '.codex'):
        return False
    if path.name.startswith('codex-last-'):
        return False
    return path.is_file()


def _workspace_fingerprint(workdir: Path) -> dict[str, tuple[int, int]]:
    fingerprint: dict[str, tuple[int, int]] = {}
    for path in workdir.rglob('*'):
        if not _is_project_file(path, workdir):
            continue
        stat = path.stat()
        fingerprint[str(path.relative_to(workdir))] = (stat.st_size, stat.st_mtime_ns)
    return fingerprint


def _workspace_changes(before: dict[str, tuple[int, int]], after: dict[str, tuple[int, int]]) -> list[str]:
    changes: list[str] = []
    for rel, meta in after.items():
        if rel not in before:
            changes.append(f'created {rel}')
        elif before[rel] != meta:
            changes.append(f'modified {rel}')
    for rel in before:
        if rel not in after:
            changes.append(f'deleted {rel}')
    return changes


def _synthesize_codex_result(changes: list[str], reason: str) -> str:
    payload = {
        'status': 'implemented' if changes else 'blocked',
        'changes': changes,
        'tests': [],
        'summary': 'Codex hat den Workspace verändert, aber keinen sauberen Abschluss-Output geliefert.' if changes else 'Codex lieferte keinen Abschluss-Output und keine Änderungen.',
        'notes': reason,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def run_codex_agent(agent: AgentSpec, prompt: str, workdir: Path, timeout: int = 600) -> str:
    prompt = _sanitize_prompt(prompt)
    prefix = build_cmd(agent)
    env = build_env(agent)
    last_err = None
    with tempfile.NamedTemporaryFile(prefix='codex-last-', suffix='.txt', dir=str(workdir), delete=False) as tmp:
        out_path = Path(tmp.name)

    try:
        variants = [
            prefix + ['exec', '--skip-git-repo-check', '-o', str(out_path), '-'],
            prefix + ['exec', '-o', str(out_path), '-'],
        ]
        for cmd in variants:
            try:
                before = _workspace_fingerprint(workdir)
                if out_path.exists():
                    out_path.write_text('', encoding='utf-8')
                p = subprocess.run(
                    cmd,
                    cwd=str(workdir),
                    input=prompt,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    env=env,
                )
                final_message = out_path.read_text(encoding='utf-8', errors='ignore').strip() if out_path.exists() else ''
                after = _workspace_fingerprint(workdir)
                changes = _workspace_changes(before, after)
                if p.returncode == 0 and final_message:
                    return final_message
                if p.returncode == 0 and (p.stdout.strip() or p.stderr.strip()):
                    return (p.stdout + '\n' + p.stderr).strip()
                if changes:
                    return _synthesize_codex_result(changes, f'Codex exit without final output: rc={p.returncode}')
                last_err = f"rc={p.returncode} {(p.stderr or p.stdout)[-400:]}"
            except subprocess.TimeoutExpired as e:
                after = _workspace_fingerprint(workdir)
                changes = _workspace_changes(before, after)
                if changes:
                    return _synthesize_codex_result(changes, f'Codex timeout after workspace changes: {changes}')
                last_err = _compact_error_text(e, timeout)
            except Exception as e:
                last_err = _compact_error_text(e, timeout)
    finally:
        try:
            out_path.unlink(missing_ok=True)
        except Exception:
            pass
    raise RuntimeError(f"Agent {agent.name} failed: {last_err}")


def run_codex_chat(agent: AgentSpec, prompt: str, workdir: Path, timeout: int = 180) -> str:
    """Run Codex in a lightweight single-attempt chat mode.

    Boss chat does not need workspace diff synthesis or the second fallback
    variant without --skip-git-repo-check. Keeping this path compact reduces
    failure latency and avoids treating a chat reply like a coder task.
    """
    prompt = _sanitize_prompt(prompt)
    prefix = build_cmd(agent)
    env = build_env(agent)
    last_err = None
    with tempfile.NamedTemporaryFile(prefix='codex-chat-', suffix='.txt', dir=str(workdir), delete=False) as tmp:
        out_path = Path(tmp.name)

    try:
        cmd = prefix + ['exec', '--skip-git-repo-check', '-o', str(out_path), '-']
        if out_path.exists():
            out_path.write_text('', encoding='utf-8')
        try:
            p = subprocess.run(
                cmd,
                cwd=str(workdir),
                input=prompt,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=env,
            )
            final_message = out_path.read_text(encoding='utf-8', errors='ignore').strip() if out_path.exists() else ''
            if p.returncode == 0 and final_message:
                return final_message
            if p.returncode == 0 and (p.stdout.strip() or p.stderr.strip()):
                return (p.stdout + '\n' + p.stderr).strip()
            last_err = f"rc={p.returncode} {(p.stderr or p.stdout)[-400:]}"
        except subprocess.TimeoutExpired as e:
            last_err = _compact_error_text(e, timeout)
        except Exception as e:
            last_err = _compact_error_text(e, timeout)
    finally:
        try:
            out_path.unlink(missing_ok=True)
        except Exception:
            pass
    raise RuntimeError(f"Agent {agent.name} failed: {last_err}")


def _extract_openai_content(payload: dict) -> str:
    choices = payload.get('choices') or []
    if not choices:
        return ''
    msg = choices[0].get('message') or {}
    content = msg.get('content')
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                text = item.get('text')
                if text:
                    parts.append(str(text))
        return '\n'.join(parts).strip()
    return ''


def _extract_openai_reasoning(payload: dict) -> str:
    choices = payload.get('choices') or []
    if not choices:
        return ''
    msg = choices[0].get('message') or {}
    reasoning = msg.get('reasoning_content')
    if isinstance(reasoning, str):
        return reasoning.strip()
    if isinstance(reasoning, list):
        parts: list[str] = []
        for item in reasoning:
            if isinstance(item, dict):
                text = item.get('text')
                if text:
                    parts.append(str(text))
        return '\n'.join(parts).strip()
    return ''


def _unwrap_markdown_fence(text: str) -> str:
    stripped = (text or '').strip()
    if not stripped.startswith('```'):
        return stripped
    lines = stripped.splitlines()
    if len(lines) < 2:
        return stripped
    if not lines[0].strip().startswith('```'):
        return stripped
    if lines[-1].strip() != '```':
        return stripped
    return '\n'.join(lines[1:-1]).strip()


def _looks_like_json_payload(text: str) -> bool:
    stripped = _unwrap_markdown_fence(text).lstrip()
    return stripped.startswith('{') or stripped.startswith('[')


def _is_incomplete_json_payload(text: str) -> bool:
    raw = (text or '').strip()
    if raw.startswith('```') and raw.count('```') < 2:
        return True
    stripped = _unwrap_markdown_fence(raw).strip()
    if not _looks_like_json_payload(stripped):
        return False
    try:
        json.loads(stripped)
        return False
    except (json.JSONDecodeError, ValueError):
        return True


def _timeout_slices(timeout: int, count: int) -> list[int]:
    if count <= 1:
        return [max(1, int(timeout or 1))]
    total = max(1, int(timeout or 1))
    if count == 2:
        first = max(1, int(total * 0.65))
        second = max(1, total - first)
        return [first, second]
    weights = [0.5, 0.3, 0.2]
    slices: list[int] = []
    used = 0
    for idx in range(count):
        if idx == count - 1:
            value = max(1, total - used)
        else:
            weight = weights[idx] if idx < len(weights) else (1 / count)
            value = max(1, int(total * weight))
            remaining_slots = count - idx - 1
            max_value = total - used - remaining_slots
            value = min(value, max_value)
        slices.append(value)
        used += value
    if sum(slices) != total:
        slices[-1] += total - sum(slices)
    return slices


def _remaining_attempt_timeout(
    total_timeout: int,
    planned_timeout: int,
    started_at: float,
    remaining_attempts_after_current: int,
    future_attempt_floor: int = 30,
) -> int:
    total = max(1, int(total_timeout or 1))
    planned = max(1, int(planned_timeout or 1))
    elapsed = max(0.0, time.monotonic() - started_at)
    remaining_total = max(1, int(total - elapsed))
    remaining_attempts = max(0, int(remaining_attempts_after_current))
    if remaining_attempts <= 0:
        return remaining_total
    minimum_reserve = remaining_attempts
    elastic_reserve = min(
        remaining_attempts * max(1, int(future_attempt_floor or 1)),
        max(0, remaining_total - planned),
    )
    reserve = max(minimum_reserve, elastic_reserve)
    reserve = min(reserve, max(0, remaining_total - 1))
    return max(1, remaining_total - reserve)


def _openai_request_worker(url: str, data: bytes, headers: dict[str, str], timeout: int, queue) -> None:
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method='POST')
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode('utf-8', errors='ignore')
        queue.put({'ok': True, 'raw': raw})
    except urllib.error.HTTPError as e:
        body_text = e.read().decode('utf-8', errors='ignore')
        queue.put({'ok': False, 'kind': 'http', 'code': e.code, 'body': body_text[:600]})
    except Exception as e:
        queue.put({'ok': False, 'kind': 'error', 'error': str(e)})


def _openai_request(url: str, data: bytes, headers: dict[str, str], timeout: int) -> str:
    ctx_name = 'fork' if sys.platform.startswith('linux') else 'spawn'
    ctx = multiprocessing.get_context(ctx_name)
    queue = ctx.Queue()
    proc = ctx.Process(target=_openai_request_worker, args=(url, data, headers, timeout, queue))
    proc.start()
    proc.join(timeout)
    if proc.is_alive():
        proc.terminate()
        proc.join(5)
        if proc.is_alive():
            proc.kill()
            proc.join(5)
        raise RuntimeError(f'timed out after {timeout} seconds')
    if queue.empty():
        raise RuntimeError('empty provider response')
    result = queue.get()
    if result.get('ok'):
        return str(result.get('raw') or '')
    if result.get('kind') == 'http':
        raise RuntimeError(f"http={result.get('code')} {str(result.get('body') or '')[:600]}")
    raise RuntimeError(str(result.get('error') or 'provider request failed'))


def run_openai_compatible_agent(agent: AgentSpec, prompt: str, timeout: int = 600) -> str:
    prompt = _sanitize_prompt(prompt)
    env = build_env(agent)

    # Look up provider_env_key from catalog if not explicitly set on agent
    env_key = agent.provider_env_key
    if not env_key:
        from .provider_matrix import AGENT_CATALOG
        lookup = agent.profile or agent.name
        if lookup in AGENT_CATALOG:
            env_key = AGENT_CATALOG[lookup].provider_env_key
    env_key = env_key or 'OPENAI_API_KEY'

    api_key = env.get(env_key, '')
    if not api_key:
        raise RuntimeError(f'Agent {agent.name} failed: missing {env_key}')

    # Look up base_url from catalog if not explicitly set
    base_url = (agent.provider_base_url or '').rstrip('/')
    if not base_url:
        from .provider_matrix import AGENT_CATALOG
        lookup = agent.profile or agent.name
        if lookup in AGENT_CATALOG:
            base_url = AGENT_CATALOG[lookup].provider_base_url or ''
    base_url = base_url.rstrip('/')

    if not base_url:
        raise RuntimeError(f'Agent {agent.name} failed: missing provider base url')
    url = f'{base_url}/chat/completions'
    if agent.execution_mode == 'api_structured_coder':
        attempts = [
            {
                'max_tokens': 2048,
                'messages': [
                    {
                        'role': 'system',
                        'content': (
                            'Return only the final answer as compact JSON. '
                            'No markdown, no prose, no reasoning. '
                            'If file operations are requested, keep JSON compact and include only the required keys.'
                        ),
                    },
                    {'role': 'user', 'content': prompt},
                ],
            },
            {
                'max_tokens': 6144,
                'messages': [
                    {
                        'role': 'system',
                        'content': (
                            'Return only the final answer as compact JSON. '
                            'No markdown, no prose, no reasoning. '
                            'A previous answer was incomplete or truncated; repeat the full JSON object from the beginning.'
                        ),
                    },
                    {'role': 'user', 'content': prompt},
                ],
            },
            {
                'max_tokens': 12288,
                'messages': [
                    {
                        'role': 'system',
                        'content': (
                            'Return only the final answer as compact JSON. '
                            'No markdown, no prose, no reasoning. '
                            'The entire JSON object must be complete and valid from the first character to the last.'
                        ),
                    },
                    {'role': 'user', 'content': prompt},
                ],
            },
        ]
    else:
        attempts = [
            {
                'max_tokens': 384,
                'messages': [
                    {
                        'role': 'system',
                        'content': 'Return the final answer directly. Keep reasoning minimal. If JSON is requested, output only the final JSON object.',
                    },
                    {'role': 'user', 'content': prompt},
                ],
            },
            {
                'max_tokens': 1536,
                'messages': [
                    {
                        'role': 'system',
                        'content': 'Return the final answer directly. Avoid long reasoning. If JSON is requested, output only the final JSON object.',
                    },
                    {'role': 'user', 'content': prompt},
                ],
            },
        ]
    attempt_timeouts = _timeout_slices(timeout, len(attempts))
    started_at = time.monotonic()
    last_raw = ''
    last_err = ''
    for idx, payload in enumerate(attempts, start=1):
        model_name = agent.model or agent_default_model(agent.profile or agent.name or 'zai')
        if not model_name:
            raise RuntimeError(f'Agent {agent.name} failed: missing model')
        body = {
            'model': model_name,
            'messages': payload['messages'],
            'max_tokens': payload['max_tokens'],
        }
        data = json.dumps(body, ensure_ascii=False).encode('utf-8')
        headers = {
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json',
        }
        attempt_timeout = _remaining_attempt_timeout(
            timeout,
            attempt_timeouts[idx - 1],
            started_at,
            len(attempts) - idx,
        )
        try:
            raw = _openai_request(url, data, headers, attempt_timeout)
        except Exception as e:
            raise RuntimeError(f'Agent {agent.name} failed: {e}') from e

        try:
            parsed = json.loads(raw)
        except Exception as e:
            raise RuntimeError(f'Agent {agent.name} failed: invalid json response {raw[:400]}') from e

        content = _extract_openai_content(parsed)
        if content:
            normalized_content = _unwrap_markdown_fence(content).strip()
            if _is_incomplete_json_payload(content):
                last_raw = normalized_content[:400] or content[:400]
                last_err = 'incomplete json content'
                if idx < len(attempts):
                    continue
            elif normalized_content:
                return normalized_content
        last_raw = raw[:400]
        finish_reason = ''
        try:
            finish_reason = str((parsed.get('choices') or [{}])[0].get('finish_reason') or '').strip().lower()
        except (IndexError, KeyError, TypeError, AttributeError):
            finish_reason = ''
        reasoning = _extract_openai_reasoning(parsed)
        if reasoning and finish_reason in ('length', 'max_tokens'):
            last_err = 'empty content after reasoning-only response'
            continue
        last_err = 'empty content'

    raise RuntimeError(f'Agent {agent.name} failed: {last_err} {last_raw}')


def run_zai_agent(agent: AgentSpec, prompt: str, timeout: int = 600) -> str:
    return run_openai_compatible_agent(agent, prompt, timeout)
