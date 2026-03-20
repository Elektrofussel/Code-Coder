"""AI Control Center - Credential Store for secure API key management."""
from __future__ import annotations

import json
import os
import stat
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any


class CredentialType(Enum):
    API_KEY = "api_key"
    OAUTH = "oauth"
    SESSION = "session"
    TOKEN = "token"


class CredentialStatus(Enum):
    UNTESTED = "untested"
    VALID = "valid"
    INVALID = "invalid"
    EXPIRED = "expired"
    UNKNOWN = "unknown"


SECRETS_FILE = Path.home() / ".coder" / "control_center" / "secrets.json"


@dataclass
class Credential:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    credential_type: CredentialType = CredentialType.API_KEY
    # The actual secret value - never logged, never shown fully in UI
    secret_value: str = ""
    subscription_id: str = ""
    provider_id: str = ""
    status: CredentialStatus = CredentialStatus.UNTESTED
    last_validated: datetime | None = None
    expires_at: datetime | None = None
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    notes: str = ""

    def masked_value(self) -> str:
        """Return a masked version safe for display."""
        if not self.secret_value:
            return "(leer)"
        if len(self.secret_value) <= 8:
            return "***"
        return self.secret_value[:4] + "***" + self.secret_value[-4:]

    def is_set(self) -> bool:
        return bool(self.secret_value and self.secret_value.strip())

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "credential_type": self.credential_type.value,
            "secret_value": self.secret_value,
            "subscription_id": self.subscription_id,
            "provider_id": self.provider_id,
            "status": self.status.value,
            "last_validated": self.last_validated.isoformat() if self.last_validated else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Credential":
        return cls(
            id=data.get("id", str(uuid.uuid4())),
            name=data.get("name", ""),
            credential_type=CredentialType(data.get("credential_type", "api_key")),
            secret_value=data.get("secret_value", ""),
            subscription_id=data.get("subscription_id", ""),
            provider_id=data.get("provider_id", ""),
            status=CredentialStatus(data.get("status", "untested")),
            last_validated=datetime.fromisoformat(data["last_validated"]) if data.get("last_validated") else None,
            expires_at=datetime.fromisoformat(data["expires_at"]) if data.get("expires_at") else None,
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else datetime.now(),
            updated_at=datetime.fromisoformat(data["updated_at"]) if data.get("updated_at") else datetime.now(),
            notes=data.get("notes", ""),
        )


class CredentialStore:
    """Secure store for credentials. Stores secrets in a chmod-600 file."""

    def __init__(self):
        self._credentials: dict[str, Credential] = {}
        self._load()

    def _load(self) -> None:
        if SECRETS_FILE.exists():
            try:
                data = json.loads(SECRETS_FILE.read_text(encoding="utf-8"))
                for cdata in data.get("credentials", []):
                    c = Credential.from_dict(cdata)
                    self._credentials[c.id] = c
            except Exception:
                pass

    def _save(self) -> None:
        SECRETS_FILE.parent.mkdir(parents=True, exist_ok=True)
        data = {"credentials": [c.to_dict() for c in self._credentials.values()]}
        SECRETS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        # chmod 600 - owner read/write only
        try:
            os.chmod(SECRETS_FILE, stat.S_IRUSR | stat.S_IWUSR)
        except Exception:
            pass

    def _audit(self, event_type_name: str, cred: "Credential", message: str) -> None:
        """Log a credential audit event."""
        try:
            from .policy import AuditLogger, EventType, EventSeverity
            AuditLogger().log(
                event_type=EventType[event_type_name],
                entity_type="credential",
                entity_id=cred.id,
                entity_name=cred.name,
                message=message,
                severity=EventSeverity.INFO,
                details={
                    "provider_id": cred.provider_id,
                    "subscription_id": cred.subscription_id,
                    "credential_type": cred.credential_type.value,
                },
            )
        except Exception:
            pass

    def create_secret(self, name: str, secret_value: str, credential_type: CredentialType = CredentialType.API_KEY,
                      subscription_id: str = "", provider_id: str = "", notes: str = "") -> Credential:
        cred = Credential(
            name=name,
            credential_type=credential_type,
            secret_value=secret_value,
            subscription_id=subscription_id,
            provider_id=provider_id,
            notes=notes,
            status=CredentialStatus.UNTESTED,
        )
        self._credentials[cred.id] = cred
        self._save()
        self._audit("CREDENTIAL_SET", cred, f"Credential '{name}' erstellt für provider '{provider_id}'")
        return cred

    def update_secret(self, credential_id: str, secret_value: str | None = None,
                      status: CredentialStatus | None = None, **kwargs) -> Credential | None:
        cred = self._credentials.get(credential_id)
        if not cred:
            return None
        old_status = cred.status
        if secret_value is not None:
            cred.secret_value = secret_value
            cred.status = CredentialStatus.UNTESTED
        if status is not None:
            cred.status = status
        for k, v in kwargs.items():
            if hasattr(cred, k):
                setattr(cred, k, v)
        cred.updated_at = datetime.now()
        self._save()
        if secret_value is not None:
            self._audit("CREDENTIAL_SET", cred, f"Credential '{cred.name}' geändert (provider: '{cred.provider_id}')")
        return cred

    def delete_secret(self, credential_id: str) -> bool:
        cred = self._credentials.get(credential_id)
        if cred:
            self._audit("CREDENTIAL_FAILED", cred, f"Credential '{cred.name}' gelöscht (provider: '{cred.provider_id}')")
            del self._credentials[credential_id]
            self._save()
            return True
        return False

    def get_secret(self, credential_id: str) -> Credential | None:
        return self._credentials.get(credential_id)

    def get_by_subscription(self, subscription_id: str) -> Credential | None:
        for c in self._credentials.values():
            if c.subscription_id == subscription_id:
                return c
        return None

    def get_by_provider(self, provider_id: str) -> list[Credential]:
        return [c for c in self._credentials.values() if c.provider_id == provider_id]

    def list_all(self) -> list[Credential]:
        return list(self._credentials.values())

    def validate_secret(self, credential_id: str) -> CredentialStatus:
        """Basic validation: check that secret_value is non-empty."""
        cred = self._credentials.get(credential_id)
        if not cred:
            return CredentialStatus.UNKNOWN
        if cred.is_set():
            new_status = CredentialStatus.VALID
        else:
            new_status = CredentialStatus.INVALID
        cred.status = new_status
        cred.last_validated = datetime.now()
        self._save()
        return new_status


_credential_store: CredentialStore | None = None


def get_credential_store() -> CredentialStore:
    global _credential_store
    if _credential_store is None:
        _credential_store = CredentialStore()
    return _credential_store
