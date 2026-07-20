from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from sqlalchemy.orm import Session

from .config import Settings
from .models import LEGACY_ADMIN_ID, UserAccount


class IntegrationUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class CustomerQuery:
    name: str
    phone_suffix: str | None = None
    birth_date: str | None = None
    id_suffix: str | None = None


@dataclass(frozen=True)
class CustomerCandidateRecord:
    external_customer_id: str
    display_name: str
    phone_suffix: str | None = None
    birth_date: str | None = None
    id_suffix: str | None = None


@dataclass(frozen=True)
class SyncStatusRecord:
    status: str
    file_status: str
    memory_status: str
    withdrawal_status: str


class CustomerRepository(Protocol):
    def search_candidates(self, query: CustomerQuery) -> list[CustomerCandidateRecord]: ...

    def get_customer(self, external_customer_id: str) -> CustomerCandidateRecord: ...


class ReviewRepository(Protocol):
    def append_review(
        self, external_customer_id: str, payload: dict[str, Any], idempotency_key: str
    ) -> str: ...

    def get_sync_status(self, external_review_id: str) -> str: ...

    def get_sync_details(self, external_review_id: str) -> SyncStatusRecord: ...

    def withdraw_review(self, external_review_id: str) -> None: ...


def normalize_name(value: str) -> str:
    """Normalize for candidate ranking only; never treat a name-only match as unique."""
    return re.sub(r"[\s·•・._-]+", "", value).casefold()


def rank_candidate(query: CustomerQuery, candidate: CustomerCandidateRecord) -> dict[str, Any]:
    same_name = normalize_name(query.name) == normalize_name(candidate.display_name)
    id_match = bool(query.id_suffix and query.id_suffix == candidate.id_suffix)
    phone_match = bool(query.phone_suffix and query.phone_suffix == candidate.phone_suffix)
    birth_match = bool(query.birth_date and query.birth_date == candidate.birth_date)

    if id_match:
        rule, score, auto = "id_suffix_exact", 90, True
    elif same_name and phone_match:
        rule, score, auto = "name_phone_suffix", 80, True
    elif same_name and birth_match:
        rule, score, auto = "name_birth_date", 75, True
    elif same_name:
        rule, score, auto = "name_only", 40, False
    else:
        rule, score, auto = "weak_candidate", 0, False
    return {
        "rule": rule,
        "score": score,
        "allow_auto_link": auto,
        "field_results": {
            "name": same_name,
            "phone_suffix": phone_match,
            "birth_date": birth_match,
            "id_suffix": id_match,
        },
    }


def rank_candidates(
    query: CustomerQuery, candidates: list[CustomerCandidateRecord]
) -> list[dict[str, Any]]:
    ranked = [
        {"candidate": candidate, "evidence": rank_candidate(query, candidate)}
        for candidate in candidates
    ]
    return sorted(ranked, key=lambda item: item["evidence"]["score"], reverse=True)


class HermesConnector(CustomerRepository, ReviewRepository):
    """Adapter for the versioned Hermes contract; disabled until phase-two configuration."""

    def __init__(self, base_url: str | None, service_token: str | None):
        if not base_url or not service_token:
            raise IntegrationUnavailable("Hermes 地址或独立 CRM 服务令牌尚未配置")
        self.base_url = base_url.rstrip("/")
        self.headers = {"Authorization": f"Bearer {service_token}"}

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        request_headers = {**self.headers, **kwargs.pop("headers", {})}
        try:
            response = httpx.request(
                method,
                f"{self.base_url}/api/insurance-review/v1{path}",
                headers=request_headers,
                timeout=15,
                **kwargs,
            )
            response.raise_for_status()
            return response.json() if response.content else None
        except (httpx.HTTPError, ValueError) as exc:
            raise IntegrationUnavailable("Hermes CRM 接口暂时不可用") from exc

    def search_candidates(self, query: CustomerQuery) -> list[CustomerCandidateRecord]:
        data = self._request(
            "POST",
            "/customer-candidates",
            json={key: value for key, value in query.__dict__.items() if value},
        )
        return [CustomerCandidateRecord(**item) for item in data.get("items", [])]

    def get_customer(self, external_customer_id: str) -> CustomerCandidateRecord:
        return CustomerCandidateRecord(**self._request("GET", f"/customers/{external_customer_id}"))

    def append_review(
        self, external_customer_id: str, payload: dict[str, Any], idempotency_key: str
    ) -> str:
        data = self._request(
            "POST",
            f"/customers/{external_customer_id}/reviews",
            json=payload,
            headers={**self.headers, "Idempotency-Key": idempotency_key},
        )
        return str(data["external_review_id"])

    def get_sync_status(self, external_review_id: str) -> str:
        return self.get_sync_details(external_review_id).status

    def get_sync_details(self, external_review_id: str) -> SyncStatusRecord:
        data = self._request("GET", f"/reviews/{external_review_id}")
        status = str(data["status"])
        return SyncStatusRecord(
            status=status,
            file_status=str(data.get("file_status") or status),
            memory_status=str(data.get("memory_status") or "disabled"),
            withdrawal_status=str(
                data.get("withdrawal_status")
                or ("withdrawn" if status == "withdrawn" else "not_requested")
            ),
        )

    def withdraw_review(self, external_review_id: str) -> None:
        self._request("DELETE", f"/reviews/{external_review_id}")


def connector_configured(settings: Settings, account: UserAccount) -> bool:
    if account.id == LEGACY_ADMIN_ID and account.hermes_connector_key == "default":
        return bool(
            settings.integration_enabled
            and settings.hermes_base_url
            and settings.hermes_crm_service_token
        )
    return bool(
        settings.integration_enabled
        and account.hermes_connector_key
        and account.hermes_connector_key in settings.hermes_account_connectors
    )


def get_connector(settings: Settings, db: Session, account_id: str) -> HermesConnector:
    if not settings.integration_enabled:
        raise IntegrationUnavailable("Hermes 集成功能未启用")
    account = db.get(UserAccount, account_id)
    if not account or not account.hermes_connector_key:
        raise IntegrationUnavailable("当前账号尚未绑定独立 Hermes 连接")
    if account.id == LEGACY_ADMIN_ID and account.hermes_connector_key == "default":
        return HermesConnector(settings.hermes_base_url, settings.hermes_crm_service_token)
    connector = settings.hermes_account_connectors.get(account.hermes_connector_key)
    if not connector:
        raise IntegrationUnavailable("当前账号绑定的 Hermes 连接尚未在服务器配置")
    return HermesConnector(connector["base_url"], connector["service_token"])
