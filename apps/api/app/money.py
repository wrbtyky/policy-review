"""Cent-exact arithmetic. Unknown is not zero; JSON numbers are boundary values only."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

CENT = Decimal("0.01")


def decimal_money(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        amount = Decimal(str(value).replace(",", ""))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("金额格式不正确") from exc
    if not amount.is_finite() or amount < 0:
        raise ValueError("金额必须为有限非负数")
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def money(value: Any) -> float | None:
    amount = decimal_money(value)
    return float(amount) if amount is not None else None


def sum_money(values, *, require_complete: bool = True) -> float | None:
    amounts = [decimal_money(value) for value in values]
    if require_complete and (not amounts or any(value is None for value in amounts)):
        return None
    return float(sum((value for value in amounts if value is not None), Decimal(0)))


def difference(left: Any, right: Any) -> float | None:
    a, b = decimal_money(left), decimal_money(right)
    return float(a - b) if a is not None and b is not None else None


def format_money(value: Any) -> str:
    if value is None or value == "":
        return "待核实"
    amount = Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    if not amount.is_finite():
        raise ValueError("金额必须为有限数")
    return f"¥{amount:,.2f}"
