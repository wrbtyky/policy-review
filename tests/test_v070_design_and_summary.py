"""Tests for v0.7.0 unified design tokens, WeChat summary PNG, and canonical sections."""

from __future__ import annotations

import io
from datetime import UTC, datetime

from app.design_tokens import BRAND_FULL_NAME, CATEGORY_COLORS, COLORS, load_design_tokens
from app.main import app
from app.models import LEGACY_ADMIN_ID, Customer, Review
from app.report_view import build_report_view
from app.reports import render_summary_png
from fastapi.testclient import TestClient
from PIL import Image


def _confirmed_review() -> Review:
    customer = Customer(id="c-v070", name="林女士", account_id=LEGACY_ADMIN_ID)
    review = Review(
        id="r-v070",
        customer_id=customer.id,
        status="confirmed",
        schema_version=2,
        revision=2,
        snapshot_id="snap-v070-summary",
        parser_version="test-v1",
        created_at=datetime.now(UTC),
        summary_json={
            "customer_name": "林女士",
            "report_date": "2026-12-01",
            "policy_count": 2,
            "applicant_only": 0,
            "insured_only": 0,
            "applicant_and_insured": 2,
            "total_paid": 86000.0,
            "cash_value": 42000.0,
            "account_value": 15000.0,
            "next_year_premium": 12800.0,
            "coverage": {"critical_illness": "500,000.00", "medical": "0"},
            "household_members": ["本人", "配偶", "子女"],
        },
        policies_json=[
            {
                "policy_number": "P001**1001",
                "insurer": "测试人寿",
                "product_name": "测试重疾险",
                "category": "重疾险",
                "applicant": "本人",
                "insured": "本人",
                "effective_date": "2022-05-01",
                "expiry_date": "终身",
                "total_paid": 72000.0,
                "cash_value": 42000.0,
            },
            {
                "policy_number": "P002**2002",
                "insurer": "测试健康",
                "product_name": "测试百万医疗",
                "category": "医疗险",
                "applicant": "本人",
                "insured": "本人",
                "effective_date": "2025-12-01",
                "expiry_date": "2026-12-01",
                "total_paid": 14000.0,
                "cash_value": 0.0,
            },
        ],
        schedules_json=[],
        issues_json=[],
    )
    review.customer = customer
    return review


def test_design_tokens_unified_and_wcag_aa_category_contrast() -> None:
    tokens = load_design_tokens()
    assert BRAND_FULL_NAME == "衡见 · 独立保单检视"
    assert COLORS["ink"] == "#1D1D1F"
    assert COLORS["brass"] == "#0071E3"
    assert tokens["colors"]["paper"] == "#F5F5F7"

    # Relative luminance vs white (#FFFFFF) must be >= 4.5 for white text on category headers
    def rel_lum(hex_color: str) -> float:
        h = hex_color.lstrip("#")
        channels = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    for key, hex_color in CATEGORY_COLORS.items():
        ratio = (1.0 + 0.05) / (rel_lum(hex_color) + 0.05)
        assert ratio >= 4.5, f"Category {key} color {hex_color} contrast {ratio:.2f} < 4.5"


def test_report_view_emits_canonical_sections_and_executive_summary() -> None:
    review = _confirmed_review()
    view = build_report_view(
        {
            "summary": review.summary_json,
            "policies": review.policies_json,
            "schedules": review.schedules_json,
        }
    )
    assert [s["key"] for s in view["sections"]] == [
        "overview",
        "matrix",
        "cashflow",
        "insights",
        "details",
        "appendix",
    ]
    assert len(view["executiveSummary"]["topItems"]) == 3


def test_render_summary_png_wechat_mobile_dimensions_and_endpoint() -> None:
    review = _confirmed_review()
    png = render_summary_png(review, None)
    with Image.open(io.BytesIO(png)) as img:
        assert img.format == "PNG"
        assert img.width == 1080
        assert 1200 <= img.height <= 3600

    # Also test end-to-end API export with format="summary_png"
    from app.db import SessionLocal

    with TestClient(app) as client:
        db = SessionLocal()
        try:
            cust = Customer(name="速览测试客户", account_id=LEGACY_ADMIN_ID)
            db.add(cust)
            db.flush()
            rev = Review(
                customer_id=cust.id,
                status="confirmed",
                snapshot_id="snap-summary-api",
                summary_json=review.summary_json,
                policies_json=review.policies_json,
                schedules_json=[],
                issues_json=[],
            )
            db.add(rev)
            db.commit()
            rev_id = rev.id
        finally:
            db.close()

        resp = client.post(
            f"/api/v1/reviews/{rev_id}/exports",
            json={"format": "summary_png"},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/png"
        with Image.open(io.BytesIO(resp.content)) as img:
            assert img.width == 1080
