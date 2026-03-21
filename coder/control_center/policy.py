"""AI Control Center - Policy Engine and Routing."""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any


# Event types for audit log
class EventType(Enum):
    """Event types for audit history."""
    PROVIDER_ADDED = "provider_added"
    PROVIDER_UPDATED = "provider_updated"
    PROVIDER_REMOVED = "provider_removed"
    SUBSCRIPTION_ADDED = "subscription_added"
    SUBSCRIPTION_UPDATED = "subscription_updated"
    SUBSCRIPTION_REMOVED = "subscription_removed"
    QUOTA_UPDATE = "quota_update"
    RESET_TIME_UPDATED = "reset_time_updated"
    AGENT_CREATED = "agent_created"
    AGENT_UPDATED = "agent_updated"
    AGENT_REMOVED = "agent_removed"
    AGENT_REASSIGNED = "agent_reassigned"
    FALLBACK_ACTIVATED = "fallback_activated"
    FALLBACK_TRIGGERED = "fallback_triggered"
    POLICY_TRIGGERED = "policy_triggered"
    AUTH_ERROR = "auth_error"
    CREDENTIAL_CREATED = "credential_created"
    CREDENTIAL_UPDATED = "credential_updated"
    CREDENTIAL_DELETED = "credential_deleted"
    CREDENTIAL_FAILED = "credential_failed"
    CREDENTIAL_VALIDATED = "credential_validated"
    CREDENTIAL_SET = "credential_set"
    CREDENTIAL_ROTATED = "credential_rotated"
    STATE_CHANGE = "state_change"
    QUOTA_SYNCED = "quota_synced"
    PROVIDER_DISABLED = "provider_disabled"
    HEALTH_CHANGED = "health_changed"


# Policy actions
class PolicyAction(Enum):
    """Actions policies can trigger."""
    PAUSE_AGENT = "pause_agent"
    ACTIVATE_FALLBACK = "activate_fallback"
    SWITCH_PROVIDER = "switch_provider"
    DISABLE_AGENT = "disable_agent"
    NOTIFY = "notify"
    LOG = "log"


# Policy trigger types
class PolicyTrigger(Enum):
    """Conditions that can trigger policies."""
    QUOTA_WARNING = "quota_warning"  # Quota below threshold
    QUOTA_CRITICAL = "quota_critical"  # Quota exhausted
    RATE_LIMIT = "rate_limit"  # Rate limited
    AUTH_FAILURE = "auth_failure"  # Auth error
    AGENT_ERROR = "agent_error"  # Agent error
    SCHEDULE = "schedule"  # Time-based


class PolicyRuleType(Enum):
    """Rule strictness type."""
    HARD = "hard"        # Must be enforced, no exceptions
    SOFT = "soft"        # Enforced unless overridden
    ADVISORY = "advisory"  # Logged but not enforced


class EventSeverity(Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass
class Policy:
    """Policy rule definition."""
    id: str
    name: str
    description: str = ""

    # Trigger
    trigger: PolicyTrigger = PolicyTrigger.QUOTA_WARNING
    trigger_config: dict[str, Any] = field(default_factory=dict)

    # Action
    action: PolicyAction = PolicyAction.LOG
    action_config: dict[str, Any] = field(default_factory=dict)

    # Scope
    target_agent_ids: list[str] = field(default_factory=list)
    target_provider_ids: list[str] = field(default_factory=list)
    target_subscription_ids: list[str] = field(default_factory=list)

    # Rule type
    rule_type: PolicyRuleType = PolicyRuleType.SOFT

    # Meta
    enabled: bool = True
    priority: int = 100
    created_at: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "trigger": self.trigger.value,
            "trigger_config": self.trigger_config,
            "action": self.action.value,
            "action_config": self.action_config,
            "target_agent_ids": self.target_agent_ids,
            "target_provider_ids": self.target_provider_ids,
            "target_subscription_ids": self.target_subscription_ids,
            "rule_type": self.rule_type.value,
            "enabled": self.enabled,
            "priority": self.priority,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> Policy:
        try:
            rule_type = PolicyRuleType(data.get("rule_type", "soft"))
        except (ValueError, KeyError):
            rule_type = PolicyRuleType.SOFT
        return cls(
            id=data["id"],
            name=data["name"],
            description=data.get("description", ""),
            trigger=PolicyTrigger(data.get("trigger", "quota_warning")),
            trigger_config=data.get("trigger_config", {}),
            action=PolicyAction(data.get("action", "log")),
            action_config=data.get("action_config", {}),
            target_agent_ids=data.get("target_agent_ids", []),
            target_provider_ids=data.get("target_provider_ids", []),
            target_subscription_ids=data.get("target_subscription_ids", []),
            rule_type=rule_type,
            enabled=data.get("enabled", True),
            priority=data.get("priority", 100),
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else datetime.now(),
        )


@dataclass
class AuditEvent:
    """Audit event for history tracking."""
    id: str
    event_type: EventType
    timestamp: datetime = field(default_factory=datetime.now)

    # Details
    entity_type: str = ""  # provider, subscription, agent, credential
    entity_id: str = ""
    entity_name: str = ""

    # Change info
    old_state: str = ""
    new_state: str = ""
    changes: dict[str, Any] = field(default_factory=dict)

    # Context
    message: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    severity: EventSeverity = EventSeverity.INFO

    # Origin: which subsystem produced this event (e.g. "quota", "routing", "credentials", "setup")
    source: str = ""

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "event_type": self.event_type.value,
            "timestamp": self.timestamp.isoformat(),
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "entity_name": self.entity_name,
            "old_state": self.old_state,
            "new_state": self.new_state,
            "changes": self.changes,
            "message": self.message,
            "details": self.details,
            "severity": self.severity.value,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: dict) -> AuditEvent:
        try:
            severity = EventSeverity(data.get("severity", "info"))
        except (ValueError, KeyError):
            severity = EventSeverity.INFO
        return cls(
            id=data["id"],
            event_type=EventType(data["event_type"]),
            timestamp=datetime.fromisoformat(data["timestamp"]) if data.get("timestamp") else datetime.now(),
            entity_type=data.get("entity_type", ""),
            entity_id=data.get("entity_id", ""),
            entity_name=data.get("entity_name", ""),
            old_state=data.get("old_state", ""),
            new_state=data.get("new_state", ""),
            changes=data.get("changes", {}),
            message=data.get("message", ""),
            details=data.get("details", {}),
            severity=severity,
            source=data.get("source", ""),
        )


# Policy storage
CC_POLICIES = Path.home() / ".coder" / "control_center" / "policies.json"
CC_AUDIT = Path.home() / ".coder" / "control_center" / "audit.json"
_policy_cache_lock = threading.Lock()
_policy_payload_cache: dict[str, tuple[int | None, dict[str, Any]]] = {}


def _policy_cache_key(path: Path) -> str:
    return str(path)


def _policy_path_mtime_ns(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def _read_cached_policy_payload(path: Path, default_key: str) -> dict[str, Any]:
    key = _policy_cache_key(path)
    mtime = _policy_path_mtime_ns(path)
    with _policy_cache_lock:
        cached = _policy_payload_cache.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {default_key: []}
    with _policy_cache_lock:
        _policy_payload_cache[key] = (_policy_path_mtime_ns(path), data)
    return data


def _write_cached_policy_payload(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    with _policy_cache_lock:
        _policy_payload_cache[_policy_cache_key(path)] = (_policy_path_mtime_ns(path), data)


# ---------------------------------------------------------------------------
# Policy Engine
# ---------------------------------------------------------------------------

class PolicyEngine:
    """Engine for evaluating and executing policies."""

    def __init__(self):
        self._policies: dict[str, Policy] = {}
        self._load_policies()

    def _load_policies(self) -> None:
        """Load policies from disk."""
        if CC_POLICIES.exists():
            try:
                data = _read_cached_policy_payload(CC_POLICIES, "policies")
                for pdata in data.get("policies", []):
                    p = Policy.from_dict(pdata)
                    self._policies[p.id] = p
            except Exception:
                pass

    def _save_policies(self) -> None:
        """Save policies to disk."""
        data = {
            "policies": [p.to_dict() for p in self._policies.values()],
        }
        _write_cached_policy_payload(CC_POLICIES, data)

    def add_policy(self, policy: Policy) -> Policy:
        """Add a policy."""
        self._policies[policy.id] = policy
        self._save_policies()
        return policy

    def get_policy(self, policy_id: str) -> Policy | None:
        """Get a policy by ID."""
        return self._policies.get(policy_id)

    def list_policies(self) -> list[Policy]:
        """List all policies."""
        return sorted(self._policies.values(), key=lambda p: p.priority)

    def list_policies_by_trigger(self, trigger: PolicyTrigger) -> list[Policy]:
        """List policies for a trigger type."""
        return [p for p in self._policies.values() if p.trigger == trigger and p.enabled]

    def remove_policy(self, policy_id: str) -> bool:
        """Remove a policy."""
        if policy_id in self._policies:
            del self._policies[policy_id]
            self._save_policies()
            return True
        return False

    def evaluate_trigger(
        self,
        trigger: PolicyTrigger,
        context: dict[str, Any],
    ) -> list[tuple[Policy, dict[str, Any]]]:
        """Evaluate policies for a trigger and return matching policies with actions."""
        results = []
        for policy in self.list_policies_by_trigger(trigger):
            if self._matches_context(policy, context):
                action_config = dict(policy.action_config)
                action_config.update(context)
                results.append((policy, action_config))
        return results

    def _matches_context(self, policy: Policy, context: dict[str, Any]) -> bool:
        """Check if policy matches the context."""
        # Check agent targets
        if policy.target_agent_ids:
            agent_id = context.get("agent_id", "")
            if agent_id and agent_id not in policy.target_agent_ids:
                return False

        # Check provider targets
        if policy.target_provider_ids:
            provider_id = context.get("provider_id", "")
            if provider_id and provider_id not in policy.target_provider_ids:
                return False

        # Check subscription targets
        if policy.target_subscription_ids:
            subscription_id = context.get("subscription_id", "")
            if subscription_id and subscription_id not in policy.target_subscription_ids:
                return False

        return True


# ---------------------------------------------------------------------------
# Audit Logger
# ---------------------------------------------------------------------------

class AuditLogger:
    """Logger for audit events."""

    MAX_EVENTS = 1000

    def __init__(self):
        self._events: list[AuditEvent] = []
        self._load_events()

    def _load_events(self) -> None:
        """Load events from disk."""
        if CC_AUDIT.exists():
            try:
                data = _read_cached_policy_payload(CC_AUDIT, "events")
                self._events = [
                    AuditEvent.from_dict(e)
                    for e in data.get("events", [])
                ]
            except Exception:
                self._events = []

    def _save_events(self) -> None:
        """Save events to disk."""
        # Keep only recent events
        events_to_save = self._events[-self.MAX_EVENTS:]
        data = {
            "events": [e.to_dict() for e in events_to_save],
        }
        _write_cached_policy_payload(CC_AUDIT, data)

    def log_event(self, event: AuditEvent) -> None:
        """Log an event."""
        self._events.append(event)
        if len(self._events) > self.MAX_EVENTS:
            self._events = self._events[-self.MAX_EVENTS:]
        self._save_events()

    def log(
        self,
        event_type: EventType,
        entity_type: str,
        entity_id: str,
        entity_name: str = "",
        old_state: str = "",
        new_state: str = "",
        changes: dict[str, Any] | None = None,
        message: str = "",
        details: dict[str, Any] | None = None,
        severity: EventSeverity = EventSeverity.INFO,
        source: str = "",
    ) -> AuditEvent:
        """Convenience method to create and log an event."""
        import uuid
        event = AuditEvent(
            id=str(uuid.uuid4()),
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            entity_name=entity_name,
            old_state=old_state,
            new_state=new_state,
            changes=changes or {},
            message=message,
            details=details or {},
            severity=severity,
            source=source,
        )
        self.log_event(event)
        return event

    def list_events(
        self,
        event_type: EventType | None = None,
        entity_id: str | None = None,
        limit: int = 100,
    ) -> list[AuditEvent]:
        """List events with optional filtering."""
        events = self._events

        if event_type:
            events = [e for e in events if e.event_type == event_type]

        if entity_id:
            events = [e for e in events if e.entity_id == entity_id]

        return events[-limit:]


# Default policies
DEFAULT_POLICIES: list[Policy] = [
    Policy(
        id="quota_warning_default",
        name="Quota Warning - Notify",
        description="Notify when quota falls below 20%",
        trigger=PolicyTrigger.QUOTA_WARNING,
        trigger_config={"threshold": 0.2},
        action=PolicyAction.NOTIFY,
        action_config={"message": "Quota is running low"},
        rule_type=PolicyRuleType.SOFT,
    ),
    Policy(
        id="quota_critical_default",
        name="Quota Critical - Pause Agent",
        description="Pause agent when quota is exhausted",
        trigger=PolicyTrigger.QUOTA_CRITICAL,
        trigger_config={},
        action=PolicyAction.PAUSE_AGENT,
        action_config={},
        rule_type=PolicyRuleType.HARD,
    ),
    Policy(
        id="fallback_on_error_default",
        name="Fallback on Agent Error",
        description="Activate fallback when agent encounters error",
        trigger=PolicyTrigger.AGENT_ERROR,
        trigger_config={"max_retries": 2},
        action=PolicyAction.ACTIVATE_FALLBACK,
        action_config={},
        rule_type=PolicyRuleType.SOFT,
    ),
    Policy(
        id="rate_limit_fallback",
        name="Rate-Limit Fallback",
        description="Activate fallback when provider is rate-limited",
        trigger=PolicyTrigger.RATE_LIMIT,
        trigger_config={},
        action=PolicyAction.ACTIVATE_FALLBACK,
        action_config={"reason": "rate_limit"},
        rule_type=PolicyRuleType.HARD,
    ),
    Policy(
        id="auth_failure_disable",
        name="Auth Failure - Disable Agent",
        description="Disable agent when authentication fails repeatedly",
        trigger=PolicyTrigger.AUTH_FAILURE,
        trigger_config={"max_failures": 3},
        action=PolicyAction.DISABLE_AGENT,
        action_config={"reason": "auth_failure"},
        rule_type=PolicyRuleType.HARD,
    ),
    Policy(
        id="schedule_reset_advisory",
        name="Scheduled Reset Advisory",
        description="Advisory notification before scheduled quota reset (soft reminder)",
        trigger=PolicyTrigger.SCHEDULE,
        trigger_config={"minutes_before_reset": 30},
        action=PolicyAction.NOTIFY,
        action_config={"message": "Quota reset in less than 30 minutes – consider pausing new jobs"},
        rule_type=PolicyRuleType.ADVISORY,
    ),
    Policy(
        id="error_count_switch_provider",
        name="High Error Count - Switch Provider",
        description="Switch provider when error rate exceeds threshold",
        trigger=PolicyTrigger.AGENT_ERROR,
        trigger_config={"max_errors": 5, "window_minutes": 10},
        action=PolicyAction.SWITCH_PROVIDER,
        action_config={"reason": "high_error_count"},
        rule_type=PolicyRuleType.SOFT,
    ),
]


def get_default_policies() -> list[Policy]:
    """Get default policies."""
    return DEFAULT_POLICIES.copy()
