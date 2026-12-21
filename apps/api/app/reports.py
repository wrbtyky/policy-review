from __future__ import annotations

import base64
import io
import json
import os
from html import escape
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from pypdf.constants import UserAccessPermissions
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont
from reportlab.platypus import (
    Image as ReportLabImage,
)
from reportlab.platypus import (
    KeepTogether,
    LongTable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from .ai_service import approved_analysis
from .design_tokens import BRAND_FULL_NAME, COLORS, REPORT_TITLE, SEMANTIC_COLORS
from .models import AgentProfile, Review
from .release_meta import release_metadata
from .report_view import build_report_view

DISCLAIMER = (
    "本报告依据上传资料整理，不代表任何保险公司官方意见；关键信息请以保险合同及保险公司核定为准。"
)
PRIMARY_INK = colors.HexColor(COLORS["ink"])
ACCENT_BRASS = colors.HexColor(COLORS["brass"])
GREEN = PRIMARY_INK
GOLD = ACCENT_BRASS
PAPER = colors.HexColor(COLORS["paper"])
INK = colors.HexColor(COLORS["ink"])
MUTED = colors.HexColor(COLORS["muted"])


def _font_candidates() -> list[Path]:
    configured = os.getenv("APP_CJK_FONT")
    return [
        Path(configured) if configured else Path("__missing__"),
        Path(r"C:\Windows\Fonts\msyh.ttc"),
        Path(r"C:\Windows\Fonts\simhei.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/System/Library/Fonts/STHeiti Medium.ttc"),
        Path("/System/Library/Fonts/STHeiti Light.ttc"),
        Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
    ]


def _font_path() -> Path:
    path = next((candidate for candidate in _font_candidates() if candidate.exists()), None)
    if not path:
        raise RuntimeError("缺少中文字体，请设置 APP_CJK_FONT")
    return path


def _register_pdf_font() -> str:
    name = "PolicyReviewCJK"
    if name not in pdfmetrics.getRegisteredFontNames():
        for candidate in _font_candidates():
            if not candidate.exists():
                continue
            try:
                pdfmetrics.registerFont(TTFont(name, str(candidate), subfontIndex=0))
                break
            except TTFError:
                continue
        else:
            raise RuntimeError("缺少 ReportLab 兼容的中文 TrueType 字体")
    return name


def _money(value: Any) -> str:
    if value is None or value == "":
        return "待核实"
    return f"¥{float(value):,.2f}"


def _count(value: Any) -> str:
    return "待核实" if value is None else str(value)


def _provenance(data: dict[str, Any]) -> str:
    return f"报告编号：{data['snapshotId'] or '草稿'}"


def _priority_label(item: dict[str, Any]) -> str:
    return str(
        item.get("priorityLabel")
        or {"P0": "先核对", "P1": "再确认", "P2": "后续留意"}.get(
            str(item.get("priority") or ""), "再确认"
        )
    )


def _ai_severity_label(value: Any) -> str:
    return {
        "info": "提示",
        "attention": "需关注",
        "important": "重要",
    }.get(str(value or "").lower(), "提示")


def _qr_bytes(data_url: str | None) -> bytes | None:
    prefixes = ("data:image/png;base64,", "data:image/jpeg;base64,")
    if not data_url or not data_url.startswith(prefixes):
        return None
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        if len(raw) > 1_500_000:
            return None
        with Image.open(io.BytesIO(raw)) as source:
            source.verify()
        return raw
    except (ValueError, OSError):
        return None


def report_data(review: Review, profile: AgentProfile | None = None) -> dict[str, Any]:
    data = {
        "title": REPORT_TITLE,
        "customerName": review.customer.name,
        "status": review.status,
        "snapshotId": review.snapshot_id,
        "parserVersion": review.parser_version,
        "createdAt": review.created_at.isoformat(),
        "summary": review.summary_json,
        "policies": review.policies_json,
        "schedules": review.schedules_json,
        "issues": review.issues_json,
        "agent": {
            "displayName": profile.display_name if profile else "专属保险顾问",
            "phone": profile.phone if profile else None,
            "wechat": profile.wechat if profile else None,
            "qrDataUrl": (
                profile.qr_data_url
                if profile and _qr_bytes(profile.qr_data_url) is not None
                else None
            ),
        },
        "disclaimer": DISCLAIMER,
        "aiAnalysis": approved_analysis(review),
        "release": release_metadata(),
    }
    data["view"] = build_report_view(data)
    return data


def render_pdf(review: Review, profile: AgentProfile | None, password: str | None = None) -> bytes:
    font = _register_pdf_font()
    data = report_data(review, profile)
    output = io.BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=17 * mm,
        bottomMargin=17 * mm,
        title=f"{data['customerName']} - {REPORT_TITLE}",
        author=data["agent"]["displayName"],
    )
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        "TitleCJK", parent=styles["Title"], fontName=font, fontSize=25, leading=33, textColor=GREEN
    )
    h2 = ParagraphStyle(
        "H2CJK", parent=styles["Heading2"], fontName=font, fontSize=15, leading=21, textColor=INK
    )
    body = ParagraphStyle(
        "BodyCJK", parent=styles["BodyText"], fontName=font, fontSize=8.8, leading=14, textColor=INK
    )
    tiny = ParagraphStyle("TinyCJK", parent=body, fontSize=7.3, leading=11, textColor=MUTED)
    inverse = ParagraphStyle(
        "InverseCJK", parent=body, fontSize=9, leading=14, textColor=colors.white
    )
    table_h2 = ParagraphStyle("TableH2CJK", parent=h2, alignment=1)
    table_body = ParagraphStyle("TableBodyCJK", parent=body, alignment=1)
    table_tiny = ParagraphStyle("TableTinyCJK", parent=tiny, alignment=1)
    table_inverse = ParagraphStyle("TableInverseCJK", parent=inverse, alignment=1)
    story: list[Any] = [
        Paragraph(BRAND_FULL_NAME, tiny),
        Spacer(1, 4 * mm),
        Paragraph(REPORT_TITLE, title),
        Paragraph(
            f"{data['customerName']} · {data['summary'].get('report_date') or '日期待确认'}", h2
        ),
        Spacer(1, 6 * mm),
    ]
    summary = data["summary"]
    metrics = [
        ("本次列示保单", _count(summary.get("policy_count")) + " 张"),
        ("累计已交", _money(summary.get("total_paid"))),
        ("现金价值", _money(summary.get("cash_value"))),
        ("账户价值", _money(summary.get("account_value"))),
        ("未来一年待交", _money(summary.get("next_year_premium"))),
    ]
    metric_cells = [
        [Paragraph(label, table_tiny), Paragraph(value, table_h2)] for label, value in metrics
    ]
    metric_table = Table([metric_cells], colWidths=[34.4 * mm] * 5)
    metric_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), PAPER),
                ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D9DDD5")),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D9DDD5")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
            ]
        )
    )
    story.extend([metric_table, Spacer(1, 6 * mm)])

    role_rows = [
        ["仅作为投保人", _count(summary.get("applicant_only"))],
        ["仅作为被保险人", _count(summary.get("insured_only"))],
        ["投保人和被保险人", _count(summary.get("applicant_and_insured"))],
        ["账户价值", _money(summary.get("account_value"))],
    ]
    role_table = Table(
        [[Paragraph("客户角色与保单价值", table_inverse), ""]]
        + [[Paragraph(a, table_body), Paragraph(b, table_body)] for a, b in role_rows],
        colWidths=[105 * mm, 67 * mm],
    )
    role_table.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (-1, 0)),
                ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                ("BACKGROUND", (0, 1), (-1, -1), colors.white),
                ("GRID", (0, 1), (-1, -1), 0.35, colors.HexColor("#D9DDD5")),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.extend([role_table, Spacer(1, 6 * mm)])

    view = data["view"]
    advisory = view.get("advisoryDiagnosis") or {}
    four_pillars = advisory.get("fourPillars") or []
    gap_findings = advisory.get("gapFindings") or []
    if four_pillars:
        story.append(Paragraph("一页看懂 · 四大保障全景", h2))
        pillar_rows = []
        for row_start in range(0, len(four_pillars), 2):
            row_cells = []
            for pillar in four_pillars[row_start : row_start + 2]:
                status_hex = {
                    "urgent": "#B42318",
                    "attention": "#B54708",
                    "good": "#027A48",
                }.get(pillar.get("status", "good"), "#1E3A5F")
                p_title = escape(str(pillar.get("title") or ""))
                p_label = escape(str(pillar.get("statusLabel") or ""))
                p_value = escape(str(pillar.get("value") or "待核实"))
                p_summary = escape(str(pillar.get("summary") or ""))
                cell_html = (
                    f"<b>{p_title}</b>  <font color='{status_hex}'>[{p_label}]</font><br/>"
                    f"<font size='13' color='#1E3A5F'><b>{p_value}</b></font><br/>"
                    f"<font size='8.5' color='#475467'>{p_summary}</font>"
                )
                row_cells.append(Paragraph(cell_html, body))
            while len(row_cells) < 2:
                row_cells.append(Paragraph("", body))
            pillar_rows.append(row_cells)
        pillar_table = Table(pillar_rows, colWidths=[86 * mm, 86 * mm])
        pillar_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                    ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#CBD5E1")),
                    ("INNERGRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#E2E8F0")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.extend([pillar_table, Spacer(1, 5 * mm)])

    if gap_findings:
        story.append(Paragraph("本次检视重点发现与优化方向", h2))
        gap_rows = [
            [
                Paragraph("优先级", table_inverse),
                Paragraph("重点发现与优化建议", table_inverse),
            ]
        ]
        for finding in gap_findings:
            tag = f"<b>{escape(str(finding.get('priorityLabel') or '重点核对'))}</b>"
            f_title = escape(str(finding.get("title") or ""))
            f_summary = escape(str(finding.get("clientSummary") or ""))
            f_action = escape(str(finding.get("clientAction") or ""))
            detail_html = (
                f"<b>{f_title}</b><br/>"
                f"{f_summary}<br/>"
                f"<font color='#1D4ED8'>建议动作：{f_action}</font>"
            )
            gap_rows.append([Paragraph(tag, table_body), Paragraph(detail_html, body)])
        gap_table = Table(gap_rows, colWidths=[28 * mm, 144 * mm], repeatRows=1)
        gap_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A5F")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER]),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("ALIGN", (0, 0), (0, -1), "CENTER"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.extend(
            [
                gap_table,
                Spacer(1, 3 * mm),
                Paragraph(escape(str(advisory.get("boundaryNote") or "")), tiny),
                Spacer(1, 6 * mm),
            ]
        )

    story.extend([Paragraph("一、家庭与险种结构", h2), Paragraph(view["classificationNote"], tiny)])
    category_rows = [
        [
            Paragraph("险种分类", table_inverse),
            Paragraph("保单数", table_inverse),
            Paragraph("涉及成员", table_inverse),
            Paragraph("主险累计已交", table_inverse),
            Paragraph("主险现金价值", table_inverse),
        ]
    ]
    category_rows.extend(
        [
            Paragraph(item["label"], table_body),
            Paragraph(f"{item['count']} 张", table_body),
            Paragraph(f"{item['memberCount']} 人", table_body),
            Paragraph(_money(item["totalPaid"]), table_body),
            Paragraph(_money(item["cashValue"]), table_body),
        ]
        for item in view["categories"]
    )
    category_table = Table(
        category_rows, colWidths=[39 * mm, 24 * mm, 25 * mm, 42 * mm, 42 * mm], repeatRows=1
    )
    category_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D9DDD5")),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend([category_table, Spacer(1, 5 * mm), Paragraph(view["valueNote"], tiny)])

    matrix_keys = view["matrixCategoryKeys"]
    matrix_rows = [
        [Paragraph("家庭成员", table_inverse)]
        + [Paragraph(view["matrixCategoryLabels"][key], table_inverse) for key in matrix_keys]
    ]
    for member in view["members"]:
        matrix_rows.append(
            [Paragraph(f"{member['name']}<br/>{member['policyCount']} 张", table_tiny)]
            + [
                Paragraph(
                    member["coverage"][key]["label"],
                    table_tiny,
                )
                for key in matrix_keys
            ]
        )
    matrix_table = Table(
        matrix_rows, colWidths=[34 * mm] + [23 * mm] * len(matrix_keys), repeatRows=1
    )
    matrix_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#244B70")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.HexColor("#F3F7FB"), colors.white]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend(
        [Spacer(1, 5 * mm), Paragraph("家庭成员 × 险种矩阵", h2), matrix_table, Spacer(1, 7 * mm)]
    )

    if data["issues"]:
        issue_flow = [Paragraph("发布前核对事项", h2)]
        for issue in data["issues"]:
            issue_flow.append(Paragraph(f"• {issue.get('message', '待核对')}", body))
        issue_box = Table([[issue_flow]], colWidths=[172 * mm])
        issue_box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFF4DB")),
                    ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#E2BE77")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ]
            )
        )
        story.extend([issue_box, Spacer(1, 7 * mm)])

    if view["coverageRows"]:
        rows = [[Paragraph("保障责任", table_inverse), Paragraph("报告金额/状态", table_inverse)]]
        rows.extend(
            [Paragraph(item["label"], table_body), Paragraph(str(item["value"]), table_body)]
            for item in view["coverageRows"]
        )
        table = Table(rows, colWidths=[86 * mm, 86 * mm], repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                    ("GRID", (0, 1), (-1, -1), 0.35, colors.HexColor("#D9DDD5")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER]),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ]
            )
        )
        story.extend([Paragraph("保障结构", h2), table, Spacer(1, 8 * mm)])

    insights = view["insights"]
    story.extend(
        [
            PageBreak(),
            Paragraph("二、家庭保障自动解读", title),
            Paragraph(f"{insights['method']}。{insights['disclaimer']}", tiny),
            Spacer(1, 5 * mm),
        ]
    )
    primary = insights.get("primaryConcern")
    if primary:
        primary_box = Table(
            [
                [
                    Paragraph(f"{_priority_label(primary)} · 优先关注", table_inverse),
                    Paragraph(primary["member"], table_body),
                    Paragraph(primary["text"], table_body),
                ]
            ],
            colWidths=[32 * mm, 30 * mm, 110 * mm],
        )
        primary_box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#8B1E3F")),
                    ("BACKGROUND", (1, 0), (-1, -1), colors.HexColor("#FFF4F4")),
                    ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D8AAB3")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.extend([primary_box, Spacer(1, 5 * mm)])

    education_rows = [
        [
            Paragraph("险种", table_inverse),
            Paragraph("主要作用", table_inverse),
            Paragraph("核对重点", table_inverse),
        ]
    ]
    education_rows.extend(
        [
            Paragraph(item["label"], table_body),
            Paragraph(f"{item['slogan']}<br/>{'；'.join(item['functions'])}", table_tiny),
            Paragraph(item["verify"], table_tiny),
        ]
        for item in view["educationCards"]
    )
    education_table = Table(education_rows, colWidths=[25 * mm, 79 * mm, 68 * mm], repeatRows=1)
    education_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#244B70")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F5F8FB")]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend([Paragraph("六类保障功能与核对重点", h2), education_table, Spacer(1, 7 * mm)])

    allocation_rows = [
        [
            Paragraph("配置功能", table_inverse),
            Paragraph("本次资料证据", table_inverse),
            Paragraph("下一步核对", table_inverse),
        ]
    ]
    allocation_rows.extend(
        [
            Paragraph(f"{item['account']}<br/>{item['label']}", table_body),
            Paragraph(item["evidence"], table_body),
            Paragraph(item["reviewFocus"], table_tiny),
        ]
        for item in view["allocationCards"]
    )
    allocation_table = Table(allocation_rows, colWidths=[47 * mm, 48 * mm, 77 * mm], repeatRows=1)
    allocation_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#8B1E3F")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FFF8F4")]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E3D5D8")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend(
        [
            Paragraph("按保障功能看现有保单", h2),
            Paragraph("按功能分层的检视框架，不推荐具体产品或个性化保额。", tiny),
            allocation_table,
            Spacer(1, 7 * mm),
        ]
    )

    status_text = {"good": "已确认", "attention": "需关注", "pending": "待评估", "info": "已识别"}
    checklist_rows = [
        [
            Paragraph("保障维度", table_inverse),
            Paragraph("当前识别", table_inverse),
            Paragraph("判断依据", table_inverse),
        ]
    ]
    checklist_rows.extend(
        [
            Paragraph(f"{status_text[item['status']]} · {item['title']}", table_body),
            Paragraph(item["finding"], table_body),
            Paragraph(item["basis"], table_tiny),
        ]
        for item in insights["checklist"]
    )
    checklist_table = LongTable(checklist_rows, colWidths=[48 * mm, 52 * mm, 72 * mm], repeatRows=1)
    checklist_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), GREEN),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D9DDD5")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend([Paragraph("家庭保障状况梳理", h2), checklist_table, Spacer(1, 7 * mm)])

    highlight_flow = [Paragraph("已确认的情况", h2)] + [
        Paragraph(f"• {item}", body) for item in insights["highlights"]
    ]
    highlight_box = Table([[highlight_flow]], colWidths=[172 * mm])
    highlight_box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EFF9F2")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#B9DCC6")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.extend([highlight_box, Spacer(1, 7 * mm)])

    attention_rows = [
        [
            Paragraph("家庭成员", table_inverse),
            Paragraph("级别", table_inverse),
            Paragraph("待核对与关注事项", table_inverse),
        ]
    ]
    for member in insights["memberAttention"]:
        for item in member["items"]:
            attention_rows.append(
                [
                    Paragraph(member["name"], table_body),
                    Paragraph(_priority_label(item), table_body),
                    Paragraph(item["text"], table_tiny),
                ]
            )
    attention_table = LongTable(
        attention_rows, colWidths=[36 * mm, 20 * mm, 116 * mm], repeatRows=1
    )
    attention_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#8B1E3F")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FFF8F4")]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E3D5D8")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    story.extend([Paragraph("建议先核对的事项", h2), attention_table, Spacer(1, 8 * mm)])

    rate = view["rateContext"]
    account_cells = []
    for item in rate["accounts"]:
        account_cells.append(
            Paragraph(
                f"<b>{item['label']}</b><br/>{item['purpose']}<br/><font size='7'>{item['boundary']}</font>",
                table_body,
            )
        )
    account_table = Table([account_cells[:2], account_cells[2:]], colWidths=[86 * mm, 86 * mm])
    account_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFFAF0")),
                ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#E5D9BF")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 9),
                ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    rate_notes = [Paragraph(f"• {item}", body) for item in rate["observations"]]
    story.extend(
        [
            Paragraph(rate["title"], h2),
            Paragraph(rate["subtitle"], tiny),
            account_table,
            Spacer(1, 3 * mm),
            *rate_notes,
            Paragraph(rate["disclaimer"], tiny),
            Spacer(1, 8 * mm),
        ]
    )

    ai_analysis = data.get("aiAnalysis")
    if ai_analysis:
        answer = ai_analysis["draft"]
        ai_rows = [
            [
                Paragraph("解读主题", table_inverse),
                Paragraph("已确认解读", table_inverse),
            ]
        ]
        for claim in answer["claims"]:
            ai_rows.append(
                [
                    Paragraph(
                        f"{_ai_severity_label(claim['severity'])} · {claim['title']}", table_body
                    ),
                    Paragraph(
                        claim["content"]
                        + (
                            f"<br/><font size='7'>不确定性：{claim['uncertainty']}</font>"
                            if claim.get("uncertainty")
                            else ""
                        ),
                        table_tiny,
                    ),
                ]
            )
        ai_table = LongTable(ai_rows, colWidths=[48 * mm, 124 * mm], repeatRows=1)
        ai_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#5B3F8C")),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#F7F3FC")],
                    ),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D9CCE8")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        story.extend(
            [
                PageBreak(),
                Paragraph("三、AI 深度解读（已人工确认）", title),
                Paragraph(answer["summary"], body),
                Spacer(1, 4 * mm),
                ai_table,
                Spacer(1, 3 * mm),
                Paragraph(
                    f"以上内容已由{ai_analysis.get('approved_by') or '保险顾问'}人工确认。",
                    tiny,
                ),
                Paragraph(answer["disclaimer"], tiny),
                Spacer(1, 8 * mm),
            ]
        )

    if view["scheduleRows"]:
        reconciliation = summary.get("premium_reconciliation") or {}
        reconciliation_rows = [
            [
                Paragraph("原报告概览", table_inverse),
                Paragraph("逐月明细合计", table_inverse),
                Paragraph("两者差额", table_inverse),
            ],
            [
                Paragraph(_money(reconciliation.get("reported_total")), table_body),
                Paragraph(_money(reconciliation.get("schedule_total")), table_body),
                Paragraph(_money(reconciliation.get("difference")), table_body),
            ],
        ]
        reconciliation_table = Table(reconciliation_rows, colWidths=[57.3 * mm] * 3)
        reconciliation_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#244B70")),
                    ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#F3F7FB")),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        selected_label = {
            "reported": "正式采用原报告概览",
            "schedule": "正式采用逐月明细合计",
            "no_upcoming": "已确认无未来一年待缴保费",
        }.get(reconciliation.get("selected_basis"), "缴费口径待人工确认")
        reconciliation_note = reconciliation.get("confirmation_note")
        reconciliation_text = selected_label
        if reconciliation_note:
            reconciliation_text += f"；核对说明：{reconciliation_note}"
        schedule_rows = [
            [
                Paragraph("月份", table_inverse),
                Paragraph("月度表金额", table_inverse),
                Paragraph("逐保单明细", table_inverse),
                Paragraph("来源", table_inverse),
                Paragraph("月内勾稽", table_inverse),
            ]
        ]
        schedule_rows.extend(
            [
                Paragraph(item["month"], table_body),
                Paragraph(_money(item["amount"]), table_body),
                Paragraph(
                    "<br/>".join(
                        f"{entry.get('policy_number') or '保单待确认'} {_money(entry.get('amount'))}"
                        for entry in item.get("lineItems") or []
                    )
                    or "、".join(item["policyNumbers"])
                    or "明细待补充",
                    table_tiny,
                ),
                Paragraph(
                    "、".join(f"P{page}" for page in item.get("sourcePages") or [])
                    or "人工补充",
                    table_tiny,
                ),
                Paragraph(
                    (
                        "一致"
                        if item.get("lineItemsComplete")
                        and item.get("difference") is not None
                        and abs(float(item["difference"])) < 0.01
                        else (
                            f"差 {_money(item.get('difference'))}"
                            if item.get("lineItemsComplete")
                            else "待补充"
                        )
                    ),
                    table_tiny,
                ),
            ]
            for item in view["scheduleRows"]
        )
        schedule_table = Table(
            schedule_rows,
            colWidths=[25 * mm, 30 * mm, 77 * mm, 20 * mm, 20 * mm],
            repeatRows=1,
        )
        schedule_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#8B1E3F")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER]),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#D9DDD5")),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.extend(
            [
                PageBreak(),
                Paragraph(f"{'四' if ai_analysis else '三'}、未来缴费与家庭现金流", h2),
                Paragraph(
                    "以下为原报告月度待交计划，便于安排现金流；实际扣费以保险公司通知为准。", tiny
                ),
                reconciliation_table,
                Spacer(1, 2 * mm),
                Paragraph(reconciliation_text, tiny),
                Spacer(1, 3 * mm),
                schedule_table,
                Spacer(1, 8 * mm),
            ]
        )
        if view["annualRows"]:
            annual_rows = [
                [Paragraph("年度", table_inverse), Paragraph("预计待交", table_inverse)]
            ] + [
                [Paragraph(item["year"], table_body), Paragraph(_money(item["amount"]), table_body)]
                for item in view["annualRows"]
            ]
            annual_table = Table(annual_rows, colWidths=[70 * mm, 102 * mm], repeatRows=1)
            annual_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#244B70")),
                        (
                            "ROWBACKGROUNDS",
                            (0, 1),
                            (-1, -1),
                            [colors.white, colors.HexColor("#F3F7FB")],
                        ),
                        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                        ("TOPPADDING", (0, 0), (-1, -1), 5),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ]
                )
            )
            story.extend(
                [
                    Paragraph(
                        f"未来十年待交 {_money(summary.get('future_ten_year_premium'))} · "
                        f"未来全部待交 {_money(summary.get('future_total_premium'))}",
                        body,
                    ),
                    Spacer(1, 3 * mm),
                    annual_table,
                    Spacer(1, 8 * mm),
                ]
            )

    story.extend(
        [
            PageBreak(),
            Paragraph(f"{'五' if ai_analysis else '四'}、保单明细表", title),
            Paragraph(
                "按险种分组列出被保险人、投保人、保单号、产品、日期、交费方式及价值字段。金额均来自原报告，空白字段显示为待确认。",
                body,
            ),
            Spacer(1, 5 * mm),
        ]
    )
    for category in view["categories"]:
        label = category["label"]
        category_color = colors.HexColor(category["color"])
        category_head = Table(
            [
                [
                    Paragraph(f"{label} · {category['count']} 张", table_inverse),
                    Paragraph(category["description"], table_inverse),
                ]
            ],
            colWidths=[55 * mm, 117 * mm],
        )
        category_head.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), category_color),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        rows = [
            [
                Paragraph("被保人 / 投保人", table_inverse),
                Paragraph("保单号", table_inverse),
                Paragraph("公司", table_inverse),
                Paragraph("产品名称 / 交费", table_inverse),
                Paragraph("生效 / 满期", table_inverse),
                Paragraph("已交 / 现金价值", table_inverse),
            ]
        ]
        for policy in category["policies"]:
            rows.append(
                [
                    Paragraph(
                        f"{policy.get('insured') or '待确认'}<br/><font color='#66766F'>投保：{policy.get('applicant') or '待确认'}</font>",
                        table_tiny,
                    ),
                    Paragraph(policy.get("policy_number") or "—", table_tiny),
                    Paragraph(policy.get("insurer") or "待确认", table_tiny),
                    Paragraph(
                        f"{policy.get('product_name') or '产品名称待确认'}<br/>"
                        f"<font color='#66766F'>{policy.get('payment_frequency') or '频率待确认'} · {policy.get('payment_period') or '期间待确认'}</font>",
                        table_tiny,
                    ),
                    Paragraph(
                        f"{policy.get('effective_date') or '待确认'}<br/>{policy.get('expiry_date') or '待确认'}",
                        table_tiny,
                    ),
                    Paragraph(
                        f"{_money(policy.get('total_paid'))}<br/>{_money(policy.get('cash_value'))}",
                        table_tiny,
                    ),
                ]
            )
        policy_table = LongTable(
            rows,
            colWidths=[29 * mm, 23 * mm, 22 * mm, 48 * mm, 25 * mm, 25 * mm],
            repeatRows=1,
        )
        policy_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                    ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#F8FAFC")],
                    ),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 4),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.extend([category_head, policy_table, Spacer(1, 5 * mm)])

    agent_parts = [data["agent"]["displayName"]]
    if data["agent"].get("phone"):
        agent_parts.append(f"电话 {data['agent']['phone']}")
    if data["agent"].get("wechat"):
        agent_parts.append(f"微信 {data['agent']['wechat']}")
    release = data["release"]
    release_line = f"系统版本 v{release['version']}"
    if release.get("releasedAt"):
        release_line += f" · 发布于 {str(release['releasedAt'])[:10]}"
    footer_text = [
        Paragraph(" · ".join(agent_parts), body),
        Paragraph(DISCLAIMER, tiny),
        Paragraph(release_line, tiny),
    ]
    qr = _qr_bytes(data["agent"].get("qrDataUrl"))
    if qr:
        footer = Table(
            [[footer_text, ReportLabImage(io.BytesIO(qr), width=24 * mm, height=24 * mm)]],
            colWidths=[142 * mm, 30 * mm],
        )
    else:
        footer = Table([[footer_text]], colWidths=[172 * mm])
    footer.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), PAPER),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#D9DDD5")),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(Paragraph(_provenance(data), tiny))
    story.append(KeepTogether(footer))

    def page(canvas, doc):
        canvas.saveState()
        canvas.setFont(font, 7)
        canvas.setFillColor(MUTED)
        canvas.drawString(
            16 * mm,
            9 * mm,
            f"v{data['release']['version']} · 快照 {data['snapshotId'] or '草稿'}",
        )
        canvas.drawRightString(A4[0] - 16 * mm, 9 * mm, f"第 {doc.page} 页")
        canvas.restoreState()

    document.build(story, onFirstPage=page, onLaterPages=page)
    raw_pdf = output.getvalue()
    if not password:
        return raw_pdf

    # ReportLab's StandardEncryption defaults to legacy RC4-40. Render first and
    # then apply modern PDF 2.0 AES-256 encryption with an independent random
    # owner password. Printing remains available, while modification and content
    # extraction are not granted to the user password.
    reader = PdfReader(io.BytesIO(raw_pdf))
    writer = PdfWriter()
    writer.clone_document_from_reader(reader)
    writer.encrypt(
        user_password=password,
        owner_password=os.urandom(32).hex(),
        permissions_flag=(
            UserAccessPermissions.PRINT | UserAccessPermissions.PRINT_TO_REPRESENTATION
        ),
        algorithm="AES-256",
    )
    encrypted = io.BytesIO()
    writer.write(encrypted)
    return encrypted.getvalue()


def _pil_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    bold_candidates = [Path(r"C:\Windows\Fonts\msyhbd.ttc"), _font_path()]
    selected = (
        next((path for path in bold_candidates if path.exists()), _font_path())
        if bold
        else _font_path()
    )
    return ImageFont.truetype(str(selected), size=size, index=0)


def _wrap_pixels(
    draw: ImageDraw.ImageDraw,
    value: Any,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int | None = None,
) -> list[str]:
    text = str(value or "")
    if not text:
        return [""]
    lines: list[str] = []
    truncated = False
    paragraphs = text.splitlines() or [text]
    for paragraph_index, paragraph in enumerate(paragraphs):
        current = ""
        for char in paragraph:
            candidate = current + char
            if current and draw.textlength(candidate, font=font) > max_width:
                lines.append(current)
                current = char
                if max_lines and len(lines) >= max_lines:
                    truncated = True
                    break
            else:
                current = candidate
        if truncated:
            break
        if current:
            lines.append(current)
        if max_lines and len(lines) >= max_lines and paragraph_index < len(paragraphs) - 1:
            truncated = True
            break
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        truncated = True
    if max_lines and lines and truncated:
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_width:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines or [""]


def render_long_png(review: Review, profile: AgentProfile | None) -> bytes:
    data = report_data(review, profile)
    policies = data["policies"]
    issues = data["issues"]
    view = data["view"]
    width = 1600
    estimated_height = (
        6600
        + len(policies) * 112
        + len(view["categories"]) * 210
        + len(view["members"]) * 84
        + len(view["scheduleRows"]) * 72
        + len(view["annualRows"]) * 70
        + len(view["insights"]["checklist"]) * 104
        + sum(len(member["items"]) for member in view["insights"]["memberAttention"]) * 86
        + (
            700
            + sum(
                180
                + len(claim.get("content", "")) // 70 * 24
                + len(claim.get("uncertainty") or "") // 70 * 22
                for claim in data["aiAnalysis"]["draft"]["claims"]
            )
            if data.get("aiAnalysis")
            else 0
        )
        + len(issues) * 76
    )
    image = Image.new("RGB", (width, estimated_height), "#F5F7FA")
    draw = ImageDraw.Draw(image)
    title_font, section_font = _pil_font(50, True), _pil_font(31, True)
    body_font, small_font, tiny_font = _pil_font(22), _pil_font(18), _pil_font(16)
    table_head_font = _pil_font(18, True)
    margin, content_width = 70, width - 140

    def section_title(y: int, number: str, title_text: str, subtitle: str) -> int:
        draw.rounded_rectangle(
            (margin, y, width - margin, y + 82), radius=16, fill="#FFFFFF", outline="#D7DEE8"
        )
        draw.rounded_rectangle((margin, y, margin + 72, y + 82), radius=16, fill="#8B1E3F")
        draw.text((margin + 25, y + 20), number, font=section_font, fill="#FFFFFF")
        draw.text((margin + 92, y + 13), title_text, font=section_font, fill="#1F3553")
        draw.text((margin + 94, y + 51), subtitle, font=tiny_font, fill="#667085")
        return y + 104

    def cell_text(
        box: tuple[int, int, int, int],
        text: Any,
        font: ImageFont.FreeTypeFont = small_font,
        color: str = "#344054",
        max_lines: int = 2,
        align: str = "left",
    ) -> None:
        x1, y1, x2, y2 = box
        lines = _wrap_pixels(draw, text, font, x2 - x1 - 22, max_lines)
        line_height = font.size + 6
        start_y = y1 + max(8, (y2 - y1 - line_height * len(lines)) // 2)
        for index, line in enumerate(lines):
            text_width = draw.textlength(line, font=font)
            x = x1 + 11
            if align == "center":
                x = x1 + (x2 - x1 - text_width) / 2
            elif align == "right":
                x = x2 - 11 - text_width
            draw.text((x, start_y + index * line_height), line, font=font, fill=color)

    draw.rectangle((0, 0, width, 365), fill=COLORS["ink"])
    draw.rectangle((0, 0, 18, 365), fill=COLORS["brass"])
    draw.text((margin, 48), BRAND_FULL_NAME, font=tiny_font, fill="#6EB4FF")
    draw.text((margin, 92), REPORT_TITLE, font=title_font, fill="#FFFFFF")
    draw.text(
        (margin, 170),
        f"{data['customerName']}  ·  数据日期 {data['summary'].get('report_date') or '待确认'}",
        font=section_font,
        fill="#E6EEF4",
    )
    draw.text((margin, 232), DISCLAIMER, font=tiny_font, fill="#C8D5DF")
    summary = data["summary"]
    metric_data = [
        ("本次列示保单", _count(summary.get("policy_count")) + " 张"),
        ("累计已交", _money(summary.get("total_paid"))),
        ("现金价值", _money(summary.get("cash_value"))),
        ("账户价值", _money(summary.get("account_value"))),
        ("未来一年待交", _money(summary.get("next_year_premium"))),
    ]
    card_gap = 18
    card_width = (content_width - card_gap * 4) // 5
    for index, (label, value) in enumerate(metric_data):
        x = margin + index * (card_width + card_gap)
        draw.rounded_rectangle(
            (x, 302, x + card_width, 458), radius=18, fill="#FFFFFF", outline="#D7DEE8"
        )
        draw.text((x + 22, 330), label, font=tiny_font, fill="#667085")
        draw.text((x + 22, 374), value, font=section_font, fill="#173A56")
    y = 505

    y = section_title(y, "1", "保单结构总览", "按主险名称和类别归类，展示保单分布与已识别价值字段")
    category_gap = 18
    category_width = (content_width - category_gap * 3) // 4
    for index, category in enumerate(view["categories"]):
        row, col = divmod(index, 4)
        x = margin + col * (category_width + category_gap)
        cy = y + row * 142
        draw.rounded_rectangle(
            (x, cy, x + category_width, cy + 122), radius=16, fill="#FFFFFF", outline="#D7DEE8"
        )
        draw.rectangle((x, cy, x + 10, cy + 122), fill=category["color"])
        draw.text((x + 28, cy + 18), category["label"], font=body_font, fill="#1F3553")
        draw.text(
            (x + 28, cy + 56),
            f"{category['count']} 张 · {category['memberCount']} 位成员",
            font=tiny_font,
            fill="#667085",
        )
        draw.text(
            (x + 28, cy + 86),
            f"主险已交 {_money(category['totalPaid'])}",
            font=tiny_font,
            fill="#8B1E3F",
        )
    y += ((len(view["categories"]) + 3) // 4) * 142 + 24
    draw.text((margin, y), view["valueNote"], font=tiny_font, fill="#667085")
    y += 55

    y = section_title(
        y, "2", "保障责任汇总", "金额来自原报告保障责任汇总页，区间值表示责任随条件变化"
    )
    coverage_rows = view["coverageRows"]
    coverage_width = (content_width - 18 * 3) // 4
    for index, item in enumerate(coverage_rows):
        row, col = divmod(index, 4)
        x = margin + col * (coverage_width + 18)
        cy = y + row * 108
        draw.rounded_rectangle(
            (x, cy, x + coverage_width, cy + 92), radius=14, fill="#EEF4F8", outline="#C9D8E4"
        )
        draw.text((x + 18, cy + 13), item["label"], font=tiny_font, fill="#52677A")
        cell_text(
            (x + 8, cy + 36, x + coverage_width - 8, cy + 88),
            item["value"],
            body_font,
            "#173A56",
            2,
        )
    y += ((len(coverage_rows) + 3) // 4) * 108 + 28

    y = section_title(
        y, "3", "六类保障功能与核对重点", "通用保险知识，用于帮助阅读保单，不构成个性化投保建议"
    )
    education_columns = [190, 450, content_width - 640]
    education_headers = ["险种", "主要作用", "核对重点"]
    x = margin
    for header, col_width in zip(education_headers, education_columns, strict=True):
        draw.rectangle((x, y, x + col_width, y + 64), fill="#244B70", outline="#FFFFFF")
        cell_text((x, y, x + col_width, y + 64), header, table_head_font, "#FFFFFF", 1, "center")
        x += col_width
    y += 64
    for row_index, item in enumerate(view["educationCards"]):
        row_fill = "#FFFFFF" if row_index % 2 == 0 else "#F3F7FB"
        values = [
            item["label"],
            f"{item['slogan']}\n{'；'.join(item['functions'])}",
            item["verify"],
        ]
        x = margin
        for value, col_width in zip(values, education_columns, strict=True):
            draw.rectangle((x, y, x + col_width, y + 100), fill=row_fill, outline="#D7DEE8")
            cell_text((x, y, x + col_width, y + 100), value, small_font, "#344054", 3, "center")
            x += col_width
        y += 100
    y += 30

    y = section_title(
        y,
        "4",
        "按保障功能看现有保单",
        "按功能分层展示本次资料证据和核对路径，不推荐具体产品或个性化保额",
    )
    allocation_columns = [310, 390, content_width - 700]
    headers = ["配置功能", "本次资料证据", "下一步核对"]
    x = margin
    for header, col_width in zip(headers, allocation_columns, strict=True):
        draw.rectangle((x, y, x + col_width, y + 64), fill="#8B1E3F", outline="#FFFFFF")
        cell_text((x, y, x + col_width, y + 64), header, table_head_font, "#FFFFFF", 1, "center")
        x += col_width
    y += 64
    for row_index, item in enumerate(view["allocationCards"]):
        row_fill = "#FFFFFF" if row_index % 2 == 0 else "#FFF8F4"
        values = [f"{item['account']}\n{item['label']}", item["evidence"], item["reviewFocus"]]
        x = margin
        for value, col_width in zip(values, allocation_columns, strict=True):
            draw.rectangle((x, y, x + col_width, y + 92), fill=row_fill, outline="#E3D5D8")
            cell_text((x, y, x + col_width, y + 92), value, tiny_font, "#344054", 3, "center")
            x += col_width
        y += 92
    y += 30

    y = section_title(
        y,
        "5",
        "家庭成员 × 险种矩阵",
        "明确金额、已有待确认、本次资料未见分开呈现；同时扫描主险与附加险",
    )
    matrix_keys = view["matrixCategoryKeys"]
    first_width = 260
    matrix_width = (content_width - first_width) // len(matrix_keys)
    matrix_columns = [first_width] + [matrix_width] * len(matrix_keys)
    matrix_columns[-1] += content_width - sum(matrix_columns)
    headers = ["家庭成员"] + [view["matrixCategoryLabels"][key] for key in matrix_keys]
    x = margin
    for header, col_width in zip(headers, matrix_columns, strict=True):
        draw.rectangle((x, y, x + col_width, y + 66), fill="#244B70", outline="#FFFFFF")
        cell_text((x, y, x + col_width, y + 66), header, table_head_font, "#FFFFFF", 1, "center")
        x += col_width
    y += 66
    for row_index, member in enumerate(view["members"]):
        row_fill = "#FFFFFF" if row_index % 2 == 0 else "#EDF3F8"
        values = [f"{member['name']}\n共 {member['policyCount']} 张"] + [
            member["coverage"][key]["label"] for key in matrix_keys
        ]
        x = margin
        for col_index, (value, col_width) in enumerate(zip(values, matrix_columns, strict=True)):
            draw.rectangle((x, y, x + col_width, y + 78), fill=row_fill, outline="#D7DEE8")
            cell_text(
                (x, y, x + col_width, y + 78),
                value,
                small_font,
                "#1F3553" if col_index == 0 else "#344054",
                2,
                "center",
            )
            x += col_width
        y += 78
    y += 30

    insights = view["insights"]
    y = section_title(
        y,
        "6",
        "家庭保障状况梳理",
        f"{insights['method']}；不使用总分",
    )
    boundary_lines = _wrap_pixels(draw, insights["disclaimer"], small_font, content_width - 40)
    boundary_height = len(boundary_lines) * 30 + 24
    draw.rectangle((margin, y, width - margin, y + boundary_height), fill="#EDF4F7")
    for line_index, line in enumerate(boundary_lines):
        draw.text((margin + 20, y + 12 + line_index * 30), line, font=small_font, fill="#334D60")
    y += boundary_height + 20
    primary = insights.get("primaryConcern")
    if primary:
        draw.rounded_rectangle(
            (margin, y, width - margin, y + 118), radius=16, fill="#FFF4F4", outline="#D8AAB3"
        )
        draw.rectangle((margin, y, margin + 14, y + 118), fill="#8B1E3F")
        draw.text(
            (margin + 34, y + 17),
            f"{_priority_label(primary)} · {primary['member']}",
            font=body_font,
            fill="#8B1E3F",
        )
        cell_text(
            (margin + 24, y + 50, width - margin - 24, y + 108),
            primary["text"],
            small_font,
            "#5F3036",
            2,
        )
        y += 140

    checklist_columns = [360, 410, content_width - 770]
    headers = ["保障维度", "当前识别", "判断依据"]
    x = margin
    for header, col_width in zip(headers, checklist_columns, strict=True):
        draw.rectangle((x, y, x + col_width, y + 64), fill="#173A56", outline="#FFFFFF")
        cell_text((x, y, x + col_width, y + 64), header, table_head_font, "#FFFFFF", 1, "center")
        x += col_width
    y += 64
    status_label = {"good": "已确认", "attention": "需关注", "pending": "待评估", "info": "已识别"}
    for row_index, item in enumerate(insights["checklist"]):
        row_fill = "#FFFFFF" if row_index % 2 == 0 else "#F8FAFC"
        values = [
            f"{status_label[item['status']]} · {item['title']}",
            item["finding"],
            item["basis"],
        ]
        x = margin
        for value, col_width in zip(values, checklist_columns, strict=True):
            draw.rectangle((x, y, x + col_width, y + 100), fill=row_fill, outline="#D7DEE8")
            cell_text((x, y, x + col_width, y + 100), value, tiny_font, "#344054", 3, "center")
            x += col_width
        y += 100
    y += 30

    y = section_title(
        y,
        "7",
        "已确认的情况",
        "只展示有字段依据的积极事实，不使用模板化达标评价",
    )
    highlight_height = 64 + len(insights["highlights"]) * 54
    draw.rounded_rectangle(
        (margin, y, width - margin, y + highlight_height),
        radius=16,
        fill="#EFF9F2",
        outline="#B9DCC6",
    )
    draw.text((margin + 24, y + 18), "已确认的情况", font=body_font, fill="#285F42")
    hy = y + 58
    for item in insights["highlights"]:
        cell_text(
            (margin + 24, hy, width - margin - 24, hy + 48), f"✓ {item}", small_font, "#285F42", 2
        )
        hy += 54
    y += highlight_height + 24

    y = section_title(
        y,
        "8",
        "建议先核对的事项",
        "按家庭成员排列；P0/P1/P2 仅表示核对优先级，不代表产品推荐",
    )

    attention_columns = [210, 110, content_width - 320]
    headers = ["家庭成员", "级别", "待核对与关注事项"]
    x = margin
    for header, col_width in zip(headers, attention_columns, strict=True):
        draw.rectangle((x, y, x + col_width, y + 64), fill="#8B1E3F", outline="#FFFFFF")
        cell_text((x, y, x + col_width, y + 64), header, table_head_font, "#FFFFFF", 1, "center")
        x += col_width
    y += 64
    attention_index = 0
    for member in insights["memberAttention"]:
        for item in member["items"]:
            row_fill = "#FFFFFF" if attention_index % 2 == 0 else "#FFF8F4"
            values = [member["name"], _priority_label(item), item["text"]]
            x = margin
            for value, col_width in zip(values, attention_columns, strict=True):
                draw.rectangle((x, y, x + col_width, y + 82), fill=row_fill, outline="#E3D5D8")
                cell_text((x, y, x + col_width, y + 82), value, tiny_font, "#344054", 2, "center")
                x += col_width
            y += 82
            attention_index += 1
    y += 34

    rate = view["rateContext"]
    y = section_title(y, "9", rate["title"], rate["subtitle"])
    account_gap = 14
    account_width = (content_width - account_gap * 3) // 4
    for index, item in enumerate(rate["accounts"]):
        x = margin + index * (account_width + account_gap)
        draw.rounded_rectangle(
            (x, y, x + account_width, y + 176), radius=14, fill="#FFFAF0", outline="#E5D9BF"
        )
        draw.text((x + 16, y + 15), f"账户 {index + 1}", font=tiny_font, fill="#B68B2E")
        draw.text((x + 16, y + 45), item["label"], font=body_font, fill="#42331D")
        cell_text(
            (x + 12, y + 78, x + account_width - 12, y + 124),
            item["purpose"],
            tiny_font,
            "#5D5140",
            2,
        )
        cell_text(
            (x + 12, y + 124, x + account_width - 12, y + 168),
            item["boundary"],
            tiny_font,
            "#81745F",
            2,
        )
    y += 198
    for item in rate["observations"]:
        cell_text((margin, y, width - margin, y + 42), f"• {item}", small_font, "#5D5140", 1)
        y += 44
    cell_text((margin, y, width - margin, y + 42), rate["disclaimer"], tiny_font, "#8A7960", 1)
    y += 70

    next_section = 10
    ai_analysis = data.get("aiAnalysis")
    if ai_analysis:
        answer = ai_analysis["draft"]
        y = section_title(
            y,
            str(next_section),
            "AI 深度解读（已人工确认）",
            "以下内容已由保险顾问人工确认，仅供保单检视与后续沟通参考",
        )
        summary_lines = _wrap_pixels(draw, answer["summary"], small_font, content_width - 48, 8)
        summary_height = max(104, len(summary_lines) * 30 + 38)
        draw.rounded_rectangle(
            (margin, y, width - margin, y + summary_height),
            radius=16,
            fill="#F7F3FC",
            outline="#D9CCE8",
        )
        for index, line in enumerate(summary_lines):
            draw.text((margin + 24, y + 20 + index * 30), line, font=small_font, fill="#4B376C")
        y += summary_height + 18
        for claim in answer["claims"]:
            title_text = f"{_ai_severity_label(claim['severity'])} · {claim['title']}"
            title_lines = _wrap_pixels(draw, title_text, body_font, content_width - 52)
            content_lines = _wrap_pixels(draw, claim["content"], tiny_font, content_width - 52)
            uncertainty_lines = (
                _wrap_pixels(
                    draw,
                    f"待确认：{claim['uncertainty']}",
                    tiny_font,
                    content_width - 52,
                )
                if claim.get("uncertainty")
                else []
            )
            row_height = max(
                132,
                28
                + len(title_lines) * 30
                + len(content_lines) * 24
                + (len(uncertainty_lines) * 22 + 12 if uncertainty_lines else 0)
                + 24,
            )
            draw.rounded_rectangle(
                (margin, y, width - margin, y + row_height),
                radius=12,
                fill="#FFFFFF",
                outline="#D9CCE8",
            )
            text_y = y + 18
            for line in title_lines:
                draw.text((margin + 24, text_y), line, font=body_font, fill="#5B3F8C")
                text_y += 30
            text_y += 8
            for line in content_lines:
                draw.text((margin + 24, text_y), line, font=tiny_font, fill="#344054")
                text_y += 24
            if uncertainty_lines:
                text_y += 8
                for line in uncertainty_lines:
                    draw.text((margin + 24, text_y), line, font=tiny_font, fill="#9B5C28")
                    text_y += 22
            y += row_height + 12
        cell_text(
            (margin, y, width - margin, y + 54),
            answer["disclaimer"],
            tiny_font,
            "#6B5B7B",
            2,
        )
        y += 78
        next_section += 1

    if view["scheduleRows"]:
        y = section_title(
            y,
            str(next_section),
            "未来缴费与家庭现金流",
            "同时展示未来一年和未来十年待交费；是否形成压力需结合收入与负债",
        )
        reconciliation = summary.get("premium_reconciliation") or {}
        metric_width = content_width // 3
        for index, (label, value) in enumerate(
            [
                ("原报告概览", reconciliation.get("reported_total")),
                ("逐月明细合计", reconciliation.get("schedule_total")),
                ("两者差额", reconciliation.get("difference")),
            ]
        ):
            x = margin + index * metric_width
            draw.rounded_rectangle(
                (x, y, x + metric_width - 12, y + 100),
                radius=12,
                fill="#F3F7FB",
                outline="#CBD5E1",
            )
            draw.text((x + 18, y + 14), label, font=tiny_font, fill="#667085")
            draw.text((x + 18, y + 50), _money(value), font=body_font, fill="#173A56")
        selected_label = {
            "reported": "正式采用原报告概览",
            "schedule": "正式采用逐月明细合计",
            "no_upcoming": "已确认无未来一年待缴保费",
        }.get(reconciliation.get("selected_basis"), "缴费口径待人工确认")
        note = reconciliation.get("confirmation_note")
        cell_text(
            (margin, y + 108, width - margin, y + 168),
            selected_label + (f"；核对说明：{note}" if note else ""),
            tiny_font,
            "#5B3A46" if reconciliation.get("status") != "matched" else "#285F42",
            2,
        )
        y += 182
        schedule_columns = [160, 180, 230, content_width - 570]
        headers = ["月份", "月度表金额", "来源页", "逐保单金额明细"]
        x = margin
        for header, col_width in zip(headers, schedule_columns, strict=True):
            draw.rectangle((x, y, x + col_width, y + 64), fill="#8B1E3F", outline="#FFFFFF")
            cell_text(
                (x, y, x + col_width, y + 64), header, table_head_font, "#FFFFFF", 1, "center"
            )
            x += col_width
        y += 64
        for row_index, item in enumerate(view["scheduleRows"]):
            row_fill = "#FFFFFF" if row_index % 2 == 0 else "#FFF6F7"
            values = [
                item["month"],
                _money(item["amount"]),
                "、".join(f"P{page}" for page in item.get("sourcePages") or []) or "人工补充",
                "\n".join(
                    f"{entry.get('policy_number') or '保单待确认'}  {_money(entry.get('amount'))}"
                    for entry in item.get("lineItems") or []
                )
                or "、".join(item["policyNumbers"])
                or "明细待补充",
            ]
            x = margin
            for value, col_width in zip(values, schedule_columns, strict=True):
                draw.rectangle((x, y, x + col_width, y + 68), fill=row_fill, outline="#E2D5D9")
                cell_text(
                    (x, y, x + col_width, y + 68),
                    value,
                    small_font,
                    "#344054",
                    3,
                    "center",
                )
                x += col_width
            y += 68
        y += 30
        if view["annualRows"]:
            summary_values = [
                ("未来一年", summary.get("next_year_premium")),
                ("未来十年", summary.get("future_ten_year_premium")),
                ("未来全部", summary.get("future_total_premium")),
            ]
            metric_width = content_width // 3
            for index, (label, value) in enumerate(summary_values):
                x = margin + index * metric_width
                draw.rounded_rectangle(
                    (x, y, x + metric_width - 12, y + 96),
                    radius=12,
                    fill="#FFF8FA",
                    outline="#EAD7DD",
                )
                draw.text((x + 18, y + 14), label, font=tiny_font, fill="#667085")
                draw.text((x + 18, y + 48), _money(value), font=body_font, fill="#8B1E3F")
            y += 120
            annual_columns = [content_width // 2, content_width - content_width // 2]
            x = margin
            for header, col_width in zip(["年度", "预计待交"], annual_columns, strict=True):
                draw.rectangle((x, y, x + col_width, y + 64), fill="#244B70", outline="#FFFFFF")
                cell_text(
                    (x, y, x + col_width, y + 64), header, table_head_font, "#FFFFFF", 1, "center"
                )
                x += col_width
            y += 64
            for row_index, item in enumerate(view["annualRows"]):
                row_fill = "#FFFFFF" if row_index % 2 == 0 else "#F3F7FB"
                x = margin
                for value, col_width in zip(
                    [item["year"], _money(item["amount"])], annual_columns, strict=True
                ):
                    draw.rectangle((x, y, x + col_width, y + 62), fill=row_fill, outline="#D7DEE8")
                    cell_text(
                        (x, y, x + col_width, y + 62), value, small_font, "#344054", 1, "center"
                    )
                    x += col_width
                y += 62
            y += 30
        next_section += 1

    if issues:
        issue_height = 76 + len(issues) * 68
        draw.rounded_rectangle(
            (margin, y, width - margin, y + issue_height),
            radius=18,
            fill="#FFF5DF",
            outline="#E3BD75",
        )
        draw.text((margin + 26, y + 20), "人工核对与数据提示", font=section_font, fill="#79551D")
        issue_y = y + 72
        for issue in issues:
            cell_text(
                (margin + 28, issue_y, width - margin - 28, issue_y + 54),
                f"• {issue.get('message', '待核对')}",
                small_font,
                "#6C542E",
                2,
            )
            issue_y += 68
        y += issue_height + 34

    y = section_title(
        y,
        str(next_section),
        "分类保单明细表",
        "保留 Excel 式字段对照，可按险种快速查找每张保单",
    )
    detail_columns = [150, 150, 160, 440, 180, 140, 120, 120]
    detail_headers = [
        "被保人",
        "投保人",
        "保单号",
        "产品名称 / 保险公司",
        "生效 / 满期",
        "交费",
        "累计已交",
        "现金价值",
    ]
    for category in view["categories"]:
        draw.rounded_rectangle(
            (margin, y, width - margin, y + 66), radius=14, fill=category["color"]
        )
        draw.text(
            (margin + 22, y + 15),
            f"{category['label']}（共 {category['count']} 张）",
            font=body_font,
            fill="#FFFFFF",
        )
        draw.text(
            (width - margin - 360, y + 19), category["description"], font=tiny_font, fill="#FFFFFF"
        )
        y += 76
        x = margin
        for header, col_width in zip(detail_headers, detail_columns, strict=True):
            draw.rectangle((x, y, x + col_width, y + 64), fill="#334155", outline="#FFFFFF")
            cell_text(
                (x, y, x + col_width, y + 64), header, table_head_font, "#FFFFFF", 2, "center"
            )
            x += col_width
        y += 64
        for row_index, policy in enumerate(category["policies"]):
            row_fill = "#FFFFFF" if row_index % 2 == 0 else "#F8FAFC"
            values = [
                policy.get("insured") or "待确认",
                policy.get("applicant") or "待确认",
                policy.get("policy_number") or "—",
                f"{policy.get('product_name') or '产品名称待确认'}\n{policy.get('insurer') or '公司待确认'}",
                f"{policy.get('effective_date') or '待确认'}\n{policy.get('expiry_date') or '待确认'}",
                f"{policy.get('payment_frequency') or '待确认'}\n{policy.get('payment_period') or '待确认'}",
                _money(policy.get("total_paid")),
                _money(policy.get("cash_value")),
            ]
            x = margin
            for col_index, (value, col_width) in enumerate(
                zip(values, detail_columns, strict=True)
            ):
                draw.rectangle((x, y, x + col_width, y + 104), fill=row_fill, outline="#D7DEE8")
                cell_text(
                    (x, y, x + col_width, y + 104),
                    value,
                    tiny_font if col_index != 3 else small_font,
                    "#344054",
                    3 if col_index == 3 else 2,
                    "center",
                )
                x += col_width
            y += 104
        y += 30

    provenance_lines = _wrap_pixels(draw, _provenance(data), tiny_font, content_width, 4)
    footer_height = 280 + len(provenance_lines) * 26
    draw.rectangle((0, y, width, y + footer_height), fill="#173A56")
    agent = data["agent"]
    draw.text((margin, y + 44), "专属保险顾问", font=tiny_font, fill="#E5C27A")
    draw.text((margin, y + 82), agent["displayName"], font=section_font, fill="#FFFFFF")
    contact = " · ".join(value for value in [agent.get("phone"), agent.get("wechat")] if value)
    draw.text((margin, y + 132), contact or "专属服务信息待完善", font=small_font, fill="#C8D5DF")
    disclaimer_lines = _wrap_pixels(draw, DISCLAIMER, tiny_font, 1040, 2)
    for index, line in enumerate(disclaimer_lines):
        draw.text((margin, y + 174 + index * 24), line, font=tiny_font, fill="#C8D5DF")
    release_text = f"系统版本 v{data['release']['version']}"
    if data["release"].get("releasedAt"):
        release_text += f" · 发布于 {str(data['release']['releasedAt'])[:10]}"
    draw.text((width - margin - 470, y + 205), release_text, font=tiny_font, fill="#C8D5DF")
    for index, line in enumerate(provenance_lines):
        draw.text((margin, y + 250 + index * 26), line, font=tiny_font, fill="#C8D5DF")
    qr = _qr_bytes(agent.get("qrDataUrl"))
    if qr:
        with Image.open(io.BytesIO(qr)) as qr_source:
            qr_image = qr_source.convert("RGB").resize((150, 150))
        image.paste(qr_image, (width - margin - 170, y + 46))
    final_height = y + footer_height
    image = image.crop((0, 0, width, final_height))
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def render_summary_png(review: Review, profile: AgentProfile | None = None) -> bytes:
    """Render a compact 1080px-wide WeChat-ready executive summary image (~3 phone screens)."""
    data = report_data(review, profile)
    view = data["view"]
    summary = data["summary"]
    font_path = str(_font_path())
    title_font = ImageFont.truetype(font_path, 48)
    section_font = ImageFont.truetype(font_path, 30)
    body_font = ImageFont.truetype(font_path, 25)
    small_font = ImageFont.truetype(font_path, 22)
    tiny_font = ImageFont.truetype(font_path, 19)

    width = 1080
    margin = 48
    content_width = width - margin * 2
    image = Image.new("RGB", (width, 7200), COLORS["paper"])
    draw = ImageDraw.Draw(image)

    draw.rectangle((0, 0, width, 285), fill=COLORS["ink"])
    draw.rectangle((0, 0, 14, 285), fill=COLORS["brass"])
    draw.text((margin, 40), BRAND_FULL_NAME, font=tiny_font, fill="#6EB4FF")
    draw.text((margin, 78), "保障全景速览（一页看懂）", font=title_font, fill="#FFFFFF")
    draw.text(
        (margin, 152),
        f"{data['customerName']}  ·  资料日期 {summary.get('report_date') or '待确认'}",
        font=section_font,
        fill="#E6EEF4",
    )
    draw.text(
        (margin, 206),
        "手机速览版 · 完整逐单明细与条款边界请打开加密 PDF 查看",
        font=tiny_font,
        fill="#CBD5E1",
    )

    y = 320
    kpis = [
        ("本次列示保单", f"{_count(summary.get('policy_count'))} 张"),
        ("累计已交", _money(summary.get("total_paid"))),
        ("现金价值", _money(summary.get("cash_value"))),
        ("账户价值", _money(summary.get("account_value"))),
        ("未来一年待交", _money(summary.get("next_year_premium"))),
    ]
    gap = 18
    w3 = (content_width - gap * 2) // 3
    for idx, (label, val) in enumerate(kpis[:3]):
        x = margin + idx * (w3 + gap)
        draw.rounded_rectangle(
            (x, y, x + w3, y + 126), radius=14, fill="#FFFFFF", outline=COLORS["border"], width=2
        )
        draw.text((x + 22, y + 20), label, font=tiny_font, fill=COLORS["muted"])
        draw.text((x + 22, y + 60), val, font=section_font, fill=COLORS["ink"])
    y += 144
    w2 = (content_width - gap) // 2
    for idx, (label, val) in enumerate(kpis[3:]):
        x = margin + idx * (w2 + gap)
        draw.rounded_rectangle(
            (x, y, x + w2, y + 126), radius=14, fill="#FFFFFF", outline=COLORS["border"], width=2
        )
        draw.text((x + 22, y + 20), label, font=tiny_font, fill=COLORS["muted"])
        draw.text((x + 22, y + 60), val, font=section_font, fill=COLORS["ink"])
    y += 160

    advisory = view.get("advisoryDiagnosis") or {}
    four_pillars = advisory.get("fourPillars") or []
    gap_findings = advisory.get("gapFindings") or []

    if four_pillars:
        draw.text((margin, y), "一、四大保障全景（一眼看懂）", font=section_font, fill=COLORS["ink"])
        draw.rectangle((margin, y + 42, margin + 88, y + 46), fill=COLORS["brass"])
        y += 66
        pillar_palette = {
            "urgent": (SEMANTIC_COLORS["attention"], SEMANTIC_COLORS["attentionBg"]),
            "attention": (SEMANTIC_COLORS["pending"], SEMANTIC_COLORS["pendingBg"]),
            "good": (SEMANTIC_COLORS["confirmed"], SEMANTIC_COLORS["confirmedBg"]),
        }
        pw = (content_width - gap) // 2
        for row_idx in range(0, len(four_pillars), 2):
            pair = four_pillars[row_idx : row_idx + 2]
            wrapped_pair = [
                _wrap_pixels(draw, str(p.get("summary") or ""), tiny_font, pw - 40, 4)
                for p in pair
            ]
            max_lines = max((len(lines) for lines in wrapped_pair), default=2)
            card_h = 128 + max_lines * 28
            for col_idx, (pillar, lines) in enumerate(zip(pair, wrapped_pair, strict=True)):
                x = margin + col_idx * (pw + gap)
                fg, bg = pillar_palette.get(
                    str(pillar.get("status") or "good"),
                    (COLORS["ink"], SEMANTIC_COLORS["unseenBg"]),
                )
                draw.rounded_rectangle(
                    (x, y, x + pw, y + card_h),
                    radius=14,
                    fill="#FFFFFF",
                    outline=COLORS["border"],
                    width=2,
                )
                draw.text(
                    (x + 20, y + 18),
                    str(pillar.get("title") or ""),
                    font=small_font,
                    fill=COLORS["muted"],
                )
                badge = str(pillar.get("statusLabel") or "")
                bw = int(draw.textlength(badge, font=tiny_font)) + 24
                draw.rounded_rectangle(
                    (x + pw - bw - 18, y + 16, x + pw - 18, y + 48), radius=8, fill=bg
                )
                draw.text((x + pw - bw - 6, y + 21), badge, font=tiny_font, fill=fg)
                draw.text(
                    (x + 20, y + 58),
                    str(pillar.get("value") or "待核实"),
                    font=section_font,
                    fill=COLORS["ink"],
                )
                for l_idx, line in enumerate(lines):
                    draw.text(
                        (x + 20, y + 108 + l_idx * 28),
                        line,
                        font=tiny_font,
                        fill="#475467",
                    )
            y += card_h + 16
        y += 14

    top_items = gap_findings or (view.get("executiveSummary", {}).get("topItems") or [])
    section_two_title = (
        "二、本次检视重点发现与优化方向" if four_pillars else "一、建议先核对的重点事项"
    )
    draw.text((margin, y), section_two_title, font=section_font, fill=COLORS["ink"])
    draw.rectangle((margin, y + 42, margin + 88, y + 46), fill=COLORS["brass"])
    y += 66
    priority_palette = {
        "P0": (SEMANTIC_COLORS["attention"], SEMANTIC_COLORS["attentionBg"]),
        "P1": (SEMANTIC_COLORS["pending"], SEMANTIC_COLORS["pendingBg"]),
        "P2": (COLORS["inkSoft"], SEMANTIC_COLORS["unseenBg"]),
    }
    if not top_items:
        top_items = [
            {
                "member": "家庭整体",
                "priority": "P2",
                "priorityLabel": "后续留意",
                "title": "定期复核成员保障与续保日期",
                "clientSummary": "请对照保险合同定期复核成员保障与续保日期。",
            }
        ]
    for item in top_items[:5]:
        fg, bg = priority_palette.get(
            item.get("priority", "P1"), (COLORS["ink"], SEMANTIC_COLORS["unseenBg"])
        )
        badge_text = str(item.get("priorityLabel") or "先核对")
        headline = str(item.get("title") or item.get("member") or "重点核对")
        summary_text = str(item.get("clientSummary") or item.get("text") or "")
        action_text = str(item.get("clientAction") or "")
        sum_lines = _wrap_pixels(draw, summary_text, small_font, content_width - 48, 4)
        act_lines = (
            _wrap_pixels(draw, f"建议：{action_text}", tiny_font, content_width - 48, 3)
            if action_text
            else []
        )
        card_h = 74 + len(sum_lines) * 32 + (len(act_lines) * 28 + 12 if act_lines else 0) + 12
        draw.rounded_rectangle(
            (margin, y, width - margin, y + card_h),
            radius=14,
            fill="#FFFFFF",
            outline=COLORS["border"],
            width=2,
        )
        bw = max(110, int(draw.textlength(badge_text, font=tiny_font)) + 28)
        draw.rounded_rectangle(
            (margin + 22, y + 20, margin + 22 + bw, y + 54), radius=8, fill=bg
        )
        draw.text((margin + 36, y + 25), badge_text, font=tiny_font, fill=fg)
        draw.text(
            (margin + 36 + bw, y + 23),
            headline[:26],
            font=body_font,
            fill=COLORS["ink"],
        )
        cur_y = y + 66
        for line in sum_lines:
            draw.text((margin + 24, cur_y), line, font=small_font, fill="#344054")
            cur_y += 32
        if act_lines:
            cur_y += 6
            for line in act_lines:
                draw.text((margin + 24, cur_y), line, font=tiny_font, fill=COLORS["inkSoft"])
                cur_y += 28
        y += card_h + 16

    y += 18
    matrix_title = "三、家庭成员 × 险种矩阵" if four_pillars else "二、家庭成员 × 险种矩阵"
    draw.text((margin, y), matrix_title, font=section_font, fill=COLORS["ink"])
    draw.rectangle((margin, y + 42, margin + 88, y + 46), fill=COLORS["brass"])
    y += 66
    keys = view["matrixCategoryKeys"]
    short_labels = {
        "critical": "重疾",
        "medical": "医疗",
        "life": "人寿",
        "accident": "意外",
        "wealth": "储蓄",
        "nursing": "护理",
    }
    member_col = 186
    cat_col = (content_width - member_col) // len(keys)
    draw.rounded_rectangle((margin, y, width - margin, y + 54), radius=10, fill=COLORS["ink"])
    draw.text((margin + 18, y + 14), "家庭成员", font=small_font, fill="#FFFFFF")
    for idx, key in enumerate(keys):
        cx = margin + member_col + idx * cat_col
        label_text = short_labels.get(key, key)
        lw = draw.textlength(label_text, font=small_font)
        draw.text((cx + (cat_col - lw) / 2, y + 14), label_text, font=small_font, fill="#FFFFFF")
    y += 58
    for row_idx, member in enumerate(view["members"][:8]):
        row_bg = "#FFFFFF" if row_idx % 2 == 0 else "#F9FAFB"
        draw.rectangle(
            (margin, y, width - margin, y + 70), fill=row_bg, outline=COLORS["border"], width=1
        )
        draw.text(
            (margin + 18, y + 12), str(member["name"])[:8], font=small_font, fill=COLORS["ink"]
        )
        draw.text(
            (margin + 18, y + 40),
            f"{member['policyCount']} 张保单",
            font=tiny_font,
            fill=COLORS["muted"],
        )
        for idx, key in enumerate(keys):
            state = member["coverage"][key]
            cx = margin + member_col + idx * cat_col
            status = state["status"]
            if status == "confirmed":
                badge_text, fg, bg = (
                    "已识别",
                    SEMANTIC_COLORS["confirmed"],
                    SEMANTIC_COLORS["confirmedBg"],
                )
            elif status == "present":
                badge_text, fg, bg = f"有{state.get('count', 1)}张", COLORS["ink"], "#EBF2F8"
            elif status == "reported_zero":
                badge_text, fg, bg = (
                    "记为0",
                    SEMANTIC_COLORS["pending"],
                    SEMANTIC_COLORS["pendingBg"],
                )
            else:
                badge_text, fg, bg = "—", SEMANTIC_COLORS["unseen"], SEMANTIC_COLORS["unseenBg"]
            draw.rounded_rectangle((cx + 12, y + 16, cx + cat_col - 12, y + 54), radius=8, fill=bg)
            tw = draw.textlength(badge_text, font=tiny_font)
            draw.text((cx + (cat_col - tw) / 2, y + 23), badge_text, font=tiny_font, fill=fg)
        y += 70

    y += 28
    draw.rounded_rectangle(
        (margin, y, width - margin, y + 124),
        radius=14,
        fill=COLORS["brassSoft"],
        outline=COLORS["brass"],
        width=2,
    )
    draw.text(
        (margin + 24, y + 22),
        "查看完整版（逐单明细、未来缴费日历与利率长期资金说明）",
        font=body_font,
        fill=COLORS["ink"],
    )
    draw.text(
        (margin + 24, y + 66),
        "请向您的保险顾问获取加密 PDF 或离线加密报告，并在本地密码解锁后查看。",
        font=small_font,
        fill="#475467",
    )
    y += 152

    agent = data["agent"]
    footer_h = 250
    draw.rectangle((0, y, width, y + footer_h), fill=COLORS["ink"])
    draw.rectangle((0, y, width, y + 6), fill=COLORS["brass"])
    draw.text(
        (margin, y + 28),
        str(agent.get("displayName") or "专属保险顾问"),
        font=section_font,
        fill="#FFFFFF",
    )
    contact = (
        " · ".join(filter(None, [agent.get("phone"), agent.get("wechat")]))
        or "专属服务信息待完善"
    )
    draw.text((margin, y + 72), contact, font=small_font, fill="#6EB4FF")
    disc_lines = _wrap_pixels(draw, DISCLAIMER, tiny_font, content_width - 190, 3)
    for line_idx, line in enumerate(disc_lines):
        draw.text((margin, y + 114 + line_idx * 26), line, font=tiny_font, fill="#CBD5E1")
    draw.text(
        (margin, y + 196),
        f"{_provenance(data)} · 系统版本 v{data['release']['version']}",
        font=tiny_font,
        fill="#94A3B8",
    )
    qr = _qr_bytes(agent.get("qrDataUrl"))
    if qr:
        with Image.open(io.BytesIO(qr)) as qr_source:
            qr_img = qr_source.convert("RGB").resize((156, 156))
        image.paste(qr_img, (width - margin - 166, y + 46))

    final_height = y + footer_h
    image = image.crop((0, 0, width, final_height))
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def render_encrypted_html(review: Review, profile: AgentProfile | None, password: str) -> bytes:
    if len(password) < 8:
        raise ValueError("离线 HTML 导出密码至少 8 位")
    plaintext = json.dumps(
        report_data(review, profile), ensure_ascii=False, separators=(",", ":")
    ).encode()
    salt, nonce = os.urandom(16), os.urandom(12)
    iterations = 600_000
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    ciphertext = AESGCM(kdf.derive(password.encode())).encrypt(nonce, plaintext, None)
    payload = {
        "salt": base64.b64encode(salt).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "ciphertext": base64.b64encode(ciphertext).decode(),
        "iterations": iterations,
    }
    html = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'"><title>加密保单检视报告</title><style>
    :root{font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","SF Pro Text","PingFang SC","Helvetica Neue",sans-serif;color:#1D1D1F;background:#F5F5F7}*{box-sizing:border-box}body{margin:0;font-variant-numeric:tabular-nums}main{max-width:1180px;margin:auto;padding:28px}.hero{background:#1D1D1F;color:white;border-radius:20px;padding:38px 42px;box-shadow:0 16px 36px rgba(0,0,0,.16)}.hero small{color:#6EB4FF;letter-spacing:.06em;font-weight:600}.hero h1{font-size:36px;font-weight:700;letter-spacing:-.025em;margin:10px 0}.hero p{color:#D2D2D7}.unlock{max-width:660px;margin:8vh auto}.unlock form{display:flex;gap:10px;margin-top:22px}.unlock input{flex:1;padding:13px 16px;border:1px solid #D2D2D7;border-radius:10px;color:#1D1D1F}.unlock button{padding:13px 24px;border:0;border-radius:980px;background:#0071E3;color:white;font-weight:600}.metrics{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin:20px 0}.metric,.card{background:white;border:1px solid rgba(0,0,0,.08);border-radius:16px;padding:18px}.metric b{display:block;font-size:24px;font-weight:700;margin-top:6px;color:#1D1D1F}.muted,.note{font-size:12px;color:#515154}.section-head{margin:28px 0 12px;padding:16px 20px;background:white;border:1px solid rgba(0,0,0,.08);border-left:5px solid #0071E3;border-radius:14px}.section-head h2{margin:0;color:#1D1D1F;font-size:20px;font-weight:700}.section-head p{margin:5px 0 0;color:#515154;font-size:13px}.category-grid,.coverage-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}.category{border-top:4px solid var(--accent)}.category b{font-size:16px}.category strong{display:block;margin:8px 0;color:#1D1D1F;font-size:20px}.coverage{background:#F5F5F7}.coverage b{display:block;color:#515154}.coverage strong{display:block;margin-top:8px;color:#1D1D1F;font-size:18px}.table-wrap{overflow:auto;border:1px solid #D2D2D7;border-radius:14px;background:white;margin-bottom:16px}table{width:100%;border-collapse:collapse;min-width:780px}th{background:#1D1D1F;color:white;padding:12px 10px;font-size:12px;white-space:nowrap;text-align:center}td{padding:11px 10px;border-bottom:1px solid #E8E8ED;font-size:13px;vertical-align:middle;text-align:center;color:#1D1D1F}tbody tr:nth-child(even){background:#FAFAFC}.num{text-align:center;white-space:nowrap}.center{text-align:center}.issues{background:#FFF4E5;border:1px solid #F5C78E;border-radius:14px;padding:16px 20px}.issues li{margin:8px 0;color:#7A3C00}.insight-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}.insight{border-left:4px solid #0071E3}.insight.attention{border-left-color:#D70015}.insight.pending{border-left-color:#B85C00}.insight.good{border-left-color:#1D8A4E}.insight strong{display:block;margin:7px 0;color:#1D1D1F}.highlights{background:#EAF8EF;border:1px solid #A8DFBE;border-radius:14px;padding:14px 20px;color:#1D8A4E;font-weight:600}.primary{background:#FFECEC;border:1px solid #F6B3BA;border-left:5px solid #D70015;border-radius:14px;padding:16px 20px;margin-bottom:14px}.reconciliation{margin:12px 0;padding:15px 18px;border:1px solid #D2D2D7;border-left:5px solid #0071E3;border-radius:14px;background:#F5F5F7}.ai-summary{background:#F4F0FA;border:1px solid #D7C8F0;border-radius:14px;padding:18px;color:#3F2B63;overflow-wrap:anywhere}.ai-claims{display:grid;gap:10px}.ai-claim{min-width:0;overflow:hidden;background:white;border:1px solid #D7C8F0;border-left:5px solid #6E3EC9;border-radius:14px;padding:15px}.ai-claim b{display:block;color:#6E3EC9}.ai-claim b,.ai-claim p{overflow-wrap:anywhere;word-break:break-word}.group{margin:14px 0}.group summary{cursor:pointer;padding:14px 18px;border-radius:14px 14px 0 0;background:var(--accent);color:white;font-weight:700}.group .table-wrap{border-radius:0 0 14px 14px}.detail-table{min-width:1120px}.detail-table th{background:#424245}.detail-table td:nth-last-child(-n+2){text-align:center;white-space:nowrap}footer{display:flex;align-items:center;gap:20px;margin:32px 0 8px;padding:26px;background:#1D1D1F;color:white;border-radius:20px}footer p{max-width:850px;color:#D2D2D7;font-size:12px}footer img{width:118px;height:118px;margin-left:auto;background:white;padding:6px;border-radius:12px}@media(max-width:760px){main{padding:12px}.hero{padding:26px 20px}.hero h1{font-size:28px}.metrics{grid-template-columns:repeat(2,1fr)}.category-grid,.coverage-grid,.insight-grid{grid-template-columns:repeat(2,1fr)}.unlock form{display:block}.unlock button{width:100%;margin-top:10px}}@media print{main{max-width:none;padding:0}.hero{box-shadow:none}.group{break-inside:avoid}details:not([open])>*:not(summary){display:block}}
    </style></head><body><main id="app"><section class="hero unlock"><small>衡见 · 独立保单检视</small><h1>报告已加密</h1><p>请输入导出时设置的密码。解密只在当前浏览器本地完成，不会上传密码。</p><form id="unlock"><input id="password" type="password" minlength="8" required autocomplete="current-password" placeholder="至少 8 位密码"><button>打开报告</button></form><p id="error"></p></section></main><script>
    const payload=__PAYLOAD__;const dec=b64=>Uint8Array.from(atob(b64),c=>c.charCodeAt(0));const text=v=>String(v??"");const money=v=>v==null||v===''?'待核实':'¥'+Number(v).toLocaleString('zh-CN',{minimumFractionDigits:2,maximumFractionDigits:2});
    function node(tag,cls,value){const n=document.createElement(tag);if(cls)n.className=cls;if(value!==undefined)n.textContent=text(value);return n}function section(title,note){const h=node('section','section-head');h.append(node('h2','',title),node('p','',note));return h}function table(headers,rows,cls=''){const wrap=node('div','table-wrap');const t=node('table',cls);const thead=node('thead',''),tr=node('tr','');headers.forEach(h=>tr.append(node('th','',h)));thead.append(tr);const tbody=node('tbody','');rows.forEach(row=>{const r=node('tr','');row.forEach((value,i)=>r.append(node('td',i>=row.length-2?'num':'',value)));tbody.append(r)});t.append(thead,tbody);wrap.append(t);return wrap}
    document.querySelector('#unlock').addEventListener('submit',async e=>{e.preventDefault();const error=document.querySelector('#error');error.textContent='';try{const material=await crypto.subtle.importKey('raw',new TextEncoder().encode(document.querySelector('#password').value),'PBKDF2',false,['deriveKey']);const key=await crypto.subtle.deriveKey({name:'PBKDF2',salt:dec(payload.salt),iterations:payload.iterations,hash:'SHA-256'},material,{name:'AES-GCM',length:256},false,['decrypt']);const raw=await crypto.subtle.decrypt({name:'AES-GCM',iv:dec(payload.nonce)},key,dec(payload.ciphertext));render(JSON.parse(new TextDecoder().decode(raw)))}catch(_){error.textContent='密码错误或文件已损坏';}});
    function render(d){const app=document.querySelector('#app');app.textContent='';const hero=node('section','hero');hero.append(node('small','','衡见 · 独立保单检视'),node('h1','',d.title),node('p','',d.customerName+' · 数据日期 '+(d.summary.report_date||'待确认')),node('p','note',d.disclaimer));app.append(hero);const metrics=node('section','metrics');[['本次列示保单',d.summary.policy_count==null?'待核实':d.summary.policy_count+' 张'],['累计已交',money(d.summary.total_paid)],['现金价值',money(d.summary.cash_value)],['账户价值',money(d.summary.account_value)],['未来一年待交',money(d.summary.next_year_premium)]].forEach(([a,b])=>{const m=node('div','metric');m.append(node('span','muted',a),node('b','',b));metrics.append(m)});app.append(metrics);
    app.append(section('一、保单结构总览',d.view.classificationNote));const grid=node('div','category-grid');d.view.categories.forEach(c=>{const card=node('div','card category');card.style.setProperty('--accent',c.color);card.append(node('b','',c.label),node('span','muted',c.description),node('strong','',c.count+' 张 · '+c.memberCount+' 位成员'),node('span','muted','主险累计已交 '+money(c.totalPaid)+' · 现金价值 '+money(c.cashValue)));grid.append(card)});app.append(grid,node('p','note',d.view.valueNote));
    app.append(section('二、保障责任汇总','金额来自原报告保障责任汇总页，区间值表示责任随条件变化'));const coverage=node('div','coverage-grid');d.view.coverageRows.forEach(i=>{const c=node('div','card coverage');c.append(node('b','',i.label),node('strong','',i.value));coverage.append(c)});app.append(coverage);
    app.append(section('三、六类保障功能与核对重点','通用保险知识，不构成个性化投保建议'));app.append(table(['险种','主要作用','核对重点'],d.view.educationCards.map(i=>[i.label,i.slogan+'；'+i.functions.join('；'),i.verify])));
    app.append(section('四、按保障功能看现有保单','按功能分层的检视框架，不提供具体产品方案或个性化保额'));app.append(table(['保障功能','本次资料证据','下一步核对'],d.view.allocationCards.map(i=>[i.account+' · '+i.label,i.evidence,i.reviewFocus])));
    app.append(section('五、家庭成员 × 险种矩阵','明确金额、已有待确认和本次资料未见分开呈现，同时扫描主险与附加险'));const keys=d.view.matrixCategoryKeys;app.append(table(['家庭成员',...keys.map(k=>d.view.matrixCategoryLabels[k])],d.view.members.map(m=>[m.name+'（'+m.policyCount+'张）',...keys.map(k=>m.coverage[k].label)])));
    app.append(section('六、家庭保障状况梳理',d.view.insights.method));if(d.view.insights.primaryConcern){const p=node('div','primary');p.append(node('b','',(d.view.insights.primaryConcern.priorityLabel||'先核对')+' · '+d.view.insights.primaryConcern.member),node('p','',d.view.insights.primaryConcern.text));app.append(p)}const ig=node('div','insight-grid');d.view.insights.checklist.forEach(i=>{const c=node('div','card insight '+i.status);c.append(node('b','',i.title),node('strong','',i.finding),node('span','muted',i.basis));ig.append(c)});app.append(ig);const hi=node('ul','highlights');d.view.insights.highlights.forEach(i=>hi.append(node('li','',i)));app.append(section('已确认的情况','仅展示有保单资料依据的事实'),hi);const ar=[];d.view.insights.memberAttention.forEach(m=>m.items.forEach(i=>ar.push([m.name,i.priorityLabel||'再确认',i.text])));app.append(section('建议先核对的事项',d.view.insights.disclaimer),table(['家庭成员','核对顺序','待核对事项'],ar));const rate=d.view.rateContext;app.append(section('七、'+rate.title,rate.subtitle),table(['资金用途','主要作用','边界'],rate.accounts.map(i=>[i.label,i.purpose,i.boundary])));const rateNotes=node('ul','issues');rate.observations.forEach(i=>rateNotes.append(node('li','',i)));rateNotes.append(node('li','',rate.disclaimer));app.append(rateNotes);let sectionNo=8;if(d.aiAnalysis){const a=d.aiAnalysis,answer=a.draft;app.append(section(sectionNo+'、AI 补充解读（已人工确认）','内容已由'+(a.approved_by||'保险顾问')+'人工确认'));app.append(node('p','ai-summary',answer.summary));const labels={info:'提示',attention:'需关注',important:'重要'};const claims=node('div','ai-claims');answer.claims.forEach(c=>{const item=node('article','ai-claim');item.append(node('b','',(labels[c.severity]||'提示')+' · '+c.title),node('p','',c.content));if(c.uncertainty)item.append(node('p','note','待确认：'+c.uncertainty));claims.append(item)});app.append(claims,node('p','note',answer.disclaimer));sectionNo++}
    if(d.view.scheduleRows.length){const r=d.summary.premium_reconciliation||{};app.append(section(sectionNo+'、未来缴费与家庭现金流','未来一年 '+money(d.summary.next_year_premium)+'；未来十年 '+money(d.summary.future_ten_year_premium)+'；未来全部 '+money(d.summary.future_total_premium)));const rc=node('div','reconciliation');rc.append(node('b','',`原报告概览 ${money(r.reported_total)} · 逐月合计 ${money(r.schedule_total)} · 差额 ${money(r.difference)}`),node('p','note',(r.selected_basis==='reported'?'正式采用原报告概览':r.selected_basis==='schedule'?'正式采用逐月明细合计':r.selected_basis==='no_upcoming'?'已确认无未来一年待缴保费':'缴费口径待人工确认')+(r.confirmation_note?'；'+r.confirmation_note:'')));app.append(rc);app.append(table(['月份','月度表金额','来源页','逐保单金额明细'],d.view.scheduleRows.map(s=>[s.month,money(s.amount),(s.sourcePages||[]).map(p=>'P'+p).join('、')||'人工补充',(s.lineItems||[]).map(i=>(i.policy_number||'保单待确认')+' '+money(i.amount)).join('；')||s.policyNumbers.join('、')||'明细待补充'])));if(d.view.annualRows.length)app.append(table(['年度','预计待交'],d.view.annualRows.map(s=>[s.year,money(s.amount)])));sectionNo++}
    if(d.issues.length){app.append(section('人工核对与数据提示','以下内容在正式使用前仍需结合保险合同核对'));const issues=node('ul','issues');d.issues.forEach(i=>issues.append(node('li','',i.message||'待核对')));app.append(issues)}
    app.append(section(sectionNo+'、分类保单明细表','按险种快速查找每一张保单'));d.view.categories.forEach(c=>{const details=node('details','group');details.open=true;details.style.setProperty('--accent',c.color);details.append(node('summary','',c.label+'（共 '+c.count+' 张）'));details.append(table(['被保人','投保人','保单号','产品名称','保险公司','生效日期','满期日期','交费频率','交费期间','累计已交','现金价值'],c.policies.map(p=>[p.insured||'待确认',p.applicant||'待确认',p.policy_number||'—',p.product_name||'产品名称待确认',p.insurer||'待确认',p.effective_date||'待确认',p.expiry_date||'待确认',p.payment_frequency||'待确认',p.payment_period||'待确认',money(p.total_paid),money(p.cash_value)]),'detail-table'));app.append(details)});
    const f=node('footer','');const info=node('div','');info.append(node('b','',d.agent.displayName),node('p','',[d.agent.phone,d.agent.wechat].filter(Boolean).join(' · ')||'专属服务信息待完善'),node('p','',d.disclaimer),node('p','',`系统版本 v${d.release.version}${d.release.releasedAt?' · 发布于 '+d.release.releasedAt.slice(0,10):''}`),node('p','',`报告编号：${d.snapshotId||'草稿'}`));f.append(info);if(d.agent.qrDataUrl&&d.agent.qrDataUrl.startsWith('data:image/')){const img=node('img','');img.alt='营销员微信二维码';img.src=d.agent.qrDataUrl;f.append(img)}app.append(f)}
    </script></body></html>""".replace("__PAYLOAD__", json.dumps(payload, separators=(",", ":")))
    return html.encode("utf-8")
