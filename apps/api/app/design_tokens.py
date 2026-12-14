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
        "ink": "#0F1F38",
        "inkDeep": "#091426",
        "inkSoft": "#344865",
        "brass": "#9A7438",
        "brassSoft": "#FAF6EE",
        "paper": "#F7F5F0",
        "card": "#FFFFFF",
        "subtle": "#F2EFE9",
        "border": "#E6E2DA",
        "muted": "#667085",
        "text": "#182230",
        "semantic": {
            "confirmed": "#146C43",
            "confirmedBg": "#ECF7F1",
            "pending": "#A15C07",
            "pendingBg": "#FEF6E7",
            "attention": "#A61B29",
            "attentionBg": "#FDF2F2",
            "unseen": "#98A2B3",
            "unseenBg": "#F5F6F8",
        },
        "categories": {
            "critical": "#86203B",
            "medical": "#1A5D8F",
            "life": "#0F1F38",
            "accident": "#A64B08",
            "wealth": "#845E1C",
            "nursing": "#583A8C",
            "other": "#4F5A69",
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
