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
    provider_base_url: str = ''
    provider_env_key: str = ''
    provider_profile: str = ''


DEFAULT_CLAUDE_MODEL = 'claude-opus-4-6'

AGENT_CATALOG: dict[str, AgentCatalogEntry] = {
    'claude': AgentCatalogEntry(
        name='claude',
        default_cmd='claude',
        default_model=DEFAULT_CLAUDE_MODEL,
        selectable_models=(DEFAULT_CLAUDE_MODEL,),
        auth_kind='oauth_or_device_code',
        role_capabilities=('boss', 'coder', 'verifier'),
    ),
    'codex': AgentCatalogEntry(
        name='codex',
        default_cmd='codex',
        default_model='',
        selectable_models=(),
        auth_kind='oauth_or_device_code',
        role_capabilities=('boss', 'coder'),
    ),
    'minimax': AgentCatalogEntry(
        name='minimax',
        default_cmd='claude',
        default_model='MiniMax-M2.1',
        selectable_models=('MiniMax-M2.5', 'MiniMax-M2.1'),
        auth_kind='claude_provider_baseurl',
        role_capabilities=('verifier',),
        provider_base_url='https://api.minimax.io/anthropic',
    ),
    'zai': AgentCatalogEntry(
        name='zai',
        default_cmd='codex',
        default_model='glm-5',
        selectable_models=('glm-5', 'glm-4.7', 'glm-4.5'),
        auth_kind='openai_compatible_provider',
        role_capabilities=('coder',),
        provider_base_url='https://api.z.ai/api/coding/paas/v4',
        provider_env_key='ZAI_API_KEY',
        provider_profile='zai',
    ),
}


def agent_entry(name: str) -> AgentCatalogEntry:
    return AGENT_CATALOG[name]


def agent_default_model(name: str) -> str:
    return agent_entry(name).default_model


def agent_default_cmd(name: str) -> str:
    return agent_entry(name).default_cmd


def agent_models(name: str) -> list[str]:
    return list(agent_entry(name).selectable_models)


def provider_agents() -> list[str]:
    return [name for name, entry in AGENT_CATALOG.items() if entry.provider_base_url]


def provider_base_url(name: str) -> str:
    return agent_entry(name).provider_base_url
