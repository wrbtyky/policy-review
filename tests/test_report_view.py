from app.report_view import build_report_view, classify_policy


def test_policy_classification_uses_product_and_category() -> None:
    assert classify_policy({"product_name": "终身护理保险"}) == "nursing"
    assert classify_policy({"product_name": "智选逸生医疗保险"}) == "medical"
    assert classify_policy({"product_name": "重大疾病保险"}) == "critical"
    assert classify_policy({"product_name": "团体意外伤害保险"}) == "accident"
    assert classify_policy({"product_name": "教育年金保险"}) == "wealth"
    assert classify_policy({"product_name": "团体定期寿险"}) == "life"


def test_report_view_builds_member_matrix_categories_and_schedule() -> None:
    data = {
        "summary": {
            "coverage": {
                "death_accident": "200,000.00",
                "disability_accident": "100,000.00",
                "medical": "100,000.00",
                "waiver": "是",
            }
        },
        "policies": [
            {
                "policy_number": "A001**0001",
                "product_name": "测试医疗保险",
                "insured": "本人",
                "total_paid": 1000,
                "cash_value": 0,
            },
            {
                "policy_number": "A001**0002",
                "product_name": "测试重大疾病保险",
                "insured": "子女-*甲",
                "total_paid": 2000,
                "cash_value": 500,
            },
        ],
        "schedules": [
            {
                "month": "2026年8月",
                "amount": 3000,
                "policy_numbers": ["A001**0001", "A001**0001", "A001**0002"],
            }
        ],
    }

    view = build_report_view(data)

    assert [item["label"] for item in view["categories"]] == ["重疾险", "医疗险"]
    assert [member["name"] for member in view["members"]] == ["本人", "子女-*甲"]
    assert view["members"][0]["categories"]["medical"] == 1
    assert view["members"][1]["categories"]["critical"] == 1
    assert view["coverageRows"] == [
        {"key": "death_accident", "label": "意外身故责任", "value": "200,000.00"},
        {
            "key": "disability_accident",
            "label": "意外伤残责任",
            "value": "100,000.00",
        },
        {"key": "medical", "label": "医疗责任", "value": "100,000.00"},
        {"key": "waiver", "label": "保费豁免", "value": "是"},
    ]
    assert view["scheduleRows"][0]["policyCount"] == 2
    assert view["insights"]["version"] == "deterministic-v2"
    assert len(view["educationCards"]) == 6
    assert len(view["allocationCards"]) == 6
    assert view["allocationCards"][0]["account"] == "家庭责任账户"
    assert len(view["rateContext"]["accounts"]) == 4
    assert "不构成" in view["rateContext"]["disclaimer"]
    assert len(view["insights"]["checklist"]) == 10
    assert any(item["label"] == "意外身故责任" for item in view["coverageRows"])
    assert any(item["label"] == "意外伤残责任" for item in view["coverageRows"])
    assert view["members"][0]["coverage"]["medical"]["status"] == "confirmed"
