"""AI Control Center - Quota Monitoring and Adaptive Polling."""
from __future__ import annotations

import json
import logging
import threading
import time

logger = logging.getLogger(__name__)
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable


class QuotaStatus(Enum):
    """Quota status levels."""
    OK = "ok"
    WARNING = "warning"  # Below threshold
    CRITICAL = "critical"  # Exhausted or very low
    UNKNOWN = "unknown"


class PollingMode(Enum):
    """Polling mode based on usage."""
    ACTIVE = "active"  # 20-30 seconds
    PASSIVE = "passive"  # 2-5 minutes
    WARNING = "warning"  # More frequent
    ERROR = "error"  # Backoff mode


class TrustLevel(Enum):
    """Trust level of quota data."""
    OFFICIAL = "official"    # From official API
    API = "api"              # From provider API
    DERIVED = "derived"      # Calculated from usage
    ESTIMATED = "estimated"  # Estimated/guessed
    UNKNOWN = "unknown"      # No information


# Configuration
POLL_INTERVALS = {
    PollingMode.ACTIVE: 25,  # seconds
    PollingMode.PASSIVE: 180,  # seconds
    PollingMode.WARNING: 15,  # seconds
    PollingMode.ERROR: 300,  # seconds (5 min backoff)
}

QUOTA_WARNING_THRESHOLD = 0.2  # 20%
QUOTA_CRITICAL_THRESHOLD = 0.05  # 5%


# Storage
QUOTA_CACHE = Path.home() / ".coder" / "control_center" / "quota_cache.json"


@dataclass
class QuotaInfo:
    """Quota information for a subscription."""
    subscription_id: str

    # Usage metrics
    current_usage: float = 0.0
    max_quota: float = 0.0
    remaining: float = 0.0

    # Status
    status: QuotaStatus = QuotaStatus.UNKNOWN

    # Reset times (in Europe/Berlin)
    reset_times: dict[str, datetime] = field(default_factory=dict)

    # Meta
    last_updated: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    data_source: str = "unknown"
    confidence: float = 0.0  # 0-1
    trust_level: TrustLevel = TrustLevel.UNKNOWN

    def usage_percentage(self) -> float:
        """Calculate usage as percentage."""
        if self.max_quota <= 0:
            return 0.0
        return self.current_usage / self.max_quota

    def remaining_percentage(self) -> float:
        """Calculate remaining as percentage."""
        if self.max_quota <= 0:
            return 0.0
        return self.remaining / self.max_quota

    def to_dict(self) -> dict:
        return {
            "subscription_id": self.subscription_id,
            "current_usage": self.current_usage,
            "max_quota": self.max_quota,
            "remaining": self.remaining,
            "status": self.status.value,
            "reset_times": {k: v.isoformat() for k, v in self.reset_times.items()},
            "last_updated": self.last_updated.isoformat(),
            "data_source": self.data_source,
            "confidence": self.confidence,
            "trust_level": self.trust_level.value,
        }

    @classmethod
    def from_dict(cls, data: dict) -> QuotaInfo:
        reset_times = {}
        for k, v in (data.get("reset_times") or {}).items():
            if isinstance(v, str):
                reset_times[k] = datetime.fromisoformat(v)
            else:
                reset_times[k] = v

        return cls(
            subscription_id=data["subscription_id"],
            current_usage=data.get("current_usage", 0.0),
            max_quota=data.get("max_quota", 0.0),
            remaining=data.get("remaining", 0.0),
            status=QuotaStatus(data.get("status", "unknown")),
            reset_times=reset_times,
            last_updated=datetime.fromisoformat(data["last_updated"]) if data.get("last_updated") else datetime.now(timezone.utc),
            data_source=data.get("data_source", "unknown"),
            confidence=data.get("confidence", 0.0),
            trust_level=TrustLevel(data.get("trust_level", "unknown")),
        )


TREND_HISTORY_SIZE = 10  # number of readings to keep per subscription


class QuotaMonitor:
    """Monitor quota and rate limits for subscriptions."""

    def __init__(self):
        self._quotas: dict[str, QuotaInfo] = {}
        self._subscription_usage: dict[str, PollingMode] = {}
        # trend history: subscription_id -> list of (timestamp, remaining) tuples
        self._history: dict[str, list[tuple[datetime, float]]] = {}
        # error counters: subscription_id -> consecutive error count
        self._error_counts: dict[str, int] = {}
        # last sync times: subscription_id -> datetime of last successful sync
        self._last_sync: dict[str, datetime] = {}
        self._lock = threading.Lock()
        self._callbacks: list[Callable[[QuotaInfo], None]] = []
        self._load_cache()

    def _load_cache(self) -> None:
        """Load cached quota data."""
        if QUOTA_CACHE.exists():
            try:
                data = json.loads(QUOTA_CACHE.read_text(encoding="utf-8"))
                for qdata in data.get("quotas", []):
                    q = QuotaInfo.from_dict(qdata)
                    self._quotas[q.subscription_id] = q
            except Exception:
                pass

    def _save_cache(self) -> None:
        """Save quota data to cache."""
        QUOTA_CACHE.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "quotas": [q.to_dict() for q in self._quotas.values()],
        }
        QUOTA_CACHE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def update_quota(
        self,
        subscription_id: str,
        current_usage: float,
        max_quota: float,
        remaining: float | None = None,
        reset_times: dict[str, datetime] | None = None,
        data_source: str = "manual",
        confidence: float = 1.0,
        trust_level: TrustLevel = TrustLevel.UNKNOWN,
    ) -> QuotaInfo:
        """Update quota information for a subscription."""
        with self._lock:
            if remaining is None:
                remaining = max(0, max_quota - current_usage)

            # Determine status
            if max_quota > 0:
                remaining_pct = remaining / max_quota
                if remaining_pct <= QUOTA_CRITICAL_THRESHOLD:
                    status = QuotaStatus.CRITICAL
                elif remaining_pct <= QUOTA_WARNING_THRESHOLD:
                    status = QuotaStatus.WARNING
                else:
                    status = QuotaStatus.OK
            else:
                status = QuotaStatus.UNKNOWN

            quota = QuotaInfo(
                subscription_id=subscription_id,
                current_usage=current_usage,
                max_quota=max_quota,
                remaining=remaining,
                status=status,
                reset_times=reset_times or {},
                last_updated=datetime.now(timezone.utc),
                data_source=data_source,
                confidence=confidence,
                trust_level=trust_level,
            )

            self._quotas[subscription_id] = quota

            # Update trend history
            history = self._history.setdefault(subscription_id, [])
            history.append((quota.last_updated, quota.remaining))
            if len(history) > TREND_HISTORY_SIZE:
                self._history[subscription_id] = history[-TREND_HISTORY_SIZE:]

            self._save_cache()

            # Notify callbacks
            for cb in self._callbacks:
                try:
                    cb(quota)
                except Exception as exc:
                    logger.debug("Quota callback failed: %s", exc)

            return quota

    def get_quota(self, subscription_id: str) -> QuotaInfo | None:
        """Get quota info for a subscription."""
        return self._quotas.get(subscription_id)

    def get_all_quotas(self) -> list[QuotaInfo]:
        """Get all quota info."""
        return list(self._quotas.values())

    def get_quotas_by_status(self, status: QuotaStatus) -> list[QuotaInfo]:
        """Get quotas by status."""
        return [q for q in self._quotas.values() if q.status == status]

    def set_subscription_usage_mode(self, subscription_id: str, mode: PollingMode) -> None:
        """Set the polling mode for a subscription based on usage."""
        self._subscription_usage[subscription_id] = mode

    def get_polling_interval(self, subscription_id: str, provider_id: str = "") -> int:
        """Get the appropriate polling interval for a subscription.

        Priority: provider override > quota-status-based > usage-mode-based.
        """
        # Check current quota status first (overrides everything except provider config)
        quota = self._quotas.get(subscription_id)
        if quota:
            if quota.status == QuotaStatus.CRITICAL:
                return POLL_INTERVALS[PollingMode.ERROR]
            elif quota.status == QuotaStatus.WARNING:
                return POLL_INTERVALS[PollingMode.WARNING]

        # Check provider-specific override
        if provider_id:
            try:
                from .registry import ProviderRegistry
                provider = ProviderRegistry().get(provider_id)
                if provider and provider.polling_interval_seconds > 0:
                    return provider.polling_interval_seconds
            except Exception as exc:
                logger.debug("Provider polling interval lookup failed: %s", exc)

        # Fall back to usage mode
        mode = self._subscription_usage.get(subscription_id, PollingMode.PASSIVE)
        return POLL_INTERVALS[mode]

    def get_trend(self, subscription_id: str) -> str:
        """Return a trend indicator for a subscription's quota remaining.

        Returns '↑' (increasing), '↓' (decreasing), '→' (stable), or '' (unknown).
        Uses the last two history entries for comparison.
        """
        history = self._history.get(subscription_id, [])
        if len(history) < 2:
            return ""
        _, prev = history[-2]
        _, curr = history[-1]
        diff = curr - prev
        if diff > 0.5:
            return "↑"
        elif diff < -0.5:
            return "↓"
        return "→"

    def set_provider_polling_interval(self, provider_id: str, seconds: int) -> bool:
        """Set a custom polling interval for a provider (persisted in registry).

        Returns True on success, False if provider not found.
        """
        try:
            from .registry import ProviderRegistry
            registry = ProviderRegistry()
            provider = registry.get(provider_id)
            if not provider:
                return False
            provider.polling_interval_seconds = seconds
            registry.update(provider)
            return True
        except Exception:
            return False

    def register_callback(self, callback: Callable[[QuotaInfo], None]) -> None:
        """Register a callback for quota changes."""
        self._callbacks.append(callback)

    def get_error_count(self, subscription_id: str) -> int:
        """Return the consecutive sync error count for a subscription."""
        return self._error_counts.get(subscription_id, 0)

    def get_last_sync(self, subscription_id: str) -> datetime | None:
        """Return the datetime of the last successful sync for a subscription."""
        return self._last_sync.get(subscription_id)

    def sync_subscription(self, subscription_id: str, provider_id: str) -> QuotaInfo | None:
        """Sync quota for one subscription via the provider adapter.

        Fetches the API key from the CredentialStore, calls the adapter,
        updates the quota cache, and logs a QUOTA_SYNCED audit event.
        Returns the updated QuotaInfo, or None if no adapter is available.
        """
        try:
            from .providers import sync_quota_for_subscription
            from .policy import AuditLogger, EventType, EventSeverity
            result = sync_quota_for_subscription(subscription_id, provider_id)
            if result:
                # Reset error counter on success
                self._error_counts[subscription_id] = 0
                self._last_sync[subscription_id] = datetime.now(timezone.utc)
                AuditLogger().log(
                    event_type=EventType.QUOTA_SYNCED,
                    entity_type="subscription",
                    entity_id=subscription_id,
                    message=(
                        f"Quota synced for {subscription_id}: "
                        f"{result.remaining:.1f} remaining "
                        f"(source={result.data_source}, "
                        f"trust={result.trust_level.value})"
                    ),
                    severity=EventSeverity.INFO,
                )
            else:
                # Increment error counter and apply aggressive backoff
                self._error_counts[subscription_id] = self._error_counts.get(subscription_id, 0) + 1
                err_count = self._error_counts[subscription_id]
                # Exponential backoff via polling mode: 3+ errors → ERROR mode
                if err_count >= 3:
                    self.set_subscription_usage_mode(subscription_id, PollingMode.ERROR)
            return result
        except Exception:
            self._error_counts[subscription_id] = self._error_counts.get(subscription_id, 0) + 1
            if self._error_counts[subscription_id] >= 3:
                self.set_subscription_usage_mode(subscription_id, PollingMode.ERROR)
            return None

    def sync_all(self, subscriptions: "list | None" = None) -> list[QuotaInfo]:
        """Sync quota for all subscriptions (or a given list).

        Expects each item to be a Subscription with .id and .provider_id,
        or a (subscription_id, provider_id) tuple.
        Returns list of updated QuotaInfo objects.
        """
        from .registry import SubscriptionRegistry
        if subscriptions is None:
            subscriptions = SubscriptionRegistry().list_all()
        results = []
        for sub in subscriptions:
            if hasattr(sub, "id"):
                result = self.sync_subscription(sub.id, sub.provider_id)
            else:
                result = self.sync_subscription(sub[0], sub[1])
            if result:
                results.append(result)
        return results

    def simulate_usage(self, subscription_id: str, amount: float) -> QuotaInfo | None:
        """Simulate usage for testing purposes."""
        quota = self._quotas.get(subscription_id)
        if not quota:
            return None

        new_usage = quota.current_usage + amount
        new_remaining = max(0, quota.remaining - amount)

        return self.update_quota(
            subscription_id=subscription_id,
            current_usage=new_usage,
            max_quota=quota.max_quota,
            remaining=new_remaining,
            reset_times=quota.reset_times,
            data_source="simulated",
            confidence=quota.confidence,
        )


# Global quota monitor instance
_quota_monitor: QuotaMonitor | None = None
_quota_monitor_lock = threading.Lock()


def get_quota_monitor() -> QuotaMonitor:
    """Get the global quota monitor instance."""
    global _quota_monitor
    if _quota_monitor is None:
        with _quota_monitor_lock:
            if _quota_monitor is None:
                _quota_monitor = QuotaMonitor()
    return _quota_monitor


def get_next_reset_time(quota: QuotaInfo) -> datetime | None:
    """Get the next reset time from quota info."""
    if not quota.reset_times:
        return None

    now = datetime.now(timezone.utc)
    next_reset = None

    for name, reset_time in quota.reset_times.items():
        # Make sure reset_time is timezone-aware
        if reset_time.tzinfo is None:
            reset_time = reset_time.replace(tzinfo=timezone.utc)

        if reset_time > now:
            if next_reset is None or reset_time < next_reset:
                next_reset = reset_time

    return next_reset


def _get_berlin_tz():
    """Return Europe/Berlin timezone (DST-aware)."""
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Berlin")
    except ImportError:
        from datetime import timedelta, timezone as _timezone
        return _timezone(timedelta(hours=1))


def convert_to_local_time(dt: datetime, tz_name: str = "Europe/Berlin") -> datetime:
    """Convert a UTC datetime to local time (default: Europe/Berlin, DST-aware)."""
    if dt is None:
        return dt
    try:
        from zoneinfo import ZoneInfo
        local_tz = ZoneInfo(tz_name)
    except ImportError:
        local_tz = _get_berlin_tz()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(local_tz)


def convert_to_utc(dt: datetime) -> datetime:
    """Convert a local datetime to UTC. Naive datetimes are assumed to be UTC."""
    if dt is None:
        return dt
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_reset_time_berlin(reset_time: datetime | None) -> str:
    """Format reset time in Europe/Berlin timezone (respects DST)."""
    if reset_time is None:
        return "N/A"
    berlin_time = convert_to_local_time(reset_time)
    return berlin_time.strftime("%Y-%m-%d %H:%M:%S (Berlin)")
