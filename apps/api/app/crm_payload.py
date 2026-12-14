from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .models import Review
from .report_view import build_report_view

SUMMARY_KEYS = (
    "report_date",
    "policy_count",
    "applicant_only",
    "insured_only",
    "applicant_and_insured",
    "total_paid",
    "cash_value",
    "account_value",
    "dividends",
    "next_year_premium",
    "future_ten_year_premium",
    "future_total_premium",
    "premium_reconciliation",
    "family_roster_confirmed",
    "household_members",
)

POLICY_KEYS = (
    "policy_number",
    "insurer",
    "product_name",
    "main_or_rider",
    "category",
    "applicant",
    "insured",
    "effective_date",
    "expiry_date",
    "payment_frequency",
    "payment_period",
    "coverage_details",
    "total_paid",
    "cash_value",
    "account_value",
    "beneficiary_type",
    "riders",
    "source_pages",
    "source_file_id",
    "field_evidence",
    "confidence",
    "review_state",
)


def crm_review_payload(review: Review, reviewed_by: str) -> dict[str, Any]:
    """Build the deterministic, human-confirmed subset written to Hermes CRM.

    AI sessions, prompts and AI conclusions are intentionally excluded.
    """

    summary = review.summary_json or {}
    base = {
        "summary": summary,
        "policies": review.policies_json or [],
        "schedules": review.schedules_json or [],
        "issues": review.issues_json or [],
    }
    view = build_report_view(base)
    return {
        "schemaVersion": "policy-review-crm/v1",
        "reviewSnapshotId": review.snapshot_id,
        "reviewedAt": datetime.now(UTC).isoformat(),
        "reviewedBy": reviewed_by,
        "source": "policy-review",
        "parserVersion": review.parser_version,
        "insightRuleVersion": view["insights"]["version"],
        "assessment": view["insights"]["assessment"],
        "customerName": review.customer.name,
        "summary": {key: summary.get(key) for key in SUMMARY_KEYS},
        "coverageSummary": summary.get("coverage") or {},
        "familyCoverage": [
            {
                "name": member.get("name"),
                "relation": member.get("relation"),
                "policyCount": member.get("policyCount"),
                "coverage": member.get("coverage"),
            }
            for member in view.get("members", [])
        ],
        "policies": [
            {key: policy.get(key) for key in POLICY_KEYS} for policy in (review.policies_json or [])
        ],
        "schedules": review.schedules_json or [],
        "issues": [
            {
                "code": issue.get("code"),
                "severity": issue.get("severity"),
                "message": issue.get("message"),
                "policy_number": issue.get("policy_number"),
                "resolved": bool(issue.get("resolved")),
            }
            for issue in (review.issues_json or [])
        ],
    }
