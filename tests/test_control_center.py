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
        # Just verify it's callable and returns bool
        result = check_has_minimum_entities()
        self.assertIsInstance(result, bool)


if __name__ == "__main__":
    unittest.main()
