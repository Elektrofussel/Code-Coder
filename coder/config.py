from __future__ import annotations
import json
import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

from .provider_matrix import (
    AGENT_CATALOG,
    agent_default_cmd,
    agent_default_model,
    agents_for_role,
    ordered_agent_names,
)
from .parallel import normalize_parallel_config
from .release import APP_VERSION, CONFIG_VERSION, STATE_VERSION

BASE = Path.home() / '.coder'
CFG = BASE / 'config.json'
LOG = BASE / 'runs.log'
STATE = BASE / 'state.json'


def ensure() -> None:
    BASE.mkdir(parents=True, exist_ok=True)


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

    available_agents = ordered_agent_names(list(agents.keys()))
    defaults = {
        'boss': 'claude',
        'coder': 'codex',
        'verifier': 'minimax',
    }
    for role_key in ('boss', 'coder', 'verifier'):
        current = str(roles.get(role_key) or '')
        choices = agents_for_role(available_agents, role_key)
        preferred = defaults[role_key]
        if current not in choices:
            replacement = preferred if preferred in choices else (choices[0] if choices else '')
            if roles.get(role_key) != replacement:
                roles[role_key] = replacement
                changed = True

    fallback = str(fallbacks.get('coder') or '')
    valid_fallbacks = [name for name in agents_for_role(available_agents, 'coder') if name != roles.get('coder')]
    if fallback and fallback not in valid_fallbacks:
        fallbacks.pop('coder', None)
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


def _get_cfg_cached() -> dict:
    """Get config with caching to avoid repeated file reads."""
    global _CFG_CACHE
    if _CFG_CACHE is None:
        try:
            _CFG_CACHE = load_cfg()
        except Exception as exc:
            logger.warning("Failed to load config from %s: %s", CFG, exc)
            _CFG_CACHE = {}
    return _CFG_CACHE


def invalidate_cfg_cache() -> None:
    """Invalidate the config cache to force a reload."""
    global _CFG_CACHE
    _CFG_CACHE = None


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

    if cfg.get('structuredLogging') or cfg.get('jsonLogs'):
        # Structured JSON log entry
        entry = {
            'timestamp': datetime.now().isoformat(timespec='milliseconds'),
            'level': level,
            'message': line.rstrip(),
        }
        if context:
            entry['context'] = context
        with LOG.open('a', encoding='utf-8') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    else:
        # Legacy plain text format
        with LOG.open('a', encoding='utf-8') as f:
            f.write(line.rstrip() + '\n')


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
