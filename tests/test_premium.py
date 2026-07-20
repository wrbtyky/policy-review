from __future__ import annotations

from app.premium import build_reconciliation, expected_months
from app.review_domain import normalize_review_data


def _year_rows(amounts: list[float]) -> list[dict]:
    months = expected_months("2026年7月")
    return [
        {
            "month": month,
            "amount": amount,
            "policy_numbers": [],
            "line_items": [],
            "line_items_complete": False,
            "source_pages": [15],
        }
        for month, amount in zip(months, amounts, strict=True)
    ]


def test_source_pdf_mismatch_preserves_both_li_yang_totals() -> None:
    schedules = _year_rows(
        [2093.25, 4289.25, 5053.25, 3400, 0, 1200, 7000, 1150, 14761.55, 307, 6850, 5400]
    )

    result = build_reconciliation(53_304.30, schedules)

    assert result["reported_total"] == 53_304.30
    assert result["schedule_total"] == 51_504.30
    assert result["difference"] == 1_800.00
    assert result["status"] == "source_inconsistent"
    assert result["requires_confirmation"] is True


def test_missing_continuation_months_are_named_instead_of_hidden() -> None:
    months = expected_months("2026年4月")[:10]
    schedules = [{"month": month, "amount": 100} for month in months]

    result = build_reconciliation(10_000, schedules)

    assert result["status"] == "incomplete"
    assert result["missing_months"] == ["2027年2月", "2027年3月"]


def test_normalization_never_overwrites_reported_total_with_schedule_sum() -> None:
    schedules = _year_rows([100] * 12)
    summary, _, _, issues = normalize_review_data(
        {
            "customer_name": "示例客户",
            "next_year_premium": 1_500,
            "reported_next_year_premium": 1_500,
        },
        [],
        schedules,
        [],
    )

    assert summary["reported_next_year_premium"] == 1_500
    assert summary["calculated_next_year_premium"] == 1_200
    assert summary["next_year_premium"] == 1_500
    assert summary["premium_reconciliation"]["requires_confirmation"] is True
    assert issues[0]["code"] == "PREMIUM_SCHEDULE_MISMATCH"


def test_operator_selection_sets_formal_total_and_resolves_premium_issue() -> None:
    schedules = _year_rows([100] * 12)
    summary, _, _, issues = normalize_review_data(
        {
            "reported_next_year_premium": 1_500,
            "premium_reconciliation": {
                "selected_basis": "schedule",
                "confirmed_by": "advisor",
                "confirmed_at": "2026-07-20T10:00:00+00:00",
                "confirmation_note": "已对照原报告逐月表。",
            },
        },
        [],
        schedules,
        [],
    )

    assert summary["next_year_premium"] == 1_200
    assert summary["premium_reconciliation"]["requires_confirmation"] is False
    assert issues[0]["resolved"] is True
    assert issues[0]["resolved_by"] == "advisor"
