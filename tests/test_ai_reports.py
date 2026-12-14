from datetime import UTC, datetime

from app.models import AIMessage, AISession, Customer, Review
from app.reports import render_encrypted_html, report_data


def test_only_approved_ai_analysis_enters_report_data(monkeypatch) -> None:
    monkeypatch.setenv("APP_RELEASED_AT", "2026-07-20T10:00:00Z")
    customer = Customer(name="演示客户")
    review = Review(
        customer=customer,
        status="confirmed",
        snapshot_id="snapshot-1",
        summary_json={"policy_count": 0},
        policies_json=[],
        schedules_json=[],
        issues_json=[],
        parser_version="test",
        created_at=datetime.now(UTC),
    )
    session = AISession(
        review=review,
        snapshot_id="snapshot-1",
        model="gpt-5.6-sol",
        reasoning_effort="medium",
        approved=False,
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    session.messages = [
        AIMessage(
            role="assistant",
            content_json={
                "summary": "这是待确认的 AI 草稿。",
                "claims": [
                    {
                        "title": "资料待核对",
                        "content": "结构化数据仍有待确认字段。",
                        "severity": "attention",
                        "field_refs": ["summary.policy_count"],
                        "page_refs": [],
                        "uncertainty": None,
                    }
                ],
                "disclaimer": "仅供人工复核。",
            },
            created_at=datetime.now(UTC),
        )
    ]
    review.ai_sessions = [session]
    initial_data = report_data(review)
    assert initial_data["aiAnalysis"] is None
    from app.release_meta import application_version

    assert initial_data["release"] == {
        "version": application_version(),
        "releasedAt": "2026-07-20T10:00:00Z",
        "deployedAt": None,
    }
    session.approved = True
    session.approved_by = "advisor"
    assert report_data(review)["aiAnalysis"]["draft"]["summary"] == "这是待确认的 AI 草稿。"
    html = render_encrypted_html(review, None, "sample-password").decode()
    assert "field_refs" not in html
    assert "page_refs" not in html
    assert "reasoning=" not in html
    assert "结构化快照" not in html
