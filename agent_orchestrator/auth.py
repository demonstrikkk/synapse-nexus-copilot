"""
Real server-side authentication & RBAC (HMAC-SHA256 JWT + PBKDF2 passwords).

Signing secrets are resolved through the single central configuration module
(``config.py``), which loads ``.env.local`` / ``.env`` before this module is
imported. Nothing is captured at import time, so the historical import-order
bug cannot reappear. A ``live`` process refuses to sign with an ephemeral
secret; development and test runs fall back to a process-local value so the
suite can run without a provisioned deployment.

SSE endpoints never accept a long-lived API JWT in the query string. A caller
first exchanges its Bearer token for a short-lived, single-use stream token via
``POST /api/nexus/stream-token`` and passes that as ``?stream_token=...``.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import warnings
from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import get_settings

TOKEN_TTL_SECONDS = 3600 * 8
STREAM_TOKEN_TTL_SECONDS = 60

security_scheme = HTTPBearer(auto_error=False)

_ephemeral_jwt_secret: Optional[bytes] = None
_ephemeral_approval_secret: Optional[bytes] = None
_ephemeral_lock = threading.Lock()


def _jwt_secret() -> bytes:
    settings = get_settings()
    secret = settings.jwt_secret or os.environ.get("SYNAPSE_SIGNING_SECRET", "")
    if secret:
        return secret.encode("utf-8")
    if settings.mode == "live":
        raise RuntimeError(
            "SYNAPSE_JWT_SECRET is required in live mode; refusing to sign tokens "
            "with an ephemeral secret. Set it in the environment or .env.local."
        )
    global _ephemeral_jwt_secret
    with _ephemeral_lock:
        if _ephemeral_jwt_secret is None:
            _ephemeral_jwt_secret = secrets.token_urlsafe(48).encode("utf-8")
            warnings.warn(
                "SYNAPSE_JWT_SECRET is not set; using a process-local development secret. "
                "Issued tokens will not survive a restart.",
                RuntimeWarning,
            )
    return _ephemeral_jwt_secret


def _approval_secret() -> bytes:
    settings = get_settings()
    secret = settings.approval_secret or settings.jwt_secret
    if secret:
        return secret.encode("utf-8")
    if settings.mode == "live":
        raise RuntimeError(
            "SYNAPSE_APPROVAL_SECRET is required in live mode; refusing to sign "
            "approvals with an ephemeral secret."
        )
    global _ephemeral_approval_secret
    with _ephemeral_lock:
        if _ephemeral_approval_secret is None:
            _ephemeral_approval_secret = secrets.token_urlsafe(48).encode("utf-8")
            warnings.warn(
                "SYNAPSE_APPROVAL_SECRET is not set; using a process-local development "
                "secret. Approvals will not survive a restart.",
                RuntimeWarning,
            )
    return _ephemeral_approval_secret


def approval_secret() -> str:
    """The single process-wide approval signing secret.

    The runtime and the HMAC helpers must sign with exactly the same bytes, so
    both resolve the secret here instead of inventing their own fallbacks.
    """
    return _approval_secret().decode("utf-8")


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_val = salt or os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_val.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256${salt_val}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        alg, salt_val, expected_hex = stored.split("$", 2)
        if alg != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_val.encode("utf-8"), 100_000)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _encode_token(payload: Dict[str, Any]) -> str:
    header = _b64url_encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8")
    )
    body = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{body}".encode("ascii")
    sig = _b64url_encode(hmac.new(_jwt_secret(), signing_input, hashlib.sha256).digest())
    return f"{header}.{body}.{sig}"


def create_jwt(user_id: str, username: str, role: str, *, must_change_password: bool = False) -> str:
    now = int(time.time())
    return _encode_token(
        {
            "sub": user_id,
            "username": username,
            "role": role,
            "pwd_change": bool(must_change_password),
            "iat": now,
            "exp": now + TOKEN_TTL_SECONDS,
        }
    )


def _verify_token(token: str) -> Dict[str, Any]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed JWT")
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = _b64url_encode(hmac.new(_jwt_secret(), signing_input, hashlib.sha256).digest())
        if not hmac.compare_digest(expected_sig, sig_b64):
            raise ValueError("Invalid JWT signature")
        payload = json.loads(_b64url_decode(payload_b64))
        if int(time.time()) > int(payload.get("exp", 0)):
            raise ValueError("Token expired")
        return payload
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired authentication token: {exc}",
        )


def decode_and_verify_jwt(token: str) -> Dict[str, Any]:
    payload = _verify_token(token)
    if payload.get("scope") == "stream":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A stream token cannot be used as an API bearer token.",
        )
    return payload


# --------------------------------------------------------------------- streams
_stream_tokens: Dict[str, int] = {}
_stream_lock = threading.Lock()


def create_stream_token(user: Dict[str, Any], ttl_seconds: Optional[int] = None) -> str:
    """Mint a short-lived, single-use token for one SSE connection."""
    ttl = max(5, min(ttl_seconds or get_settings().stream_token_ttl_seconds, 300))
    now = int(time.time())
    jti = secrets.token_urlsafe(18)
    with _stream_lock:
        # Opportunistic cleanup of expired nonces; the dict stays tiny.
        for key in [k for k, exp in _stream_tokens.items() if exp <= now]:
            _stream_tokens.pop(key, None)
        _stream_tokens[jti] = now + ttl
    return _encode_token(
        {
            "sub": user.get("sub") or "",
            "username": user.get("username") or "",
            "role": user.get("role") or "",
            "scope": "stream",
            "jti": jti,
            "iat": now,
            "exp": now + ttl,
        }
    )


def consume_stream_token(token: str) -> Dict[str, Any]:
    """Verify and atomically burn a single-use stream token."""
    payload = _verify_token(token)
    if payload.get("scope") != "stream":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="A short-lived stream token is required for this endpoint.",
        )
    jti = str(payload.get("jti") or "")
    with _stream_lock:
        expires = _stream_tokens.pop(jti, None)
    if not expires or expires <= int(time.time()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Stream token is invalid, expired or already used.",
        )
    return payload


def require_authenticated_user(
    creds: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
) -> Dict[str, Any]:
    if not creds or not creds.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token",
        )
    return decode_and_verify_jwt(creds.credentials)


def sign_approval_payload(payload: Dict[str, Any]) -> str:
    """Server-side HMAC-SHA256 signature over a canonical approval payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return "hmac-sha256:" + hmac.new(_approval_secret(), canonical, hashlib.sha256).hexdigest()


def verify_approval_signature(payload: Dict[str, Any], signature: str) -> bool:
    expected = sign_approval_payload(payload)
    return hmac.compare_digest(expected, signature or "")
