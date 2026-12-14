from datetime import UTC, datetime, timedelta

import pytest

from ops.backup.snapshot_policy import deletion_candidates, latest_snapshot

NOW = datetime(2026, 1, 20, tzinfo=UTC)


def snapshot(identifier, age, *, host="test-host", tags=None, path="/random/run"):
    return {
        "id": f"{identifier:064x}",
        "time": (NOW - timedelta(days=age)).isoformat(),
        "hostname": host,
        "tags": tags or ["policy-review", "scheduled"],
        "paths": [path],
    }


def test_expiration_ignores_random_staging_paths_and_scopes_host_and_tag():
    rows = [
        snapshot(1, 8),
        snapshot(2, 20, path="/different/run"),
        snapshot(3, 1),
        snapshot(4, 30, host="other"),
        snapshot(5, 30, tags=["other-project"]),
    ]
    assert deletion_candidates(rows, "test-host", "expired", NOW, verified_id=f"{3:064x}") == [
        f"{1:064x}",
        f"{2:064x}",
    ]


def test_predeploy_keeps_one_newest_rollback_not_one_per_path():
    tags = ["policy-review", "pre-deploy"]
    rows = [
        snapshot(1, 2, tags=tags),
        snapshot(2, 1, tags=tags, path="/other/run"),
        snapshot(3, 0.5),
    ]
    assert latest_snapshot(rows, "test-host", NOW, predeploy=True) == f"{2:064x}"
    assert deletion_candidates(rows, "test-host", "predeploy", NOW, verified_id=f"{2:064x}") == [
        f"{1:064x}"
    ]
    with pytest.raises(ValueError):
        deletion_candidates(rows, "test-host", "predeploy", NOW, verified_id=f"{3:064x}")


def test_no_fresh_recovery_point_is_fail_closed():
    with pytest.raises(ValueError):
        deletion_candidates([snapshot(1, 20)], "test-host", "expired", NOW, verified_id=f"{1:064x}")


@pytest.mark.parametrize(
    "patch",
    [
        {"id": "not-an-id"},
        {"time": "invalid"},
        {"time": (NOW + timedelta(days=1)).isoformat()},
        {"tags": "policy-review"},
        {"time": None},
        {"id": None},
    ],
)
def test_bad_metadata_is_fail_closed(patch):
    row = snapshot(1, 1)
    row.update(patch)
    with pytest.raises(ValueError):
        deletion_candidates([row], "test-host", "expired", NOW, verified_id=f"{1:064x}")


@pytest.mark.parametrize("verified_id", ["", f"{99:064x}", f"{1:064x}"])
def test_unverified_or_stale_restore_point_cannot_authorize_deletion(verified_id):
    with pytest.raises(ValueError):
        deletion_candidates(
            [snapshot(1, 20), snapshot(2, 1)],
            "test-host",
            "expired",
            NOW,
            verified_id=verified_id,
        )


def test_snapshot_added_after_verification_does_not_replace_verified_predeploy_point():
    tags = ["policy-review", "pre-deploy"]
    with pytest.raises(ValueError):
        deletion_candidates(
            [snapshot(1, 2, tags=tags), snapshot(2, 1, tags=tags)],
            "test-host",
            "predeploy",
            NOW,
            verified_id=f"{1:064x}",
        )
