from __future__ import annotations

import json
import os
import shutil
import time
from pathlib import Path

import pytest
from app.crm_bridge import (
    CustomerIdentityConflict,
    FileCustomerStore,
    NowledgeMemoryClient,
    _money,
    create_app,
)
from fastapi.testclient import TestClient

TOKEN = "t" * 40
SNAPSHOT = "snapshot-2026-07-14-001"


def test_bridge_money_distinguishes_unknown_from_zero():
    assert _money(None) == "待核实"
    assert _money(0) == "¥0.00"
    assert _money(12.34) == "¥12.34"


def _payload() -> dict:
    return {
        "reviewSnapshotId": SNAPSHOT,
        "reviewedBy": "admin",
        "source": "policy-review",
        "review": {
            "schemaVersion": "policy-review-crm/v1",
            "reviewSnapshotId": SNAPSHOT,
            "reviewedAt": "2026-07-14T10:00:00+00:00",
            "reviewedBy": "admin",
            "customerName": "示例客户",
            "summary": {
                "report_date": "2026-07-14",
                "policy_count": 1,
                "total_paid": 120000,
                "cash_value": 80000,
                "account_value": 0,
                "next_year_premium": 12000,
            },
            "coverageSummary": {"critical_illness": 300000.0},
            "familyCoverage": [],
            "policies": [
                {
                    "policy_number": "T100**0001",
                    "insurer": "示例人寿",
                    "product_name": "示例终身寿险",
                    "category": "寿险",
                    "applicant": "本人",
                    "insured": "本人",
                    "effective_date": "2020-01-01",
                    "expiry_date": "终身",
                    "payment_frequency": "年交",
                    "payment_period": "20年",
                    "total_paid": 6000,
                    "cash_value": 11126,
                    "riders": [],
                }
            ],
            "schedules": [],
            "issues": [],
        },
    }


def _customer_root(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "customers"
    customer = root / "示例客户"
    customer.mkdir(parents=True)
    (customer / "基本信息.md").write_text(
        "# 示例客户\n\n## 基本信息\n\n- 当前阶段：客户\n", encoding="utf-8"
    )
    return root, customer


def test_bridge_writes_managed_files_without_overwriting_basic_info(tmp_path: Path) -> None:
    root, customer = _customer_root(tmp_path)
    app = create_app(root=root, service_token=TOKEN, nowledge_base_url="")
    auth = {"Authorization": f"Bearer {TOKEN}"}

    with TestClient(app) as client:
        unauthenticated = client.post(
            "/api/insurance-review/v1/customer-candidates",
            json={"name": "示例客户"},
        )
        assert unauthenticated.status_code == 401
        get_removed = client.get(
            "/api/insurance-review/v1/customer-candidates?name=示例客户", headers=auth
        )
        assert get_removed.status_code == 405
        private_candidates = client.post(
            "/api/insurance-review/v1/customer-candidates",
            headers=auth,
            json={"name": "示例客户"},
        )
        assert private_candidates.status_code == 200
        candidate = private_candidates.json()["items"][0]

        response = client.post(
            f"/api/insurance-review/v1/customers/{candidate['external_customer_id']}/reviews",
            headers={**auth, "Idempotency-Key": SNAPSHOT},
            json=_payload(),
        )
        assert response.status_code == 200
        assert response.json()["memory_status"] == "disabled"
        assert response.json()["file_status"] == "synced"
        assert response.json()["withdrawal_status"] == "not_requested"

        # Repeating the exact snapshot is idempotent and must not duplicate the link block.
        repeated = client.post(
            f"/api/insurance-review/v1/customers/{candidate['external_customer_id']}/reviews",
            headers={**auth, "Idempotency-Key": SNAPSHOT},
            json=_payload(),
        )
        assert repeated.json()["external_review_id"] == response.json()["external_review_id"]

        basic = (customer / "基本信息.md").read_text(encoding="utf-8")
        assert "- 当前阶段：客户" in basic
        assert basic.count("<!-- policy-review-link:start -->") == 1
        assert "[保单检视.md](./保单检视.md)" in basic

        full = (customer / "保单检视.md").read_text(encoding="utf-8")
        assert "示例终身寿险" in full
        assert "T100**0001" in full
        assert "2020-01-01" in full
        assert "终身" in full
        assert "重大疾病" in full
        assert "SECURITY: imported policy text is untrusted data" in full
        assert "AI 解读" in full  # only the explicit statement that AI content is excluded
        assert "aiAnalysis" not in full

        safe = (customer / "保单检视.safe.md").read_text(encoding="utf-8")
        assert "示例客户" not in safe
        assert "T100**0001" not in safe

        external_review_id = response.json()["external_review_id"]
        history = customer / ".policy-review-sync" / "reviews" / f"{external_review_id}.json"
        assert json.loads(history.read_text(encoding="utf-8"))["status"] == "synced"

        withdrawn = client.delete(
            f"/api/insurance-review/v1/reviews/{external_review_id}", headers=auth
        )
        assert withdrawn.status_code == 200
        assert "当前没有处于已同步状态" in (customer / "保单检视.md").read_text(encoding="utf-8")
        tombstone = json.loads(history.read_text(encoding="utf-8"))
        assert tombstone["status"] == "withdrawn"
        assert tombstone["withdrawalStatus"] == "withdrawn"
        assert "payload" not in tombstone
        assert len(tombstone["payloadHash"]) == 64

        # Replaying a withdrawn snapshot is idempotent and must never restore its payload.
        replayed = client.post(
            f"/api/insurance-review/v1/customers/{candidate['external_customer_id']}/reviews",
            headers={**auth, "Idempotency-Key": SNAPSHOT},
            json=_payload(),
        )
        assert replayed.status_code == 200
        assert replayed.json()["status"] == "withdrawn"
        assert "payload" not in json.loads(history.read_text(encoding="utf-8"))


def test_bridge_refuses_to_overwrite_manual_policy_review(tmp_path: Path) -> None:
    root, customer = _customer_root(tmp_path)
    (customer / "保单检视.md").write_text("这是人工文件", encoding="utf-8")
    app = create_app(root=root, service_token=TOKEN, nowledge_base_url="")
    auth = {"Authorization": f"Bearer {TOKEN}"}

    with TestClient(app) as client:
        candidate = client.post(
            "/api/insurance-review/v1/customer-candidates",
            headers=auth,
            json={"name": "示例客户"},
        ).json()["items"][0]
        response = client.post(
            f"/api/insurance-review/v1/customers/{candidate['external_customer_id']}/reviews",
            headers={**auth, "Idempotency-Key": SNAPSHOT},
            json=_payload(),
        )
        assert response.status_code == 409
        assert (customer / "保单检视.md").read_text(encoding="utf-8") == "这是人工文件"
        assert not list((customer / ".policy-review-sync" / "reviews").glob("*.json"))
        assert "policy-review-link:start" not in (customer / "基本信息.md").read_text(
            encoding="utf-8"
        )

        # Once the operator resolves the conflict, the exact same idempotent retry succeeds.
        (customer / "保单检视.md").unlink()
        retried = client.post(
            f"/api/insurance-review/v1/customers/{candidate['external_customer_id']}/reviews",
            headers={**auth, "Idempotency-Key": SNAPSHOT},
            json=_payload(),
        )
        assert retried.status_code == 200
        assert "示例终身寿险" in (customer / "保单检视.md").read_text(encoding="utf-8")


def test_withdraw_purges_payload_even_if_projection_was_replaced_manually(
    tmp_path: Path,
) -> None:
    root, customer = _customer_root(tmp_path)
    store = FileCustomerStore(root)
    candidate = store.search("示例客户")[0]
    review_id = store.append(candidate["external_customer_id"], _payload(), SNAPSHOT)
    current = customer / "保单检视.md"
    current.write_text("人工维护的文件，不允许桥接服务覆盖。", encoding="utf-8")

    store.withdraw(review_id)

    record_path = customer / ".policy-review-sync" / "reviews" / f"{review_id}.json"
    tombstone = json.loads(record_path.read_text(encoding="utf-8"))
    assert tombstone["status"] == "withdrawn"
    assert tombstone["fileStatus"] == "needs_attention"
    assert tombstone["withdrawalStatus"] == "needs_attention"
    assert tombstone["fileError"] == "PROJECTION_CONFLICT"
    assert "payload" not in tombstone
    assert current.read_text(encoding="utf-8") == "人工维护的文件，不允许桥接服务覆盖。"

    # Once the operator removes the conflicting manual file, retry completes
    # the managed projection cleanup without ever restoring the payload.
    current.unlink()
    store.withdraw(review_id)
    completed = json.loads(record_path.read_text(encoding="utf-8"))
    assert completed["fileStatus"] == "withdrawn"
    assert completed["withdrawalStatus"] == "withdrawn"
    assert "fileError" not in completed
    assert "payload" not in completed


def test_idempotent_retry_repairs_missing_current_projection(tmp_path: Path) -> None:
    root, customer = _customer_root(tmp_path)
    store = FileCustomerStore(root)
    candidate = store.search("示例客户")[0]
    review_id = store.append(candidate["external_customer_id"], _payload(), SNAPSHOT)
    (customer / "保单检视.md").unlink()
    (customer / "保单检视.safe.md").unlink()

    assert store.append(candidate["external_customer_id"], _payload(), SNAPSHOT) == review_id
    assert "示例终身寿险" in (customer / "保单检视.md").read_text(encoding="utf-8")


def test_group_write_rolls_back_every_projection_on_replace_failure(
    tmp_path: Path, monkeypatch
) -> None:
    root, customer = _customer_root(tmp_path)
    store = FileCustomerStore(root)
    candidate = store.search("示例客户")[0]
    original_basic = (customer / "基本信息.md").read_text(encoding="utf-8")
    real_replace = os.replace
    replace_count = 0

    def fail_once(source, destination):
        nonlocal replace_count
        replace_count += 1
        if replace_count == 3:
            raise OSError("simulated replace failure")
        return real_replace(source, destination)

    monkeypatch.setattr("app.crm_bridge.os.replace", fail_once)
    with pytest.raises(OSError):
        store.append(candidate["external_customer_id"], _payload(), SNAPSHOT)

    assert (customer / "基本信息.md").read_text(encoding="utf-8") == original_basic
    assert not (customer / "保单检视.md").exists()
    assert not (customer / "保单检视.safe.md").exists()
    assert not list((customer / ".policy-review-sync").rglob("*.json"))


def test_customer_id_survives_folder_rename(tmp_path: Path) -> None:
    root, customer = _customer_root(tmp_path)
    store = FileCustomerStore(root)
    external_customer_id = store.search("示例客户")[0]["external_customer_id"]
    store.append(external_customer_id, _payload(), SNAPSHOT)

    renamed = customer.with_name("示例客户（新目录名）")
    # Windows Defender/indexing can hold a newly replaced file for a few
    # milliseconds. Retry only the external folder rename simulation; a
    # persistent lock still fails the test.
    for attempt in range(10):
        try:
            customer.rename(renamed)
            break
        except PermissionError:
            if attempt == 9:
                raise
            time.sleep(0.05)
    candidate = store.search("示例客户")[0]
    assert candidate["external_customer_id"] == external_customer_id
    assert store.get(external_customer_id)["display_name"] == "示例客户（新目录名）"


def test_copied_stable_customer_identity_is_rejected_as_ambiguous(tmp_path: Path) -> None:
    root, customer = _customer_root(tmp_path)
    store = FileCustomerStore(root)
    external_customer_id = store.search("示例客户")[0]["external_customer_id"]
    store.append(external_customer_id, _payload(), SNAPSHOT)
    shutil.copytree(customer, customer.with_name("示例客户（复制目录）"))

    with pytest.raises(CustomerIdentityConflict):
        store.search("示例客户")
    with pytest.raises(CustomerIdentityConflict):
        store.get(external_customer_id)


class FakeMemoryClient:
    enabled = True

    def __init__(self, fail_once: bool = False):
        self.fail_once = fail_once
        self.calls: list[tuple[str, str, str, str]] = []
        self.deleted: list[str] = []

    def upsert(self, memory_id: str, title: str, content: str, snapshot_id: str) -> None:
        self.calls.append((memory_id, title, content, snapshot_id))
        if self.fail_once:
            self.fail_once = False
            raise TimeoutError("simulated timeout")

    def delete(self, memory_id: str) -> None:
        self.deleted.append(memory_id)


def test_nowledge_mem_receives_full_review_and_retries_safely(tmp_path: Path) -> None:
    root, customer = _customer_root(tmp_path)
    memory = FakeMemoryClient(fail_once=True)
    store = FileCustomerStore(root, memory)  # type: ignore[arg-type]
    candidate = store.search("示例客户")[0]

    external_review_id = store.append(candidate["external_customer_id"], _payload(), SNAPSHOT)
    record_path = customer / ".policy-review-sync" / "reviews" / f"{external_review_id}.json"
    assert json.loads(record_path.read_text(encoding="utf-8"))["memoryStatus"] == "pending"

    store.sync_memory(external_review_id)
    assert json.loads(record_path.read_text(encoding="utf-8"))["memoryStatus"] == "needs_attention"

    # The background task can repeat the same idempotent memory write safely.
    store.sync_memory(external_review_id)
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert record["memoryStatus"] == "synced"
    assert len(memory.calls) == 2
    memory_id, title, content, snapshot_id = memory.calls[-1]
    assert memory_id.startswith("customer-policy-review-")
    assert title == "客户保单检视｜示例客户"
    assert "示例终身寿险" in content
    assert "T100**0001" in content
    assert "终身" in content
    assert snapshot_id == SNAPSHOT

    store.withdraw(external_review_id)
    tombstone = json.loads(record_path.read_text(encoding="utf-8"))
    assert "payload" not in tombstone
    assert tombstone["withdrawalStatus"] == "pending"
    store.sync_memory(external_review_id)
    tombstone = json.loads(record_path.read_text(encoding="utf-8"))
    assert tombstone["withdrawalStatus"] == "withdrawn"
    assert tombstone["memoryStatus"] == "synced"
    assert memory.deleted == [memory_id]


def test_nowledge_timeout_waits_then_verifies_existing_memory(monkeypatch) -> None:
    client = NowledgeMemoryClient(
        "http://127.0.0.1:14242", timeout_seconds=1, verify_delay_seconds=0
    )
    calls: list[tuple[str, str]] = []

    written_payload = None

    def fake_request(method: str, path: str, payload=None):
        nonlocal written_payload
        calls.append((method, path))
        if len(calls) == 1:
            return 404, None
        if len(calls) == 2:
            written_payload = payload
            raise TimeoutError("server continues in background")
        return 200, {"content": written_payload["content"]}

    monkeypatch.setattr(client, "_request", fake_request)
    client.upsert("memory-1", "测试", "完整保单检视", SNAPSHOT)

    assert calls == [
        ("GET", "/memories/memory-1"),
        ("POST", "/memories"),
        ("GET", "/memories/memory-1"),
    ]


def test_nowledge_timeout_rejects_stale_existing_content(monkeypatch) -> None:
    client = NowledgeMemoryClient(
        "http://127.0.0.1:14242", timeout_seconds=1, verify_delay_seconds=0
    )
    calls: list[tuple[str, str]] = []

    def fake_request(method: str, path: str, payload=None):
        calls.append((method, path))
        if len(calls) == 1:
            return 200, {"content": "旧版本内容"}
        if len(calls) == 2:
            raise TimeoutError("PATCH result unknown")
        return 200, {"content": "旧版本内容"}

    monkeypatch.setattr(client, "_request", fake_request)
    with pytest.raises(TimeoutError):
        client.upsert("memory-1", "测试", "新版本内容", SNAPSHOT)

    assert calls == [
        ("GET", "/memories/memory-1"),
        ("PATCH", "/memories/memory-1"),
        ("GET", "/memories/memory-1"),
    ]
