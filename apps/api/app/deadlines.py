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


def extract_review_deadlines(
    review: Review, *, today: date | None = None
) -> list[dict[str, Any]]:
    """Extract deterministic renewal, payment, grace-period, and group-expiry deadlines."""
    anchor = today or date.today()
    horizon = anchor + timedelta(days=365)
    lookback = anchor - timedelta(days=60)
    extracted: list[dict[str, Any]] = []

    for policy in review.policies_json or []:
        policy_no = str(policy.get("policy_number") or "").strip()
        product = str(policy.get("product_name") or "未命名保单").strip()
        expiry = _parse_iso_date(policy.get("expiry_date"))
        group_flag = is_group_policy(policy)

        if expiry and lookback <= expiry <= horizon:
            if group_flag:
                extracted.append(
                    {
                        "source_key": f"group_expiry:{policy_no}:{expiry.isoformat()}",
                        "policy_number": policy_no or None,
                        "deadline_type": "group_expiry",
                        "title": f"团险到期与续保衔接 · {product}",
                        "due_date": expiry,
                        "notes": "核对团险续保方案、员工名单及医疗险转换衔接窗口，需客户确认办妥。",
                    }
                )
            else:
                extracted.append(
                    {
                        "source_key": f"renewal:{policy_no}:{expiry.isoformat()}",
                        "policy_number": policy_no or None,
                        "deadline_type": "renewal",
                        "title": f"保单满期/续保核对 · {product}",
                        "due_date": expiry,
                        "notes": "核对是否自动续保、扣款账户余额及健康告知/升级条件。",
                    }
                )
                grace_due = expiry + timedelta(days=60)
                if grace_due <= horizon + timedelta(days=60):
                    extracted.append(
                        {
                            "source_key": f"grace:{policy_no}:{grace_due.isoformat()}",
                            "policy_number": policy_no or None,
                            "deadline_type": "grace_period",
                            "title": f"60天宽限期截止提醒 · {product}",
                            "due_date": grace_due,
                            "notes": (
                            "如到期未完成扣款，宽限期届满可能导致保障中止，请核实扣款成功凭证。"
                        ),
                        }
                    )

    for row in review.schedules_json or []:
        amount = row.get("amount")
        if amount is None or float(amount) <= 0:
            continue
        month_date = _parse_schedule_month(row.get("month"))
        if not month_date or not (lookback <= month_date <= horizon):
            continue
        month_label = str(row.get("month") or month_date.strftime("%Y年%m月"))
        policy_nos = [str(p) for p in row.get("policy_numbers") or [] if p]
        extracted.append(
            {
                "source_key": f"payment:{month_date.isoformat()}",
                "policy_number": policy_nos[0] if len(policy_nos) == 1 else None,
                "deadline_type": "payment_due",
                "title": f"{month_label} 应交保费 ¥{float(amount):,.2f}",
                "due_date": month_date,
                "notes": (
                    f"涉及 {len(policy_nos)} 张保单（{'、'.join(policy_nos[:4])}）；"
                    "提醒客户备足扣款余额并确认银行扣款成功。"
                    if policy_nos
                    else "提醒客户备足扣款余额并确认扣款成功。"
                ),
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
