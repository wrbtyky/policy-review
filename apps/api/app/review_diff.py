"""Deterministic incremental diff between a customer's consecutive policy reviews."""

from __future__ import annotations

from typing import Any

from .models import Review
from .money import difference

_TRACKED_POLICY_FIELDS = (
    ("product_name", "产品名称"),
    ("insurer", "保险公司"),
    ("insured", "被保人"),
    ("effective_date", "生效日期"),
    ("expiry_date", "满期日期"),
    ("payment_frequency", "交费频率"),
    ("payment_period", "交费期间"),
    ("total_paid", "累计已交"),
    ("cash_value", "现金价值"),
    ("beneficiary_type", "受益人类型"),
)


def diff_reviews(current: Review, previous: Review | None) -> dict[str, Any]:
    if previous is None:
        return {
            "hasPrevious": False,
            "previousReviewId": None,
            "previousReportDate": None,
            "addedPolicies": [],
            "removedPolicies": [],
            "changedPolicies": [],
            "summaryDeltas": {},
        }

    prev_map = {
        str(p.get("policy_number") or f"idx-{i}"): p
        for i, p in enumerate(previous.policies_json or [])
    }
    curr_map = {
        str(p.get("policy_number") or f"idx-{i}"): p
        for i, p in enumerate(current.policies_json or [])
    }

    added = [
        {
            "policyNumber": key,
            "productName": curr_map[key].get("product_name") or "产品名称待确认",
            "insured": curr_map[key].get("insured") or "待确认",
            "expiryDate": curr_map[key].get("expiry_date"),
        }
        for key in sorted(curr_map.keys() - prev_map.keys())
    ]
    removed = [
        {
            "policyNumber": key,
            "productName": prev_map[key].get("product_name") or "产品名称待确认",
            "insured": prev_map[key].get("insured") or "待确认",
            "expiryDate": prev_map[key].get("expiry_date"),
        }
        for key in sorted(prev_map.keys() - curr_map.keys())
    ]

    changed = []
    for key in sorted(curr_map.keys() & prev_map.keys()):
        before = prev_map[key]
        after = curr_map[key]
        field_changes = []
        for field_name, label in _TRACKED_POLICY_FIELDS:
            old_val = before.get(field_name)
            new_val = after.get(field_name)
            if old_val != new_val:
                field_changes.append(
                    {"field": field_name, "label": label, "before": old_val, "after": new_val}
                )
        if field_changes:
            changed.append(
                {
                    "policyNumber": key,
                    "productName": after.get("product_name")
                    or before.get("product_name")
                    or "产品名称待确认",
                    "changes": field_changes,
                }
            )

    prev_summary = previous.summary_json or {}
    curr_summary = current.summary_json or {}
    summary_deltas: dict[str, Any] = {}
    for metric in ("total_paid", "cash_value", "account_value", "next_year_premium"):
        summary_deltas[metric] = difference(curr_summary.get(metric), prev_summary.get(metric))
    prev_count = prev_summary.get("policy_count")
    curr_count = curr_summary.get("policy_count")
    summary_deltas["policy_count"] = (
        curr_count - prev_count
        if isinstance(curr_count, int) and isinstance(prev_count, int)
        else None
    )

    return {
        "hasPrevious": True,
        "previousReviewId": previous.id,
        "previousReportDate": prev_summary.get("report_date"),
        "addedPolicies": added,
        "removedPolicies": removed,
        "changedPolicies": changed,
        "summaryDeltas": summary_deltas,
    }
