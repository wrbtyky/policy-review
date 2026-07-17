from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request

MANAGED_MARKER = "<!-- managed-by: policy-review-crm-bridge/v1 -->"
LINK_START = "<!-- policy-review-link:start -->"
LINK_END = "<!-- policy-review-link:end -->"
CURRENT_FILE = "保单检视.md"
SAFE_FILE = "保单检视.safe.md"
BASIC_FILE = "基本信息.md"
SYNC_DIR = ".policy-review-sync"
MEMORY_SOURCE = "policy-review"

COVERAGE_LABELS = {
    "death": "身故责任",
    "death_accident": "意外身故",
    "total_disability": "全残/高残责任",
    "disability": "伤残责任",
    "disability_accident": "意外伤残",
    "critical_illness": "重大疾病",
    "medical": "医疗责任",
    "survival": "生存金责任",
    "nursing": "护理责任",
    "waiver": "保费豁免",
}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _normalized_name(value: str) -> str:
    return re.sub(r"[\s·•・._-]+", "", value).casefold()


def _customer_id(name: str) -> str:
    digest = hashlib.sha256(f"customer:{name}".encode()).hexdigest()[:24]
    return f"cust_{digest}"


def _review_id(customer_id: str, idempotency_key: str) -> str:
    digest = hashlib.sha256(f"{customer_id}\0{idempotency_key}".encode()).hexdigest()[:32]
    return f"review_{digest}"


def _memory_id(customer_id: str) -> str:
    return f"customer-policy-review-{customer_id.removeprefix('cust_')}"


def _atomic_write(path: Path, content: str, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or path.parent.is_symlink():
        raise RuntimeError("拒绝写入符号链接")
    handle, temp_name = tempfile.mkstemp(prefix=".policy-review-", dir=path.parent)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(handle, mode)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except Exception:
        try:
            os.close(handle)
        except OSError:
            pass
        Path(temp_name).unlink(missing_ok=True)
        raise


def _json_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _cell(value: Any) -> str:
    text = str(value if value not in (None, "") else "待确认")
    return re.sub(r"\s+", " ", text).replace("|", "｜").strip()


def _money(value: Any) -> str:
    try:
        return f"¥{float(value or 0):,.2f}"
    except (TypeError, ValueError):
        return "待确认"


def _read_limited(path: Path, limit: int = 256_000) -> str:
    if not path.exists() or path.is_symlink() or path.stat().st_size > limit:
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


class NowledgeMemoryClient:
    """Small localhost-only client for the Nowledge Mem HTTP API."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: float = 8.0,
        verify_delay_seconds: float = 15.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.verify_delay_seconds = verify_delay_seconds

    @property
    def enabled(self) -> bool:
        return bool(self.base_url)

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> int:
        body = None
        headers = {"Content-Type": "application/json"}
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=body, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                response.read(1_000_000)
                return response.status
        except urllib.error.HTTPError as exc:
            exc.read(16_384)
            return exc.code

    def upsert(self, memory_id: str, title: str, content: str) -> None:
        payload = {
            "id": memory_id,
            "title": title,
            "content": content,
            "importance": 0.85,
            "unit_type": "context",
            "source": MEMORY_SOURCE,
            "labels": ["customer", "insurance", "policy-review", "crm"],
        }
        exists = self._request("GET", f"/memories/{memory_id}") == 200
        method = "PATCH" if exists else "POST"
        path = f"/memories/{memory_id}" if exists else "/memories"
        try:
            status = self._request(method, path, payload)
        except TimeoutError:
            # Nowledge Mem may continue the upsert after its HTTP client has timed out.
            # This mirrors the host's existing safe sync script: wait, then verify.
            time.sleep(self.verify_delay_seconds)
            if self._request("GET", f"/memories/{memory_id}") == 200:
                return
            raise
        if status < 200 or status >= 300:
            raise RuntimeError(f"Nowledge Mem 写入失败（HTTP {status}）")


class FileCustomerStore:
    def __init__(self, root: Path, memory_client: NowledgeMemoryClient | None = None):
        self.root = root.resolve()
        self.memory_client = memory_client
        self._memory_lock = threading.Lock()

    def configured(self) -> bool:
        return self.root.is_dir()

    def _customer_dirs(self) -> list[Path]:
        if not self.configured():
            return []
        return sorted(
            (
                item
                for item in self.root.iterdir()
                if item.is_dir()
                and not item.is_symlink()
                and not item.name.startswith((".", "_", "00-"))
                and item.resolve().parent == self.root
            ),
            key=lambda item: item.name.casefold(),
        )

    def _by_id(self, external_customer_id: str) -> Path:
        if not re.fullmatch(r"cust_[0-9a-f]{24}", external_customer_id):
            raise KeyError(external_customer_id)
        match = next(
            (
                item
                for item in self._customer_dirs()
                if _customer_id(item.name) == external_customer_id
            ),
            None,
        )
        if not match:
            raise KeyError(external_customer_id)
        return match

    @staticmethod
    def _metadata(customer_dir: Path) -> dict[str, str | None]:
        text = _read_limited(customer_dir / "基本信息.md")
        phone = re.search(r"(?:手机号|手机|联系电话|电话)\s*[：:]\s*([^\n]+)", text)
        birth = re.search(
            r"(?:出生日期|生日)\s*[：:]\s*(\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?)", text
        )
        identity = re.search(r"(?:身份证号|证件号)\s*[：:]\s*([0-9A-Za-z*]{4,})", text)
        phone_digits = re.sub(r"\D", "", phone.group(1)) if phone else ""
        id_value = re.sub(r"[^0-9A-Za-z]", "", identity.group(1)) if identity else ""
        return {
            "phone_suffix": phone_digits[-4:] if len(phone_digits) >= 4 else None,
            "birth_date": birth.group(1) if birth else None,
            "id_suffix": id_value[-4:] if len(id_value) >= 4 else None,
        }

    def candidate(self, customer_dir: Path) -> dict[str, Any]:
        return {
            "external_customer_id": _customer_id(customer_dir.name),
            "display_name": customer_dir.name,
            **self._metadata(customer_dir),
        }

    def search(self, name: str) -> list[dict[str, Any]]:
        query = _normalized_name(name)
        candidates = []
        for customer_dir in self._customer_dirs():
            candidate_name = _normalized_name(customer_dir.name)
            if candidate_name == query or (query and query in candidate_name):
                candidates.append(self.candidate(customer_dir))
        return sorted(
            candidates,
            key=lambda item: (
                _normalized_name(item["display_name"]) != query,
                item["display_name"],
            ),
        )[:20]

    def get(self, external_customer_id: str) -> dict[str, Any]:
        return self.candidate(self._by_id(external_customer_id))

    @staticmethod
    def _record_path(customer_dir: Path, external_review_id: str) -> Path:
        return customer_dir / SYNC_DIR / "reviews" / f"{external_review_id}.json"

    def _find_record(self, external_review_id: str) -> tuple[Path, Path, dict[str, Any]]:
        if not re.fullmatch(r"review_[0-9a-f]{32}", external_review_id):
            raise KeyError(external_review_id)
        for customer_dir in self._customer_dirs():
            record_path = self._record_path(customer_dir, external_review_id)
            if record_path.exists() and not record_path.is_symlink():
                return customer_dir, record_path, json.loads(_read_limited(record_path, 5_000_000))
        raise KeyError(external_review_id)

    def append(self, external_customer_id: str, payload: dict[str, Any], key: str) -> str:
        if not key or len(key) > 160 or str(payload.get("reviewSnapshotId")) != key:
            raise ValueError("审核快照与幂等键不一致")
        customer_dir = self._by_id(external_customer_id)
        external_review_id = _review_id(external_customer_id, key)
        record_path = self._record_path(customer_dir, external_review_id)
        if record_path.exists():
            return external_review_id
        record = {
            "externalReviewId": external_review_id,
            "externalCustomerId": external_customer_id,
            "idempotencyKey": key,
            "status": "synced",
            "createdAt": _now(),
            "updatedAt": _now(),
            "memoryStatus": "pending" if self.memory_client else "disabled",
            "payload": payload,
        }
        _atomic_write(record_path, _json_text(record))
        self._refresh_current(customer_dir)
        return external_review_id

    def status(self, external_review_id: str) -> str:
        _, _, record = self._find_record(external_review_id)
        return str(record.get("status") or "needs_attention")

    def withdraw(self, external_review_id: str) -> None:
        customer_dir, record_path, record = self._find_record(external_review_id)
        record["status"] = "withdrawn"
        record["withdrawnAt"] = _now()
        record["updatedAt"] = _now()
        record["memoryStatus"] = "pending" if self.memory_client else "disabled"
        _atomic_write(record_path, _json_text(record))
        self._refresh_current(customer_dir)

    def memory_status(self, external_review_id: str) -> str:
        _, _, record = self._find_record(external_review_id)
        return str(record.get("memoryStatus") or "disabled")

    def sync_memory(self, external_review_id: str) -> None:
        with self._memory_lock:
            customer_dir, record_path, record = self._find_record(external_review_id)
            if record.get("memoryStatus") == "synced":
                return
            self._sync_memory(customer_dir, record_path, record)

    def _sync_memory(self, customer_dir: Path, record_path: Path, record: dict[str, Any]) -> None:
        client = self.memory_client
        if not client or not client.enabled:
            record["memoryStatus"] = "disabled"
            _atomic_write(record_path, _json_text(record))
            return
        active = self._active_records(customer_dir)
        if active:
            content = self._render_full(customer_dir.name, active[0])
        else:
            content = "\n".join(
                [
                    MANAGED_MARKER,
                    f"# {customer_dir.name}｜保单检视",
                    "",
                    "当前没有处于已同步状态的保单检视记录。",
                    "客户文件夹中的历史审核记录仍保留用于审计。",
                    "",
                ]
            )
        try:
            customer_id = _customer_id(customer_dir.name)
            client.upsert(
                _memory_id(customer_id),
                f"客户保单检视｜{customer_dir.name}",
                content,
            )
            record["memoryStatus"] = "synced"
            record["memorySyncedAt"] = _now()
            record.pop("memoryError", None)
        except Exception as exc:
            # The customer folder is the source of truth. Memory failure remains retryable
            # by repeating the same idempotent sync request.
            record["memoryStatus"] = "needs_attention"
            record["memoryError"] = type(exc).__name__
        record["updatedAt"] = _now()
        _atomic_write(record_path, _json_text(record))

    def _active_records(self, customer_dir: Path) -> list[dict[str, Any]]:
        records_dir = customer_dir / SYNC_DIR / "reviews"
        if not records_dir.is_dir() or records_dir.is_symlink():
            return []
        records = []
        for path in records_dir.glob("review_*.json"):
            try:
                record = json.loads(_read_limited(path, 5_000_000))
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            if record.get("status") == "synced":
                records.append(record)
        return sorted(records, key=lambda item: item.get("createdAt", ""), reverse=True)

    def _refresh_current(self, customer_dir: Path) -> None:
        self._ensure_basic_link(customer_dir)
        active = self._active_records(customer_dir)
        full_path = customer_dir / CURRENT_FILE
        safe_path = customer_dir / SAFE_FILE
        for path in (full_path, safe_path):
            if path.exists() and MANAGED_MARKER not in _read_limited(path, 2_000_000):
                raise RuntimeError(f"拒绝覆盖非桥接服务管理的文件：{path.name}")
        if not active:
            message = (
                f"{MANAGED_MARKER}\n# 保单检视系统汇总\n\n"
                "当前没有处于已同步状态的保单检视记录。历史审核记录仍保留在内部审计目录。\n"
            )
            _atomic_write(full_path, message)
            _atomic_write(safe_path, message)
            return
        latest = active[0]
        _atomic_write(full_path, self._render_full(customer_dir.name, latest))
        _atomic_write(safe_path, self._render_safe(latest))

    @staticmethod
    def _ensure_basic_link(customer_dir: Path) -> None:
        path = customer_dir / BASIC_FILE
        if path.is_symlink():
            raise RuntimeError("拒绝修改符号链接形式的基本信息文件")
        original = _read_limited(path, 2_000_000) if path.exists() else f"# {customer_dir.name}\n"
        block = "\n".join(
            [
                LINK_START,
                "## 保单检视资料",
                "",
                "- 查看本客户资料时，请同时读取同目录的 [保单检视.md](./保单检视.md)。",
                "- 该文件由保单检视系统在人工确认客户对应关系后维护，"
                "包含产品名称、保障内容、到期日期、缴费和价值信息。",
                "- 保险事实仍以保险合同及保险公司最新核定为准。",
                LINK_END,
            ]
        )
        pattern = re.compile(
            re.escape(LINK_START) + r".*?" + re.escape(LINK_END),
            flags=re.DOTALL,
        )
        if pattern.search(original):
            updated = pattern.sub(block, original)
        else:
            updated = original.rstrip() + "\n\n" + block + "\n"
        _atomic_write(path, updated)

    @staticmethod
    def _render_full(customer_name: str, record: dict[str, Any]) -> str:
        payload = record.get("payload") or {}
        review = payload.get("review") or {}
        summary = review.get("summary") or {}
        coverage = review.get("coverageSummary") or {}
        policies = review.get("policies") or []
        lines = [
            MANAGED_MARKER,
            f"# {customer_name}｜保单检视",
            "",
            "> 本文件由保单检视系统在人工确认客户对应关系后生成。"
            "不要手工修改；保险事实仍以保险合同和保险公司最新核定为准。",
            "",
            f"- 检视日期：{_cell(review.get('reviewedAt'))}",
            f"- 审核人：{_cell(review.get('reviewedBy'))}",
            f"- 有效保单：{_cell(summary.get('policy_count'))} 张",
            f"- 累计已交：{_money(summary.get('total_paid'))}",
            f"- 现金价值：{_money(summary.get('cash_value'))}",
            f"- 账户价值：{_money(summary.get('account_value'))}",
            f"- 未来一年待交：{_money(summary.get('next_year_premium'))}",
            "",
            "## 保障责任汇总（报告级）",
            "",
            "| 保障责任 | 本次报告识别值 |",
            "|---|---:|",
        ]
        if coverage:
            lines.extend(
                f"| {_cell(COVERAGE_LABELS.get(key, key))} | {_cell(value)} |"
                for key, value in coverage.items()
            )
        else:
            lines.append("| 保障责任 | 本次资料未识别，待核对 |")
        lines.extend(
            [
                "",
                "## 保单明细",
                "",
                "| 保单号 | 保险公司 | 产品名称 | 保障内容 | 投保人 | 被保险人 | "
                "生效日期 | 到期/满期日期 | 缴费 | 累计已交 | 现金价值 |",
                "|---|---|---|---|---|---|---|---|---|---:|---:|",
            ]
        )
        for policy in policies:
            riders = policy.get("riders") or []
            rider_names = [
                str(item.get("product_name")) for item in riders if item.get("product_name")
            ]
            protection = _cell(policy.get("category"))
            if rider_names:
                protection = f"{protection}；附加险：{'、'.join(rider_names)}"
            payment = (
                " / ".join(
                    value
                    for value in (
                        _cell(policy.get("payment_frequency")),
                        _cell(policy.get("payment_period")),
                    )
                    if value != "待确认"
                )
                or "待确认"
            )
            lines.append(
                "| "
                + " | ".join(
                    [
                        _cell(policy.get("policy_number")),
                        _cell(policy.get("insurer")),
                        _cell(policy.get("product_name")),
                        protection,
                        _cell(policy.get("applicant")),
                        _cell(policy.get("insured")),
                        _cell(policy.get("effective_date")),
                        _cell(policy.get("expiry_date")),
                        payment,
                        _money(policy.get("total_paid")),
                        _money(policy.get("cash_value")),
                    ]
                )
                + " |"
            )
        unresolved = [item for item in (review.get("issues") or []) if not item.get("resolved")]
        lines.extend(["", "## 待确认事项", ""])
        if unresolved:
            lines.extend(f"- {_cell(item.get('message'))}" for item in unresolved)
        else:
            lines.append("- 本次同步记录未见尚未确认的数据问题。")
        lines.extend(
            [
                "",
                "## 数据边界",
                "",
                "- 本文件只包含确定性解析及人工确认后的保单资料，不包含 AI 解读。",
                "- ‘待确认’字段不得用于覆盖其他已经核实的客户事实。",
                f"- 审核快照：`{_cell(record.get('idempotencyKey'))}`",
                "",
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def _render_safe(record: dict[str, Any]) -> str:
        review = (record.get("payload") or {}).get("review") or {}
        summary = review.get("summary") or {}
        categories = Counter(
            _cell(policy.get("category"))
            for policy in (review.get("policies") or [])
            if policy.get("category")
        )
        category_text = (
            "、".join(f"{key}{value}张" for key, value in categories.items()) or "待核对"
        )
        return "\n".join(
            [
                MANAGED_MARKER,
                "# 客户保单检视安全摘要",
                "",
                "> 不包含客户姓名、保单号、手机号、证件号、完整金额明细或完整保险合同。",
                "",
                f"- 有效保单数量：{_cell(summary.get('policy_count'))} 张",
                f"- 险种结构：{category_text}",
                f"- 报告日期：{_cell(summary.get('report_date'))}",
                "- 完整保险事实请读取同一客户目录中的《保单检视.md》。",
                "",
            ]
        )


def create_app(
    root: Path | None = None,
    service_token: str | None = None,
    nowledge_base_url: str | None = None,
) -> FastAPI:
    customers_root = root or Path(os.getenv("HERMES_CUSTOMERS_DIR", "/data/hermes-customers"))
    token = (
        service_token if service_token is not None else os.getenv("HERMES_CRM_SERVICE_TOKEN", "")
    )
    memory_url = (
        nowledge_base_url
        if nowledge_base_url is not None
        else os.getenv("NOWLEDGE_MEM_BASE_URL", "http://127.0.0.1:14242")
    )
    memory_timeout = float(os.getenv("NOWLEDGE_MEM_TIMEOUT_SECONDS", "8"))
    memory_verify_delay = float(os.getenv("NOWLEDGE_MEM_VERIFY_DELAY_SECONDS", "15"))
    memory_client = (
        NowledgeMemoryClient(memory_url, memory_timeout, memory_verify_delay)
        if memory_url
        else None
    )
    store = FileCustomerStore(customers_root, memory_client)
    application = FastAPI(title="Hermes File CRM Bridge", version="1.0.0")
    application.state.store = store

    def authorize(request: Request) -> None:
        header = request.headers.get("Authorization", "")
        supplied = header.removeprefix("Bearer ") if header.startswith("Bearer ") else ""
        if not token or not supplied or not hmac.compare_digest(supplied, token):
            raise HTTPException(status_code=401, detail="服务令牌无效")

    @application.get("/health")
    def health():
        return {
            "status": "ok",
            "configured": bool(token) and store.configured(),
            "nowledge_mem": "enabled" if memory_client else "disabled",
        }

    @application.get(
        "/api/insurance-review/v1/customer-candidates",
        dependencies=[Depends(authorize)],
    )
    def customer_candidates(name: str = Query(min_length=1, max_length=120)):
        return {"items": store.search(name)}

    @application.get(
        "/api/insurance-review/v1/customers/{external_customer_id}",
        dependencies=[Depends(authorize)],
    )
    def get_customer(external_customer_id: str):
        try:
            return store.get(external_customer_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="客户不存在") from exc

    @application.post(
        "/api/insurance-review/v1/customers/{external_customer_id}/reviews",
        dependencies=[Depends(authorize)],
    )
    async def append_review(
        external_customer_id: str,
        request: Request,
        background_tasks: BackgroundTasks,
        idempotency_key: str = Header(alias="Idempotency-Key"),
    ):
        try:
            payload = await request.json()
            external_review_id = store.append(external_customer_id, payload, idempotency_key)
            if store.memory_status(external_review_id) != "synced":
                background_tasks.add_task(store.sync_memory, external_review_id)
            return {
                "external_review_id": external_review_id,
                "status": "synced",
                "memory_status": store.memory_status(external_review_id),
            }
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="客户不存在") from exc
        except (ValueError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(status_code=409, detail="客户文件写入被安全策略拒绝") from exc

    @application.get(
        "/api/insurance-review/v1/reviews/{external_review_id}",
        dependencies=[Depends(authorize)],
    )
    def review_status(external_review_id: str, background_tasks: BackgroundTasks):
        try:
            response = {
                "external_review_id": external_review_id,
                "status": store.status(external_review_id),
                "memory_status": store.memory_status(external_review_id),
            }
            if response["memory_status"] != "synced":
                background_tasks.add_task(store.sync_memory, external_review_id)
            return response
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="同步记录不存在") from exc

    @application.delete(
        "/api/insurance-review/v1/reviews/{external_review_id}",
        dependencies=[Depends(authorize)],
    )
    def withdraw_review(external_review_id: str, background_tasks: BackgroundTasks):
        try:
            store.withdraw(external_review_id)
            background_tasks.add_task(store.sync_memory, external_review_id)
            return {"external_review_id": external_review_id, "status": "withdrawn"}
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="同步记录不存在") from exc

    return application


app = create_app()
