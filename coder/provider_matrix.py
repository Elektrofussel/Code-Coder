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
    ),
    'minimax': AgentCatalogEntry(
        name='minimax',
        default_cmd='claude',
        default_model='MiniMax-M2.1',
        selectable_models=('MiniMax-M2.5', 'MiniMax-M2.1'),
        auth_kind='claude_provider_baseurl',
        role_capabilities=('coder', 'verifier'),
        execution_mode='review_provider',
        support_tier='stable',
        support_notes=('Stabiler Primär-Verifier über Claude-kompatiblen Providerpfad. Kann auch als Coder eingesetzt werden.',),
        provider_base_url='https://api.minimax.io/anthropic',
    ),
    'zai': AgentCatalogEntry(
        name='zai',
        default_cmd='codex',
        default_model='glm-5',
        selectable_models=('glm-5', 'glm-4.7', 'glm-4.5'),
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder', 'verifier'),
        execution_mode='api_structured_coder',
        support_tier='limited',
        support_notes=('Geeignet als Coder/Fallback, tarif- und modellabhängig. Kann auch als Verifier eingesetzt werden.',),
        provider_base_url='https://api.z.ai/api/coding/paas/v4',
        provider_env_key='ZAI_API_KEY',
        provider_profile='zai',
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
        support_notes=('Experimenteller OpenRouter-Pfad über OpenAI-kompatible API.',),
        provider_base_url='https://openrouter.ai/api/v1',
        provider_env_key='OPENROUTER_API_KEY',
    ),
    'kimi': AgentCatalogEntry(
        name='kimi',
        default_cmd='python3',
        default_model='',
        selectable_models=EXPERIMENTAL_OPENAI_MODELS,
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder', 'verifier'),
        execution_mode='api_json_agent',
        support_tier='experimental',
        support_notes=('Experimenteller Kimi-/Moonshot-Pfad über konfigurierbare OpenAI-kompatible API.',),
        provider_base_url='',
        provider_env_key='KIMI_API_KEY',
    ),
    'grok': AgentCatalogEntry(
        name='grok',
        default_cmd='python3',
        default_model='',
        selectable_models=EXPERIMENTAL_OPENAI_MODELS,
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder', 'verifier'),
        execution_mode='api_json_agent',
        support_tier='experimental',
        support_notes=('Experimenteller Grok-/xAI-Pfad über konfigurierbare OpenAI-kompatible API.',),
        provider_base_url='',
        provider_env_key='XAI_API_KEY',
    ),
    'gemini': AgentCatalogEntry(
        name='gemini',
        default_cmd='python3',
        default_model='',
        selectable_models=EXPERIMENTAL_OPENAI_MODELS,
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder', 'verifier'),
        execution_mode='api_json_agent',
        support_tier='experimental',
        support_notes=('Experimenteller Gemini-Pfad über konfigurierbare OpenAI-kompatible API.',),
        provider_base_url='',
        provider_env_key='GEMINI_API_KEY',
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
)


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


def agents_for_role(names: list[str] | tuple[str, ...] | set[str], role: str) -> list[str]:
    candidates = []
    for name in names:
        if name in AGENT_CATALOG and role in agent_capabilities(name):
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
    entry = support_entry_for_roles(roles, fallback)
    if entry:
        return {
            'status': entry.status,
            'label': entry.label,
            'notes': list(entry.notes),
            'official': entry.status in ('stable', 'limited'),
        }
    return {
        'status': 'experimental',
        'label': 'Experimental Path',
        'notes': ['Kombination ist capability-seitig erlaubt, aber nicht Teil der offiziell getesteten Support-Matrix.'],
        'official': False,
    }


def provider_agents() -> list[str]:
    return [name for name, entry in AGENT_CATALOG.items() if entry.provider_base_url]


def provider_base_url(name: str) -> str:
    return agent_entry(name).provider_base_url


def ordered_agent_names(names: list[str] | tuple[str, ...] | set[str]) -> list[str]:
    ordered = [name for name in AGENT_CATALOG if name in names]
    extras = [name for name in sorted(names) if name not in ordered]
    return ordered + extras
