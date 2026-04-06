"""Roles API routes for Code-Coder WebUI."""

from typing import Any

from flask import Blueprint, jsonify, request

from coder.config import load_cfg, save_cfg
from coder.provider_matrix import (
    AGENT_CATALOG,
    agents_for_role,
    agent_capabilities,
    agent_meets_role_requirements,
)

bp = Blueprint("roles", __name__, url_prefix="/api/roles")

# Default roles
DEFAULT_ROLES = ["boss", "coder", "verifier"]

# Role requirements mapping
ROLE_REQUIREMENTS = {
    "boss": {
        "description": "Orchestrates the workflow and makes high-level decisions",
        "required_capability": "can_orchestrate",
        "label": "Boss",
    },
    "coder": {
        "description": "Generates and modifies code",
        "required_capability": "can_generate_code",
        "label": "Coder",
    },
    "verifier": {
        "description": "Reviews and verifies code quality",
        "required_capability": "can_review_code",
        "label": "Verifier",
    },
}


def _get_role_assignments(cfg: dict) -> dict:
    """Get current role assignments from config.
    
    Args:
        cfg: The configuration dictionary
        
    Returns:
        Dictionary mapping role names to agent names
    """
    roles = cfg.get('roles', {})
    assignments = {}
    
    for role in DEFAULT_ROLES:
        assignments[role] = roles.get(role, '')
    
    return assignments


def _get_agents_for_role(role: str, cfg: dict) -> list[dict]:
    """Get list of agents that can fulfill a role.
    
    Args:
        role: The role name
        cfg: The configuration dictionary
        
    Returns:
        List of agent dictionaries that can fulfill the role
    """
    agents_config = cfg.get('agents', {})
    available_agents = []
    
    # Get all agent names from catalog and configured agents
    all_agent_names = set(AGENT_CATALOG.keys()) | set(agents_config.keys())
    
    for agent_name in all_agent_names:
        catalog_entry = AGENT_CATALOG.get(agent_name)
        agent_config = agents_config.get(agent_name, {})
        
        # Check if agent has explicit allowedRoles
        allowed_roles = agent_config.get('allowedRoles')
        if allowed_roles is not None:
            if isinstance(allowed_roles, str):
                allowed_roles = [r.strip() for r in allowed_roles.split(',')]
            if role not in allowed_roles:
                continue
        elif catalog_entry:
            # Check catalog role capabilities
            if role not in catalog_entry.role_capabilities:
                # Check if agent meets role requirements anyway
                if not agent_meets_role_requirements(agent_name, role):
                    continue
        
        # Build agent info
        agent_info = {
            "name": agent_name,
            "configured": agent_name in agents_config,
        }
        
        if catalog_entry:
            agent_info["label"] = agent_name.capitalize()
            agent_info["can_orchestrate"] = catalog_entry.can_orchestrate
            agent_info["can_generate_code"] = catalog_entry.can_generate_code
            agent_info["can_review_code"] = catalog_entry.can_review_code
            agent_info["support_tier"] = catalog_entry.support_tier
            agent_info["execution_mode"] = catalog_entry.execution_mode
        else:
            agent_info["label"] = agent_name
            agent_info["can_orchestrate"] = False
            agent_info["can_generate_code"] = False
            agent_info["can_review_code"] = False
            agent_info["support_tier"] = "unknown"
            agent_info["execution_mode"] = "unknown"
        
        available_agents.append(agent_info)
    
    # Sort: configured agents first, then by name
    available_agents.sort(key=lambda x: (not x["configured"], x["name"]))
    
    return available_agents


def _validate_role_assignment(role: str, agent_name: str, cfg: dict) -> tuple[bool, str]:
    """Validate if an agent can be assigned to a role.
    
    Args:
        role: The role name
        agent_name: The agent name
        cfg: The configuration dictionary
        
    Returns:
        Tuple of (is_valid, error_message)
    """
    if role not in DEFAULT_ROLES:
        return False, f"Invalid role: {role}"
    
    if not agent_name:
        return True, ""  # Empty assignment is valid (unassign)
    
    agents_config = cfg.get('agents', {})
    catalog_entry = AGENT_CATALOG.get(agent_name)
    agent_config = agents_config.get(agent_name, {})
    
    # Check if agent exists
    if agent_name not in AGENT_CATALOG and agent_name not in agents_config:
        return False, f"Unknown agent: {agent_name}"
    
    # Check allowedRoles if configured
    allowed_roles = agent_config.get('allowedRoles')
    if allowed_roles is not None:
        if isinstance(allowed_roles, str):
            allowed_roles = [r.strip() for r in allowed_roles.split(',')]
        if role not in allowed_roles:
            return False, f"Agent '{agent_name}' is not configured for role '{role}'"
    elif catalog_entry:
        # Check catalog capabilities
        if role not in catalog_entry.role_capabilities:
            # Check if agent meets role requirements anyway
            if not agent_meets_role_requirements(agent_name, role):
                return False, f"Agent '{agent_name}' does not meet requirements for role '{role}'"
    
    return True, ""


@bp.route("", methods=["GET"])
def list_roles() -> Any:
    """List all roles with their current assignments.
    
    Returns:
        JSON response with roles list and assignments.
    """
    cfg = load_cfg()
    assignments = _get_role_assignments(cfg)
    
    roles = []
    for role in DEFAULT_ROLES:
        role_info = {
            "name": role,
            "label": ROLE_REQUIREMENTS[role]["label"],
            "description": ROLE_REQUIREMENTS[role]["description"],
            "required_capability": ROLE_REQUIREMENTS[role]["required_capability"],
            "assigned_agent": assignments.get(role, ''),
            "available_agents": _get_agents_for_role(role, cfg),
        }
        roles.append(role_info)
    
    return jsonify({
        "success": True,
        "data": {
            "roles": roles,
            "assignments": assignments,
        },
    })


@bp.route("/<role>", methods=["GET"])
def get_role(role: str) -> Any:
    """Get role details including which agent is assigned.
    
    Args:
        role: The role name.
        
    Returns:
        JSON response with role details.
    """
    if role not in DEFAULT_ROLES:
        return jsonify({
            "success": False,
            "error": f"Invalid role: {role}. Must be one of: {', '.join(DEFAULT_ROLES)}",
        }), 400
    
    cfg = load_cfg()
    assignments = _get_role_assignments(cfg)
    
    assigned_agent = assignments.get(role, '')
    available_agents = _get_agents_for_role(role, cfg)
    
    # Get assigned agent details
    assigned_info = None
    if assigned_agent:
        for agent in available_agents:
            if agent["name"] == assigned_agent:
                assigned_info = agent
                break
    
    return jsonify({
        "success": True,
        "data": {
            "name": role,
            "label": ROLE_REQUIREMENTS[role]["label"],
            "description": ROLE_REQUIREMENTS[role]["description"],
            "required_capability": ROLE_REQUIREMENTS[role]["required_capability"],
            "assigned_agent": assigned_agent,
            "assigned_agent_info": assigned_info,
            "available_agents": available_agents,
        },
    })


@bp.route("/<role>", methods=["PUT"])
def assign_agent(role: str) -> Any:
    """Assign an agent to a role.
    
    Args:
        role: The role name.
        
    Request Body:
        - agent: Agent name to assign (required, empty string to unassign)
        
    Returns:
        JSON response confirming the assignment.
    """
    if role not in DEFAULT_ROLES:
        return jsonify({
            "success": False,
            "error": f"Invalid role: {role}. Must be one of: {', '.join(DEFAULT_ROLES)}",
        }), 400
    
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    
    if data is None or 'agent' not in data:
        return jsonify({
            "success": False,
            "error": "Missing required field: agent",
        }), 400
    
    agent_name = data['agent']
    
    cfg = load_cfg()
    
    # Validate assignment
    is_valid, error_message = _validate_role_assignment(role, agent_name, cfg)
    if not is_valid:
        return jsonify({
            "success": False,
            "error": error_message,
        }), 400
    
    # Initialize roles if needed
    if 'roles' not in cfg:
        cfg['roles'] = {}
    
    # Update assignment
    if agent_name:
        cfg['roles'][role] = agent_name
    else:
        # Remove assignment if empty
        if role in cfg['roles']:
            del cfg['roles'][role]
    
    save_cfg(cfg)
    
    return jsonify({
        "success": True,
        "data": {
            "role": role,
            "assigned_agent": agent_name,
        },
        "message": f"Agent '{agent_name}' assigned to role '{role}'" if agent_name else f"Role '{role}' unassigned",
    })


@bp.route("/assignments", methods=["GET"])
def get_all_assignments() -> Any:
    """Get all current role assignments in a simple format.
    
    Returns:
        JSON response with simple role->agent mapping.
    """
    cfg = load_cfg()
    assignments = _get_role_assignments(cfg)
    
    return jsonify({
        "success": True,
        "data": assignments,
    })


@bp.route("/assignments", methods=["PUT"])
def update_all_assignments() -> Any:
    """Update all role assignments at once.
    
    Request Body:
        - boss: Agent name for boss role (optional)
        - coder: Agent name for coder role (optional)
        - verifier: Agent name for verifier role (optional)
        
    Returns:
        JSON response confirming the assignments.
    """
    if not request.is_json:
        return jsonify({
            "success": False,
            "error": "Content-Type must be application/json",
        }), 400
    
    data = request.get_json()
    
    if not data:
        return jsonify({
            "success": False,
            "error": "No assignment data provided",
        }), 400
    
    cfg = load_cfg()
    
    if 'roles' not in cfg:
        cfg['roles'] = {}
    
    updated = {}
    errors = []
    
    for role in DEFAULT_ROLES:
        if role in data:
            agent_name = data[role]
            
            # Validate assignment
            is_valid, error_message = _validate_role_assignment(role, agent_name, cfg)
            if not is_valid:
                errors.append(error_message)
                continue
            
            # Update assignment
            if agent_name:
                cfg['roles'][role] = agent_name
                updated[role] = agent_name
            else:
                if role in cfg['roles']:
                    del cfg['roles'][role]
                updated[role] = None
    
    if errors and not updated:
        return jsonify({
            "success": False,
            "error": "; ".join(errors),
        }), 400
    
    save_cfg(cfg)
    
    return jsonify({
        "success": True,
        "data": {
            "assignments": _get_role_assignments(cfg),
            "updated": updated,
        },
        "message": "Role assignments updated successfully",
    })
