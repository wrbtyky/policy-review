"""Synthetic, cross-channel contracts; never use a real customer's report in CI."""

from __future__ import annotations

import base64
import io
import json
import re
from datetime import UTC, datetime

import pytest
from app.crm_bridge import FileCustomerStore
from app.crm_payload import SUMMARY_KEYS, crm_review_payload
from app.models import Customer, Review
from app.premium import expected_months
from app.reports import render_encrypted_html, render_long_png, render_pdf, report_data
from app.review_domain import normalize_review_data
from app.services import serialize_review
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from PIL import Image, ImageDraw
from pypdf import PdfReader


@pytest.fixture
def synthetic_review():
    summary, policies, schedules, issues = normalize_review_data(
        {
            "customer_name": "合成客户甲",
            "report_date": "2026-01-01",
            "next_year_premium": 12.12,
            "coverage": {"waiver": None, "medical": None},
        },
        [
            {
                "policy_number": "S001**0001",
                "product_name": "合成医疗保险",
                "insurer": "合成保险公司",
                "insured": "本人",
                "applicant": "本人",
                "effective_date": "2026-01-01",
                "expiry_date": "2027-01-01",
                "total_paid": None,
                "cash_value": 0,
                "coverage_details": "仅供测试的人工核对责任，不代表真实保险产品。",
                "source_file_id": "source-1",
                "source_pages": [1],
            }
        ],
        [
            {
                "month": month,
                "amount": 1.01,
                "source_pages": [1],
                "source_file_id": "source-1",
                "line_items_complete": True,
                "line_items": [{"policy_number": "S001**0001", "amount": 1.01}],
            }
            for month in expected_months("2026年1月")
        ],
        [
            {
                "code": "OCR_PAGE_UNVERIFIED",
                "message": "合成图片页仍需人工核实",
                "severity": "important",
            }
        ],
    )
    return Review(
        id="synthetic-review",
        customer_id="synthetic-customer",
        customer=Customer(name="合成客户甲"),
        status="confirmed",
        snapshot_id="synthetic-snapshot",
        summary_json=summary,
        policies_json=policies,
        schedules_json=schedules,
        issues_json=issues,
        parser_version="test-v1",
        created_at=datetime(2026, 1, 2, tzinfo=UTC),
        updated_at=datetime(2026, 1, 2, tzinfo=UTC),
    )


def test_web_and_exports_use_identical_facts_and_judgment_boundaries(synthetic_review):
    web = serialize_review(synthetic_review)
    export = report_data(synthetic_review)
    assert web["summary"] == export["summary"]
    assert web["policies"] == export["policies"]
    assert web["schedules"] == export["schedules"]
    assert web["issues"] == export["issues"]
    assert web["snapshot_id"] == export["snapshotId"]
    assert web["view"] == export["view"]


def test_encrypted_html_contains_exact_snapshot_and_rejects_wrong_password_or_tamper(
    synthetic_review,
):
    password = "synthetic-export-password"
    html = render_encrypted_html(synthetic_review, None, password).decode()
    match = re.search(r"const payload=(\{.*?\});const dec=", html)
    assert match is not None
    payload = json.loads(match.group(1))
    salt, nonce, ciphertext = [
        base64.b64decode(payload[key]) for key in ("salt", "nonce", "ciphertext")
    ]

    def key(value):
        return PBKDF2HMAC(
            algorithm=hashes.SHA256(), length=32, salt=salt, iterations=payload["iterations"]
        ).derive(value.encode())

    result = json.loads(AESGCM(key(password)).decrypt(nonce, ciphertext, None))
    assert result == report_data(synthetic_review)
    assert result["summary"]["total_paid"] is None
    assert result["summary"]["cash_value"] == 0
    assert synthetic_review.customer.name not in html
    assert synthetic_review.policies_json[0]["policy_number"] not in html
    with pytest.raises(InvalidTag):
        AESGCM(key("wrong-password")).decrypt(nonce, ciphertext, None)
    with pytest.raises(InvalidTag):
        AESGCM(key(password)).decrypt(nonce, bytes([ciphertext[0] ^ 1]) + ciphertext[1:], None)


def test_pdf_and_png_render_known_unknown_values_and_same_snapshot(synthetic_review, monkeypatch):
    pdf = PdfReader(io.BytesIO(render_pdf(synthetic_review, None)))
    pdf_text = "".join(page.extract_text() for page in pdf.pages)
    drawn_text = []
    original = ImageDraw.ImageDraw.text

    def trace(self, xy, text, *args, **kwargs):
        drawn_text.append(str(text))
        return original(self, xy, text, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", trace)
    png = render_long_png(synthetic_review, None)
    with Image.open(io.BytesIO(png)) as image:
        image.verify()
    png_text = "".join(drawn_text)
    for content in (pdf_text, png_text):
        flattened = "".join(content.split())
        for expected in (
            "本次列示保单",
            "合成医疗保险",
            "2026-01-01",
            "2027-01-01",
            "待核实",
            "¥0.00",
            "¥12.12",
            "synthetic-snapshot",
            "test-v1",
            "deterministic-v2",
        ):
            assert expected in flattened
        assert "不等于保障足额" in flattened
        assert "有效保单" not in flattened
        assert "已见1张，额度待确认" in flattened
        assert "本次资料未见" in flattened
        assert "None" not in flattened


def test_hermes_archive_preserves_reviewed_facts_without_ai_or_responsibility_guess(
    synthetic_review,
):
    export = report_data(synthetic_review)
    crm = crm_review_payload(synthetic_review, "synthetic-advisor")
    assert crm["reviewSnapshotId"] == export["snapshotId"]
    assert crm["summary"] == {key: export["summary"].get(key) for key in SUMMARY_KEYS}
    assert crm["assessment"] == export["view"]["insights"]["assessment"]
    assert crm["parserVersion"] == export["parserVersion"]
    assert "aiAnalysis" not in crm
    document = FileCustomerStore._render_full("合成客户甲", {"payload": {"review": crm}})
    for expected in (
        "synthetic-snapshot",
        "test-v1",
        "deterministic-v2",
        "2027-01-01",
        "合成医疗保险",
        "¥0.00",
        "¥12.12",
        "不等于保障足额",
        synthetic_review.policies_json[0]["coverage_details"],
    ):
        assert expected in document
    assert "有效保单" not in document
