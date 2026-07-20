from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from app.db import Base
from app.models import AuditEvent, Customer, DeletionTombstone, Review, UserAccount
from app.tombstone_ledger import export_ledger, replay_ledger
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session


def _engine():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record) -> None:
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    return engine


def _seed_admin(db: Session) -> None:
    db.add(
        UserAccount(
            id="00000000-0000-4000-8000-000000000001",
            username="admin",
            display_name="管理员",
            password_hash="test",
            role="admin",
        )
    )
    db.flush()


def test_replay_prevents_deleted_customer_from_returning_after_restore() -> None:
    engine = _engine()
    now = datetime.now(UTC)
    with Session(engine) as db:
        _seed_admin(db)
        resurrected = Customer(name="不应恢复的客户")
        retained = Customer(name="正常客户")
        db.add_all([resurrected, retained])
        db.flush()
        review = Review(customer_id=resurrected.id)
        db.add(review)
        db.flush()
        db.add(AuditEvent(event_type="old", entity_id=review.id))
        db.commit()

        subject_hash = hashlib.sha256(resurrected.id.encode()).hexdigest()
        payload = {
            "schemaVersion": 1,
            "generatedAt": now.isoformat(),
            "tombstones": [
                {
                    "subjectHash": subject_hash,
                    "externalReviewHashes": [hashlib.sha256(b"external").hexdigest()],
                    "createdAt": now.isoformat(),
                    "retainUntil": (now + timedelta(days=8)).isoformat(),
                }
            ],
        }

        result = replay_ledger(db, payload)

        assert result == {"tombstones": 1, "deletedCustomers": 1}
        assert db.get(Customer, resurrected.id) is None
        assert db.get(Customer, retained.id) is not None
        assert db.query(Review).count() == 0
        assert db.query(DeletionTombstone).one().subject_hash == subject_hash
        assert db.query(AuditEvent).filter_by(event_type="old").count() == 0

        exported = export_ledger(db, now=now)
        assert exported["tombstones"][0]["subjectHash"] == subject_hash

    engine.dispose()


def test_replay_rejects_untrusted_ledger_before_mutating_database() -> None:
    engine = _engine()
    with Session(engine) as db:
        _seed_admin(db)
        customer = Customer(name="保留客户")
        db.add(customer)
        db.commit()

        with pytest.raises(ValueError, match="subject hash"):
            replay_ledger(
                db,
                {
                    "schemaVersion": 1,
                    "tombstones": [
                        {
                            "subjectHash": "not-a-hash",
                            "externalReviewHashes": [],
                            "createdAt": datetime.now(UTC).isoformat(),
                            "retainUntil": datetime.now(UTC).isoformat(),
                        }
                    ],
                },
            )

        assert db.get(Customer, customer.id) is not None

    engine.dispose()
