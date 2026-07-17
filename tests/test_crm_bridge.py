from __future__ import annotations

import json
from pathlib import Path

from app.crm_bridge import FileCustomerStore, NowledgeMemoryClient, create_app
from fastapi.testclient import TestClient

TOKEN = "t" * 40
SNAPSHOT = "snapshot-2026-07-14-001"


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
        assert (
            client.get("/api/insurance-review/v1/customer-candidates?name=示例客户").status_code == 401
        )
        candidates = client.get(
            "/api/insurance-review/v1/customer-candidates?name=示例客户", headers=auth
        )
        assert candidates.status_code == 200
        candidate = candidates.json()["items"][0]

        response = client.post(
            f"/api/insurance-review/v1/customers/{candidate['external_customer_id']}/reviews",
            headers={**auth, "Idempotency-Key": SNAPSHOT},
            json=_payload(),
        )
        assert response.status_code == 200
        assert response.json()["memory_status"] == "disabled"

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


def test_bridge_refuses_to_overwrite_manual_policy_review(tmp_path: Path) -> None:
    root, customer = _customer_root(tmp_path)
    (customer / "保单检视.md").write_text("这是人工文件", encoding="utf-8")
    app = create_app(root=root, service_token=TOKEN, nowledge_base_url="")
    auth = {"Authorization": f"Bearer {TOKEN}"}

    with TestClient(app) as client:
        candidate = client.get(
            "/api/insurance-review/v1/customer-candidates?name=示例客户", headers=auth
        ).json()["items"][0]
        response = client.post(
            f"/api/insurance-review/v1/customers/{candidate['external_customer_id']}/reviews",
            headers={**auth, "Idempotency-Key": SNAPSHOT},
            json=_payload(),
        )
        assert response.status_code == 409
        assert (customer / "保单检视.md").read_text(encoding="utf-8") == "这是人工文件"


class FakeMemoryClient:
    enabled = True

    def __init__(self, fail_once: bool = False):
        self.fail_once = fail_once
        self.calls: list[tuple[str, str, str]] = []

    def upsert(self, memory_id: str, title: str, content: str) -> None:
        self.calls.append((memory_id, title, content))
        if self.fail_once:
            self.fail_once = False
            raise TimeoutError("simulated timeout")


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
    memory_id, title, content = memory.calls[-1]
    assert memory_id.startswith("customer-policy-review-")
    assert title == "客户保单检视｜示例客户"
    assert "示例终身寿险" in content
    assert "T100**0001" in content
    assert "终身" in content


def test_nowledge_timeout_waits_then_verifies_existing_memory(monkeypatch) -> None:
    client = NowledgeMemoryClient(
        "http://127.0.0.1:14242", timeout_seconds=1, verify_delay_seconds=0
    )
    calls: list[tuple[str, str]] = []

    def fake_request(method: str, path: str, payload=None):
        calls.append((method, path))
        if len(calls) == 1:
            return 404
        if len(calls) == 2:
            raise TimeoutError("server continues in background")
        return 200

    monkeypatch.setattr(client, "_request", fake_request)
    client.upsert("memory-1", "测试", "完整保单检视")

    assert calls == [
        ("GET", "/memories/memory-1"),
        ("POST", "/memories"),
        ("GET", "/memories/memory-1"),
    ]
