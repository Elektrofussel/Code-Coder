"""Tests for AI Control Center 2.0 components."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch


class TestCredentialStore(unittest.TestCase):
    """Tests for credential store."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.secrets_file = Path(self.tmpdir) / "secrets.json"
        # Patch the SECRETS_FILE path
        import coder.control_center.credentials as creds_mod
        self._orig_path = creds_mod.SECRETS_FILE
        creds_mod.SECRETS_FILE = self.secrets_file
        # Reset global singleton
        import coder.control_center.credentials as m
        m._credential_store = None

    def tearDown(self):
        import coder.control_center.credentials as creds_mod
        creds_mod.SECRETS_FILE = self._orig_path
        import coder.control_center.credentials as m
        m._credential_store = None

    def test_create_and_get_secret(self):
        from coder.control_center.credentials import CredentialStore, CredentialType, CredentialStatus
        store = CredentialStore()
        cred = store.create_secret("test-key", "sk-abc123", subscription_id="sub1")
        self.assertEqual(cred.secret_value, "sk-abc123")
        self.assertEqual(cred.status, CredentialStatus.UNTESTED)
        fetched = store.get_secret(cred.id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.secret_value, "sk-abc123")

    def test_masked_value(self):
        from coder.control_center.credentials import Credential
        c = Credential(secret_value="sk-abcdefgh1234")
        masked = c.masked_value()
        self.assertNotIn("abcdefgh", masked)
        self.assertIn("***", masked)

    def test_validate_secret_valid(self):
        from coder.control_center.credentials import CredentialStore, CredentialStatus
        store = CredentialStore()
        cred = store.create_secret("k", "some-value")
        status = store.validate_secret(cred.id)
        self.assertEqual(status, CredentialStatus.VALID)

    def test_validate_secret_empty(self):
        from coder.control_center.credentials import CredentialStore, CredentialStatus
        store = CredentialStore()
        cred = store.create_secret("k", "")
        status = store.validate_secret(cred.id)
        self.assertEqual(status, CredentialStatus.INVALID)

    def test_delete_secret(self):
        from coder.control_center.credentials import CredentialStore
        store = CredentialStore()
        cred = store.create_secret("k", "v")
        self.assertTrue(store.delete_secret(cred.id))
        self.assertIsNone(store.get_secret(cred.id))

    def test_file_permissions(self):
        from coder.control_center.credentials import CredentialStore
        store = CredentialStore()
        store.create_secret("k", "v")
        file_mode = oct(os.stat(self.secrets_file).st_mode)[-3:]
        self.assertEqual(file_mode, "600")

    def test_persist_and_reload(self):
        from coder.control_center.credentials import CredentialStore
        store = CredentialStore()
        cred = store.create_secret("persist-test", "myvalue")
        store2 = CredentialStore()
        fetched = store2.get_secret(cred.id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.secret_value, "myvalue")


class TestTrustLevel(unittest.TestCase):
    def test_trust_level_enum(self):
        from coder.control_center.quota import TrustLevel
        self.assertEqual(TrustLevel.OFFICIAL.value, "official")
        self.assertEqual(TrustLevel.UNKNOWN.value, "unknown")

    def test_quota_info_has_trust_level(self):
        from coder.control_center.quota import QuotaInfo, TrustLevel
        q = QuotaInfo(subscription_id="s1", trust_level=TrustLevel.API)
        self.assertEqual(q.trust_level, TrustLevel.API)
        d = q.to_dict()
        self.assertEqual(d["trust_level"], "api")

    def test_quota_info_from_dict_trust_level(self):
        from coder.control_center.quota import QuotaInfo, TrustLevel
        d = {"subscription_id": "s1", "trust_level": "official"}
        q = QuotaInfo.from_dict(d)
        self.assertEqual(q.trust_level, TrustLevel.OFFICIAL)


class TestBerlinTimezone(unittest.TestCase):
    def test_format_reset_time_berlin_dst(self):
        """Should show CEST (UTC+2) in summer, CET (UTC+1) in winter."""
        from coder.control_center.quota import format_reset_time_berlin
        from datetime import timezone, timedelta
        # Summer time: 2024-07-15 12:00 UTC -> 14:00 in Berlin (CEST)
        summer_utc = datetime(2024, 7, 15, 12, 0, 0, tzinfo=timezone.utc)
        result = format_reset_time_berlin(summer_utc)
        self.assertIn("14:00:00", result)

    def test_format_reset_time_berlin_winter(self):
        """CET = UTC+1 in winter."""
        from coder.control_center.quota import format_reset_time_berlin
        from datetime import timezone
        # Winter: 2024-01-15 12:00 UTC -> 13:00 Berlin
        winter_utc = datetime(2024, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        result = format_reset_time_berlin(winter_utc)
        self.assertIn("13:00:00", result)

    def test_format_reset_time_none(self):
        from coder.control_center.quota import format_reset_time_berlin
        self.assertEqual(format_reset_time_berlin(None), "N/A")


class TestHealthStatus(unittest.TestCase):
    def test_health_status_enum(self):
        from coder.control_center.models import HealthStatus
        self.assertEqual(HealthStatus.HEALTHY.value, "healthy")
        self.assertEqual(HealthStatus.FAILED.value, "failed")

    def test_agent_has_health_status(self):
        from coder.control_center.models import Agent, HealthStatus
        a = Agent(name="test")
        self.assertEqual(a.health_status, HealthStatus.UNKNOWN)

    def test_subscription_has_health_status(self):
        from coder.control_center.models import Subscription, HealthStatus
        s = Subscription(name="test")
        self.assertEqual(s.health_status, HealthStatus.UNKNOWN)


class TestFallbackPriority(unittest.TestCase):
    def test_fallback_priority_enum(self):
        from coder.control_center.models import FallbackPriority
        self.assertEqual(FallbackPriority.PRIMARY.value, "primary")
        self.assertEqual(FallbackPriority.EMERGENCY.value, "emergency")

    def test_agent_has_fallback_priority(self):
        from coder.control_center.models import Agent, FallbackPriority
        a = Agent(name="test")
        self.assertEqual(a.fallback_priority, FallbackPriority.PRIMARY)

    def test_agent_serialization(self):
        from coder.control_center.models import Agent, FallbackPriority, HealthStatus
        a = Agent(name="test", fallback_priority=FallbackPriority.SECONDARY)
        d = a.to_dict()
        self.assertEqual(d["fallback_priority"], "secondary")
        a2 = Agent.from_dict(d)
        self.assertEqual(a2.fallback_priority, FallbackPriority.SECONDARY)


class TestPolicyRuleType(unittest.TestCase):
    def test_rule_type_enum(self):
        from coder.control_center.policy import PolicyRuleType
        self.assertEqual(PolicyRuleType.HARD.value, "hard")
        self.assertEqual(PolicyRuleType.ADVISORY.value, "advisory")

    def test_policy_has_rule_type(self):
        from coder.control_center.policy import Policy, PolicyRuleType, PolicyTrigger, PolicyAction
        p = Policy(id="test", name="test", rule_type=PolicyRuleType.HARD)
        d = p.to_dict()
        self.assertEqual(d["rule_type"], "hard")
        p2 = Policy.from_dict(d)
        self.assertEqual(p2.rule_type, PolicyRuleType.HARD)


class TestAuditSeverity(unittest.TestCase):
    def test_event_severity_enum(self):
        from coder.control_center.policy import EventSeverity
        self.assertEqual(EventSeverity.INFO.value, "info")
        self.assertEqual(EventSeverity.CRITICAL.value, "critical")

    def test_audit_event_has_severity(self):
        from coder.control_center.policy import AuditEvent, EventType, EventSeverity
        e = AuditEvent(id="1", event_type=EventType.PROVIDER_ADDED, severity=EventSeverity.WARNING)
        d = e.to_dict()
        self.assertEqual(d["severity"], "warning")
        e2 = AuditEvent.from_dict(d)
        self.assertEqual(e2.severity, EventSeverity.WARNING)


class TestMinimumEntities(unittest.TestCase):
    """Test that check_has_minimum_entities works correctly."""

    def test_function_exists(self):
        from coder.control_center.registry import check_has_minimum_entities
        result = check_has_minimum_entities()
        self.assertIsInstance(result, bool)


# ---------------------------------------------------------------------------
# Provider Adapters
# ---------------------------------------------------------------------------

class TestTimezoneHelpers(unittest.TestCase):
    """Tests for convert_to_local_time and convert_to_utc."""

    def test_convert_to_local_time_summer(self):
        from coder.control_center.quota import convert_to_local_time
        utc = datetime(2026, 7, 15, 12, 0, 0, tzinfo=timezone.utc)
        local = convert_to_local_time(utc)
        self.assertEqual(local.hour, 14)  # CEST = UTC+2

    def test_convert_to_local_time_winter(self):
        from coder.control_center.quota import convert_to_local_time
        utc = datetime(2026, 1, 15, 12, 0, 0, tzinfo=timezone.utc)
        local = convert_to_local_time(utc)
        self.assertEqual(local.hour, 13)  # CET = UTC+1

    def test_convert_to_utc_naive(self):
        from coder.control_center.quota import convert_to_utc
        naive = datetime(2026, 6, 1, 10, 0, 0)
        utc = convert_to_utc(naive)
        self.assertEqual(utc.tzinfo, timezone.utc)

    def test_convert_to_utc_aware(self):
        from coder.control_center.quota import convert_to_utc
        from datetime import timedelta
        tz_plus2 = timezone(timedelta(hours=2))
        aware = datetime(2026, 6, 1, 14, 0, 0, tzinfo=tz_plus2)
        utc = convert_to_utc(aware)
        self.assertEqual(utc.hour, 12)

    def test_convert_none_returns_none(self):
        from coder.control_center.quota import convert_to_local_time, convert_to_utc
        self.assertIsNone(convert_to_local_time(None))
        self.assertIsNone(convert_to_utc(None))


class TestQuotaMonitorSync(unittest.TestCase):
    """Tests for QuotaMonitor.sync_subscription and sync_all."""

    def test_sync_subscription_returns_quota_or_none(self):
        from coder.control_center.quota import QuotaMonitor
        monitor = QuotaMonitor()
        # No credential set → adapter returns error → sync returns None or QuotaInfo
        result = monitor.sync_subscription("nonexistent-sub", "anthropic")
        # Should not raise; returns None or QuotaInfo
        self.assertTrue(result is None or hasattr(result, 'subscription_id'))

    def test_sync_all_returns_list(self):
        from coder.control_center.quota import QuotaMonitor
        monitor = QuotaMonitor()
        results = monitor.sync_all(subscriptions=[])
        self.assertIsInstance(results, list)


class TestNewAuditEventTypes(unittest.TestCase):
    """Tests for new EventType values."""

    def test_quota_synced_event_type(self):
        from coder.control_center.policy import EventType
        self.assertEqual(EventType.QUOTA_SYNCED.value, "quota_synced")

    def test_fallback_triggered_event_type(self):
        from coder.control_center.policy import EventType
        self.assertEqual(EventType.FALLBACK_TRIGGERED.value, "fallback_triggered")

    def test_credential_failed_event_type(self):
        from coder.control_center.policy import EventType
        self.assertEqual(EventType.CREDENTIAL_FAILED.value, "credential_failed")

    def test_provider_disabled_event_type(self):
        from coder.control_center.policy import EventType
        self.assertEqual(EventType.PROVIDER_DISABLED.value, "provider_disabled")

    def test_health_changed_event_type(self):
        from coder.control_center.policy import EventType
        self.assertEqual(EventType.HEALTH_CHANGED.value, "health_changed")


class TestDefaultPolicies(unittest.TestCase):
    """Tests for default policy set."""

    def test_default_policies_count(self):
        from coder.control_center.policy import get_default_policies
        policies = get_default_policies()
        self.assertGreaterEqual(len(policies), 7)

    def test_rate_limit_policy_exists(self):
        from coder.control_center.policy import get_default_policies, PolicyTrigger
        policies = get_default_policies()
        triggers = [p.trigger for p in policies]
        self.assertIn(PolicyTrigger.RATE_LIMIT, triggers)

    def test_auth_failure_policy_is_hard(self):
        from coder.control_center.policy import get_default_policies, PolicyTrigger, PolicyRuleType
        policies = get_default_policies()
        auth_policies = [p for p in policies if p.trigger == PolicyTrigger.AUTH_FAILURE]
        self.assertTrue(any(p.rule_type == PolicyRuleType.HARD for p in auth_policies))

    def test_schedule_advisory_policy_exists(self):
        from coder.control_center.policy import get_default_policies, PolicyTrigger, PolicyRuleType
        policies = get_default_policies()
        sched = [p for p in policies if p.trigger == PolicyTrigger.SCHEDULE]
        self.assertTrue(len(sched) > 0)
        self.assertEqual(sched[0].rule_type, PolicyRuleType.ADVISORY)

    def test_error_count_switch_policy_exists(self):
        from coder.control_center.policy import get_default_policies, PolicyAction
        policies = get_default_policies()
        switch_policies = [p for p in policies if p.action == PolicyAction.SWITCH_PROVIDER]
        self.assertTrue(len(switch_policies) > 0)


class TestQuotaTrend(unittest.TestCase):
    """Tests for quota trend tracking."""

    def test_trend_unknown_with_no_history(self):
        from coder.control_center.quota import QuotaMonitor
        m = QuotaMonitor()
        self.assertEqual(m.get_trend("no-such-sub"), "")

    def test_trend_decreasing(self):
        from coder.control_center.quota import QuotaMonitor
        m = QuotaMonitor()
        m.update_quota("sub1", current_usage=10, max_quota=100, remaining=90)
        m.update_quota("sub1", current_usage=20, max_quota=100, remaining=80)
        self.assertEqual(m.get_trend("sub1"), "↓")

    def test_trend_increasing(self):
        from coder.control_center.quota import QuotaMonitor
        m = QuotaMonitor()
        m.update_quota("sub1", current_usage=20, max_quota=100, remaining=80)
        m.update_quota("sub1", current_usage=10, max_quota=100, remaining=90)
        self.assertEqual(m.get_trend("sub1"), "↑")

    def test_trend_stable(self):
        from coder.control_center.quota import QuotaMonitor
        m = QuotaMonitor()
        m.update_quota("sub1", current_usage=10, max_quota=100, remaining=90)
        m.update_quota("sub1", current_usage=10, max_quota=100, remaining=90)
        self.assertEqual(m.get_trend("sub1"), "→")


class TestPollingInterval(unittest.TestCase):
    """Tests for per-provider polling interval."""

    def test_provider_has_polling_interval_field(self):
        from coder.control_center.models import Provider
        p = Provider(id="test", name="test", display_name="Test")
        self.assertEqual(p.polling_interval_seconds, 0)

    def test_provider_polling_serialization(self):
        from coder.control_center.models import Provider
        p = Provider(id="t", name="t", display_name="T", polling_interval_seconds=120)
        d = p.to_dict()
        self.assertEqual(d["polling_interval_seconds"], 120)
        p2 = Provider.from_dict(d)
        self.assertEqual(p2.polling_interval_seconds, 120)

    def test_quota_monitor_default_interval(self):
        from coder.control_center.quota import QuotaMonitor, POLL_INTERVALS, PollingMode
        m = QuotaMonitor()
        interval = m.get_polling_interval("unknown-sub")
        self.assertEqual(interval, POLL_INTERVALS[PollingMode.PASSIVE])


class TestProviderAdapters(unittest.TestCase):
    """Tests for provider adapter framework."""

    def test_get_adapter_known(self):
        from coder.control_center.providers import get_adapter
        adapter = get_adapter("anthropic")
        self.assertIsNotNone(adapter)
        self.assertEqual(adapter.provider_id, "anthropic")

    def test_get_adapter_unknown(self):
        from coder.control_center.providers import get_adapter
        self.assertIsNone(get_adapter("nonexistent_provider"))

    def test_adapter_registry_contains_all_providers(self):
        from coder.control_center.providers import ADAPTER_REGISTRY
        for pid in ("anthropic", "minimax", "zai", "kimi", "openai", "gemini", "grok"):
            self.assertIn(pid, ADAPTER_REGISTRY)

    def test_claude_adapter_no_key(self):
        from coder.control_center.providers import ClaudeAdapter
        from coder.control_center.quota import TrustLevel
        adapter = ClaudeAdapter(api_key="")
        data = adapter.get_quota()
        self.assertEqual(data.error, "no_api_key")
        self.assertEqual(data.trust_level, TrustLevel.UNKNOWN)

    def test_claude_adapter_with_key_returns_derived(self):
        from coder.control_center.providers import ClaudeAdapter
        from coder.control_center.quota import TrustLevel
        adapter = ClaudeAdapter(api_key="sk-ant-test")
        data = adapter.get_quota()
        self.assertEqual(data.quota_type, "5h")
        self.assertEqual(data.trust_level, TrustLevel.DERIVED)

    def test_provider_quota_data_defaults(self):
        from coder.control_center.providers import ProviderQuotaData
        from coder.control_center.quota import TrustLevel
        d = ProviderQuotaData()
        self.assertEqual(d.used, 0.0)
        self.assertEqual(d.trust_level, TrustLevel.UNKNOWN)
        self.assertEqual(d.error, "")

    def test_minimax_adapter_no_key(self):
        from coder.control_center.providers import MiniMaxAdapter
        adapter = MiniMaxAdapter(api_key="")
        data = adapter.get_quota()
        self.assertEqual(data.error, "no_api_key")

    def test_zai_adapter_no_key(self):
        from coder.control_center.providers import ZAIAdapter
        adapter = ZAIAdapter(api_key="")
        data = adapter.get_quota()
        self.assertEqual(data.error, "no_api_key")

    def test_kimi_adapter_no_key(self):
        from coder.control_center.providers import KimiAdapter
        adapter = KimiAdapter(api_key="")
        data = adapter.get_quota()
        self.assertEqual(data.error, "no_api_key")

    def test_grok_adapter_always_estimated(self):
        from coder.control_center.providers import GrokAdapter
        from coder.control_center.quota import TrustLevel
        adapter = GrokAdapter()
        data = adapter.get_quota()
        self.assertEqual(data.trust_level, TrustLevel.UNKNOWN)

    def test_claude_rate_limits(self):
        from coder.control_center.providers import ClaudeAdapter
        adapter = ClaudeAdapter()
        limits = adapter.get_rate_limits()
        self.assertIn("requests_per_minute", limits)

    def test_claude_reset_times_empty(self):
        from coder.control_center.providers import ClaudeAdapter
        adapter = ClaudeAdapter()
        self.assertEqual(adapter.get_reset_times(), {})


# ---------------------------------------------------------------------------
# Routing Engine
# ---------------------------------------------------------------------------

class TestRoutingEngine(unittest.TestCase):
    """Tests for the routing engine."""

    def setUp(self):
        """Patch registries and policy store to use isolated temp dirs."""
        import tempfile
        self.tmpdir = tempfile.mkdtemp()
        import coder.control_center.registry as reg_mod
        import coder.control_center.policy as pol_mod
        import coder.control_center.routing as routing_mod

        self._orig_providers = reg_mod.CC_PROVIDERS
        self._orig_subscriptions = reg_mod.CC_SUBSCRIPTIONS
        self._orig_agents = reg_mod.CC_AGENTS
        self._orig_config = reg_mod.CC_CONFIG
        self._orig_policies = pol_mod.CC_POLICIES
        self._orig_audit = pol_mod.CC_AUDIT

        from pathlib import Path
        base = Path(self.tmpdir)
        reg_mod.CC_PROVIDERS = base / "providers.json"
        reg_mod.CC_SUBSCRIPTIONS = base / "subscriptions.json"
        reg_mod.CC_AGENTS = base / "agents.json"
        reg_mod.CC_CONFIG = base / "config.json"
        pol_mod.CC_POLICIES = base / "policies.json"
        pol_mod.CC_AUDIT = base / "audit.json"

        routing_mod._routing_engine = None

    def tearDown(self):
        import coder.control_center.registry as reg_mod
        import coder.control_center.policy as pol_mod
        import coder.control_center.routing as routing_mod
        reg_mod.CC_PROVIDERS = self._orig_providers
        reg_mod.CC_SUBSCRIPTIONS = self._orig_subscriptions
        reg_mod.CC_AGENTS = self._orig_agents
        reg_mod.CC_CONFIG = self._orig_config
        pol_mod.CC_POLICIES = self._orig_policies
        pol_mod.CC_AUDIT = self._orig_audit
        routing_mod._routing_engine = None

    def _make_engine_with_agent(self, integration_class="fully_integrated",
                                 health="unknown", state="ready",
                                 fallback_priority="primary"):
        """Build a RoutingEngine with one provider and one coder agent."""
        from coder.control_center.models import (
            Agent, AgentRole, AgentState, FallbackPriority, HealthStatus,
            IntegrationClass, Provider,
        )
        from coder.control_center.registry import AgentRegistry, ProviderRegistry
        from coder.control_center.routing import RoutingEngine

        pr = ProviderRegistry()
        provider = Provider(
            id="test-provider",
            name="test",
            display_name="Test Provider",
            integration_class=IntegrationClass(integration_class),
        )
        pr.add(provider)

        ar = AgentRegistry()
        agent = Agent(
            name="test-agent",
            role=AgentRole.CODER,
            state=AgentState(state),
            health_status=HealthStatus(health),
            fallback_priority=FallbackPriority(fallback_priority),
            preferred_provider_id="test-provider",
            enabled=True,
        )
        ar.add(agent)

        return RoutingEngine(), agent

    def test_select_agent_fully_integrated(self):
        engine, agent = self._make_engine_with_agent("fully_integrated")
        decision = engine.select_agent("coder")
        self.assertIsNotNone(decision)
        self.assertEqual(decision.agent.name, "test-agent")
        self.assertFalse(decision.fallback_used)

    def test_managed_only_excluded_from_auto_routing(self):
        engine, _ = self._make_engine_with_agent("managed_only")
        decision = engine.select_agent("coder")
        self.assertIsNone(decision)

    def test_partially_integrated_allowed_with_warning(self):
        engine, _ = self._make_engine_with_agent("partially_integrated")
        decision = engine.select_agent("coder")
        self.assertIsNotNone(decision)
        self.assertTrue(any("PARTIALLY_INTEGRATED" in w for w in decision.warnings))

    def test_failed_health_excluded(self):
        engine, _ = self._make_engine_with_agent(health="failed")
        decision = engine.select_agent("coder")
        self.assertIsNone(decision)

    def test_no_agents_returns_none(self):
        from coder.control_center.routing import RoutingEngine
        engine = RoutingEngine()
        self.assertIsNone(engine.select_agent("coder"))

    def test_routing_decision_has_provider(self):
        engine, _ = self._make_engine_with_agent()
        decision = engine.select_agent("coder")
        self.assertIsNotNone(decision)
        self.assertIsNotNone(decision.provider)
        self.assertEqual(decision.provider.id, "test-provider")

    def test_sort_primary_before_secondary(self):
        from coder.control_center.models import (
            Agent, AgentRole, AgentState, FallbackPriority, HealthStatus,
            IntegrationClass, Provider,
        )
        from coder.control_center.registry import AgentRegistry, ProviderRegistry
        from coder.control_center.routing import RoutingEngine

        pr = ProviderRegistry()
        provider = Provider(
            id="tp", name="tp", display_name="TP",
            integration_class=IntegrationClass.FULLY_INTEGRATED,
        )
        pr.add(provider)

        ar = AgentRegistry()
        secondary = Agent(
            name="secondary-agent", role=AgentRole.CODER,
            state=AgentState.READY, health_status=HealthStatus.UNKNOWN,
            fallback_priority=FallbackPriority.SECONDARY,
            preferred_provider_id="tp", enabled=True, priority=10,
        )
        primary = Agent(
            name="primary-agent", role=AgentRole.CODER,
            state=AgentState.READY, health_status=HealthStatus.UNKNOWN,
            fallback_priority=FallbackPriority.PRIMARY,
            preferred_provider_id="tp", enabled=True, priority=100,
        )
        ar.add(secondary)
        ar.add(primary)

        engine = RoutingEngine()
        decision = engine.select_agent("coder")
        self.assertIsNotNone(decision)
        self.assertEqual(decision.agent.name, "primary-agent")


if __name__ == "__main__":
    unittest.main()
