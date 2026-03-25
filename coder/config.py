from __future__ import annotations
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# Track which agents we've already warned about allowedRoles=[]
_WARNED_ALLOWED_ROLES: set[str] = set()

# Regex patterns for secret scrubbing in log output
_SECRET_PATTERNS = [
    # API keys (various formats: sk-..., key-..., Bearer ...)
    re.compile(r'((?:sk|key|api[_-]?key|token|bearer|secret)["\s:=]+)([a-zA-Z0-9_\-]{20,})', re.IGNORECASE),
    # URLs with embedded credentials (https://user:token@host)
    re.compile(r'(https?://[^:]+:)([a-zA-Z0-9_\-]{8,})(@)'),
    # Fernet keys (base64, 44 chars)
    re.compile(r'([a-zA-Z0-9_\-]{43}=)'),
    # Generic long hex tokens (32+ chars)
    re.compile(r'(?<![a-fA-F0-9])([a-fA-F0-9]{32,})(?![a-fA-F0-9])'),
]

_SCRUB_REPLACEMENT = '***REDACTED***'


def scrub_secrets(text: str) -> str:
    """Remove API keys, tokens, and other secrets from log text."""
    if not text:
        return text
    result = text
    # URL credentials: https://user:TOKEN@host -> https://user:***@host
    result = re.sub(r'(https?://[^:]+:)[a-zA-Z0-9_\-]{8,}(@)', rf'\1{_SCRUB_REPLACEMENT}\2', result)
    # Key-value patterns: key=VALUE, token: VALUE, etc.
    result = re.sub(
        r'((?:key|token|secret|password|credential|api_key|apikey|auth)["\s]*[:=]\s*["\']?)([a-zA-Z0-9_\-/.]{16,})',
        rf'\1{_SCRUB_REPLACEMENT}',
        result,
        flags=re.IGNORECASE,
    )
    return result

from .provider_matrix import (
    AGENT_CATALOG,
    agent_default_cmd,
    agent_default_model,
    agents_for_role,
    ordered_agent_names,
)
from .parallel import migrate_static_to_dynamic_parallel, normalize_parallel_config
from .release import APP_VERSION, CONFIG_VERSION, STATE_VERSION

BASE = Path.home() / '.coder'
CFG = BASE / 'config.json'
LOG = BASE / 'runs.log'
STATE = BASE / 'state.json'


def ensure() -> None:
    BASE.mkdir(parents=True, exist_ok=True)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _default_workspace_dir() -> str:
    return str((Path.home() / 'code-coder-workspace').expanduser())


def _nearest_existing_parent(path: Path) -> Path:
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    return current


def _workspace_needs_repair(value: object) -> bool:
    text = str(value or '').strip()
    if not text:
        return False
    try:
        resolved = Path(text).expanduser().resolve(strict=False)
    except Exception:
        return True
    protected = {Path('/').resolve()}
    home_root = None
    try:
        home_root = Path.home().expanduser().resolve()
    except Exception:
        home_root = None
    if home_root != Path('/root').resolve():
        root_home = Path('/root').resolve()
        if resolved == root_home or root_home in resolved.parents:
            return True
    for candidate in (Path.home(), _repo_root()):
        try:
            protected.add(candidate.expanduser().resolve())
        except Exception:
            continue
    if resolved in protected:
        return True
    parent = _nearest_existing_parent(resolved)
    return not os.access(parent, os.W_OK | os.X_OK)


def _repair_roles(roles: dict, available_agents: list[str], agents: dict | None = None) -> bool:
    """Repair role assignments only if the current agent cannot fulfill those roles.

    If all three roles are assigned to the same agent, check whether that agent
    is actually capable of all those roles (using configured allowedRoles). Only
    repair if the assignment is invalid.
    """
    changed = False
    defaults = {
        'boss': 'claude',
        'coder': 'codex',
        'verifier': 'minimax',
    }
    # Check if all roles are the same agent
    if not (roles.get('boss') == roles.get('coder') == roles.get('verifier')):
        return False

    # All roles assigned to same agent - check if that's actually valid
    agent_name = roles.get('boss', '')
    if not agent_name:
        return False

    # Check if this agent can fulfill all three roles (using configured allowedRoles)
    all_valid = True
    for role_key in ('boss', 'coder', 'verifier'):
        choices = agents_for_role(available_agents, role_key, agents)
        if agent_name not in choices:
            all_valid = False
            break

    # If the agent CAN do all roles, this is a valid configuration - don't repair
    if all_valid:
        return False

    # Agent cannot fulfill all roles - repair by spreading
    used: set[str] = set()
    for role_key in ('boss', 'coder', 'verifier'):
        choices = [name for name in agents_for_role(available_agents, role_key, agents) if name not in used]
        if not choices:
            choices = agents_for_role(available_agents, role_key, agents)
        preferred = defaults[role_key]
        replacement = preferred if preferred in choices else (choices[0] if choices else '')
        if roles.get(role_key) != replacement:
            roles[role_key] = replacement
            changed = True
        if replacement:
            used.add(replacement)
    return changed


def _migrate_cfg(cfg: dict) -> tuple[dict, bool]:
    data = dict(cfg or {})
    changed = False
    agents = data.get('agents')
    if not isinstance(agents, dict):
        agents = {}
        data['agents'] = agents
        changed = True
    roles = data.get('roles')
    if not isinstance(roles, dict):
        roles = {}
        data['roles'] = roles
        changed = True
    fallbacks = data.get('fallbacks')
    if not isinstance(fallbacks, dict):
        fallbacks = {}
        data['fallbacks'] = fallbacks
        changed = True
    # Migrate static parallel config to intelligent dynamic parallel
    old_parallel = data.get('parallel') or {}
    if isinstance(old_parallel, dict) and 'bossDynamicScaling' not in old_parallel:
        migrated_data = migrate_static_to_dynamic_parallel(data)
        data['parallel'] = migrated_data.get('parallel', {})
        changed = True
    normalized_parallel = normalize_parallel_config(data).get('parallel', {})
    if data.get('parallel') != normalized_parallel:
        data['parallel'] = normalized_parallel
        changed = True

    for name, entry in list(agents.items()):
        if not isinstance(entry, dict):
            agents[name] = {'cmd': agent_default_cmd(name)} if name in AGENT_CATALOG else {}
            entry = agents[name]
            changed = True
        if name in AGENT_CATALOG:
            if not entry.get('cmd'):
                entry['cmd'] = agent_default_cmd(name)
                changed = True
            if 'model' not in entry:
                entry['model'] = agent_default_model(name)
                changed = True
            # Warn if allowedRoles is explicitly set to empty (agent cannot do any role)
            if name in AGENT_CATALOG:
                allowed = entry.get('allowedRoles')
                if allowed is not None and not allowed and name not in _WARNED_ALLOWED_ROLES:
                    logger.warning(
                        "agent %s has allowedRoles=[] which means it cannot handle any role; "
                        "this may cause role assignment failures",
                        name,
                    )
                    _WARNED_ALLOWED_ROLES.add(name)

    available_agents = ordered_agent_names(list(agents.keys()))
    defaults = {
        'boss': 'claude',
        'coder': 'codex',
        'verifier': 'minimax',
    }
    for role_key in ('boss', 'coder', 'verifier'):
        current = str(roles.get(role_key) or '')
        choices = agents_for_role(available_agents, role_key, agents)
        if current in choices:
            continue
        # Only auto-repair if current agent is NOT allowed for this role
        preferred = defaults[role_key]
        if preferred in choices:
            replacement = preferred
        elif choices:
            replacement = choices[0]
        else:
            replacement = ''
        if replacement and roles.get(role_key) != replacement:
            roles[role_key] = replacement
            changed = True
            logger.warning(
                "role %s was assigned to %s which is not allowed; "
                "auto-repaired to %s",
                role_key, current, replacement,
            )
    if _repair_roles(roles, available_agents, agents):
        changed = True

    fallback = str(fallbacks.get('coder') or '')
    valid_fallbacks = [name for name in agents_for_role(available_agents, 'coder', agents) if name != roles.get('coder')]
    if fallback and fallback not in valid_fallbacks:
        fallbacks.pop('coder', None)
        changed = True
        logger.warning(
            "fallback coder=%s is not allowed for coder role; removed",
            fallback,
        )

    workspace = str(data.get('workspace') or '').strip()
    if _workspace_needs_repair(workspace):
        replacement = _default_workspace_dir()
        if data.get('workspace') != replacement:
            data['workspace'] = replacement
            changed = True
    last_project_root = str(data.get('lastProjectRoot') or '').strip()
    if _workspace_needs_repair(last_project_root):
        replacement = str(data.get('workspace') or _default_workspace_dir())
        if data.get('lastProjectRoot') != replacement:
            data['lastProjectRoot'] = replacement
            changed = True

    config_version = int(data.get('configVersion') or 0)
    if config_version != CONFIG_VERSION:
        data['configVersion'] = CONFIG_VERSION
        changed = True
    if data.get('appVersion') != APP_VERSION:
        data['appVersion'] = APP_VERSION
        changed = True
    return data, changed


def _migrate_state(state: dict) -> tuple[dict, bool]:
    data = dict(state or {})
    changed = False
    if int(data.get('stateVersion') or 0) != STATE_VERSION:
        data['stateVersion'] = STATE_VERSION
        changed = True
    if data.get('appVersion') != APP_VERSION:
        data['appVersion'] = APP_VERSION
        changed = True
    return data, changed


def load_cfg() -> dict:
    ensure()
    if not CFG.exists():
        return {}
    raw = json.loads(CFG.read_text(encoding='utf-8'))
    data, changed = _migrate_cfg(raw if isinstance(raw, dict) else {})
    if changed:
        save_cfg(data)
    return data


def save_cfg(cfg: dict) -> None:
    ensure()
    data, _ = _migrate_cfg(cfg if isinstance(cfg, dict) else {})
    CFG.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    invalidate_cfg_cache()


_CFG_CACHE: dict | None = None
_CFG_CACHE_MTIME: float | None = None


def _get_cfg_cached() -> dict:
    """Get config with caching to avoid repeated file reads.

    Uses mtime-based invalidation so external changes to config.json are detected.
    """
    global _CFG_CACHE, _CFG_CACHE_MTIME
    try:
        current_mtime = CFG.stat().st_mtime_ns
    except FileNotFoundError:
        current_mtime = None

    if _CFG_CACHE is None or _CFG_CACHE_MTIME != current_mtime:
        try:
            _CFG_CACHE = load_cfg()
            _CFG_CACHE_MTIME = current_mtime
        except Exception as exc:
            logger.warning("Failed to load config from %s: %s", CFG, exc)
            _CFG_CACHE = {}
            _CFG_CACHE_MTIME = None
    return _CFG_CACHE


def invalidate_cfg_cache() -> None:
    """Invalidate the config cache to force a reload on next access."""
    global _CFG_CACHE, _CFG_CACHE_MTIME
    _CFG_CACHE = None
    _CFG_CACHE_MTIME = None


def append_log(line: str, level: str = 'INFO', **context) -> None:
    """Append a log line to the main log file.

    Args:
        line: The log message
        level: Log level (DEBUG, INFO, WARNING, ERROR)
        **context: Additional structured fields to include in JSON mode
    """
    ensure()
    # Check if structured JSON logging is enabled
    cfg = _get_cfg_cached()

    scrubbed_line = scrub_secrets(line)

    if cfg.get('structuredLogging') or cfg.get('jsonLogs'):
        # Structured JSON log entry
        entry = {
            'timestamp': datetime.now().isoformat(timespec='milliseconds'),
            'level': level,
            'message': scrubbed_line.rstrip(),
        }
        if context:
            scrubbed_context = {k: scrub_secrets(str(v)) if isinstance(v, str) else v for k, v in context.items()}
            entry['context'] = scrubbed_context
        with LOG.open('a', encoding='utf-8') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    else:
        # Legacy plain text format
        with LOG.open('a', encoding='utf-8') as f:
            f.write(scrubbed_line.rstrip() + '\n')


def set_state(st: dict) -> None:
    ensure()
    data, _ = _migrate_state(st if isinstance(st, dict) else {})
    STATE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')


def get_state() -> dict:
    ensure()
    if not STATE.exists():
        return {}
    raw = json.loads(STATE.read_text(encoding='utf-8'))
    data, changed = _migrate_state(raw if isinstance(raw, dict) else {})
    if changed:
        set_state(data)
    return data
