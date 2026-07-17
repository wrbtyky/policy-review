from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

PREFIX = "PR-AI1"


@dataclass(frozen=True)
class LicenseClaims:
    license_id: str
    expires_at: datetime
    entitlements: tuple[str, ...]
    username: str | None = None


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _decode(value: str) -> bytes:
    decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if _encode(decoded) != value:
        raise ValueError("非规范 Base64 编码")
    return decoded


def issue_license_key(
    secret: str,
    *,
    days: int = 30,
    entitlements: tuple[str, ...] = ("analysis",),
    username: str | None = None,
    now: datetime | None = None,
) -> str:
    if len(secret) < 32:
        raise ValueError("授权签名密钥至少需要 32 位")
    if not 1 <= days <= 3660:
        raise ValueError("授权天数必须在 1 到 3660 天之间")
    issued_at = now or datetime.now(UTC)
    payload = {
        "v": 1,
        "jti": secrets.token_urlsafe(18),
        "iat": int(issued_at.timestamp()),
        "exp": int((issued_at + timedelta(days=days)).timestamp()),
        "entitlements": sorted(set(entitlements)),
    }
    if username:
        payload["sub"] = username
    body = _encode(json.dumps(payload, ensure_ascii=True, separators=(",", ":")).encode())
    signature = hmac.new(secret.encode(), f"{PREFIX}.{body}".encode(), hashlib.sha256).digest()
    return f"{PREFIX}.{body}.{_encode(signature)}"


def verify_license_key(
    license_key: str,
    secret: str,
    *,
    now: datetime | None = None,
) -> LicenseClaims:
    try:
        prefix, body, signature = license_key.strip().split(".", 2)
        if prefix != PREFIX:
            raise ValueError
        expected = hmac.new(secret.encode(), f"{prefix}.{body}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(_decode(signature), expected):
            raise ValueError
        payload = json.loads(_decode(body))
        if payload.get("v") != 1 or not payload.get("jti"):
            raise ValueError
        expires_at = datetime.fromtimestamp(int(payload["exp"]), UTC)
        if expires_at <= (now or datetime.now(UTC)):
            raise ValueError("授权 Key 已过期")
        entitlements = tuple(
            item for item in payload.get("entitlements", []) if isinstance(item, str) and item
        )
        if not entitlements:
            raise ValueError
        return LicenseClaims(
            license_id=str(payload["jti"]),
            expires_at=expires_at,
            entitlements=entitlements,
            username=str(payload["sub"]) if payload.get("sub") else None,
        )
    except ValueError as exc:
        if str(exc) == "授权 Key 已过期":
            raise
        raise ValueError("授权 Key 无效或已损坏") from exc
    except (KeyError, TypeError, json.JSONDecodeError, base64.binascii.Error) as exc:
        raise ValueError("授权 Key 无效或已损坏") from exc


def fingerprint(license_key: str) -> str:
    return hashlib.sha256(license_key.strip().encode()).hexdigest()


def _main() -> None:
    parser = argparse.ArgumentParser(description="生成保单检视 AI 授权 Key")
    parser.add_argument("issue", nargs="?")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--username")
    parser.add_argument("--entitlements", default="analysis")
    args = parser.parse_args()
    secret = os.getenv("APP_AI_LICENSE_SECRET", "")
    if not secret:
        raise SystemExit("请先设置 APP_AI_LICENSE_SECRET")
    key = issue_license_key(
        secret,
        days=args.days,
        username=args.username,
        entitlements=tuple(item.strip() for item in args.entitlements.split(",") if item.strip()),
    )
    print(key)


if __name__ == "__main__":
    _main()
