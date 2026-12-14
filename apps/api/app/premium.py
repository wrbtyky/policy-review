from __future__ import annotations

import re
from calendar import monthrange
from datetime import datetime
from typing import Any

from .money import difference, format_money, money, sum_money

PREMIUM_TOLERANCE = 0.01


RECONCILIATION_VERSION = "premium-v2"


def normalize_month(value: str) -> str:
    raw = str(value or "").strip()
    for pattern in ("%Y年%m月", "%Y年%-m月"):
        try:
            parsed = datetime.strptime(raw, pattern)
            return f"{parsed.year}年{parsed.month}月"
        except (ValueError, OSError):
            continue
    return raw


def expected_months(first_month: str | None, count: int = 12) -> list[str]:
    if not first_month:
        return []
    raw = normalize_month(first_month)
    try:
        year_text, month_text = raw.removesuffix("月").split("年", 1)
        year, month = int(year_text), int(month_text)
        monthrange(year, month)
    except (TypeError, ValueError):
        return []
    result: list[str] = []
    for offset in range(count):
        absolute = year * 12 + month - 1 + offset
        result.append(f"{absolute // 12}年{absolute % 12 + 1}月")
    return result


def normalize_schedule(item: dict[str, Any]) -> dict[str, Any]:
    result = dict(item)
    result["month"] = normalize_month(str(result.get("month") or ""))
    result["amount"] = money(result.get("amount"))
    line_items = []
    for raw in result.get("line_items") or []:
        entry = dict(raw)
        entry["policy_number"] = str(entry.get("policy_number") or "").strip()
        entry["amount"] = money(entry.get("amount"))
        entry["source"] = "manual" if entry.get("source") == "manual" else "parser"
        page = entry.get("source_page")
        entry["source_page"] = int(page) if page not in (None, "") else None
        line_items.append(entry)
    result["line_items"] = line_items
    result["line_items_complete"] = (
        bool(result.get("line_items_complete"))
        and all(entry["amount"] is not None and entry["policy_number"] for entry in line_items)
        and (bool(line_items) or result["amount"] == 0)
    )
    calculated = (
        sum_money([entry["amount"] for entry in line_items], require_complete=False)
        if result["line_items_complete"]
        else None
    )
    result["calculated_amount"] = calculated
    result["difference"] = difference(result["amount"], calculated)
    policy_numbers = [
        str(value).strip() for value in result.get("policy_numbers") or [] if str(value).strip()
    ]
    policy_numbers.extend(entry["policy_number"] for entry in line_items if entry["policy_number"])
    result["policy_numbers"] = list(dict.fromkeys(policy_numbers))
    source_pages = [int(value) for value in result.get("source_pages") or [] if value]
    source_pages.extend(
        int(entry["source_page"]) for entry in line_items if entry.get("source_page")
    )
    result["source_pages"] = sorted(set(source_pages))
    result["review_state"] = "edited" if result.get("review_state") == "edited" else "auto"
    return result


def build_reconciliation(
    reported_total: Any,
    schedules: list[dict[str, Any]],
    previous: dict[str, Any] | None = None,
    *,
    invalidate_selection: bool = False,
    period_start: str | None = None,
) -> dict[str, Any]:
    normalized = [normalize_schedule(item) for item in schedules]
    reported = money(reported_total)
    schedule_total = sum_money([item["amount"] for item in normalized])
    ordered_months = sorted(
        [item["month"] for item in normalized if item["month"]],
        key=lambda month: tuple(int(part) for part in re.findall(r"\d+", month)),
    )
    first_month = period_start or (ordered_months[0] if ordered_months else None)
    # A rolling year can touch thirteen calendar months. The table's continuation
    # is evidence, not an extra month to discard in order to fit a twelve-row UI.
    thirteen = expected_months(first_month, 13)
    month_count = 13 if thirteen and thirteen[-1] in ordered_months else 12
    expected = expected_months(first_month, month_count)
    missing = [month for month in expected if month not in set(ordered_months)]
    duplicate_months = sorted(
        {month for month in ordered_months if ordered_months.count(month) > 1}
    )
    unverified_months = [item["month"] for item in normalized if not item["line_items_complete"]]
    month_differences = [
        item["month"]
        for item in normalized
        if item["difference"] is not None and abs(item["difference"]) >= PREMIUM_TOLERANCE
    ]
    delta = difference(reported, schedule_total)
    if reported is None or schedule_total is None or not normalized:
        status = "unavailable"
    elif missing or duplicate_months or not expected or len(normalized) != month_count:
        status = "incomplete"
    elif month_differences:
        status = "month_mismatch"
    elif delta is not None and abs(delta) >= PREMIUM_TOLERANCE:
        status = "source_inconsistent"
    elif unverified_months:
        status = "totals_only"
    else:
        status = "matched"

    prior = previous or {}
    selected_basis = None if invalidate_selection else prior.get("selected_basis")
    if selected_basis not in {"reported", "schedule", "no_upcoming"}:
        selected_basis = None
    if status == "unavailable":
        if selected_basis != "no_upcoming":
            selected_basis = None
    elif selected_basis == "no_upcoming":
        selected_basis = None
    if status == "matched":
        selected_basis = "reported"
    if selected_basis == "no_upcoming":
        selected_premium = 0.0
    elif selected_basis == "reported":
        selected_premium = reported
    elif selected_basis == "schedule":
        selected_premium = schedule_total
    else:
        selected_premium = reported
    return {
        "rule_version": RECONCILIATION_VERSION,
        "reported_total": reported,
        "schedule_total": schedule_total,
        "difference": delta,
        "status": status,
        "expected_months": expected,
        "period_basis": "source_calendar_span",
        "period_boundary_status": "requires_source_review",
        "missing_months": missing,
        "duplicate_months": duplicate_months,
        "unverified_months": unverified_months,
        "verification_complete": status == "matched",
        "cause": "not_determined" if status != "matched" else "verified_arithmetic",
        "month_differences": month_differences,
        "selected_basis": selected_basis,
        "selected_premium": selected_premium,
        "confirmed_by": prior.get("confirmed_by") if selected_basis else None,
        "confirmed_at": prior.get("confirmed_at") if selected_basis else None,
        "confirmation_note": prior.get("confirmation_note") if selected_basis else None,
        "source_pages": sorted(
            {page for item in normalized for page in item.get("source_pages") or []}
        ),
        "requires_confirmation": status != "matched" and selected_basis is None,
    }


def premium_issue(reconciliation: dict[str, Any]) -> dict[str, Any] | None:
    status = reconciliation.get("status")
    if status == "matched":
        return None
    reported = format_money(reconciliation.get("reported_total"))
    calculated = format_money(reconciliation.get("schedule_total"))
    delta = reconciliation.get("difference")
    delta_text = f"{delta:,.2f} 元" if delta is not None else "待核实"
    if status in {"unavailable", "totals_only"}:
        message = (
            "缴费资料未取得完整金额，不能判定一致；请核对原文并补齐金额。"
            if status == "unavailable"
            else "概览与月度总额相等，但逐保单明细尚未核验；金额相等不代表逐行核对完成。"
        )
        code = "PREMIUM_DATA_UNAVAILABLE" if status == "unavailable" else "PREMIUM_LINES_UNVERIFIED"
        severity = "important"
    elif status == "incomplete":
        missing = "、".join(reconciliation.get("missing_months") or []) or "未知月份"
        message = (
            f"逐月缴费表缺少 {missing} 或存在重复/期间不完整；当前合计 {calculated}，"
            f"原报告概览 {reported}，差额 {delta_text}。"
        )
        code = "PREMIUM_SCHEDULE_INCOMPLETE"
        severity = "important"
    elif status == "month_mismatch":
        months = "、".join(reconciliation.get("month_differences") or [])
        message = f"{months} 的月度总额与逐保单合计不一致，请展开核对。"
        code = "PREMIUM_MONTH_MISMATCH"
        severity = "important"
    else:
        message = (
            f"原报告概览 {reported}，逐月明细合计 {calculated}，"
            f"相差 {delta_text}；原因待核实，请排查漏页、错行、期间和原报告差异。"
            "人工选择采用口径不等于差异原因已查明。"
        )
        code = "PREMIUM_SCHEDULE_MISMATCH"
        severity = "attention"
    resolved = not reconciliation.get("requires_confirmation", True)
    return {
        "code": code,
        "severity": severity,
        "message": message,
        "resolved": resolved,
        "resolved_by": reconciliation.get("confirmed_by") if resolved else None,
    }


def sync_premium_issues(
    issues: list[dict[str, Any]], reconciliation: dict[str, Any]
) -> list[dict[str, Any]]:
    premium_codes = {
        "PREMIUM_SCHEDULE_MISMATCH",
        "PREMIUM_SCHEDULE_INCOMPLETE",
        "PREMIUM_MONTH_MISMATCH",
        "PREMIUM_DATA_UNAVAILABLE",
        "PREMIUM_LINES_UNVERIFIED",
    }
    retained = [dict(item) for item in issues if item.get("code") not in premium_codes]
    issue = premium_issue(reconciliation)
    if issue:
        retained.append(issue)
    return retained
