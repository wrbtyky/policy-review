from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from app.parser import (
    ParsedReport,
    PDFPasswordError,
    UnsupportedReportError,
    _parse_policies,
    _parse_schedules,
    merge_reports,
    parse_pdf,
)
from pypdf import PdfWriter

SAMPLE_PATH = Path(os.getenv("POLICY_REVIEW_SAMPLE_PDF", "__private_sample_not_configured__"))
SAMPLE_PASSWORD = os.getenv("POLICY_REVIEW_SAMPLE_PASSWORD")
EXPECTATIONS_PATH = Path(
    os.getenv("POLICY_REVIEW_SAMPLE_EXPECTATIONS", "__private_expectations_not_configured__")
)


@pytest.mark.skipif(
    not SAMPLE_PATH.exists() or not SAMPLE_PASSWORD or not EXPECTATIONS_PATH.exists(),
    reason="私密回归样本、密码或忽略跟踪的期望值文件未提供",
)
def test_real_report_regression() -> None:
    expectations = json.loads(EXPECTATIONS_PATH.read_text(encoding="utf-8"))
    report = parse_pdf(SAMPLE_PATH, SAMPLE_PASSWORD, "private-sample")
    for field, expected in expectations["summary"].items():
        assert report.summary[field] == expected
    assert len(report.policies) == expectations["summary"]["policy_count"]
    assert all(policy["product_name"] for policy in report.policies)
    assert all(policy["insured"] for policy in report.policies)
    assert all(policy["effective_date"] for policy in report.policies)
    assert any(policy.get("beneficiary_type") for policy in report.policies)
    assert any(policy.get("riders") for policy in report.policies)

    by_number = {policy["policy_number"]: policy for policy in report.policies}
    for policy_number, expected in expectations.get("policies", {}).items():
        policy = by_number[policy_number]
        for field, expected_value in expected.items():
            assert policy[field] == expected_value
    for policy_number in expectations.get("requiredPolicyNumbers", []):
        assert policy_number in by_number


def test_multiple_policy_headers_are_paired_with_detail_groups_in_order() -> None:
    page = """保单号:T109**0001 友邦保险
保单号:T004**0002 友邦保险
个人
 主险 友邦守护宝贝(2021)医疗保险 身故受益人法定
• 被保人:子女-*甲 • 投保人:本人
• 险种类别:健康-医疗保险
• 生效日期:2025-08-30 • 满期日期:2026-08-30
个人
 主险 友邦欣安益(2023)意外伤害保险 身故受益人法定
• 被保人:子女-*乙 • 投保人:本人
• 险种类别:意外伤害保险
• 生效日期:2025-09-29 • 满期日期:2026-09-29
"""

    policies, issues = _parse_policies([page])

    assert not issues
    assert [policy["policy_number"] for policy in policies] == ["T109**0001", "T004**0002"]
    assert policies[0]["product_name"] == "友邦守护宝贝(2021)医疗保险"
    assert policies[0]["insured"] == "子女-*甲"
    assert policies[1]["product_name"] == "友邦欣安益(2023)意外伤害保险"
    assert policies[1]["insured"] == "子女-*乙"


def test_monthly_schedule_includes_untitled_continuation_pages() -> None:
    pages = [
        """月度交费备忘录
未来1年的月度待交费金额合计为 300.00元
2026年4月
P100**0001 100.00 100.00
""",
        """2026年5月
P200**0002 200.00 200.00
""",
        "未来年度交费明细\n2026年 保费 300.00",
    ]

    total, schedules = _parse_schedules(pages)

    assert total == 300
    assert [item["month"] for item in schedules] == ["2026年4月", "2026年5月"]
    assert schedules[1]["source_pages"] == [2]
    assert schedules[1]["line_items"][0]["policy_number"] == "P200**0002"
    assert schedules[1]["line_items"][0]["amount"] == 200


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
    with pytest.raises(UnsupportedReportError, match="扫描页.*OCR"):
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


def test_merge_reports_does_not_double_count_duplicate_overview_premium() -> None:
    first = _report_with_policy()
    first.summary["reported_next_year_premium"] = 1200.0
    first.summary["next_year_premium"] = 1200.0
    first.schedules = [{"month": "2026年7月", "amount": 1200.0}]
    second = _report_with_policy(source_pages=[8])
    second.summary["reported_next_year_premium"] = 1200.0
    second.summary["next_year_premium"] = 1200.0
    second.schedules = [{"month": "2026年7月", "amount": 1200.0}]

    merged = merge_reports([first, second])

    assert merged.summary["reported_next_year_premium"] == 1200.0
    assert merged.summary["calculated_next_year_premium"] == 1200.0
    assert merged.summary["premium_reconciliation"]["status"] == "incomplete"


def test_merge_reports_rejects_different_customer_names() -> None:
    first = _report_with_policy()
    second = _report_with_policy(policy_number="P999**9999")
    first.summary["customer_name"] = "示例客户"
    second.summary["customer_name"] = "另一客户"

    with pytest.raises(ValueError, match="客户姓名不一致"):
        merge_reports([first, second])


def test_merge_keeps_source_page_with_its_original_document():
    first = _report_with_policy(source_file_id="file-a", confidence=0.9, source_pages=[5])
    second = _report_with_policy(source_file_id="file-b", confidence=0.98, source_pages=[8])
    merged = merge_reports([first, second])
    assert merged.policies[0]["source_file_id"] == "file-b"
    assert merged.policies[0]["source_pages"] == [8]
    assert len(merged.policies[0]["source_variants"]) == 2
    assert any(item["code"] == "MULTI_SOURCE_IDENTITY_UNVERIFIED" for item in merged.issues)


def test_merge_does_not_equate_unknown_schedule_amount_with_explicit_zero():
    first = _report_with_policy()
    second = _report_with_policy()
    first.schedules = [{"month": "2026年1月", "amount": None}]
    second.schedules = [{"month": "2026年1月", "amount": 0}]
    merged = merge_reports([first, second])
    assert any(item["code"] == "PREMIUM_SCHEDULE_CONFLICT" for item in merged.issues)
    assert merged.schedules[0]["amount"] is None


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


def test_parse_summary_skips_intro_page_mentioning_policy_count_prose() -> None:
    from app.parser import _parse_summary

    pages = [
        "客户姓名：测试样例\n生成日期：2026-03-19",
        "报告概览\n保单概览：展示您持有的保单整体情况，包括有效保单件数、累计已交保费、现金价值等信息。",
        "保障小贴士",
        "目录\n01 保单概览",
        (
            "您的保单\n保单概览\n"
            "9件\n有效保单件数\n"
            "0件\n仅作为投保人\n"
            "6件\n仅作为被保人\n"
            "3件\n作为投保人和被保人\n"
            "1.58万元\n累计已交保费\n"
            "现金价值 0.06万元\n"
            "累计红利 0.00万元\n"
            "账户价值 0.00万元\n"
            "2026-03-19 09:23:02"
        ),
    ]
    summary, overview_page = _parse_summary(pages)
    assert overview_page == 5
    assert summary["policy_count"] == 9
    assert summary["applicant_only"] == 0
    assert summary["insured_only"] == 6
    assert summary["applicant_and_insured"] == 3
    assert summary["total_paid"] == 15800.0
    assert summary["cash_value"] == 600.0
    assert summary["dividends"] == 0.0
    assert summary["account_value"] == 0.0
