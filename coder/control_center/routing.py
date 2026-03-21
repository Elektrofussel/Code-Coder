"""AI Control Center - Routing Engine.

Selects agents for roles based on:
- IntegrationClass enforcement (MANAGED_ONLY never auto-routed)
- Health status (FAILED excluded)
- HARD policy violations (block agent)
- Quota status (exhausted → try fallback chain)
- Fallback priority chain (PRIMARY → SECONDARY → EMERGENCY)
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any

from .models import (
    Agent,
    AgentState,
    FallbackPriority,
    HealthStatus,
    IntegrationClass,
    Provider,
)
from .policy import PolicyAction, PolicyEngine, PolicyRuleType, PolicyTrigger
from .quota import QuotaStatus, TrustLevel, get_quota_monitor
from .registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry

# Trust levels that are acceptable for routing (ESTIMATED and UNKNOWN are excluded)
ROUTABLE_TRUST_LEVELS = frozenset({
    TrustLevel.OFFICIAL,
    TrustLevel.API,
    TrustLevel.DERIVED,
})


# ---------------------------------------------------------------------------
# Routing result
# ---------------------------------------------------------------------------

@dataclass
class RoutingDecision:
    """Result of a routing decision."""
    agent: Agent
    provider: Provider | None
    reason: str
    fallback_used: bool = False
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Routing Engine
# ---------------------------------------------------------------------------

class RoutingEngine:
    """Routes requests to the best available agent for a given role.

    Enforcement rules (in order):
    1. MANAGED_ONLY providers → excluded from auto-routing entirely
    2. PARTIALLY_INTEGRATED  → allowed, but a warning is added
    3. FAILED health status  → excluded
    4. HARD policy blocks    → excluded (PAUSE_AGENT / DISABLE_AGENT)
    5. Trust-level gate      → ESTIMATED/UNKNOWN quota data blocked; DERIVED allowed with warning
    6. CRITICAL quota        → demoted; try fallback chain
    7. Sort: PRIMARY < SECONDARY < EMERGENCY, ties by trust-level quality then priority int
    """

    def __init__(self):
        self._agents = AgentRegistry()
        self._providers = ProviderRegistry()
        self._subscriptions = SubscriptionRegistry()
        self._policies = PolicyEngine()
        self._quota = get_quota_monitor()

    def select_agent(
        self,
        role: str,
        context: dict[str, Any] | None = None,
    ) -> RoutingDecision | None:
        """Select the best agent for *role*.

        Returns None when no suitable agent is available or the system is BLOCKED.
        DEGRADED mode allows routing with warnings.
        """
        # SystemMode gate: BLOCKED prevents execution
        from .setup import is_agent_execution_allowed
        if not is_agent_execution_allowed():
            return None

        context = context or {}

        candidates = self._eligible(role)
        if not candidates:
            return None

        candidates, int_warnings = self._filter_integration(candidates)
        candidates = self._filter_health(candidates)
        if not candidates:
            return None

        candidates, pol_warnings = self._filter_hard_policies(candidates, context)
        if not candidates:
            return None

        candidates, trust_warnings = self._filter_trust_level(candidates)
        if not candidates:
            return None

        candidates = self._sort(candidates)
        all_warnings = int_warnings + pol_warnings + trust_warnings

        primary = candidates[0]
        fallback_used = False

        if self._quota_blocked(primary) and len(candidates) > 1:
            fallback = self._find_fallback(primary, candidates[1:])
            if fallback:
                msg = (
                    f"Primary '{primary.name}' quota exhausted – "
                    f"using fallback '{fallback.name}'"
                )
                all_warnings.append(msg)
                self._log_fallback(primary, fallback, msg)
                primary = fallback
                fallback_used = True

        provider = self._providers.get(primary.preferred_provider_id)
        return RoutingDecision(
            agent=primary,
            provider=provider,
            reason=f"Selected '{primary.name}' for role '{role}'",
            fallback_used=fallback_used,
            warnings=all_warnings,
        )

    # ------------------------------------------------------------------
    # Filtering helpers
    # ------------------------------------------------------------------

    def _eligible(self, role: str) -> list[Agent]:
        """Enabled agents in a workable state for *role*."""
        return [
            a for a in self._agents.list_enabled()
            if a.role.value == role
            and a.state in (AgentState.READY, AgentState.ACTIVE, AgentState.FALLBACK_ONLY)
        ]

    def _filter_integration(
        self, agents: list[Agent]
    ) -> tuple[list[Agent], list[str]]:
        """Exclude MANAGED_ONLY; warn for PARTIALLY_INTEGRATED."""
        filtered: list[Agent] = []
        warnings: list[str] = []
        for agent in agents:
            provider = self._providers.get(agent.preferred_provider_id)
            if provider is None:
                filtered.append(agent)
                continue
            if provider.integration_class == IntegrationClass.MANAGED_ONLY:
                warnings.append(
                    f"Agent '{agent.name}' skipped: "
                    f"provider '{provider.id}' is MANAGED_ONLY"
                )
                continue  # not added to filtered
            if provider.integration_class == IntegrationClass.PARTIALLY_INTEGRATED:
                warnings.append(
                    f"Agent '{agent.name}' uses PARTIALLY_INTEGRATED "
                    f"provider '{provider.id}'"
                )
            filtered.append(agent)
        return filtered, warnings

    def _filter_health(self, agents: list[Agent]) -> list[Agent]:
        """Exclude agents whose health is FAILED."""
        return [a for a in agents if a.health_status != HealthStatus.FAILED]

    def _filter_trust_level(
        self, agents: list[Agent]
    ) -> tuple[list[Agent], list[str]]:
        """Enforce trust-level gate: ESTIMATED and UNKNOWN are blocked.

        OFFICIAL and API are always routable.
        DERIVED is routable but produces a warning.
        Agents with no quota data (UNKNOWN trust) are also excluded.
        """
        filtered: list[Agent] = []
        warnings: list[str] = []
        for agent in agents:
            if not agent.subscription_id:
                warnings.append(
                    f"Agent '{agent.name}' has no subscription / quota trust data; routing continues without quota enforcement"
                )
                filtered.append(agent)
                continue
            quota = self._quota.get_quota(agent.subscription_id)
            trust = quota.trust_level if quota else TrustLevel.UNKNOWN
            if trust not in ROUTABLE_TRUST_LEVELS:
                warnings.append(
                    f"Agent '{agent.name}' skipped: "
                    f"quota trust_level='{trust.value}' is not routable "
                    f"(only official/api/derived allowed)"
                )
                continue
            if trust == TrustLevel.DERIVED:
                warnings.append(
                    f"Agent '{agent.name}' uses DERIVED quota trust – "
                    f"data may be inaccurate"
                )
            filtered.append(agent)
        return filtered, warnings

    def _filter_hard_policies(
        self,
        agents: list[Agent],
        context: dict[str, Any],
    ) -> tuple[list[Agent], list[str]]:
        """Exclude agents blocked by HARD policy rules."""
        filtered: list[Agent] = []
        warnings: list[str] = []
        blocking_actions = (PolicyAction.DISABLE_AGENT, PolicyAction.PAUSE_AGENT)

        for agent in agents:
            ctx = dict(context)
            ctx.update(
                agent_id=agent.id,
                provider_id=agent.preferred_provider_id,
                subscription_id=agent.subscription_id,
            )
            blocked = False
            # Evaluate AUTH_FAILURE unconditionally; QUOTA_CRITICAL only when
            # the agent's quota is actually exhausted (avoids false blocks).
            triggers: list[PolicyTrigger] = [PolicyTrigger.AUTH_FAILURE]
            if self._quota_blocked(agent):
                triggers.append(PolicyTrigger.QUOTA_CRITICAL)

            for trigger in triggers:
                for policy, _ in self._policies.evaluate_trigger(trigger, ctx):
                    if (
                        policy.rule_type == PolicyRuleType.HARD
                        and policy.action in blocking_actions
                    ):
                        warnings.append(
                            f"Agent '{agent.name}' blocked by HARD policy "
                            f"'{policy.name}'"
                        )
                        blocked = True
                        break
                if blocked:
                    break
            if not blocked:
                filtered.append(agent)

        return filtered, warnings

    def _sort(self, agents: list[Agent]) -> list[Agent]:
        """Sort agents: PRIMARY < SECONDARY < EMERGENCY; ties by trust-level quality, then priority int.

        Agents whose subscription has official/api-trust quota data are preferred
        over those with only derived data (within the same priority tier).
        """
        fp_order = {
            FallbackPriority.PRIMARY: 0,
            FallbackPriority.SECONDARY: 1,
            FallbackPriority.EMERGENCY: 2,
        }
        # Lower score = better trust
        trust_order = {
            TrustLevel.OFFICIAL: 0,
            TrustLevel.API: 1,
            TrustLevel.DERIVED: 2,
            TrustLevel.ESTIMATED: 3,
            TrustLevel.UNKNOWN: 4,
        }

        def sort_key(agent: Agent):
            fp = fp_order[agent.fallback_priority]
            quota = self._quota.get_quota(agent.subscription_id) if agent.subscription_id else None
            trust = trust_order.get(quota.trust_level, 4) if quota else 4
            return (fp, trust, agent.priority)

        return sorted(agents, key=sort_key)

    # ------------------------------------------------------------------
    # Quota & fallback helpers
    # ------------------------------------------------------------------

    def _quota_blocked(self, agent: Agent) -> bool:
        """True when the agent's subscription quota is CRITICAL or agent is SUSPENDED."""
        if agent.state == AgentState.SUSPENDED:
            return True
        if not agent.subscription_id:
            return False
        quota = self._quota.get_quota(agent.subscription_id)
        return quota is not None and quota.status == QuotaStatus.CRITICAL

    def _log_fallback(self, primary: Agent, fallback: Agent, reason: str) -> None:
        """Log a FALLBACK_TRIGGERED audit event."""
        try:
            from .policy import AuditLogger, EventType, EventSeverity
            AuditLogger().log(
                event_type=EventType.FALLBACK_TRIGGERED,
                entity_type="agent",
                entity_id=primary.id,
                entity_name=primary.name,
                message=reason,
                details={"fallback_agent": fallback.name, "fallback_id": fallback.id},
                severity=EventSeverity.WARNING,
            )
        except Exception:
            pass

    def _find_fallback(
        self, primary: Agent, candidates: list[Agent]
    ) -> Agent | None:
        """Find best fallback, honouring explicit fallback_chain first."""
        # 1. Explicit chain on primary agent
        for ref in primary.fallback_chain:
            for c in candidates:
                if (c.id == ref or c.name == ref) and not self._quota_blocked(c):
                    return c
        # 2. Priority order: SECONDARY then EMERGENCY
        for fp in (FallbackPriority.SECONDARY, FallbackPriority.EMERGENCY):
            for c in candidates:
                if c.fallback_priority == fp and not self._quota_blocked(c):
                    return c
        return None


# ---------------------------------------------------------------------------
# Singleton accessor
# ---------------------------------------------------------------------------

_routing_engine: RoutingEngine | None = None
_routing_engine_lock = threading.Lock()


def get_routing_engine() -> RoutingEngine:
    """Return the global RoutingEngine instance."""
    global _routing_engine
    if _routing_engine is None:
        with _routing_engine_lock:
            if _routing_engine is None:
                _routing_engine = RoutingEngine()
    return _routing_engine
