from datetime import UTC, datetime, timedelta

import pytest
from app.ai_license import issue_license_key, verify_license_key

SECRET = "unit-test-only-" + ("0123456789abcdef" * 2)


def test_signed_license_is_boundable_and_tamper_evident() -> None:
    now = datetime(2026, 7, 14, tzinfo=UTC)
    key = issue_license_key(
        SECRET,
        days=30,
        username="advisor",
        entitlements=("analysis",),
        now=now,
    )
    claims = verify_license_key(key, SECRET, now=now + timedelta(days=1))
    assert claims.username == "advisor"
    assert claims.entitlements == ("analysis",)
    with pytest.raises(ValueError, match="无效"):
        verify_license_key(key[:-1] + ("A" if key[-1] != "A" else "B"), SECRET, now=now)


def test_expired_license_is_rejected() -> None:
    now = datetime(2026, 7, 14, tzinfo=UTC)
    key = issue_license_key(SECRET, days=1, now=now)
    with pytest.raises(ValueError, match="过期"):
        verify_license_key(key, SECRET, now=now + timedelta(days=2))
