"""AI Control Center - Provider Adapters for Quota Sync.

Each adapter implements the standard interface:
- get_quota()        -> ProviderQuotaData
- get_rate_limits()  -> dict
- get_reset_times()  -> dict[str, datetime]
- get_usage()        -> dict

Real API calls are attempted where endpoints exist; graceful fallback
to TrustLevel.ESTIMATED when unavailable.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from .quota import TrustLevel


# ---------------------------------------------------------------------------
# Data structure returned by all adapters
# ---------------------------------------------------------------------------

@dataclass
class ProviderQuotaData:
    """Quota data returned by a provider adapter."""
    used: float = 0.0
    remaining: float = 0.0
    limit: float = 0.0
    reset_at: datetime | None = None
    quota_type: str = "unknown"       # 5h / weekly / monthly / unlimited
    source: str = "estimated"         # api / error / estimated / derived
    trust_level: TrustLevel = TrustLevel.UNKNOWN
    rate_limits: dict[str, Any] = field(default_factory=dict)
    usage: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    error: str = ""


# ---------------------------------------------------------------------------
# Base adapter
# ---------------------------------------------------------------------------

class BaseProviderAdapter(ABC):
    """Abstract base for all provider adapters."""

    provider_id: str = ""

    def __init__(self, api_key: str = ""):
        self.api_key = api_key

    @abstractmethod
    def get_quota(self) -> ProviderQuotaData:
        """Fetch current quota information."""
        ...

    def get_rate_limits(self) -> dict[str, Any]:
        """Fetch current rate limits."""
        return {}

    def get_reset_times(self) -> dict[str, datetime]:
        """Fetch quota reset times."""
        return {}

    def get_usage(self) -> dict[str, Any]:
        """Fetch current usage statistics."""
        return {}

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _fetch_json(self, url: str, headers: dict | None = None, timeout: int = 5) -> dict:
        """Perform a GET request and return parsed JSON. Raises on error."""
        import urllib.request
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())

    def _no_key(self, quota_type: str = "unknown") -> ProviderQuotaData:
        return ProviderQuotaData(
            quota_type=quota_type,
            source="error",
            trust_level=TrustLevel.UNKNOWN,
            error="no_api_key",
        )

    def _api_error(self, quota_type: str, exc: Exception) -> ProviderQuotaData:
        return ProviderQuotaData(
            quota_type=quota_type,
            source="error",
            trust_level=TrustLevel.UNKNOWN,
            error=str(exc),
        )


# ---------------------------------------------------------------------------
# Anthropic / Claude
# ---------------------------------------------------------------------------

class ClaudeAdapter(BaseProviderAdapter):
    """Adapter for Anthropic / Claude.

    Claude Pro uses a 5-hour rolling usage window. There is no public
    standalone quota endpoint; quota data arrives in response headers
    (x-ratelimit-remaining-requests, x-ratelimit-remaining-tokens) on
    each API call. Without a live call we return TrustLevel.DERIVED and
    document the header fields that callers should cache.
    """
    provider_id = "anthropic"
    QUOTA_TYPE = "5h"

    def get_quota(self) -> ProviderQuotaData:
        if not self.api_key:
            return self._no_key(self.QUOTA_TYPE)
        # No standalone quota endpoint – data lives in response headers.
        return ProviderQuotaData(
            quota_type=self.QUOTA_TYPE,
            source="derived",
            trust_level=TrustLevel.DERIVED,
            usage={
                "note": (
                    "Quota visible in response headers: "
                    "x-ratelimit-remaining-requests, x-ratelimit-remaining-tokens"
                )
            },
        )

    def get_rate_limits(self) -> dict[str, Any]:
        return {
            "requests_per_minute": 50,
            "tokens_per_minute": 40000,
            "source": "official_docs",
        }

    def get_reset_times(self) -> dict[str, datetime]:
        # Rolling 5-hour window – no fixed reset time
        return {}


# ---------------------------------------------------------------------------
# MiniMax
# ---------------------------------------------------------------------------

class MiniMaxAdapter(BaseProviderAdapter):
    """Adapter for MiniMax API quota."""
    provider_id = "minimax"
    QUOTA_TYPE = "monthly"
    API_BASE = "https://api.minimax.io"

    def get_quota(self) -> ProviderQuotaData:
        if not self.api_key:
            return self._no_key(self.QUOTA_TYPE)
        try:
            data = self._fetch_json(
                f"{self.API_BASE}/v1/account/balance",
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            balance = data.get("balance", {})
            remaining = float(balance.get("available", 0))
            total = float(balance.get("total", 0))
            return ProviderQuotaData(
                used=total - remaining,
                remaining=remaining,
                limit=total,
                quota_type=self.QUOTA_TYPE,
                source="api",
                trust_level=TrustLevel.API,
                raw=data,
            )
        except Exception as exc:
            return self._api_error(self.QUOTA_TYPE, exc)


# ---------------------------------------------------------------------------
# z.ai / GLM (BigModel)
# ---------------------------------------------------------------------------

class ZAIAdapter(BaseProviderAdapter):
    """Adapter for z.ai / GLM (BigModel) quota."""
    provider_id = "zai"
    QUOTA_TYPE = "monthly"
    API_BASE = "https://open.bigmodel.cn/api/paas/v4"

    def get_quota(self) -> ProviderQuotaData:
        if not self.api_key:
            return self._no_key(self.QUOTA_TYPE)
        try:
            data = self._fetch_json(
                f"{self.API_BASE}/user/balance",
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            balance = data.get("data", {})
            remaining = float(balance.get("available_tokens", 0))
            total = float(balance.get("total_tokens", 0))
            return ProviderQuotaData(
                used=total - remaining,
                remaining=remaining,
                limit=total,
                quota_type=self.QUOTA_TYPE,
                source="api",
                trust_level=TrustLevel.API,
                raw=data,
            )
        except Exception as exc:
            return self._api_error(self.QUOTA_TYPE, exc)


# ---------------------------------------------------------------------------
# Kimi / Moonshot
# ---------------------------------------------------------------------------

class KimiAdapter(BaseProviderAdapter):
    """Adapter for Moonshot / Kimi quota."""
    provider_id = "kimi"
    QUOTA_TYPE = "monthly"
    API_BASE = "https://api.moonshot.cn/v1"

    def get_quota(self) -> ProviderQuotaData:
        if not self.api_key:
            return self._no_key(self.QUOTA_TYPE)
        try:
            data = self._fetch_json(
                f"{self.API_BASE}/users/me/balance",
                headers={"Authorization": f"Bearer {self.api_key}"},
            )
            info = data.get("data", {})
            available = float(info.get("available_balance", 0))
            cash = float(info.get("cash_balance", 0))
            voucher = float(info.get("voucher_balance", 0))
            total = cash + voucher
            return ProviderQuotaData(
                used=max(0.0, total - available),
                remaining=available,
                limit=total,
                quota_type=self.QUOTA_TYPE,
                source="api",
                trust_level=TrustLevel.API,
                raw=data,
            )
        except Exception as exc:
            return self._api_error(self.QUOTA_TYPE, exc)


# ---------------------------------------------------------------------------
# OpenAI (optional)
# ---------------------------------------------------------------------------

class OpenAIAdapter(BaseProviderAdapter):
    """Adapter for OpenAI quota.

    OpenAI's billing/usage API requires a special org-scoped key and is not
    generally accessible. No quota data is available without that scope.
    Clearly labeled NO_TELEMETRY so the UI never shows misleading estimates.
    """
    provider_id = "openai"
    QUOTA_TYPE = "monthly"
    NO_TELEMETRY_REASON = (
        "OpenAI billing API requires special org-scoped key. "
        "Check https://platform.openai.com/usage for accurate quota."
    )

    def get_quota(self) -> ProviderQuotaData:
        if not self.api_key:
            return self._no_key(self.QUOTA_TYPE)
        return ProviderQuotaData(
            quota_type=self.QUOTA_TYPE,
            source="no_telemetry",
            trust_level=TrustLevel.UNKNOWN,
            usage={"note": self.NO_TELEMETRY_REASON},
            error="no_telemetry",
        )


# ---------------------------------------------------------------------------
# Google Gemini (optional)
# ---------------------------------------------------------------------------

class GeminiAdapter(BaseProviderAdapter):
    """Adapter for Google Gemini.

    No public quota API exists for Gemini API keys. Free tier limits are
    documented but not queryable. Labeled NO_TELEMETRY to prevent misleading
    estimates in the UI.
    """
    provider_id = "gemini"
    QUOTA_TYPE = "daily"
    NO_TELEMETRY_REASON = (
        "Google Gemini has no public quota API. "
        "Check https://aistudio.google.com for usage information."
    )

    def get_quota(self) -> ProviderQuotaData:
        if not self.api_key:
            return self._no_key(self.QUOTA_TYPE)
        return ProviderQuotaData(
            quota_type=self.QUOTA_TYPE,
            source="no_telemetry",
            trust_level=TrustLevel.UNKNOWN,
            usage={"note": self.NO_TELEMETRY_REASON},
            error="no_telemetry",
        )


# ---------------------------------------------------------------------------
# xAI Grok (managed only)
# ---------------------------------------------------------------------------

class GrokAdapter(BaseProviderAdapter):
    """Adapter for xAI Grok (MANAGED_ONLY – no quota sync possible).

    xAI does not expose a quota/billing API. Grok is managed only and
    cannot be auto-routed. Labeled NO_TELEMETRY explicitly.
    """
    provider_id = "grok"
    QUOTA_TYPE = "unknown"
    NO_TELEMETRY_REASON = (
        "xAI Grok does not expose a quota/billing API. "
        "Quota sync is not possible for this provider."
    )

    def get_quota(self) -> ProviderQuotaData:
        if not self.api_key:
            return self._no_key(self.QUOTA_TYPE)
        return ProviderQuotaData(
            quota_type=self.QUOTA_TYPE,
            source="no_telemetry",
            trust_level=TrustLevel.UNKNOWN,
            usage={"note": self.NO_TELEMETRY_REASON},
            error="no_telemetry",
        )


# ---------------------------------------------------------------------------
# Registry & factory
# ---------------------------------------------------------------------------

ADAPTER_REGISTRY: dict[str, type[BaseProviderAdapter]] = {
    "anthropic": ClaudeAdapter,
    "minimax": MiniMaxAdapter,
    "zai": ZAIAdapter,
    "kimi": KimiAdapter,
    "openai": OpenAIAdapter,
    "gemini": GeminiAdapter,
    "grok": GrokAdapter,
}


def get_adapter(provider_id: str, api_key: str = "") -> BaseProviderAdapter | None:
    """Return a provider adapter for the given provider ID, or None if unknown."""
    cls = ADAPTER_REGISTRY.get(provider_id)
    return cls(api_key=api_key) if cls else None


def sync_quota_for_subscription(subscription_id: str, provider_id: str) -> "Any | None":
    """Sync quota for a subscription using the matching adapter.

    Looks up the API key from the CredentialStore, calls the adapter,
    and updates the QuotaMonitor. Returns the updated QuotaInfo or None.
    """
    from .credentials import get_credential_store
    from .quota import get_quota_monitor

    # Resolve API key
    store = get_credential_store()
    credentials = store.get_by_provider(provider_id)
    api_key = credentials[0].secret_value if credentials else ""

    adapter = get_adapter(provider_id, api_key=api_key)
    if not adapter:
        return None

    quota_data = adapter.get_quota()
    reset_times = adapter.get_reset_times()

    monitor = get_quota_monitor()
    confidence = (
        1.0 if quota_data.trust_level in (TrustLevel.OFFICIAL, TrustLevel.API) else 0.5
    )
    return monitor.update_quota(
        subscription_id=subscription_id,
        current_usage=quota_data.used,
        max_quota=quota_data.limit,
        remaining=quota_data.remaining,
        reset_times=reset_times,
        data_source=quota_data.source,
        confidence=confidence,
        trust_level=quota_data.trust_level,
    )
