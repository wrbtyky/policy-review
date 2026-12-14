"""Select explicitly scoped snapshot IDs; paths and restic group defaults are irrelevant."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime, timedelta


def scoped_snapshots(snapshots: list[dict], host: str, now: datetime) -> list[tuple]:
    if not isinstance(snapshots, list):
        raise ValueError("快照列表不正确")
    scoped = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise ValueError("快照元数据不正确")
        if snapshot.get("hostname") != host:
            continue
        tags = snapshot.get("tags", [])
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise ValueError("快照标签不正确")
        if "policy-review" not in tags:
            continue
        identifier = snapshot.get("id", "")
        if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{64}", identifier):
            raise ValueError("快照标识不正确，拒绝清理")
        raw_time = snapshot.get("time")
        if not isinstance(raw_time, str):
            raise ValueError("快照时间不正确")
        timestamp = datetime.fromisoformat(raw_time.replace("Z", "+00:00"))
        if timestamp.tzinfo is None or timestamp > now + timedelta(minutes=5):
            raise ValueError("快照时间不可靠，拒绝清理")
        scoped.append((timestamp, identifier, tags))
    return scoped


def latest_snapshot(snapshots: list[dict], host: str, now: datetime, *, predeploy=False) -> str:
    scoped = scoped_snapshots(snapshots, host, now)
    if predeploy:
        scoped = [item for item in scoped if "pre-deploy" in item[2]]
    if not scoped:
        raise ValueError("没有可验证的备份")
    timestamp, identifier, _ = max(scoped)
    if timestamp < now - timedelta(days=7):
        raise ValueError("待验证的备份已超过七天")
    return identifier


def deletion_candidates(
    snapshots: list[dict], host: str, mode: str, now: datetime, *, verified_id: str
) -> list[str]:
    if mode not in {"expired", "predeploy"}:
        raise ValueError("未知清理策略")
    scoped = scoped_snapshots(snapshots, host, now)
    cutoff = now - timedelta(days=7)
    verified = [item for item in scoped if item[1] == verified_id and item[0] >= cutoff]
    if len(verified) != 1:
        raise ValueError("没有七天内已恢复验证的明确快照，拒绝删除旧恢复点")
    if mode == "expired":
        return sorted(identifier for timestamp, identifier, _ in scoped if timestamp < cutoff)
    predeploy = sorted(
        (timestamp, identifier) for timestamp, identifier, tags in scoped if "pre-deploy" in tags
    )
    if predeploy and predeploy[-1][1] != verified_id:
        raise ValueError("最新发布前备份未被恢复验证，拒绝清理")
    return [identifier for _, identifier in predeploy[:-1]]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument(
        "--mode", choices=("expired", "predeploy", "latest", "latest-predeploy"), required=True
    )
    parser.add_argument("--verified-id", default="")
    args = parser.parse_args()
    try:
        snapshots, now = json.load(sys.stdin), datetime.now(UTC)
        if args.mode.startswith("latest"):
            selected = [
                latest_snapshot(
                    snapshots, args.host, now, predeploy=args.mode == "latest-predeploy"
                )
            ]
        else:
            selected = deletion_candidates(
                snapshots, args.host, args.mode, now, verified_id=args.verified_id
            )
    except (ValueError, KeyError, TypeError):
        print("快照清理预检失败；未授权删除，请检查备份及时间配置。", file=sys.stderr)
        return 1
    for identifier in selected:
        print(identifier)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
