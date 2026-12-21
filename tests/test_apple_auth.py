from __future__ import annotations

import base64
import hashlib
import json
import time
from typing import Any

import pytest
from app import apple_auth
from app.config import get_settings
from app.db import SessionLocal, create_schema
from app.deletions import finalize_deleted_accounts, process_pending_deletions
from app.main import app
from app.models import Customer, LoginRateLimit, Review, UserAccount
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi.testclient import TestClient


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _int_to_b64url(value: int) -> str:
    byte_length = (value.bit_length() + 7) // 8
    return _b64url(value.to_bytes(byte_length, byteorder="big"))


def _make_rsa_keypair(
    kid: str = "test-apple-kid-1",
) -> tuple[rsa.RSAPrivateKey, dict[str, dict[str, Any]]]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_numbers = private_key.public_key().public_numbers()
    jwk = {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": _int_to_b64url(pub_numbers.n),
        "e": _int_to_b64url(pub_numbers.e),
    }
    return private_key, {kid: jwk}


def _sign_apple_jwt(
    private_key: rsa.RSAPrivateKey,
    *,
    kid: str = "test-apple-kid-1",
    sub: str = "001234.abcdef0123456789.0123",
    aud: str = "com.example.policyreview",
    iss: str = "https://appleid.apple.com",
    exp: int | None = None,
    nonce: str | None = None,
) -> str:
    now = int(time.time())
    header = {"alg": "RS256", "kid": kid}
    payload: dict[str, Any] = {
        "iss": iss,
        "aud": aud,
        "exp": exp if exp is not None else now + 600,
        "iat": now,
        "sub": sub,
    }
    if nonce is not None:
        payload["nonce"] = hashlib.sha256(nonce.encode("utf-8")).hexdigest()
    header_b64 = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{header_b64}.{payload_b64}.{_b64url(signature)}"


@pytest.fixture
def apple_client(monkeypatch):
    private_key, jwks = _make_rsa_keypair()
    monkeypatch.setenv("APP_AUTH_DISABLED", "false")
    monkeypatch.setenv("APP_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("APP_ADMIN_PASSWORD", "AdminPassword!2026")
    monkeypatch.setenv("APP_SESSION_SECRET", "s" * 48)
    monkeypatch.setenv("APP_ALLOW_SELF_REGISTRATION", "true")
    monkeypatch.setenv("APP_APPLE_CLIENT_IDS", "com.example.policyreview")
    monkeypatch.setenv("APP_AI_FEATURE_ENABLED", "false")
    get_settings.cache_clear()
    create_schema()
    with SessionLocal() as db:
        db.query(LoginRateLimit).delete()
        db.commit()
    monkeypatch.setattr(apple_auth, "fetch_apple_jwks", lambda **_: jwks)

    with TestClient(app) as client:
        yield client, private_key

    get_settings.cache_clear()


def test_apple_signin_creates_isolated_account_and_keeps_ai_disabled(apple_client) -> None:
    client, private_key = apple_client
    status_resp = client.get("/api/v1/auth/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["appleSignInEnabled"] is True

    raw_nonce = "random-nonce-value-123456"
    token = _sign_apple_jwt(private_key, sub="apple-sub-user-1", nonce=raw_nonce)
    resp = client.post(
        "/api/v1/auth/apple",
        json={
            "identity_token": token,
            "nonce": raw_nonce,
            "display_name": "林顾问",
            "return_token": True,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["isNewAccount"] is True
    assert body["account"]["role"] == "tester"
    assert body["account"]["displayName"] == "林顾问"
    assert body["account"]["authProvider"] == "apple"
    assert body["account"]["hermesConnected"] is False
    bearer = body["accessToken"]
    assert bearer

    # Subsequent sign-in reuses the exact same account
    token2 = _sign_apple_jwt(private_key, sub="apple-sub-user-1", nonce="another-nonce-9999")
    resp2 = client.post(
        "/api/v1/auth/apple",
        json={"identity_token": token2, "nonce": "another-nonce-9999", "return_token": True},
    )
    assert resp2.status_code == 200
    assert resp2.json()["isNewAccount"] is False
    assert resp2.json()["account"]["id"] == body["account"]["id"]

    # Apple account cannot call change-password
    pw_resp = client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {bearer}"},
        json={"current_password": "OldPassword123!", "new_password": "NewPassword123!"},
    )
    assert pw_resp.status_code == 400

    # AI remains strictly inaccessible to Apple tester accounts (403 Forbidden)
    ai_status = client.get(
        "/api/v1/ai/status",
        headers={"Authorization": f"Bearer {bearer}"},
    )
    assert ai_status.status_code == 403


def test_apple_signin_rejects_bad_signature_audience_issuer_nonce_and_expiry(apple_client) -> None:
    client, private_key = apple_client
    other_key, _ = _make_rsa_keypair()

    bad_sig = _sign_apple_jwt(other_key, sub="u-bad-sig")
    assert client.post("/api/v1/auth/apple", json={"identity_token": bad_sig}).status_code == 401

    bad_aud = _sign_apple_jwt(private_key, sub="u-bad-aud", aud="com.other.app")
    assert client.post("/api/v1/auth/apple", json={"identity_token": bad_aud}).status_code == 401

    bad_iss = _sign_apple_jwt(private_key, sub="u-bad-iss", iss="https://evil.example.com")
    assert client.post("/api/v1/auth/apple", json={"identity_token": bad_iss}).status_code == 401

    expired = _sign_apple_jwt(private_key, sub="u-expired", exp=int(time.time()) - 300)
    assert client.post("/api/v1/auth/apple", json={"identity_token": expired}).status_code == 401

    wrong_nonce = _sign_apple_jwt(private_key, sub="u-nonce", nonce="expected-nonce-1111")
    assert (
        client.post(
            "/api/v1/auth/apple",
            json={"identity_token": wrong_nonce, "nonce": "different-nonce-2222"},
        ).status_code
        == 401
    )


def test_apple_signin_tenant_isolation_and_deletion_rebind(apple_client) -> None:
    client, private_key = apple_client

    # User A signs in with Apple
    r1 = client.post(
        "/api/v1/auth/apple",
        json={
            "identity_token": _sign_apple_jwt(private_key, sub="sub-tenant-a"),
            "return_token": True,
        },
    )
    assert r1.status_code == 200
    acc_a_id = r1.json()["account"]["id"]
    tok_a = r1.json()["accessToken"]

    # Seed a customer + review owned by User A directly
    with SessionLocal() as db:
        customer = Customer(account_id=acc_a_id, name="仅租户A可见客户")
        db.add(customer)
        db.flush()
        review = Review(customer_id=customer.id, status="draft")
        db.add(review)
        db.commit()
        customer_id = customer.id
        review_id = review.id

    # User B signs in with Apple and must NOT see User A's customer or review (404 cross-tenant)
    r2 = client.post(
        "/api/v1/auth/apple",
        json={
            "identity_token": _sign_apple_jwt(private_key, sub="sub-tenant-b"),
            "return_token": True,
        },
    )
    assert r2.status_code == 200
    tok_b = r2.json()["accessToken"]
    assert (
        client.get("/api/v1/customers", headers={"Authorization": f"Bearer {tok_b}"}).json() == []
    )
    assert (
        client.get(
            f"/api/v1/reviews/{review_id}",
            headers={"Authorization": f"Bearer {tok_b}"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/v1/customers/{customer_id}",
            headers={"Authorization": f"Bearer {tok_b}"},
        ).status_code
        == 404
    )

    # User A deletes own account: old token invalid, apple_sub cleared, re-login gets fresh account
    del_resp = client.delete("/api/v1/account", headers={"Authorization": f"Bearer {tok_a}"})
    assert del_resp.status_code == 202
    assert (
        client.get("/api/v1/customers", headers={"Authorization": f"Bearer {tok_a}"}).status_code
        == 401
    )
    with SessionLocal() as db:
        old_acc = db.get(UserAccount, acc_a_id)
        assert old_acc is not None
        assert old_acc.apple_sub is None
        assert old_acc.is_active is False
        process_pending_deletions(db, get_settings())
        assert finalize_deleted_accounts(db) >= 1
        old_acc = db.get(UserAccount, acc_a_id)
        assert old_acc is not None
        assert old_acc.deleted_at is not None
        assert old_acc.apple_sub is None

    r3 = client.post(
        "/api/v1/auth/apple",
        json={
            "identity_token": _sign_apple_jwt(private_key, sub="sub-tenant-a"),
            "return_token": True,
        },
    )
    assert r3.status_code == 200
    assert r3.json()["isNewAccount"] is True
    assert r3.json()["account"]["id"] != acc_a_id
