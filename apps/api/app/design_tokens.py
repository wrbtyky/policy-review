"""Shared design tokens loaded from design/tokens.json for unified web and report branding."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_DEFAULT_TOKENS: dict[str, Any] = {
    "brand": {
        "name": "衡见",
        "fullName": "衡见 · 独立保单检视",
        "tagline": "让复杂保单回到清晰事实",
        "reportTitle": "保障全景检视报告",
    },
    "colors": {
        "ink": "#1D1D1F",
        "inkDeep": "#000000",
        "inkSoft": "#424245",
        "brass": "#0071E3",
        "brassSoft": "#EBF4FF",
        "paper": "#F5F5F7",
        "card": "#FFFFFF",
        "subtle": "#E8E8ED",
        "border": "#D2D2D7",
        "muted": "#515154",
        "text": "#1D1D1F",
        "semantic": {
            "confirmed": "#1D8A4E",
            "confirmedBg": "#EAF8EF",
            "pending": "#B85C00",
            "pendingBg": "#FFF4E5",
            "attention": "#D70015",
            "attentionBg": "#FFECEC",
            "unseen": "#6E6E73",
            "unseenBg": "#F0F0F5",
        },
        "categories": {
            "critical": "#C91F37",
            "medical": "#0066CC",
            "life": "#1D1D1F",
            "accident": "#B85000",
            "wealth": "#1E7A4C",
            "nursing": "#6E3EC9",
            "other": "#515154",
        },
    },
}


@lru_cache(maxsize=1)
def load_design_tokens() -> dict[str, Any]:
    candidates = [
        Path(__file__).resolve().parents[3] / "design" / "tokens.json",
        Path("/app/design/tokens.json"),
    ]
    for path in candidates:
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                break
    return _DEFAULT_TOKENS


TOKENS = load_design_tokens()
BRAND_NAME: str = TOKENS["brand"]["name"]
BRAND_FULL_NAME: str = TOKENS["brand"]["fullName"]
REPORT_TITLE: str = TOKENS["brand"]["reportTitle"]
COLORS: dict[str, Any] = TOKENS["colors"]
SEMANTIC_COLORS: dict[str, str] = COLORS["semantic"]
CATEGORY_COLORS: dict[str, str] = COLORS["categories"]
