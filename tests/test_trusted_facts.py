from __future__ import annotations

from decimal import Decimal

import pytest
from app.money import difference, money, sum_money
from app.parser import _parse_coverage, _parse_schedules, _parse_summary
from app.premium import build_reconciliation, expected_months, normalize_schedule
from app.report_view import build_report_view
from app.review_domain import normalize_review_data
from app.schemas import PolicyRecord, ReviewSummary
from pydantic import ValidationError


@pytest.mark.parametrize("value", [None, ""])
def test_missing_money_is_unknown_not_zero(value):
    assert money(value) is None
    assert PolicyRecord(policy_number="S001**0001", total_paid=value).total_paid is None


@pytest.mark.parametrize("value", [-1, "NaN", "Infinity", float("inf"), True, "not-money"])
def test_invalid_money_is_rejected(value):
    with pytest.raises((ValueError, ValidationError)):
        ReviewSummary(total_paid=value)


def test_cent_exact_rounding_and_complete_sum():
    assert money(Decimal("1.005")) == 1.01
    assert sum_money([0.1, 0.2]) == 0.3
    assert difference(0.3, 0.2) == 0.1
    assert sum_money([0, None]) is None
    assert sum_money([]) is None
    assert sum_money([0, 0]) == 0


def test_empty_or_partial_financial_data_cannot_be_matched():
    assert build_reconciliation(None, [])["status"] == "unavailable"
    rows = [{"month": month, "amount": 1} for month in expected_months("2026年1月")]
    result = build_reconciliation(12, rows)
    assert result["status"] == "totals_only"
    assert result["verification_complete"] is False
    assert normalize_schedule({"month": "2026年1月", "amount": 100})["calculated_amount"] is None
    rows[0]["amount"] = None
    result = build_reconciliation(12, rows, {"selected_basis": "reported"})
    assert result["selected_basis"] is None
    assert result["schedule_total"] is None


def test_one_cent_difference_and_manual_selection_do_not_hide_uncertainty():
    rows = [
        {
            "month": month,
            "amount": 1,
            "line_items_complete": True,
            "line_items": [{"policy_number": "S001**0001", "amount": 1}],
        }
        for month in expected_months("2026年1月")
    ]
    result = build_reconciliation(12.01, rows, {"selected_basis": "reported"})
    assert result["difference"] == 0.01
    assert result["status"] == "source_inconsistent"
    assert result["cause"] == "not_determined"
    assert result["verification_complete"] is False


def test_unknown_policy_amount_makes_aggregate_unknown():
    summary, _, _, _ = normalize_review_data(
        {},
        [
            {"policy_number": "S001**0001", "total_paid": 100},
            {"policy_number": "S001**0002", "total_paid": None},
        ],
        [],
        [],
    )
    assert summary["total_paid"] is None


def test_unread_overview_counts_are_not_zero():
    summary, _ = _parse_summary(["有效保单件数\n0件 仅作为投保人"])
    assert summary["policy_count"] is None
    assert summary["applicant_only"] == 0
    assert summary["insured_only"] is None
    assert ReviewSummary().policy_count is None


@pytest.mark.parametrize("unknown", [None, "", "被保人待确认", "身份未知", "未识别"])
def test_unread_role_cannot_be_counted_as_not_the_report_customer(unknown):
    summary, _, _, _ = normalize_review_data(
        {}, [{"policy_number": "S001**0001", "applicant": "本人", "insured": unknown}], [], []
    )
    assert summary["applicant_only"] is None
    assert summary["insured_only"] is None
    assert summary["applicant_and_insured"] is None


def test_full_name_and_self_label_refer_to_same_customer_in_role_counts():
    summary, _, _, _ = normalize_review_data(
        {"customer_name": "合成客户甲"},
        [
            {"policy_number": "S001**0001", "applicant": "本人", "insured": "合成客户甲"},
            {"policy_number": "S001**0002", "applicant": "本人", "insured": "配偶"},
        ],
        [],
        [],
    )
    assert summary["applicant_and_insured"] == 1
    assert summary["applicant_only"] == 1
    assert summary["insured_only"] == 0


@pytest.mark.parametrize("value", [True, -1, 1.5, "1"])
def test_policy_counts_reject_invalid_types_and_negative_values(value):
    with pytest.raises(ValidationError):
        ReviewSummary(policy_count=value)


def test_continuation_not_toc_is_used_and_rolling_year_can_have_thirteen_months():
    months = expected_months("2026年7月", 13)
    lines = [f"{month} S001**0001 测试保险 100.00 100.00" for month in months]
    pages = [
        "目录 月度交费备忘录 未来年度交费明细 2025年1月 999.00",
        "月度交费备忘录 未来1年的月度待交费金额合计为1,300.00元\n" + "\n".join(lines[:12]),
        lines[12] + "\n首月金额不包含当前已过交费期限的保费",
        "未来年度交费明细 2028年1月 999.00",
    ]
    total, rows = _parse_schedules(pages)
    assert total == 1300
    assert len(rows) == 13
    assert rows[-1]["source_pages"] == [3]
    assert all(row["line_items_complete"] for row in rows)
    assert rows[-1]["line_items"][0]["source_row_hash"]
    result = build_reconciliation(total, rows)
    assert result["status"] == "matched"
    assert result["period_boundary_status"] == "requires_source_review"


def test_column_separated_policy_and_amounts_are_not_guessed_as_row_pairs():
    _, rows = _parse_schedules(
        [
            "月度交费备忘录 未来1年的月度待交费金额合计为100.00元\n"
            "2026年1月 S001**0001\nS002**0002\n30.00\n70.00\n100.00"
        ]
    )
    assert rows[0]["line_items_complete"] is False
    assert rows[0]["calculated_amount"] is None


def test_month_split_across_pages_repeats_total_but_adds_disjoint_policies():
    pages = [
        "月度交费备忘录 未来1年的月度待交费金额合计为300.00元\n"
        "2026年1月 S001**0001 测试保险 100.00 300.00",
        "2026年1月 S002**0002 测试保险 200.00 300.00",
    ]
    total, rows = _parse_schedules(pages)
    assert total == 300
    assert len(rows) == 1
    assert rows[0]["amount"] == 300
    assert rows[0]["calculated_amount"] == 300
    assert rows[0]["difference"] == 0
    assert rows[0]["source_pages"] == [1, 2]
    assert [line["source_page"] for line in rows[0]["line_items"]] == [1, 2]
    assert rows[0]["continuation_merged"] is True


def test_duplicate_page_or_conflicting_month_total_is_not_silently_removed():
    page = "2026年1月 S001**0001 测试保险 100.00 100.00"
    _, rows = _parse_schedules(
        ["月度交费备忘录 未来1年的月度待交费金额合计为100.00元\n" + page, page]
    )
    assert len(rows) == 2
    assert build_reconciliation(100, rows)["duplicate_months"] == ["2026年1月"]


def test_no_policies_or_positive_amount_does_not_prove_adequacy():
    view = build_report_view(
        {
            "summary": {"report_date": "2026-01-01", "coverage": {"medical": "100000.00"}},
            "policies": [
                {"policy_number": "S001**0001", "insured": "本人", "product_name": "测试医疗保险"}
            ],
        }
    )
    assert view["insights"]["assessment"]["status"] == "insufficient_information"
    assert not any(item["status"] == "good" for item in view["insights"]["checklist"])
    assert all(
        item["assessment_status"] == "insufficient_information"
        for item in view["insights"]["checklist"]
    )
    assert _parse_coverage([])["waiver"] is None
    empty = build_report_view({})
    assert (
        next(item for item in empty["insights"]["checklist"] if item["key"] == "quality")["status"]
        != "info"
    )


def test_confirmed_roster_can_include_people_without_a_policy():
    view = build_report_view(
        {"summary": {"household_members": ["配偶"], "family_roster_confirmed": True}}
    )
    assert view["members"][0]["name"] == "配偶"
    assert view["members"][0]["policyCount"] == 0
    assert view["insights"]["assessment"]["status"] == "insufficient_information"


def test_unknown_responsibility_and_waiver_are_not_rendered_as_null_or_negative():
    view = build_report_view(
        {"summary": {"coverage": {"medical": None, "waiver": None, "death": "0.00"}}}
    )
    values = {item["key"]: item["value"] for item in view["coverageRows"]}
    assert values == {"medical": "待核实", "waiver": "待核实", "death": "0.00"}
