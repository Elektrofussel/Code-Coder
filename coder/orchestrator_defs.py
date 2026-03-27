from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from .config import load_cfg, append_log, _default_workspace_dir
from .adapters import AgentSpec, DEFAULT_CLAUDE_MODEL, claude_runs_as_root
from .provider_matrix import (
    agent_execution_mode,
    agents_for_role,
    ordered_agent_names,
    support_profile_for_roles,
)
from .orchestration.context import protocol_path
from .defaults import (
    PROTOCOL_ROTATE_BYTES as _DEFAULT_PROTOCOL_ROTATE_BYTES,
    WATCHDOG_GRACE_SECONDS as _DEFAULT_WATCHDOG_GRACE,
    WATCHDOG_SLOW_MIN_SECONDS as _DEFAULT_WATCHDOG_SLOW_MIN,
    WATCHDOG_SLOW_RATIO as _DEFAULT_WATCHDOG_SLOW_RATIO,
    WATCHDOG_STARTING_SECONDS as _DEFAULT_WATCHDOG_STARTING,
)

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------
BOSS_SESSION = 'coder-boss'
CODER_HOME = Path.home() / '.coder'
SECRETS_FILE = CODER_HOME / 'secrets.env'
WATCHDOG_FILE = 'agent_watchdog.json'
CURRENT_RUN_FILE = 'current_run.json'
SUPERVISOR_FILE = 'supervisor_state.json'
RESUME_POINTS_FILE = 'resume_points.json'
RECOVERY_HISTORY_FILE = 'recovery_history.json'
PAUSE_REQUEST_FILE = 'pause_request.json'
RUNS_DIR = 'runs'
PROTOCOL_BASE = 'Projekt-Plan'
PROTOCOL_ROTATE_BYTES = _DEFAULT_PROTOCOL_ROTATE_BYTES
WARMUP_DIRNAME = 'agent-handshakes'
WARMUP_MAX_ATTEMPTS = 3
ERROR_LOG_FILE = 'error.log'
VERIFIED_COMBINATIONS_FILE = 'verified_combinations.json'


# ---------------------------------------------------------------------------
# Verified combinations management
# ---------------------------------------------------------------------------


def load_verified_combinations() -> dict[str, list[dict]]:
    """Load verified agent/role combinations from ~/.coder/verified_combinations.json.

    Returns dict with keys 'verified_combinations' containing list of entries
    like [{'boss': 'minimax', 'coder': 'claude', 'verifier': 'minimax', 'verified_at': '...'}, ...]
    """
    path = CODER_HOME / VERIFIED_COMBINATIONS_FILE
    if not path.exists():
        return {'verified_combinations': []}
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (json.JSONDecodeError, OSError):
        return {'verified_combinations': []}


def save_verified_combinations(data: dict[str, list[dict]]) -> None:
    """Save verified combinations to ~/.coder/verified_combinations.json."""
    path = CODER_HOME / VERIFIED_COMBINATIONS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')


def mark_combination_verified(roles: dict) -> None:
    """Mark an agent/role combination as verified after successful run."""
    if not roles.get('boss') or not roles.get('coder') or not roles.get('verifier'):
        return

    data = load_verified_combinations()
    combos = data.get('verified_combinations', [])

    # Check if already verified
    new_entry = {
        'boss': roles['boss'],
        'coder': roles['coder'],
        'verifier': roles['verifier'],
        'verified_at': datetime.now().isoformat(),
    }

    # Remove old entry with same combination if exists
    combos = [c for c in combos if not (
        c.get('boss') == new_entry['boss'] and
        c.get('coder') == new_entry['coder'] and
        c.get('verifier') == new_entry['verifier']
    )]

    # Add new entry
    combos.insert(0, new_entry)

    # Keep only last 20 verified combinations
    data['verified_combinations'] = combos[:20]
    save_verified_combinations(data)

# ---------------------------------------------------------------------------
# Basic utility functions used across all orchestrator sub-modules
# ---------------------------------------------------------------------------


def _watchdog_config(cfg: dict | None = None) -> dict:
    """Return watchdog timing config, reading overrides from config.json."""
    w = (cfg or {}).get('watchdog') or {}
    return {
        'grace': int(w.get('graceSeconds') or _DEFAULT_WATCHDOG_GRACE),
        'starting': int(w.get('startingSeconds') or _DEFAULT_WATCHDOG_STARTING),
        'slowRatio': float(w.get('slowRatio') or _DEFAULT_WATCHDOG_SLOW_RATIO),
        'slowMin': int(w.get('slowMinSeconds') or _DEFAULT_WATCHDOG_SLOW_MIN),
    }


def ts() -> str:
    return datetime.now().isoformat(timespec='seconds')


def log(msg: str) -> None:
    append_log(f"[{ts()}] {msg}")


# ---------------------------------------------------------------------------
# Error log helpers
# ---------------------------------------------------------------------------

def error_log_path(project_root: Path) -> Path:
    """Return path to error.log in the project .coder directory."""
    return project_root / '.coder' / ERROR_LOG_FILE


def write_error_log(project_root: Path, error_type: str, message: str, context: dict | None = None) -> None:
    """Write an error.log entry with timestamp, error type, message and context."""
    log_path = error_log_path(project_root)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        'timestamp': ts(),
        'type': error_type,
        'message': message,
        'context': context or {},
    }
    with open(log_path, 'a', encoding='utf-8') as f:
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')


def read_error_log(project_root: Path) -> list[dict]:
    """Read all entries from error.log. Returns empty list if file doesn't exist."""
    log_path = error_log_path(project_root)
    if not log_path.exists():
        return []
    entries = []
    try:
        with open(log_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        entries.append({'timestamp': ts(), 'type': 'parse_error', 'raw': line})
    except Exception:
        pass
    return entries


def clear_error_log(project_root: Path) -> bool:
    """Delete error.log after reading. Returns True if file existed."""
    log_path = error_log_path(project_root)
    if log_path.exists():
        log_path.unlink()
        return True
    return False


def check_and_resolve_error_log(project_root: Path) -> list[dict]:
    """Check for error.log on startup, return entries and clear the log."""
    entries = read_error_log(project_root)
    if entries:
        clear_error_log(project_root)
    return entries


# ---------------------------------------------------------------------------
# Simple helpers (no cross-module dependencies)
# ---------------------------------------------------------------------------

def has_tmux() -> bool:
    return bool(shutil.which('tmux'))


def boss_identity(role_name: str) -> str:
    if role_name == 'claude':
        return 'Claude Code (Opus 4.6)'
    if role_name == 'codex':
        return 'Codex'
    if role_name == 'minimax':
        return 'MiniMax'
    return role_name


def fallback_plan(requirements: str) -> str:
    return (
        '## PLAN\n'
        '1. Anforderungen extrahieren und strukturieren\n'
        '2. Projekt-Workspace anlegen\n'
        '3. Iterativ implementieren\n'
        '4. Verifizieren und nachbessern\n'
        '5. Abschlussbericht\n\n'
        '## Anforderungen\n' + requirements
    )


def configured_agents(cfg: dict) -> list[str]:
    return ordered_agent_names(list(cfg.get('agents', {}).keys()))


def role_choices_for_agents(agents: dict) -> tuple[list[str], list[str], list[str]]:
    names = ordered_agent_names(list(agents.keys()))
    boss_choices = agents_for_role(names, 'boss', agents)
    coder_choices = agents_for_role(names, 'coder', agents)
    verifier_choices = agents_for_role(names, 'verifier', agents)
    return boss_choices, coder_choices, verifier_choices


def role_validation_error(roles: dict, agents: dict) -> str | None:
    """Validate role assignments. Returns all errors, not just the first."""
    boss_choices, coder_choices, verifier_choices = role_choices_for_agents(agents)
    errors: list[str] = []

    boss = roles.get('boss')
    if boss not in boss_choices:
        errors.append(f'invalid role.boss={boss}')
    coder = roles.get('coder')
    if coder not in coder_choices:
        errors.append(f'invalid role.coder={coder}')
    verifier = roles.get('verifier')
    if verifier not in verifier_choices:
        errors.append(f'invalid role.verifier={verifier}')

    if errors:
        return '; '.join(errors)
    return None


def runtime_support_profile(cfg: dict) -> dict:
    roles = cfg.get('roles', {})
    fallback = str((cfg.get('fallbacks') or {}).get('coder') or '')
    return support_profile_for_roles(roles, fallback)


def default_claude_allowed_tools() -> str:
    return 'Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS'


def _configured_workspace_root(cfg: dict | None = None) -> Path:
    cfg = cfg or {}
    raw = str(cfg.get('workspace') or _default_workspace_dir())
    return Path(raw).expanduser().resolve()


def _configured_project_root(
    cfg: dict | None = None,
    *,
    state: dict | None = None,
    explicit: str | Path | None = None,
) -> Path:
    cfg = cfg or {}
    if explicit is not None:
        raw = str(explicit)
    else:
        raw = str((state or {}).get('projectRoot') or cfg.get('lastProjectRoot') or cfg.get('workspace') or _default_workspace_dir())
    resolved = Path(raw).expanduser().resolve()
    # Fix double-nested .coder path: if projectRoot points into a .coder dir itself,
    # the real project root is the parent of that .coder dir.
    if resolved.name == '.coder' and resolved.parent.name != '.coder':
        resolved = resolved.parent
    return resolved


# ---------------------------------------------------------------------------
# Agent construction helpers
# ---------------------------------------------------------------------------

def agent_from_name(cfg: dict, agent_name: str, project_root: Path | None = None, role_key: str = '') -> AgentSpec:
    a = cfg['agents'][agent_name]
    model = a.get('model', '')
    if agent_name == 'claude' and not model:
        model = DEFAULT_CLAUDE_MODEL
    yolo_flags = a.get('yoloFlags', '')
    permission_mode = a.get('permissionMode', '')
    allowed_tools = a.get('allowedTools', '')
    setting_sources = a.get('settingSources', '')
    if agent_name == 'claude' and claude_runs_as_root(a['cmd']) and not yolo_flags and not permission_mode:
        permission_mode = 'acceptEdits'
    if agent_name == 'claude' and not allowed_tools:
        allowed_tools = default_claude_allowed_tools()
    if agent_name == 'claude' and claude_runs_as_root(a['cmd']) and not setting_sources:
        setting_sources = 'user'
    append_system_prompt_file = a.get('appendSystemPromptFile', '')
    if agent_name == 'claude' and role_key == 'boss' and project_root is not None:
        from .orchestrator import ensure_boss_system_prompt
        append_system_prompt_file = str(ensure_boss_system_prompt(project_root, cfg.get('roles', {}), parallel_cfg=cfg.get('parallel')))
    return AgentSpec(
        name=agent_name,
        cmd=a['cmd'],
        execution_mode=a.get('executionMode', '') or agent_execution_mode(agent_name),
        yolo_flags=yolo_flags,
        model=model,
        profile=a.get('profile', ''),
        provider_base_url=a.get('providerBaseUrl', ''),
        provider_key_source=a.get('providerKeySource', ''),
        provider_env_key=a.get('providerEnvKey', ''),
        permission_mode=permission_mode,
        append_system_prompt=a.get('appendSystemPrompt', ''),
        append_system_prompt_file=append_system_prompt_file,
        system_prompt=a.get('systemPrompt', ''),
        system_prompt_file=a.get('systemPromptFile', ''),
        output_format=a.get('outputFormat', ''),
        setting_sources=setting_sources,
        settings=a.get('settings', ''),
        include_partial_messages=bool(a.get('includePartialMessages', False)),
        allow_dangerously_skip_permissions=bool(a.get('allowDangerouslySkipPermissions', False)),
        allowed_tools=allowed_tools,
        tools=a.get('tools', ''),
        cc_provider_id=a.get('ccProviderId', ''),
        cc_subscription_id=a.get('ccSubscriptionId', ''),
        cc_credential_ref=a.get('ccCredentialRef', ''),
    )


def agent_from_cfg(cfg: dict, role_key: str, project_root: Path | None = None) -> AgentSpec:
    role_name = cfg['roles'][role_key]
    return agent_from_name(cfg, role_name, project_root=project_root, role_key=role_key)


def boss_fallback_agent(cfg: dict, project_root: Path | None = None) -> AgentSpec | None:
    """Return a configured fallback agent for the boss role.

    First checks cfg['fallbacks']['boss']. If not explicitly configured,
    falls back implicitly to the coder agent (if it can fulfill the boss role).
    """
    fallbacks = cfg.get('fallbacks', {})
    boss_fallback = str(fallbacks.get('boss') or '').strip().lower()

    # If no explicit boss fallback, use the coder agent as implicit fallback
    if not boss_fallback:
        roles = cfg.get('roles', {})
        boss_fallback = str(roles.get('coder') or '').strip().lower()

    if not boss_fallback:
        return None
    agents = cfg.get('agents', {})
    if boss_fallback not in agents:
        return None
    # Validate the fallback agent can actually do the boss role
    from .provider_matrix import agents_for_role
    boss_candidates = agents_for_role(list(agents.keys()), 'boss', agents)
    if boss_fallback not in boss_candidates:
        return None
    return agent_from_name(cfg, boss_fallback, project_root=project_root, role_key='boss')


def append_protocol(project_root: Path, agent: str, action: str, details: str) -> None:
    p = protocol_path(project_root)
    p.parent.mkdir(parents=True, exist_ok=True)
    block = f"\n## [{ts()}] {agent} | {action}\n{details.strip()}\n"
    with p.open('a', encoding='utf-8') as f:
        f.write(block)
    from .orchestrator_state import _write_current_run_copy
    _write_current_run_copy(project_root, 'Projekt-Plan.md', block, append=True)
