"""Verify Sign in with Apple identity tokens against Apple's official JWKS."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

APPLE_ISSUER = "https://appleid.apple.com"
APPLE_JWKS_URL = "https://appleid.apple.com/auth/keys"
JWKS_CACHE_TTL_SECONDS = 3600
CLOCK_SKEW_SECONDS = 60

_jwks_lock = threading.Lock()
_jwks_cache: tuple[float, dict[str, dict[str, Any]]] | None = None


class AppleAuthError(ValueError):
    """Raised when an Apple identity token fails structural or cryptographic checks."""


@dataclass(frozen=True)
class AppleIdentityClaims:
    sub: str
    email: str | None
    email_verified: bool
    is_private_email: bool


def _b64url_decode(segment: str) -> bytes:
    padding_len = (-len(segment)) % 4
    try:
        return base64.urlsafe_b64decode(segment + ("=" * padding_len))
    except Exception as exc:
        raise AppleAuthError("Apple 身份令牌编码无效") from exc


def _b64url_to_int(segment: str) -> int:
    raw = _b64url_decode(segment)
    if not raw:
        raise AppleAuthError("Apple 公钥参数无效")
    return int.from_bytes(raw, byteorder="big")


def _parse_jwks_payload(payload: dict[str, Any]) -> dict[str, dict[str, Any]]:
    keys = payload.get("keys")
    if not isinstance(keys, list):
        raise AppleAuthError("Apple 公钥列表格式无效")
    parsed: dict[str, dict[str, Any]] = {}
    for item in keys:
        if (
            isinstance(item, dict)
            and isinstance(item.get("kid"), str)
            and item.get("kty") == "RSA"
            and isinstance(item.get("n"), str)
            and isinstance(item.get("e"), str)
        ):
            parsed[item["kid"]] = item
    if not parsed:
        raise AppleAuthError("未能解析到可用的 Apple 公钥")
    return parsed


def fetch_apple_jwks(
    *, force_refresh: bool = False, timeout: float = 8.0
) -> dict[str, dict[str, Any]]:
    global _jwks_cache
    now = time.time()
    with _jwks_lock:
        if not force_refresh and _jwks_cache is not None:
            expires_at, cached = _jwks_cache
            if now < expires_at:
                return cached

    try:
        response = httpx.get(APPLE_JWKS_URL, timeout=timeout)
        response.raise_for_status()
        parsed = _parse_jwks_payload(response.json())
    except AppleAuthError:
        raise
    except Exception as exc:
        raise AppleAuthError("暂时无法连接 Apple 公钥服务，请稍后重试") from exc

    with _jwks_lock:
        _jwks_cache = (time.time() + JWKS_CACHE_TTL_SECONDS, parsed)
    return parsed


def clear_jwks_cache() -> None:
    global _jwks_cache
    with _jwks_lock:
        _jwks_cache = None


def _rsa_public_key_from_jwk(jwk: dict[str, Any]) -> rsa.RSAPublicKey:
    numbers = rsa.RSAPublicNumbers(
        e=_b64url_to_int(jwk["e"]),
        n=_b64url_to_int(jwk["n"]),
    )
    return numbers.public_key()


def verify_apple_identity_token(
    identity_token: str,
    *,
    allowed_audiences: tuple[str, ...],
    raw_nonce: str | None = None,
    jwks: dict[str, dict[str, Any]] | None = None,
    now: float | None = None,
) -> AppleIdentityClaims:
    """Verify an Apple identityToken JWT and return validated claims."""
    if not allowed_audiences:
        raise AppleAuthError("服务端未配置允许的 Apple 登录客户端标识")

    parts = identity_token.strip().split(".")
    if len(parts) != 3:
        raise AppleAuthError("Apple 身份令牌格式无效")

    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
        claims = json.loads(_b64url_decode(payload_b64))
    except (ValueError, json.JSONDecodeError) as exc:
        raise AppleAuthError("Apple 身份令牌解析失败") from exc

    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise AppleAuthError("Apple 身份令牌结构无效")

    if header.get("alg") != "RS256":
        raise AppleAuthError("不支持的 Apple 签名算法")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise AppleAuthError("Apple 身份令牌缺少密钥标识")

    keys = jwks if jwks is not None else fetch_apple_jwks(force_refresh=False)
    jwk = keys.get(kid)
    if jwk is None and jwks is None:
        keys = fetch_apple_jwks(force_refresh=True)
        jwk = keys.get(kid)
    if jwk is None:
        raise AppleAuthError("未找到匹配的 Apple 签名公钥")

    public_key = _rsa_public_key_from_jwk(jwk)
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = _b64url_decode(sig_b64)
    try:
        public_key.verify(signature, signing_input, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise AppleAuthError("Apple 身份令牌签名校验失败") from exc

    current_ts = time.time() if now is None else now
    if claims.get("iss") != APPLE_ISSUER:
        raise AppleAuthError("Apple 身份令牌签发方无效")

    aud = claims.get("aud")
    if isinstance(aud, str):
        aud_matches = aud in allowed_audiences
    elif isinstance(aud, list):
        aud_matches = any(isinstance(item, str) and item in allowed_audiences for item in aud)
    else:
        aud_matches = False
    if not aud_matches:
        raise AppleAuthError("Apple 身份令牌不属于当前应用")

    try:
        exp = float(claims["exp"])
    except (KeyError, TypeError, ValueError) as exc:
        raise AppleAuthError("Apple 身份令牌缺少有效期") from exc
    if exp < current_ts - CLOCK_SKEW_SECONDS:
        raise AppleAuthError("Apple 登录凭证已过期，请重新授权")

    if "iat" in claims:
        try:
            iat = float(claims["iat"])
        except (TypeError, ValueError) as exc:
            raise AppleAuthError("Apple 身份令牌签发时间无效") from exc
        if iat > current_ts + 300:
            raise AppleAuthError("Apple 身份令牌签发时间异常")

    sub = claims.get("sub")
    if not isinstance(sub, str) or not (1 <= len(sub.strip()) <= 128):
        raise AppleAuthError("Apple 身份令牌缺少用户标识")

    if raw_nonce is not None:
        expected_nonce = hashlib.sha256(raw_nonce.encode("utf-8")).hexdigest()
        token_nonce = claims.get("nonce")
        if not isinstance(token_nonce, str) or token_nonce != expected_nonce:
            raise AppleAuthError("Apple 登录安全随机数校验失败，请重试")

    email = claims.get("email") if isinstance(claims.get("email"), str) else None
    email_verified = str(claims.get("email_verified", "")).lower() == "true"
    is_private_email = str(claims.get("is_private_email", "")).lower() == "true"
    return AppleIdentityClaims(
        sub=sub.strip(),
        email=email,
        email_verified=email_verified,
        is_private_email=is_private_email,
    )
