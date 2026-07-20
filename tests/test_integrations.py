from dataclasses import replace

import pytest
from app.config import get_settings
from app.integrations import (
    CustomerCandidateRecord,
    CustomerQuery,
    HermesConnector,
    IntegrationUnavailable,
    rank_candidates,
)


def test_name_only_candidates_always_require_manual_selection() -> None:
    query = CustomerQuery(name="示例客户")
    candidates = [
        CustomerCandidateRecord("crm-1", "示例客户", phone_suffix="1234"),
        CustomerCandidateRecord("crm-2", "示 例 客 户", phone_suffix="5678"),
    ]
    matches = rank_candidates(query, candidates)
    assert len(matches) == 2
    assert all(item["evidence"]["rule"] == "name_only" for item in matches)
    assert not any(item["evidence"]["allow_auto_link"] for item in matches)


def test_strong_fields_rank_above_name_only() -> None:
    query = CustomerQuery(name="示例客户", phone_suffix="1234", birth_date="1990-01-02")
    candidates = [
        CustomerCandidateRecord("crm-name", "示例客户"),
        CustomerCandidateRecord("crm-birth", "示例客户", birth_date="1990-01-02"),
        CustomerCandidateRecord("crm-phone", "示例客户", phone_suffix="1234"),
    ]
    matches = rank_candidates(query, candidates)
    assert [item["candidate"].external_customer_id for item in matches] == [
        "crm-phone",
        "crm-birth",
        "crm-name",
    ]
    assert matches[0]["evidence"]["allow_auto_link"] is True


def test_connector_uses_private_candidate_body_and_reads_detailed_status(monkeypatch) -> None:
    calls = []

    class Response:
        content = b"{}"

        def __init__(self, data):
            self.data = data

        def raise_for_status(self):
            return None

        def json(self):
            return self.data

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if url.endswith("/customer-candidates"):
            return Response(
                {
                    "items": [
                        {
                            "external_customer_id": "cust_" + "a" * 24,
                            "display_name": "示例客户",
                            "phone_suffix": "1234",
                        }
                    ]
                }
            )
        return Response(
            {
                "status": "synced",
                "file_status": "synced",
                "memory_status": "needs_attention",
                "withdrawal_status": "not_requested",
            }
        )

    monkeypatch.setattr("app.integrations.httpx.request", fake_request)
    connector = HermesConnector.__new__(HermesConnector)
    connector.base_url = "http://bridge"
    connector.headers = {"Authorization": "Bearer token"}

    candidates = connector.search_candidates(CustomerQuery("示例客户", phone_suffix="1234"))
    assert candidates[0].display_name == "示例客户"
    assert calls[0][0] == "POST"
    assert calls[0][2]["json"] == {"name": "示例客户", "phone_suffix": "1234"}
    assert "params" not in calls[0][2]

    details = connector.get_sync_details("review_" + "b" * 32)
    assert details.status == "synced"  # legacy compatibility
    assert details.file_status == "synced"
    assert details.memory_status == "needs_attention"
    assert details.withdrawal_status == "not_requested"


def test_crm_connector_never_reuses_model_gateway_token() -> None:
    settings = replace(
        get_settings(),
        integration_enabled=True,
        hermes_base_url="http://bridge",
        hermes_crm_service_token=None,
        hermes_service_token="model-gateway-token-that-must-not-be-reused",
    )

    with pytest.raises(IntegrationUnavailable, match="独立 CRM 服务令牌"):
        HermesConnector(settings.hermes_base_url, settings.hermes_crm_service_token)
