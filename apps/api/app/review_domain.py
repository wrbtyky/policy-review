from __future__ import annotations

from typing import Any

from .money import sum_money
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
    for field in ("total_paid", "cash_value", "account_value"):
        validated_summary[field] = sum_money([item.get(field) for item in validated_policies])
    reported_total = validated_summary.get("reported_next_year_premium")
    if reported_total is None and not validated_summary.get("premium_reconciliation"):
        reported_total = validated_summary.get("next_year_premium")
    reconciliation = build_reconciliation(
        reported_total,
        validated_schedules,
        validated_summary.get("premium_reconciliation"),
        invalidate_selection=invalidate_premium_selection,
        period_start=validated_summary.get("premium_period_start"),
    )
    validated_summary["reported_next_year_premium"] = reconciliation["reported_total"]
    validated_summary["calculated_next_year_premium"] = reconciliation["schedule_total"]
    validated_summary["next_year_premium"] = reconciliation["selected_premium"]
    validated_summary["premium_reconciliation"] = reconciliation
    validated_issues = sync_premium_issues(validated_issues, reconciliation)

    applicant_only = insured_only = both = 0
    roles_complete = True
    customer_name = validated_summary["customer_name"].strip()
    self_labels = {"本人"}
    if customer_name and not any(word in customer_name for word in ("待确认", "未知")):
        self_labels.add(customer_name)
    for policy in validated_policies:
        applicant = str(policy.get("applicant") or "").strip()
        insured = str(policy.get("insured") or "").strip()
        if any(
            not role or any(word in role for word in ("待确认", "待核实", "未知", "不详", "未识别"))
            for role in (applicant, insured)
        ):
            roles_complete = False
            continue
        is_applicant = applicant in self_labels
        is_insured = insured in self_labels
        applicant_only += int(is_applicant and not is_insured)
        insured_only += int(is_insured and not is_applicant)
        both += int(is_applicant and is_insured)
    validated_summary["applicant_only"] = applicant_only if roles_complete else None
    validated_summary["insured_only"] = insured_only if roles_complete else None
    validated_summary["applicant_and_insured"] = both if roles_complete else None

    return (
        validated_summary,
        validated_policies,
        validated_schedules,
        validated_issues,
    )
