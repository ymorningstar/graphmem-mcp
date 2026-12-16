"""AES-256-GCM encrypted per-user key vault.

The whole vault payload is encrypted with AES-256-GCM. The 32-byte master key
comes from ``GRAPHMEM_VAULT_KEY`` (hex or base64), or is derived with scrypt
from ``GRAPHMEM_VAULT_PASSPHRASE``, or is a random key stored in a
user-only key file. Plaintext provider keys never touch disk, logs, or output.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

VERSION = 1
AAD = b"graphmem-byok-vault-v1"
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1


class VaultError(RuntimeError):
    """Raised when the vault cannot be read, decrypted, or written safely."""


def _b64e(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _decode_master(value: str) -> bytes:
    value = value.strip()
    try:
        raw = bytes.fromhex(value)
        if len(raw) == 32:
            return raw
    except ValueError:
        pass
    raw = base64.b64decode(value, validate=True)
    if len(raw) != 32:
        raise VaultError("vault key must decode to exactly 32 bytes")
    return raw


class Vault:
    def __init__(self, path: Path | None = None, key_path: Path | None = None) -> None:
        env_home = os.environ.get("GRAPHMEM_HOME")
        home = Path(env_home) if env_home else Path.home() / "..graphmem"
        self.path = Path(path) if path is not None else home / "vault.json"
        self.key_path = Path(key_path) if key_path is not None else self.path.with_name("vault.key")

    # ------------------------------------------------------------------ crypto
    def _master_from_env(self) -> bytes | None:
        raw = os.environ.get("GRAPHMEM_VAULT_KEY")
        if raw:
            return _decode_master(raw)
        return None

    def _master_key(self, meta: dict[str, Any] | None) -> tuple[bytes, bytes | None]:
        """Return (master_key, salt). salt is only set for passphrase mode."""
        master = self._master_from_env()
        if master is not None:
            return master, None
        passphrase = os.environ.get("GRAPHMEM_VAULT_PASSPHRASE")
        if passphrase:
            salt = _b64d(meta["salt"]) if meta and meta.get("salt") else secrets.token_bytes(16)
            key = Scrypt(salt=salt, length=32, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P).derive(
                passphrase.encode("utf-8")
            )
            return key, salt
        if meta and meta.get("kdf") == "scrypt":
            raise VaultError(
                "vault was encrypted with a passphrase: set GRAPHMEM_VAULT_PASSPHRASE"
            )
        return self._keyfile_key(), None

    def _keyfile_key(self) -> bytes:
        if self.key_path.exists():
            raw = self.key_path.read_bytes()
            if len(raw) != 32:
                raise VaultError(f"invalid key file {self.key_path}")
            return raw
        self.key_path.parent.mkdir(parents=True, exist_ok=True)
        raw = secrets.token_bytes(32)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        fd = os.open(self.key_path, flags, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
        try:
            self.key_path.chmod(0o600)
        except OSError:
            pass
        return raw

    def _read_meta(self) -> dict[str, Any] | None:
        if not self.path.exists():
            return None
        try:
            meta = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise VaultError(f"vault file is unreadable: {exc}") from exc
        if not isinstance(meta, dict) or meta.get("version") != VERSION:
            raise VaultError("unsupported vault version")
        return meta

    def _load(self) -> dict[str, Any]:
        meta = self._read_meta()
        if meta is None:
            return {"providers": {}}
        master, _salt = self._master_key(meta)
        try:
            plaintext = AESGCM(master).decrypt(
                _b64d(meta["nonce"]), _b64d(meta["data"]), AAD
            )
        except Exception as exc:
            raise VaultError("vault decryption failed: wrong master key or corrupt file") from exc
        payload = json.loads(plaintext.decode("utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("providers"), dict):
            raise VaultError("vault payload is malformed")
        return payload

    def _save(self, payload: dict[str, Any]) -> None:
        meta = self._read_meta()
        master, salt = self._master_key(meta)
        nonce = secrets.token_bytes(12)
        plaintext = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        sealed = AESGCM(master).encrypt(nonce, plaintext, AAD)
        record: dict[str, Any] = {
            "version": VERSION,
            "cipher": "AES-256-GCM",
            "kdf": "scrypt" if salt is not None else "file",
            "nonce": _b64e(nonce),
            "data": _b64e(sealed),
        }
        if salt is not None:
            record["salt"] = _b64e(salt)
        elif meta and meta.get("salt"):
            record["salt"] = meta["salt"]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle, indent=2)
        os.replace(tmp, self.path)

    # ------------------------------------------------------------------- public
    def configured(self, provider: str) -> bool:
        payload = self._load()
        entry = payload["providers"].get(provider)
        return bool(entry and entry.get("keys"))

    def put(
        self, provider: str, secret: str, *, base_url: str | None = None, label: str = ""
    ) -> dict[str, Any]:
        secret = secret.strip()
        if not secret:
            raise VaultError("refusing to store an empty key")
        payload = self._load()
        entry = payload["providers"].setdefault(provider, {"keys": [], "base_url": None})
        if base_url:
            entry["base_url"] = base_url.rstrip("/")
        for existing in entry["keys"]:
            if existing["secret"] == secret:
                return {"provider": provider, "id": existing["id"], "duplicate": True}
        record = {
            "id": secrets.token_hex(4),
            "secret": secret,
            "label": label or f"••••{secret[-4:]}",
            "created": _now(),
        }
        entry["keys"].insert(0, record)
        payload["providers"][provider] = entry
        self._save(payload)
        return {"provider": provider, "id": record["id"], "duplicate": False}

    def secrets_for(self, provider: str) -> list[str]:
        payload = self._load()
        entry = payload["providers"].get(provider) or {}
        return [key["secret"] for key in entry.get("keys", [])]

    def base_url_for(self, provider: str) -> str | None:
        payload = self._load()
        entry = payload["providers"].get(provider) or {}
        value = entry.get("base_url")
        return str(value) if value else None

    def entries(self) -> list[dict[str, Any]]:
        """Masked, JSON-safe view. Never returns a plaintext secret."""
        payload = self._load()
        rows: list[dict[str, Any]] = []
        for provider, entry in sorted(payload["providers"].items()):
            for key in entry.get("keys", []):
                rows.append(
                    {
                        "provider": provider,
                        "id": key["id"],
                        "label": key.get("label", ""),
                        "created": key.get("created", ""),
                        "base_url": entry.get("base_url"),
                    }
                )
        return rows

    def remove(self, provider: str, key_id: str | None = None) -> int:
        payload = self._load()
        entry = payload["providers"].get(provider)
        if not entry:
            return 0
        before = len(entry.get("keys", []))
        if key_id is None:
            entry["keys"] = []
        else:
            entry["keys"] = [k for k in entry.get("keys", []) if k["id"] != key_id]
        removed = before - len(entry["keys"])
        if not entry["keys"] and not entry.get("base_url"):
            payload["providers"].pop(provider, None)
        elif removed:
            payload["providers"][provider] = entry
        if removed:
            self._save(payload)
        return removed

    def set_base_url(self, provider: str, base_url: str) -> None:
        payload = self._load()
        entry = payload["providers"].setdefault(provider, {"keys": [], "base_url": None})
        entry["base_url"] = base_url.rstrip("/")
        payload["providers"][provider] = entry
        self._save(payload)
