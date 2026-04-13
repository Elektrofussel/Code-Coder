"""Agents API routes for Code-Coder WebUI."""

import time
import threading
from typing import Any

from flask import Blueprint, jsonify, request

from ..server import cached
from coder.adapters import AgentSpec, is_available, build_env, check_agent_health
from coder.config import load_cfg, save_cfg
from coder.provider_matrix import (
    AGENT_CATALOG,
    agent_default_cmd,
    agent_default_model,
    agent_models,
    agent_capabilities,
    agent_support_tier,
    agent_support_notes,
    agent_execution_mode,
    agent_capability_flags,
)

bp = Blueprint("agents", __name__, url_prefix="/api/agents")


# In-memory cache for health check results
# Structure: {f"{agent_name}:{cmd}": {"result": dict, "timestamp": float}}
_health_check_cache: dict[str, dict] = {}
_health_check_cache_lock = threading.Lock()
_HEALTH_CACHE_TTL_SECONDS = 60
# Staggered health check: minimum interval between checks for different agents
_HEALTH_STAGGER_INTERVAL_MS = 100
_last_health_check_time: float = 0.0


def _health_cache_key(agent_name: str, cmd: str) -> str:
    """Build a stable cache key for an agent command combination."""
    return f"{agent_name}:{cmd}"


def _invalidate_health_cache(agent_name: str) -> None:
    """Drop all cached health entries for an agent after config changes."""
    with _health_check_cache_lock:
        stale_keys = [key for key in _health_check_cache if key.startswith(f"{agent_name}:")]
        for key in stale_keys:
            _health_check_cache.pop(key, None)


def _get_cached_health(agent_name: str, cmd: str, force_fresh: bool = False) -> dict:
    """Get cached health check result or perform new check.
    
    Args:
        agent_name: The agent name
        cmd: The command to check
        force_fresh: If True, bypass cache and perform fresh check
        
    Returns:
        Dictionary with health status including cached_at timestamp
    """
    global _last_health_check_time
    
    now = time.time()
    cache_key = _health_cache_key(agent_name, cmd)
    
    # Check cache first (unless force_fresh)
    if not force_fresh:
        with _health_check_cache_lock:
            cached = _health_check_cache.get(cache_key)
        if cached and (now - cached["timestamp"]) < _HEALTH_CACHE_TTL_SECONDS:
            # Return cached result with cached_at timestamp
            result = cached["result"].copy()
            result["cached"] = True
            result["cached_at"] = cached["timestamp"]
            return result
    
    # Stagger health checks to avoid thundering herd
    with _health_check_cache_lock:
        elapsed_since_last = (now - _last_health_check_time) * 1000
        if elapsed_since_last < _HEALTH_STAGGER_INTERVAL_MS:
            # Return a quick "pending" status instead of blocking
            pending_result = {
                "status": "checking",
                "latency_ms": None,
                "version": None,
                "cached": False,
                "pending": True,
                "checked_at": now,
            }
            return pending_result
        
        _last_health_check_time = now
    
    # Perform fresh health check
    health = check_agent_health(cmd)
    health["cached"] = False
    health["checked_at"] = now
    
    # Cache the result
    with _health_check_cache_lock:
        _health_check_cache[cache_key] = {
            "result": health.copy(),
            "timestamp": now
        }
    
    return health


def _get_agent_status(agent_name: str, agent_config: dict, *, include_health: bool = True, 
                      force_health_refresh: bool = False) -> dict:
    """Get agent status information.
    
    Args:
        agent_name: The agent name
        agent_config: The agent configuration from config
        include_health: Whether to include detailed health check (slower)
        force_health_refresh: Force a fresh health check even if cached
        
    Returns:
        Dictionary with status info including health check results
    """
    cmd = agent_config.get('cmd', agent_default_cmd(agent_name))
    available = is_available(cmd)
    
    # Check API key availability for provider-based agents
    api_key_configured = False
    catalog_entry = AGENT_CATALOG.get(agent_name)
    
    if catalog_entry and catalog_entry.provider_env_key:
        # Filter agent_config to only include valid AgentSpec fields
        valid_fields = {'execution_mode', 'yolo_flags', 'model', 'profile', 'provider_base_url',
                       'provider_key_source', 'provider_env_key', 'permission_mode',
                       'append_system_prompt', 'append_system_prompt_file', 'system_prompt',
                       'system_prompt_file', 'output_format', 'setting_sources', 'settings',
                       'include_partial_messages', 'allow_dangerously_skip_permissions',
                       'allowed_tools', 'tools', 'cc_provider_id', 'cc_subscription_id',
                       'cc_credential_ref'}
        filtered_config = {k: v for k, v in agent_config.items() if k in valid_fields}
        env = build_env(AgentSpec(name=agent_name, cmd=cmd, **filtered_config))
        api_key = env.get(catalog_entry.provider_env_key, '')
        api_key_configured = bool(api_key)
    elif catalog_entry and catalog_entry.auth_kind == 'oauth_or_device_code':
        # OAuth agents are configured if CLI is available
        api_key_configured = available
    else:
        api_key_configured = True  # Assume configured for other types
    
    if include_health:
        health = _get_cached_health(agent_name, cmd, force_fresh=force_health_refresh)
        ready = available and api_key_configured and health["status"] == "online"
    else:
        health = {
            "status": "unknown",
            "latency_ms": None,
            "version": None,
            "cached": False,
        }
        ready = available and api_key_configured
    
    return {
        "available": available,
        "api_key_configured": api_key_configured,
        "ready": ready,
        "health": health,
    }


def _get_agent_config_with_defaults(agent_name: str, user_config: dict | None = None, 
                                    *, include_health: bool = True,
                                    include_catalog: bool = True,
                                    force_health_refresh: bool = False) -> dict:
    """Get agent configuration merged with catalog defaults.
    
    Args:
        agent_name: The agent name
        user_config: User-provided configuration
        include_health: Whether to include health check (slower)
        include_catalog: Whether to include full catalog info
        force_health_refresh: Force fresh health check
        
    Returns:
        Merged configuration dictionary
    """
    if user_config is None:
        user_config = {}
    
    # Guard against empty agent names
    if not agent_name or not isinstance(agent_name, str):
        return {
            "name": agent_name or "unknown",
            "cmd": user_config.get('cmd', ''),
            "model": user_config.get('model', ''),
            "status": {"available": False, "api_key_configured": False, "ready": False},
        }
    
    catalog_entry = AGENT_CATALOG.get(agent_name)
    if not catalog_entry:
        return {
            "name": agent_name,
            "cmd": user_config.get('cmd', ''),
            "model": user_config.get('model', ''),
            "status": _get_agent_status(agent_name, user_config, include_health=include_health),
        }
    
    # Merge user config with defaults
    config = {
        "name": agent_name,
        "cmd": user_config.get('cmd', catalog_entry.default_cmd),
        "model": user_config.get('model', catalog_entry.default_model),
        "profile": user_config.get('profile', ''),
        "execution_mode": user_config.get('execution_mode', catalog_entry.execution_mode),
        "provider_base_url": user_config.get('provider_base_url', catalog_entry.provider_base_url),
        "provider_env_key": user_config.get('provider_env_key', catalog_entry.provider_env_key),
        "allowed_roles": user_config.get('allowedRoles', list(catalog_entry.role_capabilities)),
        "yolo_flags": user_config.get('yolo_flags', ''),
        "permission_mode": user_config.get('permission_mode', ''),
        "system_prompt": user_config.get('system_prompt', ''),
        "system_prompt_file": user_config.get('system_prompt_file', ''),
        "output_format": user_config.get('output_format', ''),
        "settings": user_config.get('settings', ''),
        "tools": user_config.get('tools', ''),
    }
    
    # Add status
    config["status"] = _get_agent_status(agent_name, config, include_health=include_health,
                                         force_health_refresh=force_health_refresh)
    
    # Add catalog info (can be skipped for lightweight responses)
    if include_catalog:
        config["catalog"] = {
            "default_model": catalog_entry.default_model,
            "selectable_models": list(catalog_entry.selectable_models),
            "auth_kind": catalog_entry.auth_kind,
            "role_capabilities": list(catalog_entry.role_capabilities),
            "support_tier": catalog_entry.support_tier,
            "support_notes": list(catalog_entry.support_notes),
            "can_orchestrate": catalog_entry.can_orchestrate,
            "can_generate_code": catalog_entry.can_generate_code,
            "can_review_code": catalog_entry.can_review_code,
            "can_access_workspace": catalog_entry.can_access_workspace,
            "max_context_tokens": catalog_entry.max_context_tokens,
        }
    
    return config


@bp.route("", methods=["GET"])
@cached(timeout=60)
def list_agents() -> Any:
    """List all configured and available agents with pagination.
    
    Query Parameters:
        page: Page number (default: 1)
        per_page: Items per page (default: 20, max: 100)
        include_health: Include health checks (default: false for speed)
        include_catalog: Include full catalog info (default: true)
        
    Returns:
        JSON response with agents list and pagination info.
    """
    cfg = load_cfg()
    configured_agents = cfg.get('agents', {})
    
    # Pagination parameters
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 20, type=int)
    
    # Feature flags for performance tuning
    include_health = request.args.get('include_health', 'false').lower() in ('true', '1', 'yes')
    include_catalog = request.args.get('include_catalog', 'true').lower() in ('true', '1', 'yes')
    
    # Validate pagination
    if page < 1:
        page = 1
    if per_page < 1 or per_page > 100:
        per_page = 20
    
    configured_names = [
        name for name in configured_agents
        if name and isinstance(name, str)
    ]
    catalog_only_names = [
        name for name in AGENT_CATALOG
        if name and isinstance(name, str) and name not in configured_agents
    ]
    ordered_names = configured_names + catalog_only_names
    total = len(ordered_names)

    # Slice before building status payloads to avoid expensive health checks
    # for every catalog entry on every request.
    start = (page - 1) * per_page
    end = start + per_page
    paginated_names = ordered_names[start:end]
    paginated_agents = []

    for name in paginated_names:
        if name in configured_agents:
            agent_info = _get_agent_config_with_defaults(
                name, configured_agents[name], 
                include_health=include_health,
                include_catalog=include_catalog
            )
            agent_info["configured"] = True
        else:
            agent_info = _get_agent_config_with_defaults(
                name, {}, 
                include_health=include_health,
                include_catalog=include_catalog
            )
            agent_info["configured"] = False
        paginated_agents.append(agent_info)
    
    return jsonify({
        "success": True,
        "data": {
            "agents": paginated_agents,
            "total": total,
            "configured": len(configured_names),
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total": total,
                "pages": (total + per_page - 1) // per_page
            },
            "_meta": {
                "include_health": include_health,
                "include_catalog": include_catalog,
            }
        },
    })


@bp.route("/<name>", methods=["GET"])
def get_agent(name: str) -> Any:
    """Get agent details.
    
    Query Parameters:
        include_health: Include health check (default: true)
        force_health_refresh: Force fresh health check (default: false)
        
    Args:
        name: The agent name.
        
    Returns:
        JSON response with agent details.
    """
    # Query parameters for lazy loading
    include_health = request.args.get('include_health', 'true').lower() in ('true', '1', 'yes')
    force_health_refresh = request.args.get('force_health_refresh', 'false').lower() in ('true', '1', 'yes')
    
    cfg = load_cfg()
    configured_agents = cfg.get('agents', {})
    
    if name not in configured_agents and name not in AGENT_CATALOG:
        return jsonify({
            "success": False,
            "error": f"Agent not found: {name}",
        }), 404
    
    agent_config = configured_agents.get(name, {})
    agent_info = _get_agent_config_with_defaults(
        name, agent_config,
        include_health=include_health,
        force_health_refresh=force_health_refresh
    )
    agent_info["configured"] = name in configured_agents
    
    return jsonify({
        "success": True,
        "data": agent_info,
    })


@bp.route("/<name>/lightweight", methods=["GET"])
@cached(timeout=60)
def get_agent_lightweight(name: str) -> Any:
    """Get lightweight agent info (no health checks, minimal data).
    
    This endpoint is optimized for fast responses and should be used
    when only basic agent info is needed (e.g., dropdown lists).
    
    Args:
        name: The agent name.
        
    Returns:
        JSON response with minimal agent info.
    """
    cfg = load_cfg()
    configured_agents = cfg.get('agents', {})
    
    catalog_entry = AGENT_CATALOG.get(name)
    agent_config = configured_agents.get(name, {})
    
    if not catalog_entry and name not in configured_agents:
        return jsonify({
            "success": False,
            "error": f"Agent not found: {name}",
        }), 404
    
    # Build minimal response
    cmd = agent_config.get('cmd', catalog_entry.default_cmd if catalog_entry else name)
    available = is_available(cmd)
    
    result = {
        "name": name,
        "cmd": cmd,
        "model": agent_config.get('model', catalog_entry.default_model if catalog_entry else ''),
        "configured": name in configured_agents,
        "available": available,
        "execution_mode": catalog_entry.execution_mode if catalog_entry else 'cli_workspace',
    }
    
    return jsonify({
        "success": True,
        "data": result,
    })


@bp.route("", methods=["POST"])
def add_agent() -> Any:
    """Add or update an agent configuration.
    
    Request Body:
        - name: Agent name (required)
        - cmd: Command to run the agent (optional)
        - model: Model to use (optional)
        - profile: Profile name (optional)
        - allowedRoles: List of allowed roles (optional)
        - yolo_flags: Additional flags (optional)
        - permission_mode: Permission mode (optional)
        - provider_base_url: Provider base URL (optional)
        - provider_env_key: Provider environment key (optional)
        
    Returns:
        JSON response with created/updated agent details.
    """
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    
    if not data or "name" not in data:
        return jsonify({
            "success": False,
            "error": "Missing required field: name",
        }), 400
    
    name = data["name"]
    
    if not name or not isinstance(name, str):
        return jsonify({
            "success": False,
            "error": "Invalid agent name",
        }), 400
    
    # Validate against catalog
    if name not in AGENT_CATALOG:
        return jsonify({
            "success": False,
            "error": f"Unknown agent: {name}. Must be one of: {', '.join(AGENT_CATALOG.keys())}",
        }), 400
    
    cfg = load_cfg()
    if 'agents' not in cfg:
        cfg['agents'] = {}
    
    # Build agent config from request
    agent_config = {}
    
    if 'cmd' in data:
        agent_config['cmd'] = data['cmd']
    if 'model' in data:
        agent_config['model'] = data['model']
    if 'profile' in data:
        agent_config['profile'] = data['profile']
    if 'allowedRoles' in data:
        roles = data['allowedRoles']
        if isinstance(roles, list):
            agent_config['allowedRoles'] = ','.join(roles)
        else:
            agent_config['allowedRoles'] = str(roles)
    if 'yolo_flags' in data:
        agent_config['yolo_flags'] = data['yolo_flags']
    if 'permission_mode' in data:
        agent_config['permission_mode'] = data['permission_mode']
    if 'provider_base_url' in data:
        agent_config['provider_base_url'] = data['provider_base_url']
    if 'provider_env_key' in data:
        agent_config['provider_env_key'] = data['provider_env_key']
    if 'system_prompt' in data:
        agent_config['system_prompt'] = data['system_prompt']
    if 'system_prompt_file' in data:
        agent_config['system_prompt_file'] = data['system_prompt_file']
    if 'output_format' in data:
        agent_config['output_format'] = data['output_format']
    if 'settings' in data:
        agent_config['settings'] = data['settings']
    if 'tools' in data:
        agent_config['tools'] = data['tools']
    
    # Set default cmd if not provided
    if 'cmd' not in agent_config:
        agent_config['cmd'] = agent_default_cmd(name)
    
    # Save to config
    cfg['agents'][name] = agent_config
    save_cfg(cfg)
    _invalidate_health_cache(name)
    
    agent_info = _get_agent_config_with_defaults(name, agent_config)
    agent_info["configured"] = True
    
    return jsonify({
        "success": True,
        "data": agent_info,
        "message": f"Agent '{name}' added/updated successfully",
    }), 201


@bp.route("/<name>", methods=["PUT"])
def update_agent(name: str) -> Any:
    """Update an existing agent configuration.
    
    Args:
        name: The agent name.
        
    Request Body:
        - cmd: Command to run the agent (optional)
        - model: Model to use (optional)
        - profile: Profile name (optional)
        - allowedRoles: List of allowed roles (optional)
        - yolo_flags: Additional flags (optional)
        - permission_mode: Permission mode (optional)
        - provider_base_url: Provider base URL (optional)
        - provider_env_key: Provider environment key (optional)
        
    Returns:
        JSON response with updated agent details.
    """
    cfg = load_cfg()
    configured_agents = cfg.get('agents', {})
    
    if name not in configured_agents:
        return jsonify({
            "success": False,
            "error": f"Agent not configured: {name}",
        }), 404
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    
    if not data:
        return jsonify({
            "success": False,
            "error": "No update data provided",
        }), 400
    
    agent_config = configured_agents[name].copy()
    
    # Update fields
    if 'cmd' in data:
        agent_config['cmd'] = data['cmd']
    if 'model' in data:
        agent_config['model'] = data['model']
    if 'profile' in data:
        agent_config['profile'] = data['profile']
    if 'allowedRoles' in data:
        roles = data['allowedRoles']
        if isinstance(roles, list):
            agent_config['allowedRoles'] = ','.join(roles)
        else:
            agent_config['allowedRoles'] = str(roles)
    if 'yolo_flags' in data:
        agent_config['yolo_flags'] = data['yolo_flags']
    if 'permission_mode' in data:
        agent_config['permission_mode'] = data['permission_mode']
    if 'provider_base_url' in data:
        agent_config['provider_base_url'] = data['provider_base_url']
    if 'provider_env_key' in data:
        agent_config['provider_env_key'] = data['provider_env_key']
    if 'system_prompt' in data:
        agent_config['system_prompt'] = data['system_prompt']
    if 'system_prompt_file' in data:
        agent_config['system_prompt_file'] = data['system_prompt_file']
    if 'output_format' in data:
        agent_config['output_format'] = data['output_format']
    if 'settings' in data:
        agent_config['settings'] = data['settings']
    if 'tools' in data:
        agent_config['tools'] = data['tools']
    
    # Save to config
    cfg['agents'][name] = agent_config
    save_cfg(cfg)
    _invalidate_health_cache(name)
    
    agent_info = _get_agent_config_with_defaults(name, agent_config)
    agent_info["configured"] = True
    
    return jsonify({
        "success": True,
        "data": agent_info,
        "message": f"Agent '{name}' updated successfully",
    })


@bp.route("/<name>", methods=["DELETE"])
def delete_agent(name: str) -> Any:
    """Remove an agent configuration.
    
    Args:
        name: The agent name.
        
    Returns:
        JSON response confirming deletion.
    """
    cfg = load_cfg()
    configured_agents = cfg.get('agents', {})
    
    if name not in configured_agents:
        return jsonify({
            "success": False,
            "error": f"Agent not configured: {name}",
        }), 404
    
    # Remove from config
    del cfg['agents'][name]
    save_cfg(cfg)
    _invalidate_health_cache(name)
    
    return jsonify({
        "success": True,
        "message": f"Agent '{name}' removed from configuration",
    })


@bp.route("/<name>/test", methods=["POST"])
def test_agent(name: str) -> Any:
    """Test agent connectivity.
    
    Args:
        name: The agent name.
        
    Returns:
        JSON response with test results.
    """
    cfg = load_cfg()
    configured_agents = cfg.get('agents', {})
    
    catalog_entry = AGENT_CATALOG.get(name)
    if not catalog_entry:
        return jsonify({
            "success": False,
            "error": f"Unknown agent: {name}",
        }), 404
    
    agent_config = configured_agents.get(name, {})
    cmd = agent_config.get('cmd', catalog_entry.default_cmd)
    
    # Test 1: Check if command is available
    cmd_available = is_available(cmd)
    
    # Test 2: Check API key for provider-based agents
    api_key_status = "not_required"
    api_key_message = ""
    
    if catalog_entry.provider_env_key:
        # Filter agent_config to only include valid AgentSpec fields
        valid_fields = {'execution_mode', 'yolo_flags', 'model', 'profile', 'provider_base_url',
                       'provider_key_source', 'provider_env_key', 'permission_mode',
                       'append_system_prompt', 'append_system_prompt_file', 'system_prompt',
                       'system_prompt_file', 'output_format', 'setting_sources', 'settings',
                       'include_partial_messages', 'allow_dangerously_skip_permissions',
                       'allowed_tools', 'tools', 'cc_provider_id', 'cc_subscription_id',
                       'cc_credential_ref'}
        filtered_config = {k: v for k, v in agent_config.items() if k in valid_fields}
        env = build_env(AgentSpec(name=name, cmd=cmd, **filtered_config))
        api_key = env.get(catalog_entry.provider_env_key, '')
        if api_key:
            # Mask the key for display
            masked_key = api_key[:8] + "..." + api_key[-4:] if len(api_key) > 12 else "***"
            api_key_status = "configured"
            api_key_message = f"API key configured ({masked_key})"
        else:
            api_key_status = "missing"
            api_key_message = f"Missing {catalog_entry.provider_env_key}"
    elif catalog_entry.auth_kind == 'oauth_or_device_code':
        api_key_status = "oauth"
        api_key_message = "OAuth authentication required"
    
    # Determine overall status
    if catalog_entry.provider_env_key:
        is_ready = cmd_available and api_key_status == "configured"
    else:
        is_ready = cmd_available
    
    return jsonify({
        "success": True,
        "data": {
            "agent": name,
            "ready": is_ready,
            "tests": {
                "command": {
                    "passed": cmd_available,
                    "cmd": cmd,
                    "message": "Command found" if cmd_available else f"Command not found: {cmd}",
                },
                "api_key": {
                    "status": api_key_status,
                    "message": api_key_message,
                    "required": bool(catalog_entry.provider_env_key),
                },
            },
            "model": agent_config.get('model', catalog_entry.default_model),
            "provider": catalog_entry.provider_base_url or "native",
            "execution_mode": catalog_entry.execution_mode,
        },
    })


@bp.route("/catalog", methods=["GET"])
@cached(timeout=300)
def list_catalog() -> Any:
    """List all available agents in the catalog.
    
    Returns:
        JSON response with catalog entries.
    """
    catalog = []
    for name, entry in AGENT_CATALOG.items():
        catalog.append({
            "name": entry.name,
            "default_cmd": entry.default_cmd,
            "default_model": entry.default_model,
            "selectable_models": list(entry.selectable_models),
            "auth_kind": entry.auth_kind,
            "role_capabilities": list(entry.role_capabilities),
            "execution_mode": entry.execution_mode,
            "support_tier": entry.support_tier,
            "support_notes": list(entry.support_notes),
            "provider_base_url": entry.provider_base_url,
            "provider_env_key": entry.provider_env_key,
            "can_orchestrate": entry.can_orchestrate,
            "can_generate_code": entry.can_generate_code,
            "can_review_code": entry.can_review_code,
            "can_access_workspace": entry.can_access_workspace,
            "max_context_tokens": entry.max_context_tokens,
        })
    
    return jsonify({
        "success": True,
        "data": catalog,
    })


@bp.route("/status", methods=["GET"])
def get_agents_status() -> Any:
    """Get status of all agents with health checks.
    
    Query Parameters:
        refresh: Force refresh of health checks (default: false)
        stagger_ms: Milliseconds to stagger between checks (default: 100)
        
    Returns:
        JSON response with status for all agents including health info.
    """
    try:
        cfg = load_cfg()
        configured_agents = cfg.get('agents', {})
        
        # Allow overriding stagger interval
        stagger_ms = request.args.get('stagger_ms', type=int)
        if stagger_ms is not None and stagger_ms >= 0:
            global _HEALTH_STAGGER_INTERVAL_MS
            _HEALTH_STAGGER_INTERVAL_MS = stagger_ms
        
        force_refresh = request.args.get('refresh', 'false').lower() in ('true', '1', 'yes')
        
        agent_statuses = {}
        
        # Get status for all agents in catalog
        for name in AGENT_CATALOG:
            agent_config = configured_agents.get(name, {})
            status = _get_agent_status(name, agent_config, force_health_refresh=force_refresh)
            agent_statuses[name] = {
                "name": name,
                "configured": name in configured_agents,
                "status": status,
            }
        
        # Also include configured agents that might not be in catalog
        for name, agent_config in configured_agents.items():
            if not name or name not in AGENT_CATALOG:
                if not name:
                    continue  # Skip empty-named agents (corrupted config)
                status = _get_agent_status(name, agent_config, force_health_refresh=force_refresh)
                agent_statuses[name] = {
                    "name": name,
                    "configured": True,
                    "status": status,
                }
        
        # Calculate summary stats
        total = len(agent_statuses)
        ready = sum(1 for a in agent_statuses.values() if a["status"].get("ready", False))
        online = sum(1 for a in agent_statuses.values() 
                     if a["status"].get("health", {}).get("status") == "online")
        offline = sum(1 for a in agent_statuses.values() 
                      if a["status"].get("health", {}).get("status") == "offline")
        pending = sum(1 for a in agent_statuses.values() 
                      if a["status"].get("health", {}).get("status") == "checking")
        
        return jsonify({
            "success": True,
            "data": {
                "agents": agent_statuses,
                "total": total,
                "ready": ready,
                "online": online,
                "offline": offline,
                "pending": pending,
                "health_check_interval_seconds": _HEALTH_CACHE_TTL_SECONDS,
                "stagger_interval_ms": _HEALTH_STAGGER_INTERVAL_MS,
            },
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e),
        }), 500


@bp.route("/<name>/health", methods=["GET"])
def get_agent_health(name: str) -> Any:
    """Get detailed health status for a specific agent.
    
    Query Parameters:
        force: Force fresh health check, bypassing cache (default: false)
        
    Args:
        name: The agent name.
        
    Returns:
        JSON response with detailed health status.
    """
    cfg = load_cfg()
    configured_agents = cfg.get('agents', {})
    
    if name not in configured_agents and name not in AGENT_CATALOG:
        return jsonify({
            "success": False,
            "error": f"Agent not found: {name}",
        }), 404
    
    force_fresh = request.args.get('force', 'false').lower() in ('true', '1', 'yes')
    
    catalog_entry = AGENT_CATALOG.get(name)
    agent_config = configured_agents.get(name, {})
    cmd = agent_config.get('cmd', catalog_entry.default_cmd if catalog_entry else name)
    
    # Get health (cached or fresh depending on force parameter)
    now = time.time()
    health = _get_cached_health(name, cmd, force_fresh=force_fresh)
    
    # If force was requested, update the checked_at timestamp
    if force_fresh and not health.get("cached", False):
        health["checked_at"] = now
    
    # Get API key status for provider-based agents
    api_key_configured = False
    if catalog_entry and catalog_entry.provider_env_key:
        valid_fields = {'execution_mode', 'yolo_flags', 'model', 'profile', 'provider_base_url',
                       'provider_key_source', 'provider_env_key', 'permission_mode',
                       'append_system_prompt', 'append_system_prompt_file', 'system_prompt',
                       'system_prompt_file', 'output_format', 'setting_sources', 'settings',
                       'include_partial_messages', 'allow_dangerously_skip_permissions',
                       'allowed_tools', 'tools', 'cc_provider_id', 'cc_subscription_id',
                       'cc_credential_ref'}
        filtered_config = {k: v for k, v in agent_config.items() if k in valid_fields}
        env = build_env(AgentSpec(name=name, cmd=cmd, **filtered_config))
        api_key = env.get(catalog_entry.provider_env_key, '')
        api_key_configured = bool(api_key)
    elif catalog_entry and catalog_entry.auth_kind == 'oauth_or_device_code':
        api_key_configured = health["status"] == "online"
    else:
        api_key_configured = True
    
    return jsonify({
        "success": True,
        "data": {
            "agent": name,
            "cmd": cmd,
            "configured": name in configured_agents,
            "health": health,
            "api_key_configured": api_key_configured,
            "ready": health["status"] == "online" and api_key_configured,
        },
    })


@bp.route("/health/batch", methods=["POST"])
def batch_health_check() -> Any:
    """Check health for multiple agents in one request.
    
    Request Body:
        agents: List of agent names to check (default: all configured agents)
        force: Force fresh checks (default: false)
        
    Returns:
        JSON response with health status for requested agents.
    """
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json() or {}
    cfg = load_cfg()
    configured_agents = cfg.get('agents', {})
    
    # Get list of agents to check
    agent_names = data.get('agents', list(configured_agents.keys()))
    force_fresh = data.get('force', False)
    
    results = {}
    for name in agent_names:
        if name not in configured_agents and name not in AGENT_CATALOG:
            results[name] = {"error": "Agent not found"}
            continue
        
        catalog_entry = AGENT_CATALOG.get(name)
        agent_config = configured_agents.get(name, {})
        cmd = agent_config.get('cmd', catalog_entry.default_cmd if catalog_entry else name)
        
        health = _get_cached_health(name, cmd, force_fresh=force_fresh)
        results[name] = health
    
    return jsonify({
        "success": True,
        "data": {
            "agents": results,
            "total": len(results),
            "force_fresh": force_fresh,
        },
    })


@bp.route("/cache/clear", methods=["POST"])
def clear_health_cache() -> Any:
    """Clear the health check cache.
    
    Returns:
        JSON response confirming cache clear.
    """
    global _health_check_cache
    with _health_check_cache_lock:
        count = len(_health_check_cache)
        _health_check_cache.clear()
    
    return jsonify({
        "success": True,
        "message": f"Health cache cleared ({count} entries)",
        "data": {"cleared_entries": count},
    })
