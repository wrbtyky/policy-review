import json
from dataclasses import replace

import httpx
from app.config import get_settings
from app.model_gateway import HermesModelGateway


def test_hermes_gateway_uses_locked_model_and_validates_json_schema() -> None:
    answer = {
        "summary": "家庭保障结构已形成，但部分责任仍需核对。",
        "claims": [
            {
                "title": "医疗责任待核对",
                "content": "结构化汇总中的医疗责任为零，应对照合同确认。",
                "severity": "attention",
                "field_refs": ["summary.coverage.medical"],
                "page_refs": [],
                "uncertainty": "可能是汇总字段缺失。",
            }
        ],
        "disclaimer": "内容仅供人工复核参考。",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["model"] == "hermes-agent"
        assert payload["reasoning_effort"] == "medium"
        assert payload["response_format"]["type"] == "json_schema"
        assert "不要输出 Markdown" in payload["messages"][0]["content"]
        assert request.headers["authorization"] == "Bearer hermes-test-token"
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(answer, ensure_ascii=False)}}]},
        )

    settings = replace(
        get_settings(),
        hermes_model_gateway_url="http://hermes.internal/v1/chat/completions",
        hermes_service_token="hermes-test-token",
        openai_model="gpt-5.6-sol",
        openai_reasoning_effort="medium",
    )
    result = HermesModelGateway(settings, httpx.MockTransport(handler)).generate_analysis(
        {"summary": {"policy_count": 1}}
    )
    assert result.claims[0].field_refs == ["summary.coverage.medical"]


def test_hermes_gateway_normalizes_agent_markdown_and_common_aliases() -> None:
    content = """已按要求整理：
```json
{
  "summary": "家庭保障结构需要继续核对。",
  "claims": [{
    "title": "医疗责任待核对",
    "content": "当前结构化资料需要人工核对医疗责任。",
    "severity": "关注",
    "fieldRefs": "deterministicInsights.checklist",
    "pageRefs": "12",
    "uncertainty": null
  }]
}
```
"""

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    settings = replace(
        get_settings(),
        hermes_model_gateway_url="http://hermes.internal/v1/chat/completions",
        hermes_service_token="hermes-test-token",
    )
    result = HermesModelGateway(settings, httpx.MockTransport(handler)).generate_analysis(
        {"policies": [{"sourcePages": [12]}]}
    )
    assert result.claims[0].severity == "attention"
    assert result.claims[0].field_refs == ["deterministicInsights.checklist"]
    assert result.claims[0].page_refs == [12]
    assert "人工复核" in result.disclaimer
