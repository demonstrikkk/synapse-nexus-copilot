"""
Real Server-Side Authentication & RBAC (HMAC-SHA256 JWT + PBKDF2 Password Hashing).
The backend derives actor identity and role exclusively from verified Bearer tokens,
never from request-body fields.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import warnings
from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

_configured_secret = os.environ.get("SYNAPSE_JWT_SECRET") or os.environ.get("SYNAPSE_SIGNING_SECRET")
if _configured_secret:
    SIGNING_SECRET = _configured_secret.encode("utf-8")
else:
    SIGNING_SECRET = secrets.token_urlsafe(48).encode("utf-8")
    warnings.warn(
        "SYNAPSE_JWT_SECRET is not set; using an ephemeral process secret. "
        "Issued tokens will not survive a restart. Set the variable for any real deployment.",
        RuntimeWarning,
    )
TOKEN_TTL_SECONDS = 3600 * 8

security_scheme = HTTPBearer(auto_error=False)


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


def create_jwt(user_id: str, username: str, role: str) -> str:
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    now = int(time.time())
    payload = _b64url_encode(
        json.dumps(
            {"sub": user_id, "username": username, "role": role, "iat": now, "exp": now + TOKEN_TTL_SECONDS},
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url_encode(hmac.new(SIGNING_SECRET, signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def decode_and_verify_jwt(token: str) -> Dict[str, Any]:
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Malformed JWT")
        header_b64, payload_b64, sig_b64 = parts
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = _b64url_encode(hmac.new(SIGNING_SECRET, signing_input, hashlib.sha256).digest())
        if not hmac.compare_digest(expected_sig, sig_b64):
            raise ValueError("Invalid JWT signature")
        payload = json.loads(_b64url_decode(payload_b64))
        if int(time.time()) > int(payload.get("exp", 0)):
            raise ValueError("Token expired")
        return payload
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired authentication token: {exc}",
        )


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
    """Compute server-side HMAC-SHA256 cryptographic signature over canonical approval payload."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return "hmac-sha256:" + hmac.new(SIGNING_SECRET, canonical, hashlib.sha256).hexdigest()


def verify_approval_signature(payload: Dict[str, Any], signature: str) -> bool:
    expected = sign_approval_payload(payload)
    return hmac.compare_digest(expected, signature or "")
