from __future__ import annotations

from calendar import monthrange
from datetime import datetime
from typing import Any

PREMIUM_TOLERANCE = 0.01


def _money(value: Any) -> float:
    try:
        return round(float(value or 0), 2)
    except (TypeError, ValueError):
        return 0.0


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
    result["amount"] = _money(result.get("amount"))
    line_items = []
    for raw in result.get("line_items") or []:
        entry = dict(raw)
        entry["policy_number"] = str(entry.get("policy_number") or "").strip()
        entry["amount"] = _money(entry.get("amount"))
        entry["source"] = "manual" if entry.get("source") == "manual" else "parser"
        page = entry.get("source_page")
        entry["source_page"] = int(page) if page not in (None, "") else None
        line_items.append(entry)
    result["line_items"] = line_items
    result["line_items_complete"] = bool(result.get("line_items_complete"))
    calculated = (
        round(sum(entry["amount"] for entry in line_items), 2)
        if result["line_items_complete"]
        else result["amount"]
    )
    result["calculated_amount"] = calculated
    result["difference"] = round(result["amount"] - calculated, 2)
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
    result["review_state"] = (
        "edited" if result.get("review_state") == "edited" else "auto"
    )
    return result


def build_reconciliation(
    reported_total: Any,
    schedules: list[dict[str, Any]],
    previous: dict[str, Any] | None = None,
    *,
    invalidate_selection: bool = False,
) -> dict[str, Any]:
    normalized = [normalize_schedule(item) for item in schedules]
    reported = _money(reported_total)
    schedule_total = round(sum(item["amount"] for item in normalized), 2)
    ordered_months = [item["month"] for item in normalized if item["month"]]
    expected = expected_months(ordered_months[0] if ordered_months else None)
    missing = [month for month in expected if month not in set(ordered_months)]
    month_differences = [
        item["month"]
        for item in normalized
        if item["line_items_complete"] and abs(item["difference"]) > PREMIUM_TOLERANCE
    ]
    if missing:
        status = "incomplete"
    elif month_differences:
        status = "month_mismatch"
    elif abs(reported - schedule_total) > PREMIUM_TOLERANCE:
        status = "source_inconsistent"
    else:
        status = "matched"

    prior = previous or {}
    selected_basis = None if invalidate_selection else prior.get("selected_basis")
    if selected_basis not in {"reported", "schedule"}:
        selected_basis = None
    if status == "matched":
        selected_basis = "reported"
    selected_premium = reported if selected_basis == "reported" else schedule_total
    if selected_basis is None:
        selected_premium = reported
    return {
        "reported_total": reported,
        "schedule_total": schedule_total,
        "difference": round(reported - schedule_total, 2),
        "status": status,
        "expected_months": expected,
        "missing_months": missing,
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
    reported = _money(reconciliation.get("reported_total"))
    calculated = _money(reconciliation.get("schedule_total"))
    difference = _money(reconciliation.get("difference"))
    if status == "incomplete":
        missing = "、".join(reconciliation.get("missing_months") or []) or "未知月份"
        message = (
            f"逐月缴费表缺少 {missing}；当前合计 {calculated:,.2f} 元，"
            f"原报告概览 {reported:,.2f} 元，差额 {difference:,.2f} 元。"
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
            f"原报告概览 {reported:,.2f} 元，逐月明细合计 {calculated:,.2f} 元，"
            f"相差 {difference:,.2f} 元；原始报告自身存在不一致，请选择正式采用口径。"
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
    }
    retained = [dict(item) for item in issues if item.get("code") not in premium_codes]
    issue = premium_issue(reconciliation)
    if issue:
        retained.append(issue)
    return retained
