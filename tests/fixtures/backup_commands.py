"""Fake external commands for the backup safety contract. No network or Docker calls."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

root = Path(os.environ["BACKUP_TEST_ROOT"])
failure = os.environ.get("BACKUP_TEST_FAILURE", "")
command = Path(sys.argv[0]).name
args = sys.argv[1:]


def record(action, repo=None, snapshot=None):
    with (root / "events.jsonl").open("a", encoding="utf-8") as output:
        output.write(
            json.dumps({"command": command, "action": action, "repo": repo, "snapshot": snapshot})
            + "\n"
        )


if command == "hostname":
    print("test-host")
elif command == "verify-dump":
    repo = Path(args[0]).with_name("repo.txt").read_text()
    record("verify", repo)
    raise SystemExit(1 if failure == f"{repo}:verify" else 0)
elif command == "docker":
    if "pg_dump" in args:
        sys.stdout.buffer.write(b"SYNTHETIC-DUMP-NOT-A-REAL-DATABASE")
    elif "pg_restore" in args:
        sys.stdin.buffer.read()
    elif "psql" in args:
        print("no")
elif command == "restic":
    assert args[0] == "--repo"
    repo, action = args[1:3]
    record(action, repo, args[3] if action in {"restore", "forget"} else None)
    if failure == f"{repo}:{action}":
        raise SystemExit(1)
    if action == "snapshots":
        now = datetime.now(UTC)
        rows = [
            {
                "id": f"{identifier:064x}",
                "time": (now - timedelta(days=age)).isoformat(),
                "hostname": "test-host",
                "tags": ["policy-review", reason],
                "paths": [f"/random/staging-{identifier}"],
            }
            for identifier, age, reason in (
                (1, 20, "pre-deploy"),
                (2, 2, "pre-deploy"),
                (3, 1, "pre-deploy"),
                (4, 0.1, "scheduled"),
            )
        ]
        print(json.dumps(rows))
    elif action == "restore":
        target = Path(args[args.index("--target") + 1]) / "restored"
        target.mkdir()
        (target / "postgres.dump").write_bytes(b"SYNTHETIC-DUMP-NOT-A-REAL-DATABASE")
        (target / "repo.txt").write_text(repo)
        manifest = "".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
            for path in sorted(target.iterdir())
        )
        (target / "SHA256SUMS").write_text(manifest)
        if failure == f"{repo}:manifest":
            (target / "postgres.dump").write_bytes(b"modified")
    elif action not in {"cat", "init", "backup", "check", "forget", "prune"}:
        raise AssertionError("Unexpected fake restic operation")
else:
    raise AssertionError("Unexpected fake command")
