"""Deterministic key-deadline extraction and group-insurance checklist helpers (v1.0.0)."""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, timedelta
from typing import Any

from .models import Review

DEADLINE_STATUSES = ("pending", "notified", "client_confirmed", "completed")
DEADLINE_TYPES = (
    "renewal",
    "payment_due",
    "grace_period",
    "group_expiry",
    "medical_upgrade",
    "custom",
)


def _parse_iso_date(raw: Any) -> date | None:
    text = str(raw or "").strip()
    if not text:
        return None
    match = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _parse_schedule_month(raw: Any) -> date | None:
    text = str(raw or "").strip()
    match = re.search(r"(\d{4})年(\d{1,2})月", text)
    if not match:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    try:
        monthrange(year, month)
        return date(year, month, 1)
    except ValueError:
        return None


def is_group_policy(policy: dict[str, Any]) -> bool:
    if policy.get("is_group"):
        return True
    combined = " ".join(
        str(policy.get(key) or "") for key in ("category", "product_name", "insurer")
    )
    return any(keyword in combined for keyword in ("团体", "团险", "雇主", "企业员工"))


def _safe_add_years(base: date, years: int) -> date:
    target_year = base.year + years
    last_day = monthrange(target_year, base.month)[1]
    return date(target_year, base.month, min(base.day, last_day))


def _roll_annual_date(original: date, lookback: date, horizon: date) -> tuple[date, bool] | None:
    """Return (due_date, rolled) inside [lookback, horizon] for an annual recurring date."""
    if lookback <= original <= horizon:
        return original, False
    if original > horizon:
        return None
    years = max(1, lookback.year - original.year)
    candidate = _safe_add_years(original, years)
    while candidate < lookback:
        years += 1
        candidate = _safe_add_years(original, years)
    if lookback <= candidate <= horizon:
        return candidate, True
    return None


def _is_annual_term(effective: date | None, expiry: date | None) -> bool:
    if not effective or not expiry:
        return False
    return 0 < (expiry - effective).days <= 375


def extract_review_deadlines(
    review: Review, *, today: date | None = None
) -> list[dict[str, Any]]:
    """Extract deterministic renewal, payment, grace-period, and group-expiry deadlines."""
    anchor = today or date.today()
    horizon = anchor + timedelta(days=365)
    lookback = anchor - timedelta(days=60)
    extracted: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    def _append_unique(entry: dict[str, Any]) -> None:
        key = entry["source_key"]
        if key not in seen_keys:
            seen_keys.add(key)
            extracted.append(entry)

    for policy in review.policies_json or []:
        policy_no = str(policy.get("policy_number") or "").strip()
        product = str(policy.get("product_name") or "未命名保单").strip()
        effective = _parse_iso_date(policy.get("effective_date"))
        expiry = _parse_iso_date(policy.get("expiry_date"))
        group_flag = is_group_policy(policy)

        due_result: tuple[date, bool] | None = None
        if expiry:
            if lookback <= expiry <= horizon:
                due_result = (expiry, False)
            elif expiry < lookback and (group_flag or _is_annual_term(effective, expiry)):
                due_result = _roll_annual_date(expiry, lookback, horizon)

        if due_result:
            due_date, rolled = due_result
            roll_note = (
                f"（按一年期保单周年日顺延推算，原报告满期 {expiry.isoformat()}，"
                "请核对最新续保状态）"
                if rolled and expiry
                else ""
            )
            if group_flag:
                _append_unique(
                    {
                        "source_key": f"group_expiry:{policy_no}:{due_date.isoformat()}",
                        "policy_number": policy_no or None,
                        "deadline_type": "group_expiry",
                        "title": f"团险到期与续保衔接 · {product}",
                        "due_date": due_date,
                        "notes": (
                            "核对团险续保方案、员工名单及医疗险转换衔接窗口，需客户确认办妥。"
                            + roll_note
                        ),
                    }
                )
            else:
                _append_unique(
                    {
                        "source_key": f"renewal:{policy_no}:{due_date.isoformat()}",
                        "policy_number": policy_no or None,
                        "deadline_type": "renewal",
                        "title": f"保单满期/续保核对 · {product}",
                        "due_date": due_date,
                        "notes": (
                            "核对是否自动续保、扣款账户余额及健康告知/升级条件。"
                            + roll_note
                        ),
                    }
                )
                grace_due = due_date + timedelta(days=60)
                if grace_due <= horizon + timedelta(days=60):
                    _append_unique(
                        {
                            "source_key": f"grace:{policy_no}:{grace_due.isoformat()}",
                            "policy_number": policy_no or None,
                            "deadline_type": "grace_period",
                            "title": f"60天宽限期截止提醒 · {product}",
                            "due_date": grace_due,
                            "notes": (
                                "如到期未完成扣款，宽限期届满可能导致保障中止，请核实扣款成功凭证。"
                                + roll_note
                            ),
                        }
                    )

        # Scan 1-year riders (e.g. annual medical/accident riders under long-term main policies)
        for rider in policy.get("riders") or []:
            r_name = str(rider.get("product_name") or "").strip()
            if not r_name:
                continue
            r_eff = _parse_iso_date(rider.get("effective_date")) or effective
            r_exp = _parse_iso_date(rider.get("expiry_date"))
            if not r_exp or not _is_annual_term(r_eff, r_exp):
                continue
            r_result = _roll_annual_date(r_exp, lookback, horizon)
            if not r_result:
                continue
            r_due, r_rolled = r_result
            # Skip duplicate if identical to main policy's already-emitted renewal on same date
            if due_result and due_result[0] == r_due:
                continue
            r_note = (
                f"附加险续保核对（主单 {policy_no or '待确认'}，原报告满期 {r_exp.isoformat()}）；"
                "请核对是否保证续保及扣款状态。"
                if r_rolled
                else (
                    f"附加险续保核对（主单 {policy_no or '待确认'}）；"
                    "请核对是否保证续保及扣款状态。"
                )
            )
            _append_unique(
                {
                    "source_key": f"rider_renewal:{policy_no}:{r_name[:24]}:{r_due.isoformat()}",
                    "policy_number": policy_no or None,
                    "deadline_type": "renewal",
                    "title": f"附加险续保核对 · {r_name}",
                    "due_date": r_due,
                    "notes": r_note,
                }
            )

    summary = review.summary_json or {}
    future_annual_years = {
        int(m.group(1))
        for item in (summary.get("annual_premiums") or [])
        if (item.get("amount") is not None and float(item.get("amount") or 0) > 0)
        and (m := re.search(r"(\d{4})", str(item.get("year") or "")))
    }

    for row in review.schedules_json or []:
        amount = row.get("amount")
        if amount is None or float(amount) <= 0:
            continue
        month_date = _parse_schedule_month(row.get("month"))
        if not month_date:
            continue
        sched_result: tuple[date, bool] | None = None
        if lookback <= month_date <= horizon:
            sched_result = (month_date, False)
        elif month_date < lookback:
            rolled_candidate = _roll_annual_date(month_date, lookback, horizon)
            if rolled_candidate and (
                not future_annual_years or rolled_candidate[0].year in future_annual_years
            ):
                sched_result = rolled_candidate
        if not sched_result:
            continue
        due_date, rolled = sched_result
        orig_month_label = str(row.get("month") or month_date.strftime("%Y年%m月"))
        due_month_label = (
            due_date.strftime("%Y年%m月") if rolled else orig_month_label
        )
        policy_nos = [str(p) for p in row.get("policy_numbers") or [] if p]
        base_note = (
            f"涉及 {len(policy_nos)} 张保单（{'、'.join(policy_nos[:4])}）；"
            "提醒客户备足扣款余额并确认银行扣款成功。"
            if policy_nos
            else "提醒客户备足扣款余额并确认扣款成功。"
        )
        if rolled:
            base_note += f"（按原报告 {orig_month_label} 周年缴费月顺延推算，请核对当年应交金额）"
        _append_unique(
            {
                "source_key": f"payment:{due_date.isoformat()}",
                "policy_number": policy_nos[0] if len(policy_nos) == 1 else None,
                "deadline_type": "payment_due",
                "title": f"{due_month_label} 应交保费 ¥{float(amount):,.2f}",
                "due_date": due_date,
                "notes": base_note,
            }
        )

    extracted.sort(key=lambda item: (item["due_date"], item["source_key"]))
    return extracted


def build_group_insurance_summary(review: Review) -> dict[str, Any]:
    """Summarize detected group-insurance policies and standard renewal/conversion checks."""
    policies = review.policies_json or []
    group_policies = [item for item in policies if is_group_policy(item)]
    items = []
    for policy in group_policies:
        expiry = _parse_iso_date(policy.get("expiry_date"))
        items.append(
            {
                "policyNumber": policy.get("policy_number") or "待核实",
                "productName": policy.get("product_name") or "团险名称待确认",
                "insurer": policy.get("insurer") or "待确认",
                "insured": policy.get("insured") or "被保成员待核实",
                "expiryDate": policy.get("expiry_date") or "待核实",
                "daysUntilExpiry": (expiry - date.today()).days if expiry else None,
            }
        )
    return {
        "hasGroupPolicies": bool(group_policies),
        "count": len(group_policies),
        "policies": items,
        "checklist": [
            "核对团险到期日与续保报价时间点，避免保障空窗期",
            "核实员工/家属名单变动与理赔记录是否已同步",
            "评估离职或到期前的个人医疗险衔接/转换窗口与等待期条件",
            "确认团险保障范围（免赔额、医院等级、除外责任）与个人保单的互补关系",
        ],
    }
