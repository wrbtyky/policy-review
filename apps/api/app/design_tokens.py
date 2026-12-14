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
        "ink": "#1F3553",
        "inkDeep": "#15253C",
        "inkSoft": "#344B6B",
        "brass": "#B08A3E",
        "brassSoft": "#F6EFE0",
        "paper": "#F6F4EF",
        "card": "#FFFFFF",
        "subtle": "#F1EFEA",
        "border": "#E3E6EA",
        "muted": "#667085",
        "text": "#1D2939",
        "semantic": {
            "confirmed": "#177245",
            "confirmedBg": "#ECF7F1",
            "pending": "#B54708",
            "pendingBg": "#FFF6ED",
            "attention": "#B42318",
            "attentionBg": "#FEF3F2",
            "unseen": "#667085",
            "unseenBg": "#F4F5F7",
        },
        "categories": {
            "critical": "#8B1E3F",
            "medical": "#1D6398",
            "life": "#1F3553",
            "accident": "#B55309",
            "wealth": "#8A661A",
            "nursing": "#5E3E99",
            "other": "#525C6C",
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
