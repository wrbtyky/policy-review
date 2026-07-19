from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from .db import SessionLocal
from .models import AuditEvent, Customer, DeletionTombstone

HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def export_ledger(db: Session, *, now: datetime | None = None) -> dict[str, Any]:
    current = now or datetime.now(UTC)
    rows = (
        db.query(DeletionTombstone)
        .filter(DeletionTombstone.retain_until >= current)
        .order_by(DeletionTombstone.created_at.asc())
        .all()
    )
    return {
        "schemaVersion": 1,
        "generatedAt": current.isoformat(),
        "tombstones": [
            {
                "subjectHash": row.subject_hash,
                "externalReviewHashes": sorted(row.external_review_hashes_json or []),
                "createdAt": _utc(row.created_at).isoformat(),
                "retainUntil": _utc(row.retain_until).isoformat(),
            }
            for row in rows
        ],
    }


def _parse_ledger(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or payload.get("schemaVersion") != 1:
        raise ValueError("Unsupported tombstone ledger schema")
    rows = payload.get("tombstones")
    if not isinstance(rows, list) or len(rows) > 100_000:
        raise ValueError("Invalid tombstone ledger rows")
    parsed: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid tombstone ledger row")
        subject_hash = row.get("subjectHash")
        external_hashes = row.get("externalReviewHashes", [])
        if not isinstance(subject_hash, str) or not HASH_PATTERN.fullmatch(subject_hash):
            raise ValueError("Invalid tombstone subject hash")
        if not isinstance(external_hashes, list) or any(
            not isinstance(item, str) or not HASH_PATTERN.fullmatch(item)
            for item in external_hashes
        ):
            raise ValueError("Invalid external review hash")
        try:
            created_at = datetime.fromisoformat(str(row["createdAt"]))
            retain_until = datetime.fromisoformat(str(row["retainUntil"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Invalid tombstone timestamp") from exc
        parsed.append(
            {
                "subject_hash": subject_hash,
                "external_hashes": sorted(set(external_hashes)),
                "created_at": _utc(created_at),
                "retain_until": _utc(retain_until),
            }
        )
    return parsed


def replay_ledger(db: Session, payload: Any) -> dict[str, int]:
    """Apply a newer deletion ledger after restoring an older database snapshot."""

    rows = _parse_ledger(payload)
    by_hash = {row["subject_hash"]: row for row in rows}
    deleted_customers = 0
    for customer in db.query(Customer).all():
        subject_hash = hashlib.sha256(customer.id.encode("utf-8")).hexdigest()
        if subject_hash not in by_hash:
            continue
        review_ids = [review.id for review in customer.reviews]
        entity_ids = [customer.id, *review_ids]
        db.query(AuditEvent).filter(AuditEvent.entity_id.in_(entity_ids)).delete(
            synchronize_session=False
        )
        db.delete(customer)
        deleted_customers += 1

    upserted = 0
    for row in rows:
        existing = (
            db.query(DeletionTombstone)
            .filter_by(subject_hash=row["subject_hash"])
            .one_or_none()
        )
        if existing is None:
            existing = DeletionTombstone(
                subject_hash=row["subject_hash"],
                external_review_hashes_json=row["external_hashes"],
                created_at=row["created_at"],
                retain_until=row["retain_until"],
            )
            db.add(existing)
        else:
            existing.external_review_hashes_json = sorted(
                set(existing.external_review_hashes_json or []) | set(row["external_hashes"])
            )
            existing.retain_until = max(_utc(existing.retain_until), row["retain_until"])
        upserted += 1

    if rows:
        db.add(
            AuditEvent(
                event_type="restore.deletion_tombstones.replayed",
                actor="restore-tool",
                entity_id=None,
                payload_json={
                    "tombstone_count": len(rows),
                    "deleted_customer_count": deleted_customers,
                },
            )
        )
    db.commit()
    return {"tombstones": upserted, "deletedCustomers": deleted_customers}


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    db = SessionLocal()
    try:
        if command == "export":
            json.dump(export_ledger(db), sys.stdout, ensure_ascii=False, separators=(",", ":"))
            sys.stdout.write("\n")
            return 0
        if command == "replay":
            payload = json.load(sys.stdin)
            result = replay_ledger(db, payload)
            json.dump(result, sys.stdout, ensure_ascii=False, separators=(",", ":"))
            sys.stdout.write("\n")
            return 0
        print("usage: python -m app.tombstone_ledger {export|replay}", file=sys.stderr)
        return 64
    except (ValueError, json.JSONDecodeError) as exc:
        db.rollback()
        print(str(exc), file=sys.stderr)
        return 65
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
