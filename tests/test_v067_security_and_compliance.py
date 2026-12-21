"""Security, reliability, and copy-compliance guard tests added in v0.6.7."""

from __future__ import annotations

import base64
import io
import json
import re
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from app import main as app_main
from app.ai_service import analysis_input
from app.auth import hash_password
from app.config import get_settings
from app.db import SessionLocal
from app.deletions import process_pending_deletions
from app.integrations import HermesConnector, IntegrationUnavailable
from app.main import app
from app.models import LEGACY_ADMIN_ID, Customer, DeletionJob, Review, UserAccount
from app.parser import ParsedReport, merge_reports
from app.premium import build_reconciliation
from app.report_view import build_report_view
from app.reports import render_encrypted_html, render_pdf
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from fastapi.testclient import TestClient
from pypdf import PdfReader


def _make_review() -> Review:
    customer = Customer(id="cust-guard", name="张伟", account_id=LEGACY_ADMIN_ID)
    review = Review(
        id="rev-guard",
        customer_id=customer.id,
        status="confirmed",
        schema_version=2,
        revision=2,
        snapshot_id="snap-guard-001",
        parser_version="test-v1",
        created_at=datetime.now(UTC),
        summary_json={
            "customer_name": "张伟",
            "report_date": "2026-01-01",
            "policy_count": 1,
            "applicant_only": 0,
            "insured_only": 0,
            "applicant_and_insured": 1,
            "total_paid": None,
            "cash_value": 0.0,
            "account_value": None,
            "next_year_premium": 0.0,
            "reported_next_year_premium": None,
            "calculated_next_year_premium": None,
            "premium_reconciliation": build_reconciliation(
                None,
                [],
                previous={
                    "selected_basis": "no_upcoming",
                    "confirmed_by": "admin",
                    "confirmation_note": "全部保单已缴清",
                },
            ),
            "coverage": {"medical": "0"},
            "household_members": ["本人", "配偶"],
        },
        policies_json=[
            {
                "policy_number": "P001**0001",
                "insurer": "测试寿险",
                "product_name": "测试医疗险",
                "category": "医疗险",
                "applicant": "本人",
                "insured": "本人",
                "effective_date": "2026-01-01",
                "expiry_date": "2027-01-01",
                "payment_frequency": "年交",
                "payment_period": "1年",
                "total_paid": None,
                "cash_value": 0.0,
                "account_value": None,
                "source_pages": [1],
            }
        ],
        schedules_json=[],
        issues_json=[],
    )
    review.customer = customer
    return review


def test_get_customer_candidates_removed() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/integrations/customer-candidates?name=测试")
        assert response.status_code == 405


def test_patch_review_cannot_forge_premium_reconciliation() -> None:
    db = SessionLocal()
    try:
        customer = Customer(name="防伪造客户", account_id=LEGACY_ADMIN_ID)
        db.add(customer)
        db.flush()
        reconciliation = build_reconciliation(
            1200.0,
            [
                {
                    "month": "2026年1月",
                    "amount": 100.0,
                    "policy_numbers": ["P1"],
                    "line_items": [{"policy_number": "P1", "amount": 100.0}],
                    "line_items_complete": True,
                    "source_pages": [1],
                }
            ],
        )
        review = Review(
            customer_id=customer.id,
            status="draft",
            schema_version=2,
            revision=1,
            summary_json={
                "customer_name": "防伪造客户",
                "policy_count": 1,
                "reported_next_year_premium": 1200.0,
                "calculated_next_year_premium": 100.0,
                "next_year_premium": 1200.0,
                "premium_reconciliation": reconciliation,
            },
            policies_json=[
                {
                    "policy_number": "P1",
                    "product_name": "测试险",
                    "applicant": "本人",
                    "insured": "本人",
                }
            ],
            schedules_json=[
                {
                    "month": "2026年1月",
                    "amount": 100.0,
                    "policy_numbers": ["P1"],
                    "line_items": [{"policy_number": "P1", "amount": 100.0}],
                    "line_items_complete": True,
                    "source_pages": [1],
                }
            ],
            issues_json=[],
        )
        db.add(review)
        db.commit()
        review_id = review.id
    finally:
        db.close()

    with TestClient(app) as client:
        forged = client.patch(
            f"/api/v1/reviews/{review_id}/draft",
            json={
                "schema_version": 2,
                "revision": 1,
                "summary": {
                    "customer_name": "防伪造客户",
                    "reported_next_year_premium": 1200.0,
                    "premium_reconciliation": {
                        "selected_basis": "reported",
                        "confirmed_by": "fake-admin",
                        "confirmation_note": "forged",
                        "requires_confirmation": False,
                    },
                },
            },
        )
        assert forged.status_code == 200
        rec = forged.json()["summary"]["premium_reconciliation"]
        assert rec["selected_basis"] is None
        assert rec["confirmed_by"] is None
        assert rec["requires_confirmation"] is True

        confirm = client.post(
            f"/api/v1/reviews/{review_id}/confirm",
            headers={"If-Match": str(forged.json()["revision"])},
        )
        assert confirm.status_code == 409


def test_paid_up_no_upcoming_basis_allows_confirmation() -> None:
    rec = build_reconciliation(
        None,
        [],
        previous={
            "selected_basis": "no_upcoming",
            "confirmed_by": "admin",
            "confirmation_note": "已全部缴清，无未来一年待缴",
        },
    )
    assert rec["status"] == "unavailable"
    assert rec["selected_basis"] == "no_upcoming"
    assert rec["selected_premium"] == 0.0
    assert rec["requires_confirmation"] is False


def test_logout_revokes_previous_session_cookie(monkeypatch) -> None:
    strict = replace(get_settings(), auth_disabled=False, env="test")
    monkeypatch.setattr(app_main, "get_settings", lambda: strict)
    app.dependency_overrides[get_settings] = lambda: strict
    db = SessionLocal()
    try:
        user = UserAccount(
            username="logout_tester",
            display_name="登出测试",
            password_hash=hash_password("StrongPass1234!"),
            role="tester",
            is_active=True,
        )
        db.add(user)
        db.commit()
    finally:
        db.close()
    try:
        with TestClient(app) as client:
            login_resp = client.post(
                "/api/v1/auth/login",
                json={"username": "logout_tester", "password": "StrongPass1234!"},
            )
            assert login_resp.status_code == 200
            saved_cookie = client.cookies.get("policy_review_session")
            assert saved_cookie
            assert client.get("/api/v1/reviews").status_code == 200

            assert client.post("/api/v1/auth/logout").status_code == 200

            # Replay the old cookie manually — must be rejected by incremented session_version
            replayed = client.get(
                "/api/v1/reviews", cookies={"policy_review_session": saved_cookie}
            )
            assert replayed.status_code == 401
    finally:
        app.dependency_overrides.pop(get_settings, None)


def test_connector_rejects_traversal_and_wraps_malformed_payload(monkeypatch) -> None:
    connector = HermesConnector("http://hermes.invalid", "t" * 40)
    with pytest.raises(IntegrationUnavailable):
        connector.get_customer("../etc/passwd")

    monkeypatch.setattr(connector, "_request", lambda *args, **kwargs: {"unexpected": True})
    with pytest.raises(IntegrationUnavailable):
        connector.append_review("cust_1234", {}, "snap-1")
    with pytest.raises(IntegrationUnavailable):
        connector.get_sync_details("review_1234")


def test_poisoned_deletion_job_does_not_block_queue(monkeypatch) -> None:
    db = SessionLocal()
    try:
        c1 = Customer(name="毒任务客户", account_id=LEGACY_ADMIN_ID)
        c2 = Customer(name="正常删除客户", account_id=LEGACY_ADMIN_ID)
        db.add_all([c1, c2])
        db.flush()
        poison = DeletionJob(
            account_id=LEGACY_ADMIN_ID,
            customer_id=c1.id,
            requested_by="admin",
            status="pending",
            external_review_ids_json=["ext-boom"],
        )
        healthy = DeletionJob(
            account_id=LEGACY_ADMIN_ID,
            customer_id=c2.id,
            requested_by="admin",
            status="pending",
            external_review_ids_json=[],
        )
        db.add_all([poison, healthy])
        db.commit()
        poison_id, healthy_id = poison.id, healthy.id

        class ExplodingConnector:
            def withdraw_review(self, _ext_id: str) -> None:
                raise KeyError("unexpected-key")

        monkeypatch.setattr(
            "app.deletions.get_connector", lambda *_args, **_kwargs: ExplodingConnector()
        )
        process_pending_deletions(db, get_settings())
        db.expire_all()
        assert db.get(DeletionJob, poison_id).status == "needs_attention"
        assert db.get(DeletionJob, poison_id).error_code == "EXTERNAL_SYNC_ERROR"
        assert db.get(DeletionJob, healthy_id).status == "completed"
    finally:
        db.close()


def test_upload_rejects_non_pdf_magic_bytes() -> None:
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/review-jobs",
            headers={"X-Policy-Review-Consent": "privacy-v4"},
            files=[("files", ("fake.pdf", io.BytesIO(b"not-a-pdf"), "application/pdf"))],
        )
        assert resp.status_code == 400
        assert "PDF" in resp.json()["detail"]


def test_merge_reports_adds_disjoint_policies_in_same_month() -> None:
    r1 = ParsedReport(
        summary={
            "customer_name": "合并测试",
            "reported_next_year_premium": 100.0,
            "source_documents": [{"source_file_id": "f1", "sha256": "a" * 64, "page_count": 1}],
        },
        policies=[{"policy_number": "P1", "product_name": "险A", "total_paid": 100.0}],
        schedules=[
            {
                "month": "2026年1月",
                "amount": 100.0,
                "policy_numbers": ["P1"],
                "line_items": [{"policy_number": "P1", "amount": 100.0}],
                "line_items_complete": True,
                "source_pages": [1],
            }
        ],
        issues=[],
    )
    r2 = ParsedReport(
        summary={
            "customer_name": "合并测试",
            "reported_next_year_premium": 100.0,
            "source_documents": [{"source_file_id": "f2", "sha256": "b" * 64, "page_count": 1}],
        },
        policies=[{"policy_number": "P2", "product_name": "险B", "total_paid": 200.0}],
        schedules=[
            {
                "month": "2026年1月",
                "amount": 100.0,
                "policy_numbers": ["P2"],
                "line_items": [{"policy_number": "P2", "amount": 100.0}],
                "line_items_complete": True,
                "source_pages": [2],
            }
        ],
        issues=[],
    )
    merged = merge_reports([r1, r2])
    assert len(merged.schedules) == 1
    assert merged.schedules[0]["amount"] == 200.0
    assert sorted(merged.schedules[0]["policy_numbers"]) == ["P1", "P2"]


def test_ai_deidentify_handles_substring_names_and_unknown_amounts() -> None:
    review = _make_review()
    review.policies_json[0]["insured"] = "张伟明"
    review.summary_json["household_members"] = ["张伟", "张伟明"]
    payload = analysis_input(review)
    assert payload["policies"][0]["totalPaid"] is None
    assert "张伟明" not in json.dumps(payload, ensure_ascii=False)
    assert "张伟" not in json.dumps(payload, ensure_ascii=False)


def test_encrypted_html_requires_8_chars_and_uses_600k_pbkdf2() -> None:
    review = _make_review()
    with pytest.raises(ValueError, match="8"):
        render_encrypted_html(review, None, "1234567")
    html = render_encrypted_html(review, None, "12345678").decode("utf-8")
    assert 'minlength="8"' in html
    match = re.search(r"const payload=(\{.*?\});", html)
    assert match is not None
    envelope = json.loads(match.group(1))
    assert envelope["iterations"] >= 600_000
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=base64.b64decode(envelope["salt"]),
        iterations=envelope["iterations"],
    )
    decrypted = AESGCM(kdf.derive(b"12345678")).decrypt(
        base64.b64decode(envelope["nonce"]),
        base64.b64decode(envelope["ciphertext"]),
        None,
    )
    assert json.loads(decrypted)["snapshotId"] == "snap-guard-001"


def test_compliance_copy_guard_forbids_sales_or_jargon_phrases() -> None:
    review = _make_review()
    view = build_report_view(
        {
            "summary": review.summary_json,
            "policies": review.policies_json,
            "schedules": review.schedules_json,
        }
    )
    pdf_bytes = render_pdf(review, None)
    pdf_text = "".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf_bytes)).pages)
    html_text = render_encrypted_html(review, None, "secret-1234").decode("utf-8")
    forbidden = (
        "资产配置推荐",
        "保障优化建议",
        "家庭保障亮点",
        "主险已交字段",
        "主险现金价值字段",
        "保证收益",
        "稳赚",
        "最优配置",
        "P0 核对顺序",
    )
    for corpus in (pdf_text, html_text):
        for phrase in forbidden:
            assert phrase not in corpus, f"Forbidden phrase {phrase!r} leaked into export"
    # Rate context stays in customer report per owner decision #4, without guaranteed-return claims
    assert view["rateContext"]["title"] == "利率变化与长期资金安排"
    assert "长期增值账户" not in json.dumps(view["rateContext"], ensure_ascii=False)


def test_all_id_routes_require_auth_guard() -> None:
    """Guard: every API route carrying a resource ID must enforce auth dependencies."""
    public_allowlist: set[tuple[str, str]] = set()
    id_param_pattern = re.compile(r"\{[^}]*id[^}]*\}")
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/") or not id_param_pattern.search(path):
            continue
        dependant = getattr(route, "dependant", None)
        dep_calls = set()
        if dependant:
            stack = list(dependant.dependencies)
            while stack:
                dep = stack.pop()
                dep_calls.add(getattr(dep.call, "__name__", ""))
                stack.extend(dep.dependencies)
        for method in getattr(route, "methods", set()):
            if method in {"HEAD", "OPTIONS"} or (method, path) in public_allowlist:
                continue
            assert dep_calls & {
                "require_auth",
                "require_principal",
                "require_admin",
            }, f"Route {method} {path} lacks authentication dependency"


def test_stale_sync_without_external_id_is_retryable(monkeypatch) -> None:
    db = SessionLocal()
    try:
        from app.models import IntegrationLink, SyncAttempt

        customer = Customer(name="重试客户", account_id=LEGACY_ADMIN_ID)
        db.add(customer)
        db.flush()
        review = Review(
            customer_id=customer.id,
            status="confirmed",
            snapshot_id="snap-stale-sync",
            summary_json={"customer_name": "重试客户", "policy_count": 0},
            policies_json=[],
            schedules_json=[],
            issues_json=[],
        )
        db.add(review)
        db.flush()
        db.add(
            IntegrationLink(
                customer_id=customer.id,
                source_system="hermes",
                external_customer_id="cust_retry_01",
                confirmed_by="admin",
            )
        )
        stale_attempt = SyncAttempt(
            review_id=review.id,
            idempotency_key="snap-stale-sync",
            status="syncing",
            external_review_id=None,
            updated_at=datetime.now(UTC) - timedelta(minutes=10),
        )
        db.add(stale_attempt)
        db.commit()
        review_id = review.id
    finally:
        db.close()

    fake_connector = SimpleNamespace(
        append_review=lambda *_args, **_kwargs: "review_recovered_01",
        get_sync_details=lambda _ext: SimpleNamespace(
            status="synced",
            file_status="synced",
            memory_status="disabled",
            withdrawal_status="not_requested",
        ),
    )
    monkeypatch.setattr(app_main, "_connector", lambda *_args, **_kwargs: fake_connector)
    with TestClient(app) as client:
        resp = client.post(f"/api/v1/integrations/reviews/{review_id}/sync")
        assert resp.status_code == 200
        assert resp.json()["status"] == "synced"
        assert resp.json()["external_review_id"] == "review_recovered_01"


def test_delete_review_is_tenant_scoped_and_cleans_orphan_customer() -> None:
    with TestClient(app) as client:
        db = SessionLocal()
        try:
            other_account = UserAccount(
                id="other-account-del",
                username="other_tester_del",
                display_name="其他测试员",
                role="tester",
                password_hash=hash_password("OtherPass123!"),
                is_active=True,
            )
            db.add(other_account)
            db.flush()
            owned_customer = Customer(name="自删客户", account_id=LEGACY_ADMIN_ID)
            other_customer = Customer(name="他租户客户", account_id=other_account.id)
            db.add_all([owned_customer, other_customer])
            db.flush()
            owned_review = Review(
                customer_id=owned_customer.id,
                status="draft",
                summary_json={"customer_name": "自删客户", "policy_count": 0},
                policies_json=[],
                schedules_json=[],
                issues_json=[],
            )
            other_review = Review(
                customer_id=other_customer.id,
                status="draft",
                summary_json={"customer_name": "他租户客户", "policy_count": 0},
                policies_json=[],
                schedules_json=[],
                issues_json=[],
            )
            db.add_all([owned_review, other_review])
            db.commit()
            owned_id, other_id, owned_cid = owned_review.id, other_review.id, owned_customer.id
        finally:
            db.close()

        assert client.delete(f"/api/v1/reviews/{other_id}").status_code == 404
        assert client.delete(f"/api/v1/reviews/{owned_id}").status_code == 204
        assert client.get(f"/api/v1/reviews/{owned_id}").status_code == 404

    db = SessionLocal()
    try:
        assert db.get(Customer, owned_cid) is None
        assert db.get(Review, other_id) is not None
    finally:
        db.close()
