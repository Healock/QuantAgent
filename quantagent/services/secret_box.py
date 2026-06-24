from __future__ import annotations

import base64
import hashlib
import hmac
import os

from cryptography.fernet import Fernet


def _is_production() -> bool:
    return os.getenv("QUANTAGENT_ENV", "").strip().lower() in {"prod", "production", "staging"}


def ensure_secret_key_ready() -> bool:
    if _is_production() and not os.getenv("ENCRYPTION_KEY"):
        raise RuntimeError("ENCRYPTION_KEY is required for production secret encryption.")
    return True


def _master_key() -> bytes:
    ensure_secret_key_ready()
    raw = os.getenv("ENCRYPTION_KEY") or os.getenv("JWT_SECRET") or "quantagent-dev-secret"
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(_master_key())
    return Fernet(key)


def _keystream(salt: bytes, length: int) -> bytes:
    key = _master_key()
    chunks: list[bytes] = []
    counter = 0
    while sum(len(chunk) for chunk in chunks) < length:
        counter += 1
        chunks.append(hmac.new(key, salt + counter.to_bytes(4, "big"), hashlib.sha256).digest())
    return b"".join(chunks)[:length]


def encrypt_secret(value: str | None) -> str | None:
    if not value:
        return None
    ensure_secret_key_ready()
    return "v2:" + _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def _encrypt_secret_v1(value: str | None) -> str | None:
    if not value:
        return None
    plaintext = value.encode("utf-8")
    salt = os.urandom(16)
    cipher = bytes(left ^ right for left, right in zip(plaintext, _keystream(salt, len(plaintext))))
    mac = hmac.new(_master_key(), salt + cipher, hashlib.sha256).digest()
    return "v1:" + base64.urlsafe_b64encode(salt + mac + cipher).decode("ascii")


def decrypt_secret(value: str | None) -> str:
    if not value:
        return ""
    ensure_secret_key_ready()
    if value.startswith("v2:"):
        return _fernet().decrypt(value[3:].encode("ascii")).decode("utf-8")
    if not value.startswith("v1:"):
        if _is_production():
            raise ValueError("Plaintext legacy secrets are not accepted in production.")
        return value
    raw = base64.urlsafe_b64decode(value[3:].encode("ascii"))
    salt, mac, cipher = raw[:16], raw[16:48], raw[48:]
    expected = hmac.new(_master_key(), salt + cipher, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expected):
        raise ValueError("Encrypted secret integrity check failed")
    plaintext = bytes(left ^ right for left, right in zip(cipher, _keystream(salt, len(cipher))))
    return plaintext.decode("utf-8")


def mask_secret(value: str | None) -> str:
    if not value:
        return ""
    if len(value) <= 10:
        return "********"
    return f"{value[:4]}...{value[-4:]}"
