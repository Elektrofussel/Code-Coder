from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AgentCatalogEntry:
    name: str
    default_cmd: str
    default_model: str
    selectable_models: tuple[str, ...]
    auth_kind: str
    role_capabilities: tuple[str, ...]
    execution_mode: str
    support_tier: str
    support_notes: tuple[str, ...] = ()
    provider_base_url: str = ''
    provider_env_key: str = ''
    provider_profile: str = ''
    can_orchestrate: bool = False
    can_generate_code: bool = False
    can_review_code: bool = False
    can_access_workspace: bool = False
    max_context_tokens: int = 0


@dataclass(frozen=True)
class SupportMatrixEntry:
    boss: str
    coder: str
    verifier: str
    fallbacks: tuple[str, ...]
    status: str
    label: str
    notes: tuple[str, ...]


DEFAULT_CLAUDE_MODEL = 'claude-opus-4-6'
EXPERIMENTAL_OPENAI_MODELS = ('',)

AGENT_CATALOG: dict[str, AgentCatalogEntry] = {
    'claude': AgentCatalogEntry(
        name='claude',
        default_cmd='claude',
        default_model=DEFAULT_CLAUDE_MODEL,
        selectable_models=(DEFAULT_CLAUDE_MODEL,),
        auth_kind='oauth_or_device_code',
        role_capabilities=('boss', 'coder', 'verifier'),
        execution_mode='cli_workspace',
        support_tier='stable',
        support_notes=('Primärer Boss für stabile Pfade.',),
        can_orchestrate=True,
        can_generate_code=True,
        can_review_code=True,
        can_access_workspace=True,
        max_context_tokens=200000,
    ),
    'codex': AgentCatalogEntry(
        name='codex',
        default_cmd='codex',
        default_model='',
        selectable_models=(),
        auth_kind='oauth_or_device_code',
        role_capabilities=('boss', 'coder'),
        execution_mode='cli_workspace',
        support_tier='stable',
        support_notes=('Stabiler Primär-Coder, Boss nur eingeschränkt empfohlen.',),
        can_orchestrate=True,
        can_generate_code=True,
        can_review_code=True,
        can_access_workspace=True,
        max_context_tokens=200000,
    ),
    'minimax': AgentCatalogEntry(
        name='minimax',
        default_cmd='claude',
        default_model='claude-opus-4-6',
        selectable_models=(
            'claude-opus-4-6',
            'claude-sonnet-4-6',
            'claude-haiku-4-5-20251001',
        ),
        auth_kind='claude_provider_baseurl',
        role_capabilities=('coder', 'verifier'),
        execution_mode='review_provider',
        support_tier='stable',
        support_notes=('Stabiler Primär-Verifier über Claude-kompatiblen Providerpfad. Nutzt Claude-Modellnamen da MiniMax die Anthropic-API emuliert.',),
        provider_base_url='https://api.minimax.io/anthropic',
        can_orchestrate=True,
        can_generate_code=True,
        can_review_code=True,
        can_access_workspace=False,
        max_context_tokens=128000,
    ),
    'zai': AgentCatalogEntry(
        name='zai',
        default_cmd='codex',
        default_model='glm-4.7',
        selectable_models=('glm-4.7', 'glm-5', 'glm-4.6', 'glm-4.5', 'glm-4.5-air', 'glm-4.5v', 'glm-4.6v'),
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder', 'verifier'),
        execution_mode='api_structured_coder',
        support_tier='limited',
        support_notes=('Geeignet als Coder/Fallback/Boss, tarif- und modellabhängig.',),
        provider_base_url='https://api.z.ai/api/coding/paas/v4',
        provider_env_key='ZAI_API_KEY',
        provider_profile='zai',
        can_orchestrate=True,
        can_generate_code=True,
        can_review_code=True,
        can_access_workspace=False,
        max_context_tokens=128000,
    ),
    'openrouter': AgentCatalogEntry(
        name='openrouter',
        default_cmd='python3',
        default_model='openrouter/auto',
        selectable_models=('openrouter/auto',),
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder', 'verifier'),
        execution_mode='api_json_agent',
        support_tier='experimental',
        support_notes=('Experimenteller OpenRouter-Pfad über OpenAI-kompatible API. Kann auch als Boss eingesetzt werden.',),
        provider_base_url='https://openrouter.ai/api/v1',
        provider_env_key='OPENROUTER_API_KEY',
        can_orchestrate=True,
        can_generate_code=True,
        can_review_code=True,
        max_context_tokens=128000,
    ),
    'kimi': AgentCatalogEntry(
        name='kimi',
        default_cmd='python3',
        default_model='moonshot-v1-8k',
        selectable_models=('moonshot-v1-8k', 'moonshot-v1-32k', 'moonshot-v1-128k'),
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder', 'verifier'),
        execution_mode='api_json_agent',
        support_tier='limited',
        support_notes=('Kimi/Moonshot als Coder/Verifier/Boss ueber OpenAI-kompatible API.',),
        provider_base_url='https://api.moonshot.cn/v1',
        provider_env_key='KIMI_API_KEY',
        can_orchestrate=True,
        can_generate_code=True,
        can_review_code=True,
        max_context_tokens=128000,
    ),
    'grok': AgentCatalogEntry(
        name='grok',
        default_cmd='python3',
        default_model='grok-3',
        selectable_models=('grok-3', 'grok-3-mini', 'grok-2'),
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder', 'verifier'),
        execution_mode='api_json_agent',
        support_tier='limited',
        support_notes=('Grok/xAI als Coder/Verifier/Boss ueber OpenAI-kompatible API.',),
        provider_base_url='https://api.x.ai/v1',
        provider_env_key='XAI_API_KEY',
        can_orchestrate=True,
        can_generate_code=True,
        can_review_code=True,
        max_context_tokens=131072,
    ),
    'gemini': AgentCatalogEntry(
        name='gemini',
        default_cmd='python3',
        default_model='gemini-2.5-flash',
        selectable_models=('gemini-2.5-flash', 'gemini-2.5-pro'),
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder', 'verifier'),
        execution_mode='api_json_agent',
        support_tier='limited',
        support_notes=('Gemini als Coder/Verifier/Boss ueber OpenAI-kompatible API.',),
        provider_base_url='https://generativelanguage.googleapis.com/v1beta/openai',
        provider_env_key='GEMINI_API_KEY',
        can_orchestrate=True,
        can_generate_code=True,
        can_review_code=True,
        max_context_tokens=1000000,
    ),
}

SUPPORT_MATRIX: tuple[SupportMatrixEntry, ...] = (
    SupportMatrixEntry(
        boss='claude',
        coder='codex',
        verifier='minimax',
        fallbacks=('', 'zai'),
        status='stable',
        label='Stable Path',
        notes=(
            'Empfohlener Standardpfad für v1.0.',
            'Claude orchestriert, Codex implementiert, MiniMax verifiziert.',
        ),
    ),
    SupportMatrixEntry(
        boss='claude',
        coder='zai',
        verifier='minimax',
        fallbacks=('', 'codex'),
        status='stable',
        label='Stable Path',
        notes=(
            'Stabiler API-Coder-Pfad, wenn z.ai tarifseitig freigeschaltet ist.',
            'Für GLM-Modelle mit fehlender Freischaltung auf glm-4.7 ausweichen.',
        ),
    ),
    SupportMatrixEntry(
        boss='claude',
        coder='minimax',
        verifier='zai',
        fallbacks=('', 'codex'),
        status='limited',
        label='Advanced Path',
        notes=(
            'MiniMax als Coder, z.ai als Verifier. Beide API-basiert.',
            'Funktioniert mit MiniMax-M2.7 und GLM-4.7.',
        ),
    ),
    SupportMatrixEntry(
        boss='claude',
        coder='minimax',
        verifier='minimax',
        fallbacks=('', 'codex', 'zai'),
        status='limited',
        label='Advanced Path',
        notes=(
            'MiniMax fuer Coder und Verifier. Codex oder z.ai als Fallback.',
        ),
    ),
    SupportMatrixEntry(
        boss='claude',
        coder='claude',
        verifier='minimax',
        fallbacks=('', 'codex', 'zai'),
        status='limited',
        label='Advanced Path',
        notes=(
            'Technisch möglich, aber weniger bevorzugt als Codex oder z.ai als Coder.',
        ),
    ),
    SupportMatrixEntry(
        boss='codex',
        coder='codex',
        verifier='minimax',
        fallbacks=('', 'zai'),
        status='experimental',
        label='Experimental Path',
        notes=(
            'Boss=codex ist möglich, aber nicht der primär getestete Release-Pfad.',
        ),
    ),
    SupportMatrixEntry(
        boss='codex',
        coder='zai',
        verifier='minimax',
        fallbacks=('', 'codex'),
        status='experimental',
        label='Experimental Path',
        notes=(
            'Boss=codex plus API-Coder ist technisch möglich, aber nur experimentell freigegeben.',
        ),
    ),
    SupportMatrixEntry(
        boss='claude',
        coder='codex',
        verifier='claude',
        fallbacks=('', 'zai'),
        status='experimental',
        label='Experimental Path',
        notes=(
            'Claude als Verifier ist als Fallback/Experiment gedacht, nicht als Standardpfad.',
        ),
    ),
    # Kimi as coder
    SupportMatrixEntry(
        boss='claude',
        coder='kimi',
        verifier='minimax',
        fallbacks=('', 'codex', 'zai'),
        status='limited',
        label='Advanced Path',
        notes=('Kimi/Moonshot als Coder ueber OpenAI-kompatible API.',),
    ),
    # Grok as coder
    SupportMatrixEntry(
        boss='claude',
        coder='grok',
        verifier='minimax',
        fallbacks=('', 'codex', 'zai'),
        status='limited',
        label='Advanced Path',
        notes=('Grok/xAI als Coder ueber OpenAI-kompatible API.',),
    ),
    # Gemini as coder
    SupportMatrixEntry(
        boss='claude',
        coder='gemini',
        verifier='minimax',
        fallbacks=('', 'codex', 'zai'),
        status='limited',
        label='Advanced Path',
        notes=('Gemini als Coder ueber OpenAI-kompatible API.',),
    ),
    # OpenRouter as coder
    SupportMatrixEntry(
        boss='claude',
        coder='openrouter',
        verifier='minimax',
        fallbacks=('', 'codex', 'zai'),
        status='limited',
        label='Advanced Path',
        notes=('OpenRouter als Coder ueber OpenAI-kompatible API.',),
    ),
)


ROLE_REQUIREMENTS: dict[str, dict[str, bool]] = {
    'boss': {'can_orchestrate': True},
    'coder': {'can_generate_code': True},
    'verifier': {'can_review_code': True},
}


def agent_entry(name: str) -> AgentCatalogEntry:
    return AGENT_CATALOG[name]


def agent_default_model(name: str) -> str:
    return agent_entry(name).default_model


def agent_default_cmd(name: str) -> str:
    return agent_entry(name).default_cmd


def agent_models(name: str) -> list[str]:
    return list(agent_entry(name).selectable_models)


def agent_capabilities(name: str) -> tuple[str, ...]:
    return agent_entry(name).role_capabilities


def agent_support_tier(name: str) -> str:
    return agent_entry(name).support_tier


def agent_support_notes(name: str) -> list[str]:
    return list(agent_entry(name).support_notes)


def agent_execution_mode(name: str) -> str:
    return agent_entry(name).execution_mode


def agent_meets_role_requirements(name: str, role: str) -> bool:
    """Check if an agent has the capabilities required by a role."""
    if name not in AGENT_CATALOG:
        return False
    reqs = ROLE_REQUIREMENTS.get(role)
    if not reqs:
        return False
    entry = agent_entry(name)
    return all(getattr(entry, cap, False) == val for cap, val in reqs.items())


def agent_capability_flags(name: str) -> dict[str, bool | int]:
    """Returns dict of capability booleans for a given agent name."""
    entry = agent_entry(name)
    return {
        'can_orchestrate': entry.can_orchestrate,
        'can_generate_code': entry.can_generate_code,
        'can_review_code': entry.can_review_code,
        'can_access_workspace': entry.can_access_workspace,
        'max_context_tokens': entry.max_context_tokens,
    }


def configured_agent_roles(name: str, agents: dict | None = None) -> tuple[str, ...]:
    if agents and name in agents:
        override = agents[name].get('allowedRoles')
        if override is not None:
            if isinstance(override, str):
                override = [part.strip() for part in override.split(',')]
            normalized = []
            for item in override:
                role_name = str(item or '').strip().lower()
                if role_name in ('boss', 'coder', 'verifier', 'fallback') and role_name not in normalized:
                    normalized.append(role_name)
            return tuple(normalized)
    return agent_capabilities(name)


def agents_for_role(names: list[str] | tuple[str, ...] | set[str], role: str, agents: dict | None = None) -> list[str]:
    candidates = []
    for name in names:
        if name not in AGENT_CATALOG:
            continue
        allowed_roles = configured_agent_roles(name, agents)
        if role in allowed_roles:
            candidates.append(name)
            continue
        if agents and name in agents and agents[name].get('allowedRoles') is not None:
            continue
        if agent_meets_role_requirements(name, role):
            candidates.append(name)
    return candidates


def support_entry_for_roles(roles: dict, fallback: str = '') -> SupportMatrixEntry | None:
    boss = str(roles.get('boss') or '')
    coder = str(roles.get('coder') or '')
    verifier = str(roles.get('verifier') or '')
    fallback_name = str(fallback or '')
    for entry in SUPPORT_MATRIX:
        if entry.boss == boss and entry.coder == coder and entry.verifier == verifier and fallback_name in entry.fallbacks:
            return entry
    return None


def support_profile_for_roles(roles: dict, fallback: str = '') -> dict:
    # Check official support matrix first — stable/limited paths take precedence
    entry = support_entry_for_roles(roles, fallback)
    if entry:
        return {
            'status': entry.status,
            'label': entry.label,
            'notes': list(entry.notes),
            'official': entry.status in ('stable', 'limited'),
        }

    # Check if combination has been user-verified (approved after successful run)
    boss = str(roles.get('boss') or '')
    coder = str(roles.get('coder') or '')
    verifier = str(roles.get('verifier') or '')
    if _is_combination_verified(boss, coder, verifier):
        return {
            'status': 'approved',
            'label': 'Verified Combination',
            'notes': ['Diese Kombination wurde erfolgreich verifiziert.'],
            'official': True,
        }

    return {
        'status': 'experimental',
        'label': 'Experimental Path',
        'notes': ['Kombination ist capability-seitig erlaubt, aber nicht Teil der offiziell getesteten Support-Matrix.'],
        'official': False,
    }


def _is_combination_verified(boss: str, coder: str, verifier: str) -> bool:
    """Check if agent/role combination is in verified_combinations.json."""
    import json
    from pathlib import Path
    path = Path.home() / '.coder' / 'verified_combinations.json'
    if not path.exists():
        return False
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        combos = data.get('verified_combinations', [])
        return any(
            c.get('boss') == boss and
            c.get('coder') == coder and
            c.get('verifier') == verifier
            for c in combos
        )
    except (json.JSONDecodeError, OSError):
        return False


def provider_agents() -> list[str]:
    return [name for name, entry in AGENT_CATALOG.items() if entry.provider_base_url]


def provider_base_url(name: str) -> str:
    return agent_entry(name).provider_base_url


def ordered_agent_names(names: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    ordered = [name for name in AGENT_CATALOG if name in names]
    extras = [name for name in sorted(names) if name not in ordered]
    return ordered + extras
