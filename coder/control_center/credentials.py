"""AI Control Center - Credential Store for secure API key management.

Secrets are encrypted at rest using Fernet (AES-128-CBC + HMAC-SHA256).
The master key is resolved in this order:
  1. Environment variable CODE_CODER_SECRET_KEY (base64-encoded 32-byte key)
  2. File ~/.coder/control_center/master.key (auto-generated if missing)
"""
from __future__ import annotations

import fcntl
import json
import logging
import os
import stat
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Iterator

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)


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
MASTER_KEY_FILE = Path.home() / ".coder" / "control_center" / "master.key"

# Marker prefix for encrypted values
_ENCRYPTED_PREFIX = "enc:v1:"
_credential_store_lock = threading.Lock()
_credential_payload_lock = threading.Lock()
_credential_payload_cache: dict[str, tuple[int | None, dict[str, Any]]] = {}


class CredentialDecryptionError(RuntimeError):
    """Raised when an encrypted credential cannot be decrypted with the current master key."""


_LOCK_FILE = Path.home() / ".coder" / "control_center" / ".secrets.lock"


@contextmanager
def _file_lock(exclusive: bool = False) -> Iterator[None]:
    """Cross-process file lock for secrets.json using fcntl.flock().

    Uses a separate .secrets.lock file so we don't interfere with the
    JSON file itself. Shared lock for reads, exclusive for writes.
    """
    _LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    lock_fd = os.open(str(_LOCK_FILE), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        op = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
        fcntl.flock(lock_fd, op)
        yield
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def _cache_key(path: Path) -> str:
    return str(path)


def _path_mtime_ns(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


def _read_cached_credentials_payload() -> dict[str, Any]:
    key = _cache_key(SECRETS_FILE)
    mtime = _path_mtime_ns(SECRETS_FILE)
    with _credential_payload_lock:
        cached = _credential_payload_cache.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
    with _file_lock(exclusive=False):
        if SECRETS_FILE.exists():
            data = json.loads(SECRETS_FILE.read_text(encoding="utf-8"))
        else:
            data = {"credentials": []}
    with _credential_payload_lock:
        _credential_payload_cache[key] = (_path_mtime_ns(SECRETS_FILE), data)
    return data


def _write_cached_credentials_payload(data: dict[str, Any]) -> None:
    SECRETS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(exclusive=True):
        SECRETS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    with _credential_payload_lock:
        _credential_payload_cache[_cache_key(SECRETS_FILE)] = (_path_mtime_ns(SECRETS_FILE), data)


# ---------------------------------------------------------------------------
# Master Key Management
# ---------------------------------------------------------------------------

def _get_or_create_master_key() -> bytes:
    """Resolve the Fernet master key.

    Priority:
      1. CODE_CODER_SECRET_KEY env var (must be valid Fernet key, i.e. url-safe
         base64 of 32 bytes)
      2. ~/.coder/control_center/master.key (auto-generated on first use)
    """
    env_key = os.environ.get("CODE_CODER_SECRET_KEY")
    if env_key:
        # Validate that it's a usable Fernet key
        try:
            Fernet(env_key.encode())
            return env_key.encode()
        except (ValueError, InvalidToken):
            logger.warning("CODE_CODER_SECRET_KEY is not a valid Fernet key – falling back to file.")

    if MASTER_KEY_FILE.exists():
        key = MASTER_KEY_FILE.read_text(encoding="utf-8").strip().encode()
        try:
            Fernet(key)
            return key
        except (ValueError, InvalidToken):
            logger.warning("master.key is corrupt – regenerating.")

    # Generate new key
    key = Fernet.generate_key()
    MASTER_KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    MASTER_KEY_FILE.write_text(key.decode(), encoding="utf-8")
    try:
        os.chmod(MASTER_KEY_FILE, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    logger.info("Generated new master key at %s", MASTER_KEY_FILE)
    return key


def _get_fernet() -> Fernet:
    """Return a Fernet instance using the current master key."""
    return Fernet(_get_or_create_master_key())


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a secret value. Returns a prefixed string safe for JSON storage."""
    if not plaintext:
        return ""
    token = _get_fernet().encrypt(plaintext.encode("utf-8"))
    return _ENCRYPTED_PREFIX + token.decode("ascii")


def decrypt_secret(stored: str) -> str:
    """Decrypt a stored secret value.

    Handles both encrypted (prefixed) and legacy plaintext values.
    """
    if not stored:
        return ""
    if not stored.startswith(_ENCRYPTED_PREFIX):
        # Legacy plaintext – return as-is (will be migrated on next save)
        return stored
    token = stored[len(_ENCRYPTED_PREFIX):].encode("ascii")
    try:
        return _get_fernet().decrypt(token).decode("utf-8")
    except InvalidToken as exc:
        logger.error("Failed to decrypt secret – invalid token or wrong key.")
        raise CredentialDecryptionError(
            "Secret could not be decrypted. The master key is missing, replaced, or the token is corrupted."
        ) from exc


@dataclass
class Credential:
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    name: str = ""
    credential_type: CredentialType = CredentialType.API_KEY
    # The actual secret value (plaintext in memory, encrypted on disk)
    secret_value: str = ""
    subscription_id: str = ""
    provider_id: str = ""
    status: CredentialStatus = CredentialStatus.UNTESTED
    last_validated: datetime | None = None
    validation_error: str = ""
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
        """Serialize to dict. secret_value is encrypted for safe storage."""
        return {
            "id": self.id,
            "name": self.name,
            "credential_type": self.credential_type.value,
            "secret_value": encrypt_secret(self.secret_value),
            "subscription_id": self.subscription_id,
            "provider_id": self.provider_id,
            "status": self.status.value,
            "last_validated": self.last_validated.isoformat() if self.last_validated else None,
            "validation_error": self.validation_error,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Credential":
        """Deserialize from dict. Handles both encrypted and legacy plaintext values."""
        raw_secret = data.get("secret_value", "")
        decryption_error = ""
        secret_value = ""
        try:
            secret_value = decrypt_secret(raw_secret)
        except CredentialDecryptionError as exc:
            decryption_error = str(exc)
        status_value = data.get("status", "untested")
        validation_error = data.get("validation_error", "")
        if decryption_error:
            status_value = CredentialStatus.INVALID.value
            validation_error = (
                f"{validation_error} | {decryption_error}".strip(" |")
            )
        return cls(
            id=data.get("id", str(uuid.uuid4())),
            name=data.get("name", ""),
            credential_type=CredentialType(data.get("credential_type", "api_key")),
            secret_value=secret_value,
            subscription_id=data.get("subscription_id", ""),
            provider_id=data.get("provider_id", ""),
            status=CredentialStatus(status_value),
            last_validated=datetime.fromisoformat(data["last_validated"]) if data.get("last_validated") else None,
            validation_error=validation_error,
            expires_at=datetime.fromisoformat(data["expires_at"]) if data.get("expires_at") else None,
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else datetime.now(),
            updated_at=datetime.fromisoformat(data["updated_at"]) if data.get("updated_at") else datetime.now(),
            notes=data.get("notes", ""),
        )


class CredentialStore:
    """Secure store for credentials.

    Secrets are encrypted with Fernet before writing to disk.
    File permissions are set to chmod 600.
    """

    def __init__(self):
        self._credentials: dict[str, Credential] = {}
        self._load()

    def _load(self) -> None:
        if SECRETS_FILE.exists():
            try:
                data = _read_cached_credentials_payload()
                migrated = False
                for cdata in data.get("credentials", []):
                    raw = cdata.get("secret_value", "")
                    c = Credential.from_dict(cdata)
                    self._credentials[c.id] = c
                    # Detect legacy plaintext values (not encrypted, not empty)
                    if raw and not raw.startswith(_ENCRYPTED_PREFIX):
                        migrated = True
                        logger.info("Migrating unencrypted credential '%s' to encrypted storage.", c.name)
                if migrated:
                    self._save()
                    logger.info("All credentials migrated to encrypted storage.")
            except Exception as exc:
                logger.warning("Failed to load credentials from %s: %s", SECRETS_FILE, exc)

    def _save(self) -> None:
        SECRETS_FILE.parent.mkdir(parents=True, exist_ok=True)
        data = {"credentials": [c.to_dict() for c in self._credentials.values()]}
        _write_cached_credentials_payload(data)
        # chmod 600 - owner read/write only
        try:
            os.chmod(SECRETS_FILE, stat.S_IRUSR | stat.S_IWUSR)
        except OSError:
            pass

    def _audit(self, event_type_name: str, cred: "Credential", message: str,
               severity_name: str = "INFO") -> None:
        """Log a credential audit event."""
        try:
            from .policy import AuditLogger, EventType, EventSeverity
            AuditLogger().log(
                event_type=EventType[event_type_name],
                entity_type="credential",
                entity_id=cred.id,
                entity_name=cred.name,
                message=message,
                severity=EventSeverity[severity_name],
                details={
                    "provider_id": cred.provider_id,
                    "subscription_id": cred.subscription_id,
                    "credential_type": cred.credential_type.value,
                },
                source="credentials",
            )
        except Exception as exc:
            logger.debug("Audit log for credential event failed: %s", exc)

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
        self._audit("CREDENTIAL_CREATED", cred, f"Credential '{name}' created for provider '{provider_id}'")
        return cred

    def update_secret(self, credential_id: str, secret_value: str | None = None,
                      status: CredentialStatus | None = None, **kwargs) -> Credential | None:
        cred = self._credentials.get(credential_id)
        if not cred:
            return None
        if secret_value is not None:
            cred.secret_value = secret_value
            cred.status = CredentialStatus.UNTESTED
            cred.validation_error = ""
        if status is not None:
            cred.status = status
        for k, v in kwargs.items():
            if hasattr(cred, k):
                setattr(cred, k, v)
        cred.updated_at = datetime.now()
        self._save()
        if secret_value is not None:
            self._audit("CREDENTIAL_UPDATED", cred, f"Credential '{cred.name}' updated (provider: '{cred.provider_id}')")
        return cred

    def delete_secret(self, credential_id: str) -> bool:
        cred = self._credentials.get(credential_id)
        if cred:
            self._audit("CREDENTIAL_DELETED", cred,
                        f"Credential '{cred.name}' deleted (provider: '{cred.provider_id}')")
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

    def validate_secret(self, credential_id: str, provider_validate: bool = True) -> CredentialStatus:
        """Validate a credential.

        If provider_validate is True, attempts a real API call via the
        provider adapter. Falls back to basic non-empty check if no
        adapter is available.
        """
        cred = self._credentials.get(credential_id)
        if not cred:
            return CredentialStatus.UNKNOWN

        if not cred.is_set():
            cred.status = CredentialStatus.INVALID
            cred.validation_error = "Secret value is empty"
            cred.last_validated = datetime.now()
            self._save()
            return CredentialStatus.INVALID

        # Try real provider validation
        if provider_validate and cred.provider_id:
            try:
                result = validate_credential_for_provider(cred.provider_id, cred.secret_value)
                cred.status = result["status"]
                cred.validation_error = result.get("error", "")
                cred.last_validated = datetime.now()
                self._save()
                self._audit(
                    "CREDENTIAL_VALIDATED", cred,
                    f"Credential '{cred.name}' validated: {cred.status.value}",
                    severity_name="INFO" if cred.status == CredentialStatus.VALID else "WARNING",
                )
                return cred.status
            except Exception as exc:
                logger.warning("Provider validation failed for %s: %s", cred.provider_id, exc)

        # Fallback: basic non-empty check
        cred.status = CredentialStatus.VALID
        cred.validation_error = ""
        cred.last_validated = datetime.now()
        self._save()
        return CredentialStatus.VALID

    def rotate_secret(self, credential_id: str, new_secret_value: str) -> Credential | None:
        """Rotate a credential's secret value. Resets status to UNTESTED."""
        cred = self._credentials.get(credential_id)
        if not cred:
            return None
        old_provider = cred.provider_id
        cred.secret_value = new_secret_value
        cred.status = CredentialStatus.UNTESTED
        cred.validation_error = ""
        cred.updated_at = datetime.now()
        self._save()
        self._audit("CREDENTIAL_ROTATED", cred,
                     f"Credential '{cred.name}' rotated (provider: '{old_provider}')")
        return cred


# ---------------------------------------------------------------------------
# Provider-specific credential validation
# ---------------------------------------------------------------------------

def validate_credential_for_provider(provider_id: str, api_key: str, model: str = "") -> dict:
    """Validate a credential against its provider's API.

    Returns dict with 'status' (CredentialStatus) and optionally 'error'.
    For minimax, a specific model can be passed to validate that the model
    is available in the current plan (not just that credentials work).
    """
    validators = {
        "anthropic": _validate_anthropic,
        "openai": _validate_openai,
        "openrouter": _validate_openrouter,
        "minimax": lambda key: _validate_minimax(key, model=model),
        "zai": _validate_zai,
        "kimi": _validate_kimi,
        "gemini": _validate_gemini,
        "grok": _validate_grok,
    }
    validator = validators.get(provider_id)
    if not validator:
        return {"status": CredentialStatus.VALID, "error": ""}
    return validator(api_key)


def _http_request(url: str, headers: dict, method: str = "GET",
                  payload: bytes | None = None, timeout: int = 10) -> tuple[int, dict]:
    """Perform an HTTP request and return (status_code, parsed_json)."""
    import urllib.request
    import urllib.error
    req = urllib.request.Request(url, headers=headers, method=method, data=payload)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            response_data = json.loads(e.read().decode())
        except (json.JSONDecodeError, ValueError, UnicodeDecodeError, OSError):
            response_data = {}
        return e.code, response_data
    except (urllib.error.URLError, OSError, ConnectionError) as exc:
        raise ConnectionError(f"Cannot reach {url}: {exc}") from exc


def _validate_anthropic(api_key: str) -> dict:
    """Validate Anthropic API key with a minimal models list call."""
    try:
        status, data = _http_request(
            "https://api.anthropic.com/v1/models",
            headers={
                "x-api-key": api_key,
                "anthropic-version": "2023-06-01",
            },
        )
        if status == 200:
            return {"status": CredentialStatus.VALID, "error": ""}
        if status == 401:
            return {"status": CredentialStatus.INVALID,
                    "error": data.get("error", {}).get("message", "Invalid API key")}
        return {"status": CredentialStatus.UNKNOWN,
                "error": f"Unexpected status {status}"}
    except ConnectionError as e:
        return {"status": CredentialStatus.UNKNOWN, "error": str(e)}


def _validate_openai(api_key: str) -> dict:
    """Validate OpenAI API key with a models list call."""
    try:
        status, data = _http_request(
            "https://api.openai.com/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        if status == 200:
            return {"status": CredentialStatus.VALID, "error": ""}
        if status == 401:
            return {"status": CredentialStatus.INVALID,
                    "error": data.get("error", {}).get("message", "Invalid API key")}
        return {"status": CredentialStatus.UNKNOWN,
                "error": f"Unexpected status {status}"}
    except ConnectionError as e:
        return {"status": CredentialStatus.UNKNOWN, "error": str(e)}


def _validate_openrouter(api_key: str) -> dict:
    """Validate OpenRouter API key with a models list call."""
    try:
        status, data = _http_request(
            "https://openrouter.ai/api/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        if status == 200:
            return {"status": CredentialStatus.VALID, "error": ""}
        if status in (401, 403):
            return {"status": CredentialStatus.INVALID,
                    "error": data.get("error", {}).get("message", "Invalid API key")}
        return {"status": CredentialStatus.UNKNOWN,
                "error": f"Unexpected status {status}"}
    except ConnectionError as e:
        return {"status": CredentialStatus.UNKNOWN, "error": str(e)}


def _validate_minimax(api_key: str, model: str = "MiniMax-M2.7") -> dict:
    """Validate MiniMax API key with a tiny OpenAI-compatible chat request.

    Args:
        api_key: The MiniMax API key.
        model: The specific model to validate access for. If empty, uses MiniMax-M2.7.
               A 400/404 with a model-related error indicates the model is not
               available in the current plan (vs. a credential problem).
    """
    try:
        status, data = _http_request(
            "https://api.minimax.io/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
            payload=json.dumps(
                {
                    "model": model or "MiniMax-M2.7",
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                }
            ).encode("utf-8"),
        )
        if status == 200:
            return {"status": CredentialStatus.VALID, "error": ""}
        if status in (401, 403):
            return {"status": CredentialStatus.INVALID, "error": "Invalid API key"}
        # 400/404 with model in error message → model not in current plan
        if status in (400, 404):
            error_msg = str(data.get("error", {}) or data.get("message", ""))
            if any(kw in error_msg.lower() for kw in ("model", "not found", "not available", "unavailable")):
                return {"status": CredentialStatus.INVALID,
                        "error": f"model '{model}' not included in current plan"}
            return {"status": CredentialStatus.UNKNOWN,
                    "error": f"Unexpected status {status}: {error_msg[:120]}"}
        return {"status": CredentialStatus.UNKNOWN,
                "error": f"Unexpected status {status}"}
    except ConnectionError as e:
        return {"status": CredentialStatus.UNKNOWN, "error": str(e)}


ZAI_CODING_API_BASE = "https://api.z.ai/api/coding/paas/v4"
ZAI_SAFE_DEFAULT_MODEL = "glm-4.7"


def validate_zai_model_access(api_key: str, model: str = ZAI_SAFE_DEFAULT_MODEL) -> dict:
    """Validate z.ai coding-plan access for a specific model."""
    model_name = str(model or ZAI_SAFE_DEFAULT_MODEL).strip() or ZAI_SAFE_DEFAULT_MODEL
    try:
        status, data = _http_request(
            f"{ZAI_CODING_API_BASE}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
            payload=json.dumps(
                {
                    "model": model_name,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                }
            ).encode("utf-8"),
            timeout=12,
        )
        message = str((data.get("error") or {}).get("message") or data.get("message") or "").strip()
        lowered = message.lower()
        model_issue = any(
            marker in lowered
            for marker in (
                "not yet include access",
                "does not include access",
                "model not found",
                "unsupported model",
                "invalid model",
                "model is not available",
            )
        )
        if status == 200:
            return {"status": CredentialStatus.VALID, "error": "", "model_supported": True}
        if status in (401, 403):
            return {
                "status": CredentialStatus.INVALID,
                "error": message or "Invalid API key",
                "model_supported": None,
            }
        if model_issue:
            return {
                "status": CredentialStatus.VALID,
                "error": message or f"Model {model_name} not available for current plan",
                "model_supported": False,
            }
        return {
            "status": CredentialStatus.UNKNOWN,
            "error": message or f"Unexpected status {status}",
            "model_supported": None,
        }
    except ConnectionError as e:
        return {
            "status": CredentialStatus.UNKNOWN,
            "error": str(e),
            "model_supported": None,
        }


def _validate_zai(api_key: str) -> dict:
    """Validate z.ai / GLM API key against the coding-plan endpoint."""
    result = validate_zai_model_access(api_key, ZAI_SAFE_DEFAULT_MODEL)
    return {
        "status": result["status"],
        "error": result.get("error", ""),
    }


def _validate_kimi(api_key: str) -> dict:
    """Validate Kimi / Moonshot API key with a balance check."""
    try:
        status, data = _http_request(
            "https://api.moonshot.cn/v1/users/me/balance",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        if status == 200:
            return {"status": CredentialStatus.VALID, "error": ""}
        if status in (401, 403):
            return {"status": CredentialStatus.INVALID, "error": "Invalid API key"}
        return {"status": CredentialStatus.UNKNOWN,
                "error": f"Unexpected status {status}"}
    except ConnectionError as e:
        return {"status": CredentialStatus.UNKNOWN, "error": str(e)}


def _validate_gemini(api_key: str) -> dict:
    """Validate Gemini API key with a models list call."""
    try:
        status, data = _http_request(
            "https://generativelanguage.googleapis.com/v1/models",
            headers={"x-goog-api-key": api_key},
        )
        if status == 200:
            return {"status": CredentialStatus.VALID, "error": ""}
        if status in (400, 401, 403):
            return {"status": CredentialStatus.INVALID,
                    "error": data.get("error", {}).get("message", "Invalid API key")}
        return {"status": CredentialStatus.UNKNOWN,
                "error": f"Unexpected status {status}"}
    except ConnectionError as e:
        return {"status": CredentialStatus.UNKNOWN, "error": str(e)}


def _validate_grok(api_key: str) -> dict:
    """Validate xAI Grok API key with a models list call."""
    try:
        status, data = _http_request(
            "https://api.x.ai/v1/models",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        if status == 200:
            return {"status": CredentialStatus.VALID, "error": ""}
        if status in (401, 403):
            return {"status": CredentialStatus.INVALID, "error": "Invalid API key"}
        return {"status": CredentialStatus.UNKNOWN,
                "error": f"Unexpected status {status}"}
    except ConnectionError as e:
        return {"status": CredentialStatus.UNKNOWN, "error": str(e)}


_credential_store: CredentialStore | None = None


def get_credential_store() -> CredentialStore:
    global _credential_store
    if _credential_store is None:
        with _credential_store_lock:
            if _credential_store is None:
                _credential_store = CredentialStore()
    return _credential_store
