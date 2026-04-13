"""Tests for AI Control Center 2.0 components."""
import io
import json
import os
import subprocess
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
        m._credential_payload_cache.clear()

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


class TestSecretEncryption(unittest.TestCase):
    """Tests for Fernet encryption of secrets."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.secrets_file = Path(self.tmpdir) / "secrets.json"
        self.master_key_file = Path(self.tmpdir) / "master.key"
        import coder.control_center.credentials as creds_mod
        self._orig_secrets = creds_mod.SECRETS_FILE
        self._orig_master = creds_mod.MASTER_KEY_FILE
        creds_mod.SECRETS_FILE = self.secrets_file
        creds_mod.MASTER_KEY_FILE = self.master_key_file
        creds_mod._credential_store = None

    def tearDown(self):
        import coder.control_center.credentials as creds_mod
        creds_mod.SECRETS_FILE = self._orig_secrets
        creds_mod.MASTER_KEY_FILE = self._orig_master
        creds_mod._credential_store = None

    def test_encrypt_decrypt_roundtrip(self):
        from coder.control_center.credentials import encrypt_secret, decrypt_secret
        original = "sk-test-key-12345"
        encrypted = encrypt_secret(original)
        self.assertTrue(encrypted.startswith("enc:v1:"))
        self.assertNotIn(original, encrypted)
        decrypted = decrypt_secret(encrypted)
        self.assertEqual(decrypted, original)

    def test_empty_string_no_encryption(self):
        from coder.control_center.credentials import encrypt_secret, decrypt_secret
        self.assertEqual(encrypt_secret(""), "")
        self.assertEqual(decrypt_secret(""), "")

    def test_legacy_plaintext_decryption(self):
        from coder.control_center.credentials import decrypt_secret
        legacy = "sk-old-plaintext-key"
        self.assertEqual(decrypt_secret(legacy), legacy)

    def test_encrypted_on_disk(self):
        from coder.control_center.credentials import CredentialStore
        store = CredentialStore()
        store.create_secret("enc-test", "my-secret-api-key", provider_id="openai")
        raw = json.loads(self.secrets_file.read_text(encoding="utf-8"))
        stored_value = raw["credentials"][0]["secret_value"]
        self.assertTrue(stored_value.startswith("enc:v1:"))
        self.assertNotIn("my-secret-api-key", stored_value)

    def test_migration_plaintext_to_encrypted(self):
        """Legacy plaintext secrets are migrated to encrypted on load."""
        # Write a legacy plaintext secrets file
        legacy_data = {"credentials": [{
            "id": "test-id", "name": "legacy", "credential_type": "api_key",
            "secret_value": "sk-plaintext-legacy", "subscription_id": "",
            "provider_id": "openai", "status": "untested",
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
        }]}
        self.secrets_file.write_text(json.dumps(legacy_data), encoding="utf-8")
        from coder.control_center.credentials import CredentialStore
        store = CredentialStore()
        cred = store.get_secret("test-id")
        self.assertEqual(cred.secret_value, "sk-plaintext-legacy")
        # After load, file should be migrated
        raw = json.loads(self.secrets_file.read_text(encoding="utf-8"))
        self.assertTrue(raw["credentials"][0]["secret_value"].startswith("enc:v1:"))

    def test_master_key_auto_generated(self):
        from coder.control_center.credentials import _get_or_create_master_key
        self.assertFalse(self.master_key_file.exists())
        key = _get_or_create_master_key()
        self.assertTrue(self.master_key_file.exists())
        self.assertGreater(len(key), 0)
        file_mode = oct(os.stat(self.master_key_file).st_mode)[-3:]
        self.assertEqual(file_mode, "600")

    def test_master_key_from_env(self):
        from cryptography.fernet import Fernet
        from coder.control_center.credentials import _get_or_create_master_key
        test_key = Fernet.generate_key().decode()
        with patch.dict(os.environ, {"CODE_CODER_SECRET_KEY": test_key}):
            key = _get_or_create_master_key()
            self.assertEqual(key.decode(), test_key)

    def test_decrypt_secret_raises_when_master_key_changes(self):
        from cryptography.fernet import Fernet
        from coder.control_center.credentials import (
            CredentialDecryptionError,
            decrypt_secret,
            encrypt_secret,
        )

        first_key = Fernet.generate_key().decode()
        second_key = Fernet.generate_key().decode()
        with patch.dict(os.environ, {"CODE_CODER_SECRET_KEY": first_key}, clear=False):
            encrypted = encrypt_secret("sk-secret")

        with patch.dict(os.environ, {"CODE_CODER_SECRET_KEY": second_key}, clear=False):
            with self.assertRaises(CredentialDecryptionError):
                decrypt_secret(encrypted)

    def test_from_dict_marks_secret_invalid_when_decryption_fails(self):
        from cryptography.fernet import Fernet
        from coder.control_center.credentials import Credential, CredentialStatus, encrypt_secret

        first_key = Fernet.generate_key().decode()
        second_key = Fernet.generate_key().decode()
        with patch.dict(os.environ, {"CODE_CODER_SECRET_KEY": first_key}, clear=False):
            encrypted = encrypt_secret("sk-secret")

        with patch.dict(os.environ, {"CODE_CODER_SECRET_KEY": second_key}, clear=False):
            credential = Credential.from_dict(
                {
                    "id": "cred-1",
                    "name": "broken",
                    "credential_type": "api_key",
                    "secret_value": encrypted,
                    "provider_id": "openai",
                    "status": "valid",
                }
            )

        self.assertEqual(credential.secret_value, "")
        self.assertEqual(credential.status, CredentialStatus.INVALID)
        self.assertIn("master key", credential.validation_error.lower())


class TestRotateSecret(unittest.TestCase):
    """Tests for credential rotation."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        import coder.control_center.credentials as creds_mod
        self._orig_path = creds_mod.SECRETS_FILE
        creds_mod.SECRETS_FILE = Path(self.tmpdir) / "secrets.json"
        creds_mod._credential_store = None

    def tearDown(self):
        import coder.control_center.credentials as creds_mod
        creds_mod.SECRETS_FILE = self._orig_path
        creds_mod._credential_store = None

    def test_rotate_secret(self):
        from coder.control_center.credentials import CredentialStore, CredentialStatus
        store = CredentialStore()
        cred = store.create_secret("rot-test", "old-key", provider_id="openai")
        store.update_secret(cred.id, status=CredentialStatus.VALID)
        rotated = store.rotate_secret(cred.id, "new-key")
        self.assertEqual(rotated.secret_value, "new-key")
        self.assertEqual(rotated.status, CredentialStatus.UNTESTED)
        self.assertEqual(rotated.validation_error, "")

    def test_rotate_nonexistent(self):
        from coder.control_center.credentials import CredentialStore
        store = CredentialStore()
        self.assertIsNone(store.rotate_secret("nonexistent", "key"))


class TestProviderValidation(unittest.TestCase):
    """Tests for provider-specific credential validation (mocked HTTP)."""

    def test_validate_openai_valid(self):
        from coder.control_center.credentials import _validate_openai, CredentialStatus
        with patch("coder.control_center.credentials._http_request") as mock:
            mock.return_value = (200, {"data": []})
            result = _validate_openai("sk-test")
            self.assertEqual(result["status"], CredentialStatus.VALID)

    def test_validate_openai_invalid(self):
        from coder.control_center.credentials import _validate_openai, CredentialStatus
        with patch("coder.control_center.credentials._http_request") as mock:
            mock.return_value = (401, {"error": {"message": "Bad key"}})
            result = _validate_openai("sk-bad")
            self.assertEqual(result["status"], CredentialStatus.INVALID)
            self.assertIn("Bad key", result["error"])

    def test_validate_anthropic_valid(self):
        from coder.control_center.credentials import _validate_anthropic, CredentialStatus
        with patch("coder.control_center.credentials._http_request") as mock:
            mock.return_value = (200, {"data": []})
            result = _validate_anthropic("sk-ant-test")
            self.assertEqual(result["status"], CredentialStatus.VALID)

    def test_validate_anthropic_unreachable(self):
        from coder.control_center.credentials import _validate_anthropic, CredentialStatus
        with patch("coder.control_center.credentials._http_request") as mock:
            mock.side_effect = ConnectionError("timeout")
            result = _validate_anthropic("sk-ant-test")
            self.assertEqual(result["status"], CredentialStatus.UNKNOWN)
            self.assertIn("timeout", result["error"])

    def test_validate_openrouter_valid(self):
        from coder.control_center.credentials import _validate_openrouter, CredentialStatus
        with patch("coder.control_center.credentials._http_request") as mock:
            mock.return_value = (200, {"data": []})
            result = _validate_openrouter("or-test")
            self.assertEqual(result["status"], CredentialStatus.VALID)

    def test_validate_openrouter_invalid(self):
        from coder.control_center.credentials import _validate_openrouter, CredentialStatus
        with patch("coder.control_center.credentials._http_request") as mock:
            mock.return_value = (401, {"error": {"message": "Invalid bearer"}})
            result = _validate_openrouter("or-bad")
            self.assertEqual(result["status"], CredentialStatus.INVALID)
            self.assertIn("Invalid bearer", result["error"])

    def test_validate_minimax_uses_chat_completions_probe(self):
        from coder.control_center.credentials import _validate_minimax, CredentialStatus
        with patch("coder.control_center.credentials._http_request") as mock:
            mock.return_value = (401, {"error": {"message": "Invalid API key"}})
            result = _validate_minimax("mm-bad")

        self.assertEqual(result["status"], CredentialStatus.INVALID)
        self.assertEqual(result["error"], "Invalid API key")
        args = mock.call_args.args
        kwargs = mock.call_args.kwargs
        self.assertEqual(args[0], "https://api.minimax.io/v1/chat/completions")
        self.assertEqual(kwargs["method"], "POST")
        self.assertIn("Authorization", kwargs["headers"])
        self.assertIn(b"MiniMax-M2.7", kwargs["payload"])

    def test_validate_gemini_invalid(self):
        from coder.control_center.credentials import _validate_gemini, CredentialStatus
        with patch("coder.control_center.credentials._http_request") as mock:
            mock.return_value = (403, {"error": {"message": "Forbidden"}})
            result = _validate_gemini("bad-key")
            self.assertEqual(result["status"], CredentialStatus.INVALID)

    def test_validate_unknown_provider(self):
        from coder.control_center.credentials import validate_credential_for_provider, CredentialStatus
        result = validate_credential_for_provider("unknown_provider", "any-key")
        self.assertEqual(result["status"], CredentialStatus.VALID)

    def test_validate_secret_with_provider_check(self):
        """validate_secret() calls real provider validation when available."""
        from coder.control_center.credentials import CredentialStore, CredentialStatus
        store = CredentialStore()
        cred = store.create_secret("prov-test", "sk-test", provider_id="openai")
        with patch("coder.control_center.credentials.validate_credential_for_provider") as mock:
            mock.return_value = {"status": CredentialStatus.VALID, "error": ""}
            status = store.validate_secret(cred.id, provider_validate=True)
            self.assertEqual(status, CredentialStatus.VALID)
            mock.assert_called_once_with("openai", "sk-test")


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

    def test_grok_adapter_no_key(self):
        from coder.control_center.providers import GrokAdapter
        from coder.control_center.quota import TrustLevel
        adapter = GrokAdapter()
        data = adapter.get_quota()
        self.assertEqual(data.trust_level, TrustLevel.UNKNOWN)
        self.assertEqual(data.source, "error")
        self.assertEqual(data.error, "no_api_key")

    def test_openai_adapter_no_telemetry(self):
        from coder.control_center.providers import OpenAIAdapter
        from coder.control_center.quota import TrustLevel
        adapter = OpenAIAdapter(api_key="sk-test")
        data = adapter.get_quota()
        self.assertEqual(data.trust_level, TrustLevel.UNKNOWN)
        self.assertEqual(data.source, "no_telemetry")
        self.assertEqual(data.error, "no_telemetry")

    def test_gemini_adapter_no_telemetry(self):
        from coder.control_center.providers import GeminiAdapter
        from coder.control_center.quota import TrustLevel
        adapter = GeminiAdapter(api_key="test-key")
        data = adapter.get_quota()
        self.assertEqual(data.trust_level, TrustLevel.UNKNOWN)
        self.assertEqual(data.source, "no_telemetry")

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
        """Patch registries, policy store, and quota cache to use isolated temp dirs."""
        import tempfile
        self.tmpdir = tempfile.mkdtemp()
        import coder.control_center.registry as reg_mod
        import coder.control_center.policy as pol_mod
        import coder.control_center.routing as routing_mod
        import coder.control_center.quota as quota_mod

        self._orig_providers = reg_mod.CC_PROVIDERS
        self._orig_subscriptions = reg_mod.CC_SUBSCRIPTIONS
        self._orig_agents = reg_mod.CC_AGENTS
        self._orig_config = reg_mod.CC_CONFIG
        self._orig_policies = pol_mod.CC_POLICIES
        self._orig_audit = pol_mod.CC_AUDIT
        self._orig_quota_cache = quota_mod.QUOTA_CACHE
        self._orig_quota_monitor = quota_mod._quota_monitor

        from pathlib import Path
        base = Path(self.tmpdir)
        reg_mod.CC_PROVIDERS = base / "providers.json"
        reg_mod.CC_SUBSCRIPTIONS = base / "subscriptions.json"
        reg_mod.CC_AGENTS = base / "agents.json"
        reg_mod.CC_CONFIG = base / "config.json"
        pol_mod.CC_POLICIES = base / "policies.json"
        pol_mod.CC_AUDIT = base / "audit.json"
        quota_mod.QUOTA_CACHE = base / "quota_cache.json"
        quota_mod._quota_monitor = None
        routing_mod._routing_engine = None

        # Patch SystemMode gate so routing tests can run in isolation
        self._mode_patcher = patch("coder.control_center.setup.is_agent_execution_allowed", return_value=True)
        self._mode_patcher.start()

    def tearDown(self):
        import coder.control_center.registry as reg_mod
        import coder.control_center.policy as pol_mod
        import coder.control_center.routing as routing_mod
        import coder.control_center.quota as quota_mod
        self._mode_patcher.stop()
        reg_mod.CC_PROVIDERS = self._orig_providers
        reg_mod.CC_SUBSCRIPTIONS = self._orig_subscriptions
        reg_mod.CC_AGENTS = self._orig_agents
        reg_mod.CC_CONFIG = self._orig_config
        pol_mod.CC_POLICIES = self._orig_policies
        pol_mod.CC_AUDIT = self._orig_audit
        quota_mod.QUOTA_CACHE = self._orig_quota_cache
        quota_mod._quota_monitor = self._orig_quota_monitor
        routing_mod._routing_engine = None

    def _make_engine_with_agent(self, integration_class="fully_integrated",
                                 health="unknown", state="ready",
                                 fallback_priority="primary"):
        """Build a RoutingEngine with one provider, subscription, quota, and coder agent."""
        from coder.control_center.models import (
            Agent, AgentRole, AgentState, FallbackPriority, HealthStatus,
            IntegrationClass, Provider, Subscription, SubscriptionState, AccessType,
        )
        from coder.control_center.registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry
        from coder.control_center.quota import get_quota_monitor, TrustLevel
        from coder.control_center.routing import RoutingEngine

        pr = ProviderRegistry()
        provider = Provider(
            id="test-provider",
            name="test",
            display_name="Test Provider",
            integration_class=IntegrationClass(integration_class),
        )
        pr.add(provider)

        sr = SubscriptionRegistry()
        sub = Subscription(
            id="test-sub",
            name="test-sub",
            provider_id="test-provider",
            access_type=AccessType.API_KEY,
            state=SubscriptionState.ACTIVE,
            enabled=True,
        )
        sr.add(sub)

        ar = AgentRegistry()
        agent = Agent(
            name="test-agent",
            role=AgentRole.CODER,
            state=AgentState(state),
            health_status=HealthStatus(health),
            fallback_priority=FallbackPriority(fallback_priority),
            preferred_provider_id="test-provider",
            subscription_id="test-sub",
            enabled=True,
        )
        ar.add(agent)

        # Set up quota with OFFICIAL trust so trust-level filter passes
        monitor = get_quota_monitor()
        monitor.update_quota(
            subscription_id="test-sub",
            current_usage=10.0,
            max_quota=100.0,
            remaining=90.0,
            trust_level=TrustLevel.OFFICIAL,
        )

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
            IntegrationClass, Provider, Subscription, SubscriptionState, AccessType,
        )
        from coder.control_center.registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry
        from coder.control_center.quota import get_quota_monitor, TrustLevel
        from coder.control_center.routing import RoutingEngine

        pr = ProviderRegistry()
        provider = Provider(
            id="tp", name="tp", display_name="TP",
            integration_class=IntegrationClass.FULLY_INTEGRATED,
        )
        pr.add(provider)

        sr = SubscriptionRegistry()
        sub1 = Subscription(id="sub-sort-1", name="s1", provider_id="tp",
                            access_type=AccessType.API_KEY,
                            state=SubscriptionState.ACTIVE, enabled=True)
        sub2 = Subscription(id="sub-sort-2", name="s2", provider_id="tp",
                            access_type=AccessType.API_KEY,
                            state=SubscriptionState.ACTIVE, enabled=True)
        sr.add(sub1)
        sr.add(sub2)

        monitor = get_quota_monitor()
        for sid in ("sub-sort-1", "sub-sort-2"):
            monitor.update_quota(subscription_id=sid, current_usage=5.0,
                                 max_quota=100.0, remaining=95.0,
                                 trust_level=TrustLevel.OFFICIAL)

        ar = AgentRegistry()
        secondary = Agent(
            name="secondary-agent", role=AgentRole.CODER,
            state=AgentState.READY, health_status=HealthStatus.UNKNOWN,
            fallback_priority=FallbackPriority.SECONDARY,
            preferred_provider_id="tp", subscription_id="sub-sort-1",
            enabled=True, priority=10,
        )
        primary = Agent(
            name="primary-agent", role=AgentRole.CODER,
            state=AgentState.READY, health_status=HealthStatus.UNKNOWN,
            fallback_priority=FallbackPriority.PRIMARY,
            preferred_provider_id="tp", subscription_id="sub-sort-2",
            enabled=True, priority=100,
        )
        ar.add(secondary)
        ar.add(primary)

        engine = RoutingEngine()
        decision = engine.select_agent("coder")
        self.assertIsNotNone(decision)
        self.assertEqual(decision.agent.name, "primary-agent")


# ---------------------------------------------------------------------------
# Tests: OpenAI / Gemini / Grok adapter NO_TELEMETRY
# ---------------------------------------------------------------------------

class TestNoTelemetryAdapters(unittest.TestCase):
    """Tests for adapters that return NO_TELEMETRY source."""

    def test_openai_no_telemetry(self):
        from coder.control_center.providers import OpenAIAdapter
        from coder.control_center.quota import TrustLevel
        adapter = OpenAIAdapter(api_key="sk-fake")
        quota = adapter.get_quota()
        self.assertEqual(quota.source, "no_telemetry")
        self.assertEqual(quota.trust_level, TrustLevel.UNKNOWN)
        self.assertEqual(quota.error, "no_telemetry")
        self.assertIn("note", quota.usage)

    def test_openai_no_key(self):
        from coder.control_center.providers import OpenAIAdapter
        from coder.control_center.quota import TrustLevel
        adapter = OpenAIAdapter(api_key="")
        quota = adapter.get_quota()
        self.assertEqual(quota.source, "error")
        self.assertEqual(quota.error, "no_api_key")

    def test_gemini_no_telemetry(self):
        from coder.control_center.providers import GeminiAdapter
        from coder.control_center.quota import TrustLevel
        adapter = GeminiAdapter(api_key="fake-gemini-key")
        quota = adapter.get_quota()
        self.assertEqual(quota.source, "no_telemetry")
        self.assertEqual(quota.trust_level, TrustLevel.UNKNOWN)
        self.assertEqual(quota.quota_type, "daily")

    def test_grok_no_telemetry(self):
        from coder.control_center.providers import GrokAdapter
        from coder.control_center.quota import TrustLevel
        adapter = GrokAdapter(api_key="fake-grok-key")
        quota = adapter.get_quota()
        self.assertEqual(quota.source, "no_telemetry")
        self.assertEqual(quota.trust_level, TrustLevel.UNKNOWN)

    def test_openai_no_telemetry_reason_documented(self):
        from coder.control_center.providers import OpenAIAdapter
        adapter = OpenAIAdapter(api_key="sk-x")
        quota = adapter.get_quota()
        note = quota.usage.get("note", "")
        self.assertIn("OpenAI", note)

    def test_gemini_no_telemetry_reason_documented(self):
        from coder.control_center.providers import GeminiAdapter
        adapter = GeminiAdapter(api_key="test-key")
        quota = adapter.get_quota()
        note = quota.usage.get("note", "")
        self.assertIn("Gemini", note)

    def test_grok_no_telemetry_reason_documented(self):
        from coder.control_center.providers import GrokAdapter
        adapter = GrokAdapter(api_key="fake-grok-key")
        quota = adapter.get_quota()
        note = quota.usage.get("note", "")
        self.assertIn("Grok", note)


# ---------------------------------------------------------------------------
# Tests: Trust-Level routing enforcement
# ---------------------------------------------------------------------------

class TestRoutingTrustLevelEnforcement(unittest.TestCase):
    """Tests that routing rejects agents with ESTIMATED/UNKNOWN quota trust."""

    def setUp(self):
        import tempfile
        self.tmpdir = tempfile.mkdtemp()
        import coder.control_center.registry as reg_mod
        import coder.control_center.policy as pol_mod
        import coder.control_center.routing as routing_mod
        import coder.control_center.quota as quota_mod

        self._orig_providers = reg_mod.CC_PROVIDERS
        self._orig_subscriptions = reg_mod.CC_SUBSCRIPTIONS
        self._orig_agents = reg_mod.CC_AGENTS
        self._orig_config = reg_mod.CC_CONFIG
        self._orig_policies = pol_mod.CC_POLICIES
        self._orig_audit = pol_mod.CC_AUDIT
        self._orig_quota_cache = quota_mod.QUOTA_CACHE
        self._orig_quota_monitor = quota_mod._quota_monitor

        from pathlib import Path
        base = Path(self.tmpdir)
        reg_mod.CC_PROVIDERS = base / "providers.json"
        reg_mod.CC_SUBSCRIPTIONS = base / "subscriptions.json"
        reg_mod.CC_AGENTS = base / "agents.json"
        reg_mod.CC_CONFIG = base / "config.json"
        pol_mod.CC_POLICIES = base / "policies.json"
        pol_mod.CC_AUDIT = base / "audit.json"
        quota_mod.QUOTA_CACHE = base / "quota_cache.json"
        quota_mod._quota_monitor = None
        routing_mod._routing_engine = None

        # Patch SystemMode gate so routing tests can run in isolation
        self._mode_patcher = patch("coder.control_center.setup.is_agent_execution_allowed", return_value=True)
        self._mode_patcher.start()

    def tearDown(self):
        self._mode_patcher.stop()
        import coder.control_center.registry as reg_mod
        import coder.control_center.policy as pol_mod
        import coder.control_center.routing as routing_mod
        import coder.control_center.quota as quota_mod
        reg_mod.CC_PROVIDERS = self._orig_providers
        reg_mod.CC_SUBSCRIPTIONS = self._orig_subscriptions
        reg_mod.CC_AGENTS = self._orig_agents
        reg_mod.CC_CONFIG = self._orig_config
        pol_mod.CC_POLICIES = self._orig_policies
        pol_mod.CC_AUDIT = self._orig_audit
        quota_mod.QUOTA_CACHE = self._orig_quota_cache
        quota_mod._quota_monitor = self._orig_quota_monitor
        routing_mod._routing_engine = None

    def _setup_agent_with_quota(self, trust_level_val: str):
        """Create provider, agent, and quota with given trust level."""
        from coder.control_center.models import (
            Agent, AgentRole, AgentState, FallbackPriority, HealthStatus,
            IntegrationClass, Provider, Subscription, SubscriptionState, AccessType,
        )
        from coder.control_center.registry import (
            AgentRegistry, ProviderRegistry, SubscriptionRegistry,
        )
        from coder.control_center.quota import get_quota_monitor, TrustLevel

        pr = ProviderRegistry()
        provider = Provider(
            id="test-provider", name="tp", display_name="Test Provider",
            integration_class=IntegrationClass.FULLY_INTEGRATED,
        )
        pr.add(provider)

        sr = SubscriptionRegistry()
        sub = Subscription(
            id="sub-trust-test", name="trust-sub",
            provider_id="test-provider",
            access_type=AccessType.API_KEY,
            state=SubscriptionState.ACTIVE,
            enabled=True,
        )
        sr.add(sub)

        ar = AgentRegistry()
        agent = Agent(
            name="trust-test-agent", role=AgentRole.CODER,
            state=AgentState.READY, health_status=HealthStatus.HEALTHY,
            fallback_priority=FallbackPriority.PRIMARY,
            preferred_provider_id="test-provider",
            subscription_id="sub-trust-test",
            enabled=True, priority=100,
        )
        ar.add(agent)

        monitor = get_quota_monitor()
        monitor.update_quota(
            subscription_id="sub-trust-test",
            current_usage=10.0,
            max_quota=100.0,
            remaining=90.0,
            trust_level=TrustLevel(trust_level_val),
        )
        return agent

    def test_official_trust_routable(self):
        from coder.control_center.routing import RoutingEngine
        self._setup_agent_with_quota("official")
        engine = RoutingEngine()
        decision = engine.select_agent("coder")
        self.assertIsNotNone(decision)

    def test_api_trust_routable(self):
        from coder.control_center.routing import RoutingEngine
        self._setup_agent_with_quota("api")
        engine = RoutingEngine()
        decision = engine.select_agent("coder")
        self.assertIsNotNone(decision)

    def test_derived_trust_routable_with_warning(self):
        from coder.control_center.routing import RoutingEngine
        self._setup_agent_with_quota("derived")
        engine = RoutingEngine()
        decision = engine.select_agent("coder")
        self.assertIsNotNone(decision)
        self.assertTrue(any("DERIVED" in w.upper() or "derived" in w for w in decision.warnings))

    def test_estimated_trust_blocked(self):
        from coder.control_center.routing import RoutingEngine
        self._setup_agent_with_quota("estimated")
        engine = RoutingEngine()
        decision = engine.select_agent("coder")
        self.assertIsNone(decision)

    def test_unknown_trust_blocked(self):
        from coder.control_center.routing import RoutingEngine
        self._setup_agent_with_quota("unknown")
        engine = RoutingEngine()
        decision = engine.select_agent("coder")
        self.assertIsNone(decision)

    def test_no_quota_data_blocked(self):
        """Agent with subscription but no quota data in monitor → UNKNOWN → blocked."""
        from coder.control_center.models import (
            Agent, AgentRole, AgentState, FallbackPriority, HealthStatus,
            IntegrationClass, Provider, Subscription, SubscriptionState, AccessType,
        )
        from coder.control_center.registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry
        from coder.control_center.routing import RoutingEngine

        pr = ProviderRegistry()
        pr.add(Provider(id="tp2", name="tp2", display_name="TP2",
                        integration_class=IntegrationClass.FULLY_INTEGRATED))
        sr = SubscriptionRegistry()
        sr.add(Subscription(id="sub-no-quota", name="nq", provider_id="tp2",
                            access_type=AccessType.API_KEY,
                            state=SubscriptionState.ACTIVE, enabled=True))
        ar = AgentRegistry()
        ar.add(Agent(name="nq-agent", role=AgentRole.CODER, state=AgentState.READY,
                     health_status=HealthStatus.HEALTHY,
                     fallback_priority=FallbackPriority.PRIMARY,
                     preferred_provider_id="tp2", subscription_id="sub-no-quota",
                     enabled=True, priority=100))
        engine = RoutingEngine()
        decision = engine.select_agent("coder")
        self.assertIsNone(decision)

    def test_agent_without_subscription_remains_routable_with_warning(self):
        from coder.control_center.models import (
            Agent,
            AgentRole,
            AgentState,
            FallbackPriority,
            HealthStatus,
            IntegrationClass,
            Provider,
        )
        from coder.control_center.registry import AgentRegistry, ProviderRegistry
        from coder.control_center.routing import RoutingEngine

        pr = ProviderRegistry()
        pr.add(
            Provider(
                id="tp3",
                name="tp3",
                display_name="TP3",
                integration_class=IntegrationClass.FULLY_INTEGRATED,
            )
        )
        ar = AgentRegistry()
        ar.add(
            Agent(
                name="oauth-agent",
                role=AgentRole.CODER,
                state=AgentState.READY,
                health_status=HealthStatus.HEALTHY,
                fallback_priority=FallbackPriority.PRIMARY,
                preferred_provider_id="tp3",
                subscription_id="",
                enabled=True,
                priority=10,
            )
        )

        engine = RoutingEngine()
        decision = engine.select_agent("coder")

        self.assertIsNotNone(decision)
        self.assertEqual(decision.agent.name, "oauth-agent")
        self.assertTrue(any("no subscription" in warning for warning in decision.warnings))


# ---------------------------------------------------------------------------
# Tests: SystemMode
# ---------------------------------------------------------------------------

class TestSystemMode(unittest.TestCase):
    """Tests for get_system_mode() and get_setup_status()."""

    def setUp(self):
        import tempfile
        self.tmpdir = tempfile.mkdtemp()
        import coder.control_center.registry as reg_mod
        import coder.control_center.credentials as creds_mod
        import coder.control_center.policy as pol_mod

        self._orig_providers = reg_mod.CC_PROVIDERS
        self._orig_subscriptions = reg_mod.CC_SUBSCRIPTIONS
        self._orig_agents = reg_mod.CC_AGENTS
        self._orig_config = reg_mod.CC_CONFIG
        self._orig_secrets = creds_mod.SECRETS_FILE
        self._orig_master_key = creds_mod.MASTER_KEY_FILE
        self._orig_policies = pol_mod.CC_POLICIES
        self._orig_audit = pol_mod.CC_AUDIT

        from pathlib import Path
        base = Path(self.tmpdir)
        reg_mod.CC_PROVIDERS = base / "providers.json"
        reg_mod.CC_SUBSCRIPTIONS = base / "subscriptions.json"
        reg_mod.CC_AGENTS = base / "agents.json"
        reg_mod.CC_CONFIG = base / "config.json"
        creds_mod.SECRETS_FILE = base / "secrets.json"
        creds_mod.MASTER_KEY_FILE = base / "master.key"
        creds_mod._credential_store = None
        pol_mod.CC_POLICIES = base / "policies.json"
        pol_mod.CC_AUDIT = base / "audit.json"

    def tearDown(self):
        import coder.control_center.registry as reg_mod
        import coder.control_center.credentials as creds_mod
        import coder.control_center.policy as pol_mod
        reg_mod.CC_PROVIDERS = self._orig_providers
        reg_mod.CC_SUBSCRIPTIONS = self._orig_subscriptions
        reg_mod.CC_AGENTS = self._orig_agents
        reg_mod.CC_CONFIG = self._orig_config
        creds_mod.SECRETS_FILE = self._orig_secrets
        creds_mod.MASTER_KEY_FILE = self._orig_master_key
        creds_mod._credential_store = None
        pol_mod.CC_POLICIES = self._orig_policies
        pol_mod.CC_AUDIT = self._orig_audit

    def test_blocked_when_not_initialized(self):
        from coder.control_center.setup import get_system_mode, SystemMode
        mode = get_system_mode()
        self.assertEqual(mode, SystemMode.BLOCKED)

    def test_degraded_when_initialized_no_credentials(self):
        from coder.control_center.registry import set_control_center_initialized
        from coder.control_center.setup import get_system_mode, SystemMode, run_setup_wizard
        # Use strict=False to allow setup without credentials (DEGRADED mode)
        run_setup_wizard(interactive=False, provider_id="anthropic", strict=False)
        mode = get_system_mode()
        # No credentials → DEGRADED
        self.assertEqual(mode, SystemMode.DEGRADED)

    def test_blocked_strict_no_credentials(self):
        """Strict mode without credentials returns DEGRADED (entities exist but no creds)."""
        from coder.control_center.setup import run_setup_wizard, SystemMode
        result = run_setup_wizard(interactive=False, provider_id="anthropic")
        self.assertFalse(result["success"])
        self.assertEqual(result["system_mode"], SystemMode.DEGRADED.value)

    def test_ready_when_valid_credential(self):
        from coder.control_center.setup import get_system_mode, SystemMode, run_setup_wizard
        from coder.control_center.credentials import get_credential_store, CredentialStatus
        # Use strict=False to allow initial setup, then validate manually
        run_setup_wizard(interactive=False, provider_id="anthropic", strict=False)
        store = get_credential_store()
        cred = store.create_secret("test-key", "sk-valid-key", provider_id="anthropic")
        store.update_secret(cred.id, status=CredentialStatus.VALID)
        mode = get_system_mode()
        self.assertEqual(mode, SystemMode.READY)

    def test_setup_status_includes_mode(self):
        from coder.control_center.setup import get_setup_status
        status = get_setup_status()
        self.assertIn("system_mode", status)
        self.assertEqual(status["system_mode"], "BLOCKED")

    def test_setup_status_includes_restrictions(self):
        from coder.control_center.setup import get_setup_status
        status = get_setup_status()
        self.assertIn("restrictions", status)
        self.assertFalse(status["restrictions"]["agent_execution"])
        self.assertFalse(status["restrictions"]["configuration"])

    def test_setup_status_counts_only_configured_providers(self):
        from coder.control_center.setup import get_setup_status, run_setup_wizard

        run_setup_wizard(
            interactive=False,
            provider_id="openai",
            subscription_name="default",
            agent_name="boss",
            agent_role="boss",
            strict=False,
        )

        status = get_setup_status()
        self.assertTrue(status["initialized"])
        self.assertEqual(status["providers"], 1)
        self.assertEqual(status["subscriptions"], 1)
        self.assertEqual(status["agents"], 1)

    def test_agent_execution_allowed_in_degraded(self):
        from coder.control_center.setup import (
            is_agent_execution_allowed,
            run_setup_wizard,
            get_system_mode,
            SystemMode,
        )
        run_setup_wizard(interactive=False, provider_id="anthropic", strict=False)
        mode = get_system_mode()
        self.assertEqual(mode, SystemMode.DEGRADED)
        self.assertTrue(is_agent_execution_allowed())

    def test_agent_execution_allowed_in_ready(self):
        from coder.control_center.setup import is_agent_execution_allowed, run_setup_wizard
        from coder.control_center.credentials import get_credential_store, CredentialStatus
        run_setup_wizard(interactive=False, provider_id="anthropic", strict=False)
        store = get_credential_store()
        cred = store.create_secret("test-key", "sk-valid-key", provider_id="anthropic")
        store.update_secret(cred.id, status=CredentialStatus.VALID)
        self.assertTrue(is_agent_execution_allowed())

    def test_mode_restrictions_ready(self):
        from coder.control_center.setup import get_mode_restrictions, SystemMode
        r = get_mode_restrictions(SystemMode.READY)
        self.assertTrue(r["agent_execution"])
        self.assertTrue(r["configuration"])

    def test_mode_restrictions_degraded(self):
        from coder.control_center.setup import get_mode_restrictions, SystemMode
        r = get_mode_restrictions(SystemMode.DEGRADED)
        self.assertTrue(r["agent_execution"])
        self.assertTrue(r["configuration"])

    def test_setup_reuses_subscription_per_provider_scope(self):
        from coder.control_center.registry import SubscriptionRegistry
        from coder.control_center.setup import run_setup_wizard

        run_setup_wizard(
            interactive=False,
            provider_id="anthropic",
            subscription_name="default",
            strict=False,
        )
        run_setup_wizard(
            interactive=False,
            provider_id="openai",
            subscription_name="default",
            strict=False,
        )
        run_setup_wizard(
            interactive=False,
            provider_id="anthropic",
            subscription_name="default",
            strict=False,
        )

        sr = SubscriptionRegistry()
        default_subs = [s for s in sr.list_all() if s.name == "default"]
        anthropic_sub = sr.get_by_name_and_provider("default", "anthropic")
        openai_sub = sr.get_by_name_and_provider("default", "openai")

        self.assertEqual(len(default_subs), 2)
        self.assertIsNotNone(anthropic_sub)
        self.assertIsNotNone(openai_sub)
        self.assertNotEqual(anthropic_sub.id, openai_sub.id)

    def test_mode_restrictions_blocked(self):
        from coder.control_center.setup import get_mode_restrictions, SystemMode
        r = get_mode_restrictions(SystemMode.BLOCKED)
        self.assertFalse(r["agent_execution"])
        self.assertFalse(r["configuration"])


class TestRoutingSystemModeGate(unittest.TestCase):
    """Tests that routing respects SystemMode (DEGRADED/BLOCKED blocks execution)."""

    def test_routing_blocked_when_not_ready(self):
        """select_agent returns None when system is not READY."""
        from coder.control_center.routing import RoutingEngine
        with patch("coder.control_center.setup.is_agent_execution_allowed", return_value=False):
            engine = RoutingEngine()
            decision = engine.select_agent("coder")
            self.assertIsNone(decision)

    def test_routing_allowed_when_ready(self):
        """select_agent proceeds normally when system is READY (tested via other routing tests)."""
        # This is implicitly tested by all TestRoutingEngine tests (which mock is_agent_execution_allowed=True)
        pass


class TestInteractiveControlCenterSetup(unittest.TestCase):
    def test_resolve_cli_path_finds_user_local_bin(self):
        from coder.control_center.setup import _resolve_cli_path

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cli = home / ".local" / "bin" / "claude"
            cli.parent.mkdir(parents=True)
            cli.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            cli.chmod(0o755)

            with patch.dict(os.environ, {"HOME": str(home), "PATH": "/usr/bin:/bin"}, clear=False):
                self.assertEqual(_resolve_cli_path("claude"), str(cli))

    def test_oauth_login_uses_user_local_cli_outside_path(self):
        from coder.control_center.setup import _run_oauth_login

        class FakeConsole:
            def __init__(self):
                self.messages = []

            def print(self, message, *args, **kwargs):
                self.messages.append(str(message))

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cli = home / ".local" / "bin" / "claude"
            cli.parent.mkdir(parents=True)
            cli.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            cli.chmod(0o755)
            console = FakeConsole()

            with patch.dict(os.environ, {"HOME": str(home), "PATH": "/usr/bin:/bin"}, clear=False):
                with patch("subprocess.call", return_value=0) as call_mock:
                    with patch(
                        "subprocess.run",
                        return_value=subprocess.CompletedProcess([str(cli)], 0, stdout="OK", stderr=""),
                    ) as run_mock:
                        self.assertTrue(_run_oauth_login(console, "anthropic"))

            self.assertEqual(call_mock.call_args[0][0], [str(cli), "auth", "login"])
            self.assertEqual(run_mock.call_args[0][0], [str(cli), "-p", "Reply exactly: OK"])
            self.assertTrue(any("nicht im PATH" in msg for msg in console.messages))

    def test_interactive_setup_reprompts_invalid_provider_choice(self):
        from coder.control_center.setup import run_interactive_setup_wizard

        setup_result = {
            "success": True,
            "provider": {"id": "anthropic"},
            "subscription": {"id": "sub-1"},
            "agent": {"id": "agent-1"},
        }

        with patch("rich.prompt.Prompt.ask") as prompt_mock:
            prompt_mock.side_effect = [
                "1,2,3,4",
                "1",
                "default",
                "main",
                "boss",
                "claude-opus-4-6",
            ]
            with patch("rich.prompt.Confirm.ask", side_effect=[False, False, True, False, False]):
                with patch("coder.control_center.setup.run_setup_wizard", return_value=setup_result) as setup_mock:
                    with patch("coder.control_center.bridge.sync_cc_to_config"):
                        result = run_interactive_setup_wizard(offer_doctor=False)

        self.assertTrue(result["success"])
        self.assertEqual(setup_mock.call_args.kwargs["provider_id"], "anthropic")
        self.assertEqual(setup_mock.call_args.kwargs["subscription_name"], "default")

    def test_interactive_setup_openai_keeps_empty_codex_model_default(self):
        from coder.control_center.setup import run_interactive_setup_wizard

        setup_result = {
            "success": True,
            "provider": {"id": "openai"},
            "subscription": {"id": "sub-1"},
            "agent": {"id": "agent-1"},
        }

        with patch("rich.prompt.Prompt.ask") as prompt_mock:
            prompt_mock.side_effect = [
                "2",        # provider = openai
                "default",  # subscription
                "1",        # auth choice = OAuth
                "codex",    # agent name
                "boss",     # role
                "",         # model -> keep CLI default
            ]
            with patch("coder.control_center.setup._run_oauth_login", return_value=True):
                with patch("rich.prompt.Confirm.ask", side_effect=[True, False, False]):
                    with patch("coder.control_center.setup.run_setup_wizard", return_value=setup_result) as setup_mock:
                        with patch("coder.control_center.bridge.sync_cc_to_config"):
                            result = run_interactive_setup_wizard(offer_doctor=False)

        self.assertTrue(result["success"])
        self.assertEqual(setup_mock.call_args.kwargs["provider_id"], "openai")
        self.assertEqual(setup_mock.call_args.kwargs["model"], "")

    def test_interactive_setup_handles_keyboard_interrupt_cleanly(self):
        from coder.control_center.setup import run_interactive_setup_wizard

        with patch("rich.prompt.Prompt.ask", side_effect=KeyboardInterrupt):
            with patch("builtins.print") as print_mock:
                result = run_interactive_setup_wizard()

        self.assertFalse(result["success"])
        self.assertIn("Abgebrochen durch Benutzer", result["errors"])
        print_mock.assert_called_with("\nSetup abgebrochen.")

    def test_interactive_setup_minimax_uses_masked_api_key_prompt(self):
        from coder.control_center.setup import run_interactive_setup_wizard

        setup_result = {
            "success": True,
            "provider": {"id": "minimax"},
            "subscription": {"id": "sub-1"},
            "agent": {"id": "agent-1"},
        }

        with patch("rich.prompt.Prompt.ask") as prompt_mock:
            prompt_mock.side_effect = [
                "3",            # provider = minimax
                "default",      # subscription
                "main",         # agent name
                "verifier",     # role
                "minimax-m1",   # model
            ]
            with patch("coder.control_center.setup._prompt_secret_value", return_value="mm-secret") as secret_mock:
                with patch("coder.control_center.setup._discover_minimax_models", return_value=([], "fallback")):
                    with patch("rich.prompt.Confirm.ask", side_effect=[True, False, False]):
                        with patch("coder.control_center.setup.run_setup_wizard", return_value=setup_result) as setup_mock:
                            with patch("coder.control_center.bridge.sync_cc_to_config"):
                                result = run_interactive_setup_wizard(offer_doctor=False)

        self.assertTrue(result["success"])
        self.assertEqual(secret_mock.call_count, 1)
        self.assertEqual(setup_mock.call_args.kwargs["provider_id"], "minimax")
        self.assertEqual(setup_mock.call_args.kwargs["api_key"], "mm-secret")

    def test_interactive_setup_minimax_discovers_models_after_api_key(self):
        from coder.control_center.setup import run_interactive_setup_wizard

        setup_result = {
            "success": True,
            "provider": {"id": "minimax"},
            "subscription": {"id": "sub-1"},
            "agent": {"id": "agent-1"},
        }

        with patch("rich.prompt.Prompt.ask") as prompt_mock:
            prompt_mock.side_effect = [
                "3",          # provider = minimax
                "default",    # subscription
                "main",       # agent name
                "verifier",   # role
                "2",          # model choice -> MiniMax-M2.7-highspeed
            ]
            with patch("coder.control_center.setup._prompt_secret_value", return_value="mm-secret"):
                with patch("coder.control_center.setup._discover_minimax_models", return_value=(["MiniMax-M2.7", "MiniMax-M2.7-highspeed"], "api")):
                    with patch("rich.prompt.Confirm.ask", side_effect=[True, False, False]):
                        with patch("coder.control_center.setup.run_setup_wizard", return_value=setup_result) as setup_mock:
                            with patch("coder.control_center.bridge.sync_cc_to_config"):
                                result = run_interactive_setup_wizard(offer_doctor=False)

        self.assertTrue(result["success"])
        self.assertEqual(setup_mock.call_args.kwargs["model"], "MiniMax-M2.7-highspeed")

    def test_discover_minimax_models_filters_irrelevant_doc_hits_and_appends_known_fallbacks(self):
        from coder.control_center.setup import _discover_minimax_models

        with patch("coder.control_center.setup._fetch_minimax_models_from_api", return_value=[]):
            with patch("coder.control_center.setup._fetch_minimax_models_from_docs", return_value=["MiniMax-M2.7", "MiniMax-M2.7-highspeed"]):
                models, source = _discover_minimax_models("mm-secret")

        self.assertEqual(source, "docs")
        self.assertEqual(models[0], "MiniMax-M2.7")
        self.assertEqual(models[1], "MiniMax-M2.7-highspeed")
        self.assertIn("MiniMax-M2.5", models)
        self.assertNotIn("MiniMax-M1", models)

    def test_interactive_setup_openai_api_key_branch_uses_masked_prompt(self):
        from coder.control_center.setup import run_interactive_setup_wizard

        setup_result = {
            "success": True,
            "provider": {"id": "openai"},
            "subscription": {"id": "sub-1"},
            "agent": {"id": "agent-1"},
        }

        with patch("rich.prompt.Prompt.ask") as prompt_mock:
            prompt_mock.side_effect = [
                "2",            # provider = openai
                "default",      # subscription
                "2",            # auth choice = API key
                "codex",        # agent name
                "boss",         # role
                "",             # model -> keep CLI default
            ]
            with patch("coder.control_center.setup._prompt_secret_value", return_value="sk-openai") as secret_mock:
                with patch("rich.prompt.Confirm.ask", side_effect=[True, False, False]):
                    with patch("coder.control_center.setup.run_setup_wizard", return_value=setup_result) as setup_mock:
                        with patch("coder.control_center.bridge.sync_cc_to_config"):
                            result = run_interactive_setup_wizard(offer_doctor=False)

        self.assertTrue(result["success"])
        self.assertEqual(secret_mock.call_count, 1)
        self.assertEqual(setup_mock.call_args.kwargs["provider_id"], "openai")
        self.assertEqual(setup_mock.call_args.kwargs["api_key"], "sk-openai")
        self.assertEqual(setup_mock.call_args.kwargs["model"], "gpt-4o")

    def test_interactive_setup_offers_doctor_at_end_of_successful_run(self):
        from coder.control_center.setup import run_interactive_setup_wizard

        setup_result = {
            "success": True,
            "provider": {"id": "zai"},
            "subscription": {"id": "sub-1"},
            "agent": {"id": "agent-1"},
        }

        with patch("rich.prompt.Prompt.ask") as prompt_mock:
            prompt_mock.side_effect = [
                "4",        # provider = zai
                "zai",      # subscription
                "zai",      # agent name
                "fallback", # role
                "glm-4.7",  # model
            ]
            with patch("coder.control_center.setup._prompt_secret_value", return_value="zai-secret"):
                with patch("coder.control_center.setup._discover_zai_models", return_value=(["glm-4.7"], "docs")):
                    with patch("coder.control_center.setup._validate_zai_selected_model", return_value={"model_supported": True}):
                        with patch("rich.prompt.Confirm.ask", side_effect=[True, True, False, True]):
                            with patch("coder.control_center.setup.run_setup_wizard", return_value=setup_result):
                                with patch("coder.control_center.bridge.sync_cc_to_config"):
                                    with patch("coder.control_center.setup._run_coder_doctor", return_value=0) as doctor_mock:
                                        result = run_interactive_setup_wizard()

        self.assertTrue(result["success"])
        self.assertTrue(result["doctor_ran"])
        self.assertEqual(result["doctor_exit_code"], 0)
        doctor_mock.assert_called_once()

    def test_interactive_setup_anthropic_can_enable_dangerous_autonomy(self):
        from coder.control_center.setup import run_interactive_setup_wizard

        setup_result = {
            "success": True,
            "provider": {"id": "anthropic"},
            "subscription": {"id": "sub-1"},
            "agent": {"id": "agent-1"},
        }

        with patch("rich.prompt.Prompt.ask") as prompt_mock:
            prompt_mock.side_effect = [
                "1",                 # provider = anthropic
                "claude",            # subscription
                "claude",            # agent name
                "boss",              # role
                "claude-sonnet-4-6", # model
                "claude-code",       # runner user
            ]
            with patch(
                "coder.control_center.setup._load_claude_runtime_settings",
                return_value={
                    "dangerousAutonomy": False,
                    "runnerUser": "claude-code",
                    "permissionMode": "bypassPermissions",
                    "yoloFlags": "--dangerously-skip-permissions",
                    "allowDangerouslySkipPermissions": False,
                    "allowedTools": "Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS",
                    "settingSources": "user",
                },
            ):
                with patch("rich.prompt.Confirm.ask", side_effect=[False, True, True, False, False]):
                    with patch("coder.control_center.setup.run_setup_wizard", return_value=setup_result):
                        with patch("coder.control_center.setup._save_claude_runtime_settings") as save_mock:
                            with patch("coder.control_center.bridge.sync_cc_to_config"):
                                result = run_interactive_setup_wizard(offer_doctor=False)

        self.assertTrue(result["success"])
        self.assertTrue(result["claude_runtime"]["dangerousAutonomy"])
        self.assertEqual(result["claude_runtime"]["runnerUser"], "claude-code")
        self.assertEqual(result["claude_runtime"]["permissionMode"], "bypassPermissions")
        self.assertEqual(result["claude_runtime"]["yoloFlags"], "--dangerously-skip-permissions")
        save_mock.assert_called_once()

    def test_interactive_setup_zai_reprompts_until_supported_model_is_selected(self):
        from coder.control_center.credentials import CredentialStatus
        from coder.control_center.setup import run_interactive_setup_wizard

        setup_result = {
            "success": True,
            "provider": {"id": "zai"},
            "subscription": {"id": "sub-1"},
            "agent": {"id": "agent-1"},
        }

        with patch("rich.prompt.Prompt.ask") as prompt_mock:
            prompt_mock.side_effect = [
                "4",          # provider = zai
                "zai",        # subscription
                "zai",        # agent name
                "fallback",   # role
                "2",          # first model selection -> glm-5
                "1",          # second model selection -> glm-4.7
            ]
            with patch("coder.control_center.setup._prompt_secret_value", return_value="zai-secret"):
                with patch("coder.control_center.setup._discover_zai_models", return_value=(["glm-4.7", "glm-5"], "docs")):
                    with patch(
                        "coder.control_center.setup._validate_zai_selected_model",
                        side_effect=[
                            {"status": CredentialStatus.VALID, "error": "Your current subscription plan does not yet include access to GLM-5", "model_supported": False},
                            {"status": CredentialStatus.VALID, "error": "", "model_supported": True},
                        ],
                    ):
                        with patch("rich.prompt.Confirm.ask", side_effect=[True, False, False]):
                            with patch("coder.control_center.setup.run_setup_wizard", return_value=setup_result) as setup_mock:
                                with patch("coder.control_center.bridge.sync_cc_to_config"):
                                    result = run_interactive_setup_wizard(offer_doctor=False)

        self.assertTrue(result["success"])
        self.assertEqual(setup_mock.call_args.kwargs["provider_id"], "zai")
        self.assertEqual(setup_mock.call_args.kwargs["model"], "glm-4.7")


class TestControlCenterBridge(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        import coder.control_center.registry as reg_mod
        import coder.config as cfg_mod

        self._orig_providers = reg_mod.CC_PROVIDERS
        self._orig_subscriptions = reg_mod.CC_SUBSCRIPTIONS
        self._orig_agents = reg_mod.CC_AGENTS
        self._orig_config = reg_mod.CC_CONFIG
        self._orig_cfg_base = cfg_mod.BASE
        self._orig_cfg_file = cfg_mod.CFG
        self._orig_cfg_cache = cfg_mod._CFG_CACHE

        base = Path(self.tmpdir)
        reg_mod.CC_PROVIDERS = base / "providers.json"
        reg_mod.CC_SUBSCRIPTIONS = base / "subscriptions.json"
        reg_mod.CC_AGENTS = base / "agents.json"
        reg_mod.CC_CONFIG = base / "cc-config.json"
        cfg_mod.BASE = base / ".coder"
        cfg_mod.CFG = cfg_mod.BASE / "config.json"
        cfg_mod._CFG_CACHE = None

    def tearDown(self):
        import coder.control_center.registry as reg_mod
        import coder.config as cfg_mod

        reg_mod.CC_PROVIDERS = self._orig_providers
        reg_mod.CC_SUBSCRIPTIONS = self._orig_subscriptions
        reg_mod.CC_AGENTS = self._orig_agents
        reg_mod.CC_CONFIG = self._orig_config
        cfg_mod.BASE = self._orig_cfg_base
        cfg_mod.CFG = self._orig_cfg_file
        cfg_mod._CFG_CACHE = self._orig_cfg_cache

    def test_sync_uses_catalog_defaults_for_provider_commands(self):
        from coder.control_center.bridge import sync_cc_to_config
        from coder.control_center.models import Agent, AgentRole, AgentState, Provider
        from coder.control_center.registry import AgentRegistry, ProviderRegistry, set_control_center_initialized

        pr = ProviderRegistry()
        for provider_id in ("zai", "kimi", "gemini", "grok"):
            pr.add(Provider.from_dict({"id": provider_id, "name": provider_id, "display_name": provider_id}))

        ar = AgentRegistry()
        ar.add(
            Agent(
                name="zai-coder",
                role=AgentRole.CODER,
                preferred_provider_id="zai",
                state=AgentState.READY,
                enabled=True,
            )
        )
        ar.add(
            Agent(
                name="kimi-coder",
                role=AgentRole.CODER,
                preferred_provider_id="kimi",
                state=AgentState.READY,
                enabled=True,
                priority=50,
            )
        )
        ar.add(
            Agent(
                name="gemini-verifier",
                role=AgentRole.VERIFIER,
                preferred_provider_id="gemini",
                state=AgentState.READY,
                enabled=True,
            )
        )
        ar.add(
            Agent(
                name="grok-fallback",
                role=AgentRole.FALLBACK,
                preferred_provider_id="grok",
                state=AgentState.READY,
                enabled=True,
            )
        )

        set_control_center_initialized(True)
        cfg = sync_cc_to_config()

        self.assertEqual(cfg["agents"]["zai"]["cmd"], "codex")
        self.assertEqual(
            cfg["agents"]["zai"]["providerBaseUrl"],
            "https://api.z.ai/api/coding/paas/v4",
        )
        self.assertEqual(cfg["agents"]["zai"]["providerEnvKey"], "ZAI_API_KEY")
        self.assertEqual(cfg["agents"]["zai"]["profile"], "zai")
        self.assertNotIn("baseUrl", cfg["agents"]["zai"])
        self.assertEqual(cfg["agents"]["kimi"]["cmd"], "kimi")    # CLI-based OAuth agent
        self.assertEqual(cfg["agents"]["gemini"]["cmd"], "gemini")  # CLI-based OAuth agent
        self.assertEqual(cfg["agents"]["grok"]["cmd"], "python3")
        # Roles/fallbacks are user-controlled, bridge does NOT overwrite them
        self.assertNotIn("fallbacks", cfg.get("__bridge_set__", {}))

    def test_sync_openai_api_key_subscription_uses_openai_compatible_runtime(self):
        from coder.control_center.bridge import sync_cc_to_config
        from coder.control_center.models import AccessType, Agent, AgentRole, AgentState, Provider, Subscription
        from coder.control_center.registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry, set_control_center_initialized

        pr = ProviderRegistry()
        pr.add(Provider.from_dict({"id": "openai", "name": "openai", "display_name": "OpenAI"}))

        sr = SubscriptionRegistry()
        sub = sr.add(
            Subscription(
                name="default",
                provider_id="openai",
                access_type=AccessType.API_KEY,
                credential_ref="cred-openai",
            )
        )

        ar = AgentRegistry()
        ar.add(
            Agent(
                name="codex-api",
                role=AgentRole.CODER,
                preferred_provider_id="openai",
                subscription_id=sub.id,
                state=AgentState.READY,
                enabled=True,
            )
        )

        set_control_center_initialized(True)
        cfg = sync_cc_to_config()
        agent_cfg = cfg["agents"]["codex"]

        self.assertEqual(agent_cfg["cmd"], "python3")
        self.assertEqual(agent_cfg["executionMode"], "api_json_agent")
        self.assertEqual(agent_cfg["providerBaseUrl"], "https://api.openai.com/v1")
        self.assertEqual(agent_cfg["providerEnvKey"], "OPENAI_API_KEY")
        self.assertEqual(agent_cfg["authMethod"]["kind"], "openai_compatible_provider")
        self.assertEqual(agent_cfg["model"], "gpt-4o")
        self.assertEqual(agent_cfg["ccProviderId"], "openai")
        self.assertEqual(agent_cfg["ccSubscriptionId"], sub.id)
        self.assertEqual(agent_cfg["ccCredentialRef"], "cred-openai")
        self.assertTrue(agent_cfg["oauthReady"])

    def test_sync_prefers_newer_agent_for_shared_runtime_alias_and_role_tiebreak(self):
        from datetime import timedelta

        from coder.control_center.bridge import sync_cc_to_config
        from coder.control_center.models import AccessType, Agent, AgentRole, AgentState, Provider, Subscription
        from coder.control_center.registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry, set_control_center_initialized

        pr = ProviderRegistry()
        pr.add(Provider.from_dict({"id": "anthropic", "name": "anthropic", "display_name": "Anthropic"}))
        pr.add(Provider.from_dict({"id": "minimax", "name": "minimax", "display_name": "MiniMax", "api_base_url": "https://api.minimax.io/anthropic"}))

        sr = SubscriptionRegistry()
        old_sub = sr.add(
            Subscription(
                name="old",
                provider_id="anthropic",
                access_type=AccessType.OAUTH,
                credential_ref="cred-old",
            )
        )
        boss_sub = sr.add(
            Subscription(
                name="claude",
                provider_id="anthropic",
                access_type=AccessType.OAUTH,
                credential_ref="cred-boss",
            )
        )
        minimax_sub = sr.add(
            Subscription(
                name="minimax",
                provider_id="minimax",
                access_type=AccessType.API_KEY,
                credential_ref="cred-minimax",
            )
        )

        now = datetime.now()
        ar = AgentRegistry()
        ar.add(
            Agent(
                name="main",
                role=AgentRole.CODER,
                preferred_provider_id="anthropic",
                subscription_id=old_sub.id,
                model="claude-opus-4-6",
                state=AgentState.READY,
                enabled=True,
                priority=100,
                created_at=now - timedelta(hours=1),
                updated_at=now - timedelta(hours=1),
            )
        )
        ar.add(
            Agent(
                name="claude",
                role=AgentRole.BOSS,
                preferred_provider_id="anthropic",
                subscription_id=boss_sub.id,
                model="claude-sonnet-4-6",
                state=AgentState.READY,
                enabled=True,
                priority=100,
                created_at=now,
                updated_at=now,
            )
        )
        ar.add(
            Agent(
                name="minimax",
                role=AgentRole.CODER,
                preferred_provider_id="minimax",
                subscription_id=minimax_sub.id,
                model="MiniMax-M2.7",
                state=AgentState.READY,
                enabled=True,
                priority=100,
                created_at=now + timedelta(minutes=5),
                updated_at=now + timedelta(minutes=5),
            )
        )

        set_control_center_initialized(True)
        cfg = sync_cc_to_config()

        self.assertEqual(cfg["agents"]["claude"]["model"], "claude-sonnet-4-6")
        # Roles are user-controlled — bridge syncs agent metadata only, not roles

    def test_sync_applies_claude_dangerous_runtime_from_cc_config(self):
        from coder.control_center.bridge import sync_cc_to_config
        from coder.control_center.models import AccessType, Agent, AgentRole, AgentState, Provider, Subscription
        from coder.control_center.registry import AgentRegistry, ProviderRegistry, SubscriptionRegistry, CC_CONFIG, set_control_center_initialized

        pr = ProviderRegistry()
        pr.add(Provider.from_dict({"id": "anthropic", "name": "anthropic", "display_name": "Anthropic"}))

        sr = SubscriptionRegistry()
        sub = sr.add(
            Subscription(
                name="claude",
                provider_id="anthropic",
                access_type=AccessType.OAUTH,
                credential_ref="cred-claude",
            )
        )

        ar = AgentRegistry()
        ar.add(
            Agent(
                name="claude",
                role=AgentRole.BOSS,
                preferred_provider_id="anthropic",
                subscription_id=sub.id,
                model="claude-sonnet-4-6",
                state=AgentState.READY,
                enabled=True,
            )
        )

        CC_CONFIG.write_text(
            json.dumps(
                {
                    "claudeRuntime": {
                        "dangerousAutonomy": True,
                        "runnerUser": "claude-code",
                        "permissionMode": "bypassPermissions",
                        "yoloFlags": "--dangerously-skip-permissions",
                        "allowDangerouslySkipPermissions": True,
                        "allowedTools": "Bash,Read,Edit,MultiEdit,Write,Glob,Grep,LS",
                        "settingSources": "user",
                    }
                }
            ),
            encoding="utf-8",
        )

        set_control_center_initialized(True)
        cfg = sync_cc_to_config()
        agent_cfg = cfg["agents"]["claude"]

        self.assertEqual(agent_cfg["cmd"], "claude")
        self.assertEqual(agent_cfg["permissionMode"], "bypassPermissions")
        self.assertEqual(agent_cfg["yoloFlags"], "--dangerously-skip-permissions")
        self.assertTrue(agent_cfg["allowDangerouslySkipPermissions"])
        self.assertEqual(agent_cfg["claudeRunnerUser"], "claude-code")
        self.assertTrue(agent_cfg["claudeDangerousAutonomy"])


class TestSubscriptionValidationFields(unittest.TestCase):
    """Tests for new validation fields on Subscription model."""

    def test_subscription_has_validation_fields(self):
        from coder.control_center.models import Subscription
        sub = Subscription(name="test")
        self.assertIsNone(sub.last_validated)
        self.assertEqual(sub.validation_status, "untested")
        self.assertEqual(sub.validation_error, "")

    def test_subscription_validation_roundtrip(self):
        from coder.control_center.models import Subscription
        sub = Subscription(name="test", validation_status="valid",
                           validation_error="", last_validated=datetime.now())
        d = sub.to_dict()
        self.assertEqual(d["validation_status"], "valid")
        self.assertIsNotNone(d["last_validated"])
        restored = Subscription.from_dict(d)
        self.assertEqual(restored.validation_status, "valid")
        self.assertIsNotNone(restored.last_validated)

    def test_subscription_uses_single_credential_ref_field_on_save(self):
        from coder.control_center.models import Subscription

        sub = Subscription(name="test", credential_ref="cred-1")
        data = sub.to_dict()

        self.assertEqual(data["credential_ref"], "cred-1")
        self.assertNotIn("credentials_ref", data)

    def test_subscription_loads_legacy_credentials_ref_alias(self):
        from coder.control_center.models import Subscription

        sub = Subscription.from_dict({"name": "test", "credentials_ref": "legacy-cred"})

        self.assertEqual(sub.credential_ref, "legacy-cred")
        self.assertEqual(sub.credentials_ref, "legacy-cred")


class TestControlCenterSetupModelDefaults(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        import coder.control_center.registry as reg_mod
        import coder.control_center.credentials as creds_mod
        import coder.control_center.policy as pol_mod

        self._orig_providers = reg_mod.CC_PROVIDERS
        self._orig_subscriptions = reg_mod.CC_SUBSCRIPTIONS
        self._orig_agents = reg_mod.CC_AGENTS
        self._orig_config = reg_mod.CC_CONFIG
        self._orig_secrets = creds_mod.SECRETS_FILE
        self._orig_master_key = creds_mod.MASTER_KEY_FILE
        self._orig_policies = pol_mod.CC_POLICIES
        self._orig_audit = pol_mod.CC_AUDIT

        base = Path(self.tmpdir)
        reg_mod.CC_PROVIDERS = base / "providers.json"
        reg_mod.CC_SUBSCRIPTIONS = base / "subscriptions.json"
        reg_mod.CC_AGENTS = base / "agents.json"
        reg_mod.CC_CONFIG = base / "config.json"
        creds_mod.SECRETS_FILE = base / "secrets.json"
        creds_mod.MASTER_KEY_FILE = base / "master.key"
        creds_mod._credential_store = None
        pol_mod.CC_POLICIES = base / "policies.json"
        pol_mod.CC_AUDIT = base / "audit.json"

    def tearDown(self):
        import coder.control_center.registry as reg_mod
        import coder.control_center.credentials as creds_mod
        import coder.control_center.policy as pol_mod

        reg_mod.CC_PROVIDERS = self._orig_providers
        reg_mod.CC_SUBSCRIPTIONS = self._orig_subscriptions
        reg_mod.CC_AGENTS = self._orig_agents
        reg_mod.CC_CONFIG = self._orig_config
        creds_mod.SECRETS_FILE = self._orig_secrets
        creds_mod.MASTER_KEY_FILE = self._orig_master_key
        creds_mod._credential_store = None
        pol_mod.CC_POLICIES = self._orig_policies
        pol_mod.CC_AUDIT = self._orig_audit

    def test_noninteractive_openai_uses_codex_default_model(self):
        from coder.control_center.registry import AgentRegistry
        from coder.control_center.setup import run_setup_wizard

        result = run_setup_wizard(
            interactive=False,
            provider_id="openai",
            subscription_name="default",
            agent_name="codex",
            agent_role="boss",
            strict=False,
        )

        self.assertTrue(result["success"])
        agent = AgentRegistry().get_by_name("codex")
        self.assertIsNotNone(agent)
        self.assertEqual(agent.model, "")

    def test_noninteractive_openai_api_key_uses_api_access_type_and_default_model(self):
        from coder.control_center.models import AccessType
        from coder.control_center.registry import AgentRegistry, SubscriptionRegistry
        from coder.control_center.setup import run_setup_wizard

        result = run_setup_wizard(
            interactive=False,
            provider_id="openai",
            subscription_name="api",
            agent_name="codex-api",
            agent_role="coder",
            api_key="sk-openai",
            strict=False,
        )

        self.assertTrue(result["success"])
        agent = AgentRegistry().get_by_name("codex-api")
        subscription = SubscriptionRegistry().get_by_name_and_provider("api", "openai")
        self.assertIsNotNone(agent)
        self.assertIsNotNone(subscription)
        self.assertEqual(agent.model, "gpt-4o")
        self.assertEqual(subscription.access_type, AccessType.API_KEY)
        self.assertTrue(bool(subscription.credential_ref))

    def test_noninteractive_setup_rejects_invalid_role_without_writing_entities(self):
        from coder.control_center.registry import AgentRegistry, SubscriptionRegistry
        from coder.control_center.setup import run_setup_wizard

        result = run_setup_wizard(
            interactive=False,
            provider_id="openai",
            subscription_name="default",
            agent_name="codex",
            agent_role="verifier, fallback",
            strict=False,
        )

        self.assertFalse(result["success"])
        self.assertIn("Ungueltige Agenten-Rolle", result["errors"][0])
        self.assertEqual(SubscriptionRegistry().list_all(), [])
        self.assertEqual(AgentRegistry().list_all(), [])

    def test_interactive_oauth_setup_persists_subscription_credential_ref(self):
        from coder.control_center.registry import SubscriptionRegistry
        from coder.control_center.setup import run_interactive_setup_wizard

        with patch("rich.prompt.Prompt.ask") as prompt_mock:
            prompt_mock.side_effect = [
                "1",                # provider = anthropic
                "claude",           # subscription
                "claude",           # agent name
                "boss",             # role
                "claude-sonnet-4-6" # model
            ]
            with patch("coder.control_center.setup._run_oauth_login", return_value=True):
                with patch("rich.prompt.Confirm.ask", side_effect=[True, False, True, True, False]):
                    with patch("coder.control_center.bridge.sync_cc_to_config"):
                        result = run_interactive_setup_wizard(offer_doctor=False)

        self.assertTrue(result["success"])
        subscription = SubscriptionRegistry().get_by_name_and_provider("claude", "anthropic")
        self.assertIsNotNone(subscription)
        self.assertTrue(bool(subscription.credential_ref))


class TestCheckAndRunSetup(unittest.TestCase):
    def test_interactive_setup_exception_does_not_trigger_default_noninteractive_fallback(self):
        from coder.control_center.setup import check_and_run_setup

        with patch("coder.control_center.setup.is_control_center_initialized", return_value=False), \
             patch("coder.control_center.setup.run_interactive_setup_wizard", side_effect=RuntimeError("boom")), \
             patch("coder.control_center.setup.run_setup_wizard") as setup_mock, \
             patch("sys.stdout.isatty", return_value=True), \
             patch("builtins.print"):
            ok = check_and_run_setup()

        self.assertFalse(ok)
        setup_mock.assert_not_called()


# ---------------------------------------------------------------------------
# Tests: AuditEvent source field
# ---------------------------------------------------------------------------

class TestAuditEventSource(unittest.TestCase):
    """Tests for the new source field on AuditEvent."""

    def setUp(self):
        import tempfile
        self.tmpdir = tempfile.mkdtemp()
        import coder.control_center.policy as pol_mod
        self._orig_audit = pol_mod.CC_AUDIT
        pol_mod.CC_AUDIT = Path(self.tmpdir) / "audit.json"

    def tearDown(self):
        import coder.control_center.policy as pol_mod
        pol_mod.CC_AUDIT = self._orig_audit

    def test_source_field_defaults_empty(self):
        from coder.control_center.policy import AuditEvent, EventType
        event = AuditEvent(id="x", event_type=EventType.QUOTA_SYNCED)
        self.assertEqual(event.source, "")

    def test_source_field_persisted(self):
        from coder.control_center.policy import AuditLogger, EventType
        logger = AuditLogger()
        event = logger.log(
            event_type=EventType.QUOTA_SYNCED,
            entity_type="subscription",
            entity_id="sub1",
            message="test",
            source="quota",
        )
        self.assertEqual(event.source, "quota")

    def test_source_field_round_trips_to_dict(self):
        from coder.control_center.policy import AuditEvent, EventType, EventSeverity
        import uuid
        event = AuditEvent(
            id=str(uuid.uuid4()),
            event_type=EventType.FALLBACK_TRIGGERED,
            source="routing",
        )
        d = event.to_dict()
        self.assertEqual(d["source"], "routing")
        restored = AuditEvent.from_dict(d)
        self.assertEqual(restored.source, "routing")

    def test_source_field_missing_in_old_data(self):
        """from_dict should handle data without 'source' (backwards compat)."""
        from coder.control_center.policy import AuditEvent, EventType
        import uuid
        data = {
            "id": str(uuid.uuid4()),
            "event_type": EventType.QUOTA_SYNCED.value,
            "entity_type": "subscription",
            "entity_id": "sub1",
        }
        event = AuditEvent.from_dict(data)
        self.assertEqual(event.source, "")


# ---------------------------------------------------------------------------
# Tests: QuotaMonitor error counter and last sync
# ---------------------------------------------------------------------------

class TestQuotaMonitorErrorCounter(unittest.TestCase):
    """Tests for error counting and last sync tracking in QuotaMonitor."""

    def setUp(self):
        import tempfile
        self.tmpdir = tempfile.mkdtemp()
        import coder.control_center.quota as quota_mod
        self._orig_cache = quota_mod.QUOTA_CACHE
        self._orig_monitor = quota_mod._quota_monitor
        quota_mod.QUOTA_CACHE = Path(self.tmpdir) / "quota_cache.json"
        quota_mod._quota_monitor = None

    def tearDown(self):
        import coder.control_center.quota as quota_mod
        quota_mod.QUOTA_CACHE = self._orig_cache
        quota_mod._quota_monitor = self._orig_monitor

    def test_error_count_starts_zero(self):
        from coder.control_center.quota import get_quota_monitor
        monitor = get_quota_monitor()
        self.assertEqual(monitor.get_error_count("sub-x"), 0)

    def test_last_sync_starts_none(self):
        from coder.control_center.quota import get_quota_monitor
        monitor = get_quota_monitor()
        self.assertIsNone(monitor.get_last_sync("sub-x"))


class TestControlCenterTui(unittest.TestCase):
    def test_render_current_page_uses_compact_admin_layout_on_narrow_console(self):
        from rich.console import Console

        from coder.control_center import tui as tui_mod
        from coder.control_center.models import HealthStatus, IntegrationClass, Provider

        provider = Provider(
            id="anthropic",
            name="anthropic",
            display_name="Anthropic / Claude",
            model_families=["claude-sonnet-4-6", "claude-opus-4-6"],
            integration_class=IntegrationClass.FULLY_INTEGRATED,
            enabled=True,
            health_status=HealthStatus.HEALTHY,
        )
        data = {
            "status": {"initialized": True, "system_mode": "READY"},
            "providers": [provider],
            "subscriptions": [],
            "agents": [],
            "quotas": [],
            "policies": [],
            "events": [],
        }
        console = Console(record=True, width=90, file=io.StringIO())

        with patch("coder.control_center.tui._mode_for_console", return_value="compact"):
            tui_mod._render_current_page(console, 1, data, False)

        rendered = console.export_text()
        self.assertIn("health: healthy", rendered)
        self.assertIn("doctor", rendered.lower())
        self.assertNotIn("Integration", rendered)

    def test_interactive_tui_only_renders_when_state_changes(self):
        from coder.control_center import tui as tui_mod

        render_calls = []
        select_responses = [([], [], []), ([0], [], [])]
        keys = iter(["q"])

        with patch("coder.control_center.tui._render_current_page", side_effect=lambda console, page, data, show_help: render_calls.append((page, show_help))), \
             patch("coder.control_center.tui._load_data", return_value={"status": {}, "providers": [], "subscriptions": [], "agents": [], "quotas": [], "policies": [], "events": []}), \
             patch("coder.control_center.tui.Console"), \
             patch("coder.control_center.tui.time.time", return_value=0), \
             patch.object(tui_mod.sys.stdin, "isatty", return_value=True), \
             patch.object(tui_mod.sys.stdout, "isatty", return_value=True), \
             patch.object(tui_mod.sys.stdin, "fileno", return_value=0), \
             patch("tty.setraw"), \
             patch("termios.tcgetattr", return_value="old-settings"), \
             patch("termios.tcsetattr"), \
             patch("select.select", side_effect=select_responses), \
             patch.object(tui_mod.sys.stdin, "read", side_effect=lambda n: next(keys)):
            tui_mod.run_control_center_tui()

        self.assertEqual(len(render_calls), 1)
        self.assertEqual(render_calls[0], (0, False))

    def test_interactive_tui_rerenders_after_manual_refresh(self):
        from coder.control_center import tui as tui_mod

        render_calls = []
        load_calls = []
        select_responses = [([0], [], []), ([0], [], [])]
        keys = iter(["r", "q"])

        def load_data():
            load_calls.append("load")
            return {"status": {}, "providers": [], "subscriptions": [], "agents": [], "quotas": [], "policies": [], "events": []}

        with patch("coder.control_center.tui._render_current_page", side_effect=lambda console, page, data, show_help: render_calls.append((page, show_help, len(load_calls)))), \
             patch("coder.control_center.tui._load_data", side_effect=load_data), \
             patch("coder.control_center.tui.Console"), \
             patch("coder.control_center.tui.time.time", return_value=0), \
             patch.object(tui_mod.sys.stdin, "isatty", return_value=True), \
             patch.object(tui_mod.sys.stdout, "isatty", return_value=True), \
             patch.object(tui_mod.sys.stdin, "fileno", return_value=0), \
             patch("tty.setraw"), \
             patch("termios.tcgetattr", return_value="old-settings"), \
             patch("termios.tcsetattr"), \
             patch("select.select", side_effect=select_responses), \
             patch.object(tui_mod.sys.stdin, "read", side_effect=lambda n: next(keys)):
            tui_mod.run_control_center_tui()

        self.assertEqual(load_calls, ["load", "load"])
        self.assertEqual(render_calls, [(0, False, 1), (0, False, 2)])

    def test_interactive_tui_doctor_shortcut_runs_doctor_helper(self):
        from coder.control_center import tui as tui_mod

        select_responses = [([0], [], []), ([0], [], [])]
        keys = iter(["d", "q"])

        with patch("coder.control_center.tui._render_current_page"), \
             patch("coder.control_center.tui._load_data", return_value={"status": {}, "providers": [], "subscriptions": [], "agents": [], "quotas": [], "policies": [], "events": []}), \
             patch("coder.control_center.tui.Console"), \
             patch("coder.control_center.tui.time.time", return_value=0), \
             patch.object(tui_mod.sys.stdin, "isatty", return_value=True), \
             patch.object(tui_mod.sys.stdout, "isatty", return_value=True), \
             patch.object(tui_mod.sys.stdin, "fileno", return_value=0), \
             patch("tty.setraw"), \
             patch("termios.tcgetattr", return_value="old-settings"), \
             patch("termios.tcsetattr"), \
             patch("select.select", side_effect=select_responses), \
             patch.object(tui_mod.sys.stdin, "read", side_effect=lambda n: next(keys)), \
             patch("coder.control_center.tui._run_doctor_from_admin_tui") as doctor_mock:
            tui_mod.run_control_center_tui()

        doctor_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
