from app.integrations import (
    CustomerCandidateRecord,
    CustomerQuery,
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
