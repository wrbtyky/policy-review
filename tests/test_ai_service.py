from app.ai_service import analysis_input
from app.models import Customer, Review


def test_analysis_input_excludes_customer_identity_and_policy_number() -> None:
    review = Review(
        customer=Customer(name="真实客户姓名"),
        status="confirmed",
        snapshot_id="snapshot-1",
        summary_json={"customer_name": "真实客户姓名", "policy_count": 1, "total_paid": 1000},
        policies_json=[
            {
                "policy_number": "SECRET-POLICY-NUMBER",
                "applicant": "真实客户姓名",
                "insured": "真实客户姓名",
                "product_name": "示例终身寿险",
                "category": "life",
                "source_pages": [8],
            }
        ],
        schedules_json=[],
        issues_json=[],
    )
    payload = analysis_input(review)
    serialized = str(payload)
    assert "真实客户姓名" not in serialized
    assert "SECRET-POLICY-NUMBER" not in serialized
    assert payload["policies"][0]["sourcePages"] == [8]
