from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from .auth import normalize_username
from .config import Settings
from .model_gateway import HermesModelGateway
from .models import AIAccessGrant, AIMessage, AISession, Review
from .report_view import build_report_view
from .schemas import AIAnswer


def active_grant(
    db: Session,
    username: str,
    capability: str,
    settings: Settings,
) -> AIAccessGrant | None:
    if not settings.ai_enabled or capability not in settings.ai_entitlements:
        return None
    now = datetime.now(UTC)
    normalized_username = normalize_username(username)
    grants = (
        db.query(AIAccessGrant)
        .filter_by(revoked_at=None)
        .order_by(AIAccessGrant.activated_at.desc())
        .all()
    )
    for grant in grants:
        # v0.6.2 stored the configured administrator username verbatim. Keep
        # those grants usable after v0.6.3 normalizes account usernames.
        if normalize_username(grant.username) != normalized_username:
            continue
        expires_at = grant.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at > now and capability in (grant.entitlements_json or []):
            return grant
    return None


def analysis_input(review: Review) -> dict[str, Any]:
    view = build_report_view(
        {
            "summary": review.summary_json,
            "policies": review.policies_json,
            "schedules": review.schedules_json,
        }
    )
    summary_keys = (
        "policy_count",
        "applicant_only",
        "insured_only",
        "applicant_and_insured",
        "total_paid",
        "cash_value",
        "account_value",
        "next_year_premium",
        "future_ten_year_premium",
        "future_total_premium",
        "coverage",
    )
    relation_counts: Counter[str] = Counter()
    aliases: dict[str, str] = {}
    safe_relations = {"本人", "配偶", "父亲", "母亲", "父母", "子女", "儿子", "女儿", "其他"}
    members = []
    for member in view["members"]:
        relation = member.get("relation") or "家庭成员"
        if relation not in safe_relations:
            relation = "家庭成员"
        relation_counts[relation] += 1
        alias = (
            relation if relation_counts[relation] == 1 else f"{relation}{relation_counts[relation]}"
        )
        members.append(
            {
                "member": alias,
                "policyCount": member["policyCount"],
                "coverage": member["coverage"],
            }
        )
        aliases[str(member.get("name") or "")] = alias

    ordered_aliases = sorted(
        ((name, alias) for name, alias in aliases.items() if name),
        key=lambda item: len(item[0]),
        reverse=True,
    )

    def deidentify(value: Any) -> Any:
        if isinstance(value, str):
            for name, alias in ordered_aliases:
                value = value.replace(name, alias)
            return value
        if isinstance(value, list):
            return [deidentify(item) for item in value]
        if isinstance(value, dict):
            return {key: deidentify(item) for key, item in value.items()}
        return value

    policies = [
        {
            "policyRef": f"policy[{index}]",
            "insurer": item.get("insurer"),
            "productName": item.get("product_name"),
            "category": item.get("category"),
            "effectiveDate": item.get("effective_date"),
            "expiryDate": item.get("expiry_date"),
            "paymentFrequency": item.get("payment_frequency"),
            "paymentPeriod": item.get("payment_period"),
            "totalPaid": item.get("total_paid"),
            "cashValue": item.get("cash_value"),
            "sourcePages": item.get("source_pages") or [],
        }
        for index, item in enumerate(review.policies_json)
    ]
    return {
        "snapshotId": review.snapshot_id,
        "parserVersion": review.parser_version,
        "summary": {key: review.summary_json.get(key) for key in summary_keys},
        "familyMatrix": members,
        "deterministicInsights": deidentify(view["insights"]),
        "allocationEvidence": view["allocationCards"],
        "annualPremiums": view["annualRows"],
        "policies": policies,
        "instructions": {
            "language": "zh-CN",
            "maxClaims": 8,
            "productRecommendationAllowed": False,
        },
    }


def generate_analysis(
    db: Session,
    review: Review,
    actor: str,
    settings: Settings,
    gateway: HermesModelGateway | None = None,
) -> AISession:
    grant = active_grant(db, actor, "analysis", settings)
    if not grant:
        raise PermissionError("当前账号没有可用的 AI 解读授权")
    answer = (gateway or HermesModelGateway(settings)).generate_analysis(analysis_input(review))
    session = AISession(
        review_id=review.id,
        snapshot_id=review.snapshot_id,
        model=settings.openai_model,
        reasoning_effort=settings.openai_reasoning_effort,
        approved=False,
    )
    db.add(session)
    db.flush()
    db.add(
        AIMessage(
            session_id=session.id,
            role="user",
            content_json={"type": "analysis_request", "snapshot_id": review.snapshot_id},
        )
    )
    db.add(AIMessage(session_id=session.id, role="assistant", content_json=answer.model_dump()))
    grant.last_used_at = datetime.now(UTC)
    db.commit()
    db.refresh(session)
    return session


def session_answer(session: AISession) -> AIAnswer:
    messages = sorted(session.messages, key=lambda item: item.created_at)
    message = next((item for item in reversed(messages) if item.role == "assistant"), None)
    if not message:
        raise LookupError("AI 解读草稿不存在")
    return AIAnswer.model_validate(message.content_json)


def update_session_answer(session: AISession, answer: AIAnswer, actor: str) -> None:
    messages = sorted(session.messages, key=lambda item: item.created_at)
    message = next((item for item in reversed(messages) if item.role == "assistant"), None)
    if not message:
        raise LookupError("AI 解读草稿不存在")
    message.content_json = answer.model_dump()
    session.approved = False
    session.approved_by = None
    session.approved_at = None
    session.updated_at = datetime.now(UTC)


def serialize_session(session: AISession) -> dict[str, Any]:
    return {
        "id": session.id,
        "review_id": session.review_id,
        "snapshot_id": session.snapshot_id,
        "model": session.model,
        "reasoning_effort": session.reasoning_effort,
        "approved": session.approved,
        "approved_by": session.approved_by,
        "approved_at": session.approved_at.isoformat() if session.approved_at else None,
        "draft": session_answer(session).model_dump(),
        "created_at": session.created_at.isoformat(),
        "updated_at": session.updated_at.isoformat(),
    }


def approved_analysis(review: Review) -> dict[str, Any] | None:
    sessions = sorted(review.ai_sessions, key=lambda item: item.created_at, reverse=True)
    session = next((item for item in sessions if item.approved), None)
    return serialize_session(session) if session else None
