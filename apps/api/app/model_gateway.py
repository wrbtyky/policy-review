from __future__ import annotations

import json
import logging
from typing import Any

import httpx
from pydantic import ValidationError

from .config import Settings
from .schemas import AIAnswer

logger = logging.getLogger(__name__)


class ModelGatewayError(RuntimeError):
    pass


class HermesModelGateway:
    """OpenAI-compatible adapter to the model route already managed by Hermes."""

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        if not settings.hermes_model_gateway_url or not settings.hermes_service_token:
            raise ModelGatewayError("Hermes 模型网关尚未配置")
        self.settings = settings
        self.transport = transport

    def generate_analysis(self, structured_data: dict[str, Any]) -> AIAnswer:
        schema = AIAnswer.model_json_schema()
        payload = {
            # Hermes Agent advertises itself through this cosmetic API model id.
            # The actual provider/model remains locked in Hermes' server-side config.
            "model": "hermes-agent",
            "reasoning_effort": self.settings.openai_reasoning_effort,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是保险保单检视助手。只依据给定的去标识化结构化数据输出中文 JSON。"
                        "不得补造保额、日期、客户身份或保险责任；不得推荐具体产品；资料不足必须说明待确认。"
                        "每项 claims 必须填写可核对的 field_refs，"
                        "只有输入中存在页码时才填写 page_refs。"
                        "输出将由保险顾问编辑和确认，未经确认不得进入正式报告。\n"
                        "不要调用工具，不要输出 Markdown、解释、标题或代码围栏。"
                        "必须只返回一个 JSON 对象，且严格使用下面的英文键名与结构：\n"
                        '{"summary":"中文综合摘要","claims":['
                        '{"title":"结论标题","content":"结论内容",'
                        '"severity":"info|attention|important",'
                        '"field_refs":["summary.policy_count"],'
                        '"page_refs":[1],"uncertainty":null}],'
                        '"disclaimer":"风险与人工复核声明"}\n'
                        "claims 必须有 1 至 8 项；severity 只能取三个英文值之一。"
                        "每项至少提供一个 field_refs 或 page_refs。"
                        "field_refs 只能以 summary、familyMatrix、deterministicInsights、"
                        "allocationEvidence、annualPremiums 或 policies 开头。"
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        structured_data, ensure_ascii=False, separators=(",", ":")
                    ),
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "policy_review_analysis", "strict": True, "schema": schema},
            },
        }
        try:
            with httpx.Client(
                timeout=self.settings.hermes_model_timeout_seconds,
                transport=self.transport,
            ) as client:
                response = client.post(
                    self.settings.hermes_model_gateway_url,
                    headers={
                        "Authorization": f"Bearer {self.settings.hermes_service_token}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                response.raise_for_status()
                raw = response.json()
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            raise ModelGatewayError("Hermes 模型网关暂时不可用") from exc
        content = self._content(raw)
        try:
            content = self._normalize_answer(self._decode_content(content))
            answer = AIAnswer.model_validate(content)
            allowed_pages = {
                int(page)
                for policy in structured_data.get("policies", [])
                for page in policy.get("sourcePages", [])
            }
            allowed_roots = {
                "summary",
                "familyMatrix",
                "deterministicInsights",
                "allocationEvidence",
                "annualPremiums",
                "policies",
            }
            for claim in answer.claims:
                if any(page not in allowed_pages for page in claim.page_refs):
                    raise ModelGatewayError("Hermes 返回了审核快照中不存在的 PDF 页码")
                if any(self._field_root(ref) not in allowed_roots for ref in claim.field_refs):
                    raise ModelGatewayError("Hermes 返回了不受支持的字段引用")
            return answer
        except (json.JSONDecodeError, ValidationError, TypeError) as exc:
            logger.warning("Hermes response structure validation failed: %s", self._reason(exc))
            raise ModelGatewayError("Hermes 返回内容未通过报告结构校验") from exc

    @classmethod
    def _decode_content(cls, content: Any) -> Any:
        if not isinstance(content, str):
            return content
        cleaned = content.strip()
        if cleaned.startswith("```"):
            first_newline = cleaned.find("\n")
            if first_newline >= 0:
                cleaned = cleaned[first_newline + 1 :]
            if cleaned.rstrip().endswith("```"):
                cleaned = cleaned.rstrip()[:-3].rstrip()
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            return json.loads(cls._first_json_object(cleaned))

    @staticmethod
    def _first_json_object(text: str) -> str:
        start = text.find("{")
        if start < 0:
            raise json.JSONDecodeError("missing JSON object", text, 0)
        depth = 0
        in_string = False
        escaped = False
        for index in range(start, len(text)):
            char = text[index]
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return text[start : index + 1]
        raise json.JSONDecodeError("unterminated JSON object", text, start)

    @classmethod
    def _normalize_answer(cls, content: Any) -> Any:
        if not isinstance(content, dict):
            return content
        for wrapper in ("analysis", "result", "data"):
            nested = content.get(wrapper)
            if "summary" not in content and isinstance(nested, dict):
                content = nested
                break
        normalized = dict(content)
        claims = normalized.get("claims")
        if isinstance(claims, list):
            normalized["claims"] = [cls._normalize_claim(item) for item in claims]
        if not normalized.get("disclaimer"):
            normalized["disclaimer"] = "本解读仅基于已上传资料，须由保险顾问结合合同人工复核。"
        return normalized

    @staticmethod
    def _normalize_claim(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        claim = dict(item)
        aliases = {
            "fieldRefs": "field_refs",
            "pageRefs": "page_refs",
            "evidence": "field_refs",
            "risk_level": "severity",
            "riskLevel": "severity",
        }
        for source, target in aliases.items():
            if target not in claim and source in claim:
                claim[target] = claim[source]
        severity = str(claim.get("severity", "info")).strip().lower()
        severity_map = {
            "提示": "info",
            "低": "info",
            "low": "info",
            "关注": "attention",
            "注意": "attention",
            "中": "attention",
            "medium": "attention",
            "warning": "attention",
            "重要": "important",
            "高": "important",
            "high": "important",
            "critical": "important",
        }
        claim["severity"] = severity_map.get(severity, severity)
        for key in ("field_refs", "page_refs"):
            if isinstance(claim.get(key), (str, int)):
                claim[key] = [claim[key]]
        if isinstance(claim.get("page_refs"), list):
            claim["page_refs"] = [
                int(page)
                for page in claim["page_refs"]
                if isinstance(page, int) or str(page).strip().isdigit()
            ]
        return claim

    @staticmethod
    def _field_root(reference: str) -> str:
        return reference.split(".", 1)[0].split("[", 1)[0]

    @staticmethod
    def _reason(exc: Exception) -> str:
        if isinstance(exc, ValidationError):
            return "; ".join(
                f"{'.'.join(str(part) for part in item['loc'])}:{item['type']}"
                for item in exc.errors(include_input=False)[:5]
            )
        return type(exc).__name__

    @staticmethod
    def _content(raw: dict[str, Any]) -> Any:
        if raw.get("output_text") is not None:
            return raw["output_text"]
        choices = raw.get("choices") or []
        if choices and isinstance(choices[0], dict):
            return (choices[0].get("message") or {}).get("content")
        if raw.get("content") is not None:
            return raw["content"]
        if isinstance(raw.get("data"), dict) and raw["data"].get("content") is not None:
            return raw["data"]["content"]
        raise ModelGatewayError("Hermes 返回内容缺少模型输出")
