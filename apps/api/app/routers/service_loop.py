"""v1.0.0 Service-Loop API router: deadlines, incremental diff, group summary, and clause binder."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth import AuthActor, AuthPrincipal, require_auth
from ..db import get_db
from ..deadlines import (
    DEADLINE_STATUSES,
    DEADLINE_TYPES,
    build_group_insurance_summary,
    extract_review_deadlines,
)
from ..models import AuditEvent, ClauseReference, Customer, PolicyDeadline, Review
from ..review_diff import diff_reviews
from ..tenancy import owned_customer, owned_review

router = APIRouter(prefix="/api/v1", tags=["service-loop"])


class DeadlineCreate(BaseModel):
    customer_id: str = Field(min_length=1, max_length=64)
    review_id: str | None = Field(default=None, max_length=64)
    policy_number: str | None = Field(default=None, max_length=80)
    deadline_type: Literal[
        "renewal", "payment_due", "grace_period", "group_expiry", "medical_upgrade", "custom"
    ] = "custom"
    title: str = Field(min_length=1, max_length=200)
    due_date: date
    notes: str | None = Field(default=None, max_length=2000)


class DeadlineUpdate(BaseModel):
    status: Literal["pending", "notified", "client_confirmed", "completed"] | None = None
    due_date: date | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)
    evidence_note: str | None = Field(default=None, max_length=2000)


class ClauseCreate(BaseModel):
    clause_code: str = Field(min_length=1, max_length=80)
    product_name: str = Field(min_length=1, max_length=200)
    insurer: str | None = Field(default=None, max_length=120)
    version_year: str | None = Field(default=None, max_length=20)
    benefit_scope: str | None = Field(default=None, max_length=4000)
    ward_standard: str | None = Field(default=None, max_length=1000)
    exclusions: str | None = Field(default=None, max_length=4000)
    source_doc_note: str | None = Field(default=None, max_length=500)
    verified: bool = False


class ClauseUpdate(BaseModel):
    product_name: str | None = Field(default=None, min_length=1, max_length=200)
    insurer: str | None = Field(default=None, max_length=120)
    version_year: str | None = Field(default=None, max_length=20)
    benefit_scope: str | None = Field(default=None, max_length=4000)
    ward_standard: str | None = Field(default=None, max_length=1000)
    exclusions: str | None = Field(default=None, max_length=4000)
    source_doc_note: str | None = Field(default=None, max_length=500)
    verified: bool | None = None


def _serialize_deadline(item: PolicyDeadline, customer_name: str | None = None) -> dict:
    days_left = (item.due_date - date.today()).days
    return {
        "id": item.id,
        "customerId": item.customer_id,
        "customerName": customer_name,
        "reviewId": item.review_id,
        "policyNumber": item.policy_number,
        "deadlineType": item.deadline_type,
        "title": item.title,
        "dueDate": item.due_date.isoformat(),
        "daysLeft": days_left,
        "overdue": days_left < 0 and item.status != "completed",
        "status": item.status,
        "notes": item.notes,
        "evidenceNote": item.evidence_note,
        "notifiedAt": item.notified_at.isoformat() if item.notified_at else None,
        "confirmedAt": item.confirmed_at.isoformat() if item.confirmed_at else None,
        "completedAt": item.completed_at.isoformat() if item.completed_at else None,
        "createdAt": item.created_at.isoformat(),
        "updatedAt": item.updated_at.isoformat(),
    }


def _serialize_clause(item: ClauseReference) -> dict:
    return {
        "id": item.id,
        "clauseCode": item.clause_code,
        "productName": item.product_name,
        "insurer": item.insurer,
        "versionYear": item.version_year,
        "benefitScope": item.benefit_scope,
        "wardStandard": item.ward_standard,
        "exclusions": item.exclusions,
        "sourceDocNote": item.source_doc_note,
        "verified": item.verified,
        "verifiedBy": item.verified_by,
        "verifiedAt": item.verified_at.isoformat() if item.verified_at else None,
        "createdAt": item.created_at.isoformat(),
        "updatedAt": item.updated_at.isoformat(),
    }


@router.post("/reviews/{review_id}/deadlines/sync", dependencies=[Depends(require_auth)])
def sync_review_deadlines(
    review_id: str,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    review = owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    extracted = extract_review_deadlines(review)
    existing_by_key = {
        item.source_key: item
        for item in db.query(PolicyDeadline)
        .filter_by(account_id=principal.account_id, customer_id=review.customer_id)
        .all()
        if item.source_key
    }
    created = 0
    for entry in extracted:
        existing = existing_by_key.get(entry["source_key"])
        if existing:
            if existing.status != "completed":
                existing.title = entry["title"]
                existing.due_date = entry["due_date"]
                existing.notes = entry["notes"]
                existing.review_id = review.id
            continue
        db.add(
            PolicyDeadline(
                account_id=principal.account_id,
                customer_id=review.customer_id,
                review_id=review.id,
                source_key=entry["source_key"],
                policy_number=entry["policy_number"],
                deadline_type=entry["deadline_type"],
                title=entry["title"],
                due_date=entry["due_date"],
                status="pending",
                notes=entry["notes"],
            )
        )
        created += 1
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="deadlines.synced",
            actor=actor,
            entity_id=review.id,
            payload_json={"extracted": len(extracted), "created": created},
        )
    )
    db.commit()
    rows = (
        db.query(PolicyDeadline)
        .filter_by(account_id=principal.account_id, customer_id=review.customer_id)
        .order_by(PolicyDeadline.due_date.asc())
        .all()
    )
    return {
        "created": created,
        "total": len(rows),
        "items": [_serialize_deadline(row, review.customer.name) for row in rows],
    }


@router.get("/deadlines", dependencies=[Depends(require_auth)])
def list_deadlines(
    principal: AuthPrincipal,
    status: str | None = Query(default=None),
    customer_id: str | None = Query(default=None),
    due_within_days: int | None = Query(default=None, ge=1, le=730),
    db: Session = Depends(get_db),
):
    query = (
        db.query(PolicyDeadline, Customer.name)
        .join(Customer, Customer.id == PolicyDeadline.customer_id)
        .filter(PolicyDeadline.account_id == principal.account_id)
    )
    if status and status in DEADLINE_STATUSES:
        query = query.filter(PolicyDeadline.status == status)
    if customer_id:
        query = query.filter(PolicyDeadline.customer_id == customer_id)
    if due_within_days is not None:
        cutoff = date.today() + timedelta(days=due_within_days)
        query = query.filter(PolicyDeadline.due_date <= cutoff)
    rows = query.order_by(PolicyDeadline.due_date.asc()).all()
    return [_serialize_deadline(item, name) for item, name in rows]


@router.post("/deadlines", status_code=201, dependencies=[Depends(require_auth)])
def create_deadline(
    payload: DeadlineCreate,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    customer = owned_customer(db, payload.customer_id, principal)
    if not customer:
        raise HTTPException(status_code=404, detail="客户不存在")
    if payload.review_id and not owned_review(db, payload.review_id, principal):
        raise HTTPException(status_code=404, detail="检视不存在")
    if payload.deadline_type not in DEADLINE_TYPES:
        raise HTTPException(status_code=422, detail="不支持的提醒类型")
    item = PolicyDeadline(
        account_id=principal.account_id,
        customer_id=customer.id,
        review_id=payload.review_id,
        policy_number=payload.policy_number,
        deadline_type=payload.deadline_type,
        title=payload.title.strip(),
        due_date=payload.due_date,
        status="pending",
        notes=(payload.notes or "").strip() or None,
    )
    db.add(item)
    db.flush()
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="deadline.created",
            actor=actor,
            entity_id=item.id,
            payload_json={
                "deadline_type": item.deadline_type,
                "due_date": item.due_date.isoformat(),
            },
        )
    )
    db.commit()
    db.refresh(item)
    return _serialize_deadline(item, customer.name)


@router.patch("/deadlines/{deadline_id}", dependencies=[Depends(require_auth)])
def update_deadline(
    deadline_id: str,
    payload: DeadlineUpdate,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    item = (
        db.query(PolicyDeadline)
        .filter_by(id=deadline_id, account_id=principal.account_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(status_code=404, detail="提醒事项不存在")
    now = datetime.now(UTC)
    if payload.title is not None:
        item.title = payload.title.strip()
    if payload.due_date is not None:
        item.due_date = payload.due_date
    if payload.notes is not None:
        item.notes = payload.notes.strip() or None
    if payload.evidence_note is not None:
        item.evidence_note = payload.evidence_note.strip() or None
    if payload.status is not None:
        if payload.status == "completed" and not (item.evidence_note or "").strip():
            raise HTTPException(
                status_code=422,
                detail="标记“已办妥”必须填写办理凭证或核实说明（已通知不等于已办妥）",
            )
        item.status = payload.status
        if payload.status == "notified" and not item.notified_at:
            item.notified_at = now
        elif payload.status == "client_confirmed":
            item.notified_at = item.notified_at or now
            item.confirmed_at = now
        elif payload.status == "completed":
            item.notified_at = item.notified_at or now
            item.confirmed_at = item.confirmed_at or now
            item.completed_at = now
    db.add(
        AuditEvent(
            account_id=principal.account_id,
            event_type="deadline.updated",
            actor=actor,
            entity_id=item.id,
            payload_json={"status": item.status},
        )
    )
    db.commit()
    db.refresh(item)
    customer = db.get(Customer, item.customer_id)
    return _serialize_deadline(item, customer.name if customer else None)


@router.delete("/deadlines/{deadline_id}", dependencies=[Depends(require_auth)])
def delete_deadline(
    deadline_id: str,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    item = (
        db.query(PolicyDeadline)
        .filter_by(id=deadline_id, account_id=principal.account_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(status_code=404, detail="提醒事项不存在")
    db.delete(item)
    db.commit()
    return {"ok": True}


@router.get("/reviews/{review_id}/diff", dependencies=[Depends(require_auth)])
def get_review_diff(
    review_id: str,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    review = owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    previous = (
        db.query(Review)
        .filter(
            Review.customer_id == review.customer_id,
            Review.id != review.id,
            Review.created_at <= review.created_at,
        )
        .order_by(Review.created_at.desc())
        .first()
    )
    return diff_reviews(review, previous)


@router.get("/reviews/{review_id}/group-summary", dependencies=[Depends(require_auth)])
def get_review_group_summary(
    review_id: str,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    review = owned_review(db, review_id, principal)
    if not review:
        raise HTTPException(status_code=404, detail="检视不存在")
    return build_group_insurance_summary(review)


@router.get("/clauses", dependencies=[Depends(require_auth)])
def list_clauses(
    principal: AuthPrincipal,
    q: str | None = Query(default=None, max_length=100),
    db: Session = Depends(get_db),
):
    query = db.query(ClauseReference).filter_by(account_id=principal.account_id)
    rows = query.order_by(ClauseReference.clause_code.asc()).all()
    if q and q.strip():
        needle = q.strip().lower()
        rows = [
            row
            for row in rows
            if needle in row.clause_code.lower()
            or needle in row.product_name.lower()
            or needle in (row.insurer or "").lower()
        ]
    return [_serialize_clause(row) for row in rows]


@router.post("/clauses", status_code=201, dependencies=[Depends(require_auth)])
def create_clause(
    payload: ClauseCreate,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    code = payload.clause_code.strip().upper()
    existing = (
        db.query(ClauseReference)
        .filter_by(account_id=principal.account_id, clause_code=code)
        .one_or_none()
    )
    if existing:
        raise HTTPException(status_code=409, detail=f"条款编号 {code} 已存在，请直接编辑原条目")
    now = datetime.now(UTC)
    item = ClauseReference(
        account_id=principal.account_id,
        clause_code=code,
        product_name=payload.product_name.strip(),
        insurer=(payload.insurer or "").strip() or None,
        version_year=(payload.version_year or "").strip() or None,
        benefit_scope=(payload.benefit_scope or "").strip() or None,
        ward_standard=(payload.ward_standard or "").strip() or None,
        exclusions=(payload.exclusions or "").strip() or None,
        source_doc_note=(payload.source_doc_note or "").strip() or None,
        verified=payload.verified,
        verified_by=actor if payload.verified else None,
        verified_at=now if payload.verified else None,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return _serialize_clause(item)


@router.patch("/clauses/{clause_id}", dependencies=[Depends(require_auth)])
def update_clause(
    clause_id: str,
    payload: ClauseUpdate,
    actor: AuthActor,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    item = (
        db.query(ClauseReference)
        .filter_by(id=clause_id, account_id=principal.account_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(status_code=404, detail="条款记录不存在")
    for attr in (
        "product_name",
        "insurer",
        "version_year",
        "benefit_scope",
        "ward_standard",
        "exclusions",
        "source_doc_note",
    ):
        val = getattr(payload, attr)
        if val is not None:
            setattr(item, attr, val.strip() or None if attr != "product_name" else val.strip())
    if payload.verified is not None:
        item.verified = payload.verified
        item.verified_by = actor if payload.verified else None
        item.verified_at = datetime.now(UTC) if payload.verified else None
    db.commit()
    db.refresh(item)
    return _serialize_clause(item)


@router.delete("/clauses/{clause_id}", dependencies=[Depends(require_auth)])
def delete_clause(
    clause_id: str,
    principal: AuthPrincipal,
    db: Session = Depends(get_db),
):
    item = (
        db.query(ClauseReference)
        .filter_by(id=clause_id, account_id=principal.account_id)
        .one_or_none()
    )
    if not item:
        raise HTTPException(status_code=404, detail="条款记录不存在")
    db.delete(item)
    db.commit()
    return {"ok": True}
