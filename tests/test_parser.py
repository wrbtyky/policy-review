from __future__ import annotations

import os
from pathlib import Path

import pytest
from app.parser import (
    ParsedReport,
    PDFPasswordError,
    UnsupportedReportError,
    _parse_policies,
    merge_reports,
    parse_pdf,
)
from pypdf import PdfWriter

SAMPLE_PATH = Path(os.getenv("POLICY_REVIEW_SAMPLE_PDF", "__private_sample_not_configured__"))
SAMPLE_PASSWORD = os.getenv("POLICY_REVIEW_SAMPLE_PASSWORD")


@pytest.mark.skipif(
    not SAMPLE_PATH.exists() or not SAMPLE_PASSWORD,
    reason="私密回归样本或密码环境变量未提供",
)
def test_real_report_regression() -> None:
    report = parse_pdf(SAMPLE_PATH, SAMPLE_PASSWORD, "private-sample")
    assert report.summary["policy_count"] == 30
    assert report.summary["applicant_only"] == 14
    assert report.summary["insured_only"] == 5
    assert report.summary["applicant_and_insured"] == 11
    assert report.summary["total_paid"] == 371_900
    assert report.summary["cash_value"] == 126_900
    assert report.summary["account_value"] == 0
    assert report.summary["dividends"] == 0
    assert report.summary["future_ten_year_premium"] == 334_789.75
    assert report.summary["future_total_premium"] == 468_270.75
    assert len(report.summary["annual_premiums"]) == 10
    assert len(report.policies) == 30
    assert all(policy["product_name"] for policy in report.policies)
    assert all(policy["insured"] for policy in report.policies)
    assert all(policy["effective_date"] for policy in report.policies)
    assert any(policy.get("beneficiary_type") for policy in report.policies)
    assert any(policy.get("riders") for policy in report.policies)

    expected = {
        "C203**3913": ("友邦优享长伴(2024)终身护理保险", "本人", "2025-03-29"),
        "C193**9209": ("友邦优享长伴(2025)终身护理保险", "本人", "2025-10-31"),
        "C162**1182": ('友邦全佑一生"六合一"疾病保险', "配偶-*菲", "2011-08-30"),
        "C163**5709": ("友邦尊享全佑一生(乐成长版)疾病保险", "子女-*俊佑", "2014-03-14"),
        "1821**4951": ("和泰宝贝教育年金保险", "子女-*俊佑", "2018-02-06"),
        "C903**8616": ("友邦全佑倍呵护(2019)重大疾病保险", "子女-*俊佑", "2019-05-31"),
        "T109**0001": ("友邦守护宝贝(2021)医疗保险", "子女-*俊佑", "2025-08-30"),
        "T004**0002": ("友邦欣安益(2023)意外伤害保险", "子女-*蔓婕", "2025-09-29"),
        "H906**3288": ("友邦守护丽人(2021)医疗保险", "配偶-*菲", "2025-10-15"),
        "2020**335E": ("人保健康悠长保癌症医疗保险(费率可调)", "父母-*永昌", "2025-10-19"),
        "H171**2031": ("友邦尊享康惠(2020)医疗保险", "子女-*蔓婕", "2025-11-29"),
        "H906**3301": ("友邦智选逸生医疗保险", "子女-*俊佑", "2026-03-27"),
        "H909**3068": ("友邦智选逸生医疗保险", "子女-*蔓婕", "2026-03-27"),
        "H171**1977": ("友邦守护希望特药器械医疗保险", "子女-*蔓婕", "2026-03-31"),
        "C137**1137": ("友邦优享长伴(2025)终身护理保险", "子女-*蔓婕", "2026-06-26"),
        "2007**5770": ("国寿稳泰团体年金保险(分红型)", "本人", "2007-12-01"),
        "2301**2953": ("友邦加惠(2024C)团体定期寿险", "本人", "2026-03-01"),
    }
    by_number = {policy["policy_number"]: policy for policy in report.policies}
    for policy_number, values in expected.items():
        policy = by_number[policy_number]
        assert (policy["product_name"], policy["insured"], policy["effective_date"]) == values

    old_policy = next(p for p in report.policies if p["policy_number"] == "T100**0001")
    assert "平安" in old_policy["insurer"]
    assert "长寿保险" in old_policy["product_name"].replace("⻓", "长")


def test_multiple_policy_headers_are_paired_with_detail_groups_in_order() -> None:
    page = """保单号:T109**0001 友邦保险
保单号:T004**0002 友邦保险
个人
 主险 友邦守护宝贝(2021)医疗保险 身故受益人法定
• 被保人:子女-*俊佑 • 投保人:本人
• 险种类别:健康-医疗保险
• 生效日期:2025-08-30 • 满期日期:2026-08-30
个人
 主险 友邦欣安益(2023)意外伤害保险 身故受益人法定
• 被保人:子女-*蔓婕 • 投保人:本人
• 险种类别:意外伤害保险
• 生效日期:2025-09-29 • 满期日期:2026-09-29
"""

    policies, issues = _parse_policies([page])

    assert not issues
    assert [policy["policy_number"] for policy in policies] == ["T109**0001", "T004**0002"]
    assert policies[0]["product_name"] == "友邦守护宝贝(2021)医疗保险"
    assert policies[0]["insured"] == "子女-*俊佑"
    assert policies[1]["product_name"] == "友邦欣安益(2023)意外伤害保险"
    assert policies[1]["insured"] == "子女-*蔓婕"


@pytest.mark.skipif(not SAMPLE_PATH.exists(), reason="私密回归样本未提供")
def test_wrong_password_is_rejected() -> None:
    with pytest.raises(PDFPasswordError):
        parse_pdf(SAMPLE_PATH, "not-the-password")


def test_scanned_pdf_reports_missing_ocr_cleanly(tmp_path: Path, monkeypatch) -> None:
    scanned = tmp_path / "scanned.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    with scanned.open("wb") as target:
        writer.write(target)

    def unavailable(_path):
        raise RuntimeError("OCR runtime unavailable")

    monkeypatch.setattr("app.parser.fitz.open", unavailable)
    with pytest.raises(UnsupportedReportError, match="扫描型 PDF.*OCR 不可用"):
        parse_pdf(scanned, "")


def _report_with_policy(**overrides) -> ParsedReport:
    policy = {
        "policy_number": "P123**4567",
        "insurer": "测试保险",
        "product_name": "测试终身寿险",
        "applicant": "示例客户",
        "insured": "示例客户",
        "effective_date": "2020-01-01",
        "expiry_date": "终身",
        "total_paid": 10_000.0,
        "cash_value": 8_000.0,
        "account_value": 0.0,
        "source_pages": [5],
        "confidence": 0.9,
    }
    policy.update(overrides)
    return ParsedReport(
        summary={"policy_count": 1, "customer_name": "示例客户"},
        policies=[policy],
        schedules=[],
    )


def test_merge_reports_flags_duplicate_policy_conflict() -> None:
    first = _report_with_policy(confidence=0.91, source_pages=[5])
    second = _report_with_policy(
        product_name="测试重大疾病保险",
        insured="另一客户",
        confidence=0.98,
        source_pages=[8],
    )

    merged = merge_reports([first, second])

    assert len(merged.policies) == 1
    assert merged.policies[0]["product_name"] == "测试重大疾病保险"
    assert merged.policies[0]["source_pages"] == [5, 8]
    conflict = next(item for item in merged.issues if item["code"] == "DUPLICATE_POLICY_CONFLICT")
    assert conflict["severity"] == "important"
    assert set(conflict["conflicting_fields"]) == {"product_name", "insured"}


def test_merge_reports_deduplicates_identical_policy_without_conflict() -> None:
    merged = merge_reports(
        [
            _report_with_policy(confidence=0.91, source_pages=[5]),
            _report_with_policy(confidence=0.95, source_pages=[8]),
        ]
    )

    assert len(merged.policies) == 1
    assert merged.policies[0]["source_pages"] == [5, 8]
    assert not any(item["code"] == "DUPLICATE_POLICY_CONFLICT" for item in merged.issues)


def test_merge_reports_rejects_different_customer_names() -> None:
    first = _report_with_policy()
    second = _report_with_policy(policy_number="P999**9999")
    first.summary["customer_name"] = "示例客户"
    second.summary["customer_name"] = "另一客户"

    with pytest.raises(ValueError, match="客户姓名不一致"):
        merge_reports([first, second])


@pytest.mark.parametrize("unknown_name", [None, "", "待确认客户", "未知客户"])
def test_merge_reports_rejects_any_report_without_reliable_customer_name(
    unknown_name: str | None,
) -> None:
    first = _report_with_policy()
    second = _report_with_policy(policy_number="P999**9999")
    first.summary["customer_name"] = "示例客户"
    second.summary["customer_name"] = unknown_name

    with pytest.raises(ValueError, match="未识别出可靠客户姓名"):
        merge_reports([first, second])
