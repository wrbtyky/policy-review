from __future__ import annotations

from typing import Any

from .premium import build_reconciliation, normalize_schedule, sync_premium_issues
from .schemas import PolicyRecord, ReviewIssue, ReviewSchedule, ReviewSummary


def normalize_review_data(
    summary: dict[str, Any],
    policies: list[dict[str, Any]],
    schedules: list[dict[str, Any]],
    issues: list[dict[str, Any]],
    *,
    invalidate_premium_selection: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate a draft and deterministically rebuild all derived totals."""

    validated_policies = [
        PolicyRecord.model_validate(item).model_dump(mode="json") for item in policies
    ]
    validated_schedules = []
    for item in schedules:
        normalized_schedule = normalize_schedule(item)
        validated_schedules.append(
            ReviewSchedule.model_validate(normalized_schedule).model_dump(mode="json")
        )
    validated_issues = [
        ReviewIssue.model_validate(item).model_dump(mode="json") for item in issues
    ]
    validated_summary = ReviewSummary.model_validate(summary).model_dump(mode="json")

    validated_summary["policy_count"] = len(validated_policies)
    validated_summary["total_paid"] = round(
        sum(float(item.get("total_paid") or 0) for item in validated_policies), 2
    )
    validated_summary["cash_value"] = round(
        sum(float(item.get("cash_value") or 0) for item in validated_policies), 2
    )
    validated_summary["account_value"] = round(
        sum(float(item.get("account_value") or 0) for item in validated_policies), 2
    )
    reported_total = validated_summary.get("reported_next_year_premium")
    if reported_total in (None, 0, 0.0) and not validated_summary.get("premium_reconciliation"):
        reported_total = validated_summary.get("next_year_premium")
    reconciliation = build_reconciliation(
        reported_total,
        validated_schedules,
        validated_summary.get("premium_reconciliation"),
        invalidate_selection=invalidate_premium_selection,
    )
    validated_summary["reported_next_year_premium"] = reconciliation["reported_total"]
    validated_summary["calculated_next_year_premium"] = reconciliation["schedule_total"]
    validated_summary["next_year_premium"] = reconciliation["selected_premium"]
    validated_summary["premium_reconciliation"] = reconciliation
    validated_issues = sync_premium_issues(validated_issues, reconciliation)

    applicant_only = insured_only = both = 0
    for policy in validated_policies:
        is_applicant = str(policy.get("applicant") or "").strip() == "本人"
        is_insured = str(policy.get("insured") or "").strip() == "本人"
        applicant_only += int(is_applicant and not is_insured)
        insured_only += int(is_insured and not is_applicant)
        both += int(is_applicant and is_insured)
    validated_summary["applicant_only"] = applicant_only
    validated_summary["insured_only"] = insured_only
    validated_summary["applicant_and_insured"] = both

    return (
        validated_summary,
        validated_policies,
        validated_schedules,
        validated_issues,
    )
