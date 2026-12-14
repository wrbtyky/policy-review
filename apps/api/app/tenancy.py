"""Centralized tenant-scoped queries to enforce P1 account isolation invariants."""

from __future__ import annotations

from sqlalchemy.orm import Session

from .auth import Principal
from .models import LEGACY_ADMIN_ID, Customer, Review


def owned_customer(db: Session, customer_id: str, principal: Principal) -> Customer | None:
    return (
        db.query(Customer)
        .filter(Customer.id == customer_id, Customer.account_id == principal.account_id)
        .one_or_none()
    )


def owned_review(
    db: Session,
    review_id: str,
    principal: Principal,
    *,
    for_update: bool = False,
) -> Review | None:
    query = (
        db.query(Review)
        .join(Customer, Customer.id == Review.customer_id)
        .filter(Review.id == review_id, Customer.account_id == principal.account_id)
    )
    if for_update:
        query = query.with_for_update()
    return query.one_or_none()


def integration_source(account_id: str) -> str:
    return "hermes" if account_id == LEGACY_ADMIN_ID else f"hermes:{account_id}"
