from __future__ import annotations

import hashlib
import io
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import fitz
from pypdf import PdfReader, PdfWriter

from .premium import build_reconciliation, normalize_schedule, sync_premium_issues

PARSER_VERSION = "cbitc-v4"
POLICY_NUMBER_RE = re.compile(r"\b[A-Z0-9]{4,5}\*{2}[A-Z0-9]{4}\b")
POLICY_HEADER_RE = re.compile(r"保单号[：:]\s*([A-Z0-9]{4,5}\*{2}[A-Z0-9]{4})\s*([^\n]*)")
POLICY_DETAIL_GROUP_RE = re.compile(r"(?:个人|团体)\s*\n?\s*主险\s+")


class PDFPasswordError(ValueError):
    pass


class UnsupportedReportError(ValueError):
    pass


@dataclass
class ParsedReport:
    summary: dict[str, Any]
    policies: list[dict[str, Any]]
    schedules: list[dict[str, Any]]
    issues: list[dict[str, Any]] = field(default_factory=list)
    source_count: int = 1
    parser_version: str = PARSER_VERSION


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "")
    value = value.translate(
        str.maketrans({"⺠": "民", "⻉": "贝", "⻋": "车", "⻓": "长", "⻛": "风", "戶": "户"})
    )
    value = value.replace("\x00", "").replace("\x01", " ")
    value = value.replace("\u200b", "").replace("\ufeff", "")
    value = re.sub(r"[ \t]+", " ", value)
    return re.sub(r"\n{3,}", "\n\n", value).strip()


def _number(raw: str | None, multiplier: float = 1.0) -> float:
    if not raw:
        return 0.0
    return round(float(raw.replace(",", "").replace(" ", "")) * multiplier, 2)


def _first(pattern: str, text: str, flags: int = 0, default: str | None = None) -> str | None:
    match = re.search(pattern, text, flags)
    return match.group(1).strip() if match else default


def _evidence(file_id: str, page: int, section: str, raw: str) -> dict[str, Any]:
    return {
        "source_file_id": file_id,
        "page": page,
        "section": section,
        "raw_text_hash": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        "bbox": None,
    }


def _reader(path: Path, password: str) -> PdfReader:
    reader = PdfReader(str(path))
    if reader.is_encrypted and not reader.decrypt(password):
        raise PDFPasswordError("PDF 密码错误")
    return reader


def decrypted_pdf_bytes(path: Path, password: str) -> bytes:
    reader = _reader(path, password)
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def _extract_pages(path: Path, password: str, reader: PdfReader) -> list[str]:
    pages = [normalize_text(page.extract_text() or "") for page in reader.pages]
    needs_ocr = not any("有效保单件数" in page for page in pages) and sum(map(len, pages)) < 2_000
    if not needs_ocr:
        return pages
    try:
        with fitz.open(path) as document:
            if document.needs_pass and not document.authenticate(password):
                raise PDFPasswordError("PDF 密码错误")
            languages = os.getenv("APP_OCR_LANGUAGES", "chi_sim+eng")
            ocr_pages: list[str] = []
            for page in document:
                text_page = page.get_textpage_ocr(language=languages, dpi=200, full=True)
                ocr_pages.append(normalize_text(page.get_text("text", textpage=text_page)))
    except PDFPasswordError:
        raise
    except Exception as exc:
        raise UnsupportedReportError(
            "检测到扫描型 PDF，但当前环境的中文 OCR 不可用；请安装 Tesseract chi_sim 语言包。"
        ) from exc
    return ocr_pages


def _parse_summary(pages: list[str]) -> tuple[dict[str, Any], int]:
    overview_index = next((index for index, text in enumerate(pages) if "有效保单件数" in text), -1)
    if overview_index < 0:
        raise UnsupportedReportError("未识别到中国银保信保单概览")
    text = pages[overview_index]

    def count(label: str) -> int:
        match = re.search(rf"(\d+)件\s*{label}", text)
        return int(match.group(1)) if match else 0

    def ten_thousand(label: str, value_first: bool = False) -> float:
        before = re.search(rf"([\d,.]+)万元\s*{label}", text)
        after = re.search(rf"{label}\s*([\d,.]+)万元", text)
        match = (before or after) if value_first else (after or before)
        return _number(match.group(1), 10_000) if match else 0.0

    all_text = "\n".join(pages[:5])
    report_date = _first(r"(20\d{2}-\d{2}-\d{2})\s+\d{2}:\d{2}:\d{2}", all_text)
    customer_name = _first(r"客户(?:姓名)?[：:]\s*([^\s\n]+)", all_text, default="待确认客户")
    return (
        {
            "customer_name": customer_name,
            "report_date": report_date,
            "policy_count": count("有效保单件数"),
            "applicant_only": count("仅作为投保人"),
            "insured_only": count("仅作为被保人"),
            "applicant_and_insured": count("作为投保人和被保人"),
            "total_paid": ten_thousand("累计已交保费", value_first=True),
            "cash_value": ten_thousand("现金价值"),
            "account_value": ten_thousand("账户价值"),
            "dividends": ten_thousand("累计红利"),
            "next_year_premium": 0.0,
            "coverage": {},
        },
        overview_index + 1,
    )


def _parse_policy_segment(
    segment: str, policy_number: str, insurer: str | None, page: int
) -> dict[str, Any]:
    blocks = list(re.finditer(r"(?:^|\n)\s*(?:主险|附加险)\s+", segment))
    if blocks:
        # 调用方已经把每张保单限制在自己的详情组内，第一块就是该保单的主险。
        detail = segment[blocks[0].start() :]
    else:
        detail = segment
    applicant_insured = re.search(r"被保人[：:]\s*(.+?)\s*[•·]\s*投保人[：:]\s*([^\n]+)", detail)
    product = _first(r"(?:^|\n)\s*主险\s+(.+?)(?:\s*※|\s+身故受益人|\n)", detail)
    main_or_rider = "主险" if re.search(r"(?:^|\n)\s*主险", detail) else None
    if not product:
        product = _first(r"(?:^|\n)\s*附加险\s+(.+?)(?:\s*※|\n)", detail)
        if product:
            main_or_rider = "附加险"
    effective = _first(r"生效日期[：:]\s*([^\s•\n]+)", detail)
    expiry = _first(r"满期日期[：:]\s*([^\s•\n]+)", detail)

    riders: list[dict[str, Any]] = []
    for index, block in enumerate(blocks):
        kind = re.search(r"(主险|附加险)", block.group(0))
        if not kind or kind.group(1) != "附加险":
            continue
        end = blocks[index + 1].start() if index + 1 < len(blocks) else len(segment)
        rider_text = segment[block.start() : end]
        rider_name = _first(r"(?:^|\n)\s*附加险\s+(.+?)(?:\s*※|\s+身故受益人|\n)", rider_text)
        if not rider_name:
            continue
        riders.append(
            {
                "product_name": rider_name,
                "category": _first(r"险种类别[：:]\s*([^\n•]+)", rider_text),
                "effective_date": _first(r"生效日期[：:]\s*([^\s•\n]+)", rider_text),
                "expiry_date": _first(r"满期日期[：:]\s*([^\s•\n]+)", rider_text),
                "beneficiary_type": _first(r"身故受益人[：:\s]*(法定|指定)", rider_text),
            }
        )

    def money(label: str) -> float:
        return _number(_first(rf"{label}[：:]\s*([\d,]+(?:\.\d+)?)", detail))

    confidence = 0.98 if product and applicant_insured else 0.78
    return {
        "policy_number": policy_number,
        "insurer": insurer,
        "product_name": product,
        "main_or_rider": main_or_rider,
        "category": _first(r"险种类别[：:]\s*([^\n•]+)", detail),
        "applicant": applicant_insured.group(2).strip() if applicant_insured else None,
        "insured": applicant_insured.group(1).strip() if applicant_insured else None,
        "effective_date": effective,
        "expiry_date": expiry,
        "payment_frequency": _first(r"交费频率[：:]\s*([^\s•\n]+)", detail),
        "payment_period": _first(r"交费期间[：:]\s*([^\n•]+)", detail),
        "total_paid": money("已交保费"),
        "cash_value": money("现金价值"),
        "account_value": money("账户价值"),
        "beneficiary_type": _first(r"身故受益人[：:\s]*(法定|指定)", detail),
        "riders": riders,
        "source_pages": [page],
        "confidence": confidence,
        "review_state": "auto" if confidence >= 0.9 else "needs_review",
    }


def _parse_policies(pages: list[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    policies: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []
    for page_index, text in enumerate(pages, start=1):
        markers = list(POLICY_HEADER_RE.finditer(text))
        if not markers:
            continue

        # 银保信详情页可能先连续列出多张保单号，再按相同顺序给出多个“个人/团体 + 主险”
        # 详情组。若直接按“本保单号到下一个保单号”切片，前几张会没有详情，最后一张还会
        # 错拿第一张的产品名称。只有组数与保单数完全一致时才按顺序绑定，避免静默错配。
        detail_groups = list(POLICY_DETAIL_GROUP_RE.finditer(text))
        layouts_match = len(detail_groups) == len(markers)
        if not layouts_match:
            issues.append(
                {
                    "code": "POLICY_LAYOUT_AMBIGUOUS",
                    "severity": "important",
                    "message": (
                        f"第 {page_index} 页识别到 {len(markers)} 个保单号、"
                        f"{len(detail_groups)} 个主险详情组，未自动跨组配对，请人工确认。"
                    ),
                    "page": page_index,
                    "policy_numbers": [marker.group(1) for marker in markers],
                }
            )

        for marker_index, marker in enumerate(markers):
            policy_number = marker.group(1)
            insurer = re.sub(r"\s*(?:个人|团体).*$", "", marker.group(2).strip()) or None
            if layouts_match:
                group_start = detail_groups[marker_index].start()
                group_end = (
                    detail_groups[marker_index + 1].start()
                    if marker_index + 1 < len(detail_groups)
                    else len(text)
                )
                segment = marker.group(0) + "\n" + text[group_start:group_end]
            else:
                # 兼容未知或 OCR 破损版式，但只在保单号自己的原始切片内取值；宁可提示
                # 待确认，也不把另一张保单的详情猜测性地写入当前保单。
                end = (
                    markers[marker_index + 1].start()
                    if marker_index + 1 < len(markers)
                    else len(text)
                )
                segment = text[marker.start() : end]
            candidate = _parse_policy_segment(segment, policy_number, insurer, page_index)
            existing = policies.get(policy_number)
            if not existing or candidate["confidence"] > existing["confidence"]:
                policies[policy_number] = candidate

    all_text = "\n".join(pages)
    ordered_numbers = list(dict.fromkeys(POLICY_NUMBER_RE.findall(all_text)))
    for policy_number in ordered_numbers:
        if policy_number not in policies:
            policies[policy_number] = {
                "policy_number": policy_number,
                "insurer": None,
                "product_name": None,
                "main_or_rider": None,
                "category": None,
                "applicant": None,
                "insured": None,
                "effective_date": None,
                "expiry_date": None,
                "payment_frequency": None,
                "payment_period": None,
                "total_paid": 0.0,
                "cash_value": 0.0,
                "account_value": 0.0,
                "beneficiary_type": None,
                "riders": [],
                "source_pages": [],
                "confidence": 0.55,
                "review_state": "needs_review",
            }
            issues.append(
                {
                    "code": "POLICY_DETAIL_INCOMPLETE",
                    "severity": "attention",
                    "message": f"保单 {policy_number} 已识别，但详情字段需要人工确认。",
                    "policy_number": policy_number,
                }
            )
    return [policies[number] for number in ordered_numbers], issues


def _parse_coverage(pages: list[str]) -> dict[str, Any]:
    candidates = [value for value in pages if "保障责任汇总" in value and "保障金额-一级" in value]
    text = max(candidates, key=len, default="")
    fields = {
        "death": "身故责任",
        "death_accident": "身故-意外",
        "total_disability": "全残/高残责任",
        "disability": "伤残责任",
        "disability_accident": "伤残-意外",
        "critical_illness": "重大疾病",
        "medical": "医疗责任",
        "survival": "生存金责任",
        "nursing": "护理",
    }
    result: dict[str, Any] = {}
    for key, label in fields.items():
        match = re.search(rf"{re.escape(label)}\s+([\d,.]+(?:-[\d,.]+)?\*?)", text)
        if match:
            result[key] = match.group(1)
    result["waiver"] = "是" if re.search(r"豁免\s+是", text) else "否"
    return result


def _monthly_section_pages(pages: list[str]) -> list[tuple[int, str]]:
    start = next((index for index, value in enumerate(pages) if "月度交费备忘录" in value), -1)
    if start < 0:
        return []
    stop_headings = ("未来年度交费明细", "保单明细", "保障责任明细")
    result: list[tuple[int, str]] = []
    for index in range(start, min(len(pages), start + 5)):
        value = pages[index]
        if index > start:
            stop_positions = [value.find(heading) for heading in stop_headings if heading in value]
            if stop_positions:
                prefix = value[: min(stop_positions)].strip()
                if re.search(r"20\d{2}年\d{1,2}月", prefix):
                    result.append((index + 1, prefix))
                break
        result.append((index + 1, value))
    return result


def _parse_schedules(pages: list[str]) -> tuple[float, list[dict[str, Any]]]:
    section_pages = _monthly_section_pages(pages)
    text = "\n".join(f"__PAGE_{page}__\n{value}" for page, value in section_pages)
    total = _number(_first(r"未来\s*1年\s*的月度待交费金额合计为\s*([\d,.]+)元", text))
    matches = list(re.finditer(r"(20\d{2}年\d{1,2}月)", text))
    schedules: list[dict[str, Any]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.end() : end]
        amounts = re.findall(r"([\d,]+\.\d{2})", block)
        policy_numbers = POLICY_NUMBER_RE.findall(block)
        if amounts:
            page_markers = re.findall(r"__PAGE_(\d+)__", text[: match.start()])
            source_page = int(page_markers[-1]) if page_markers else None
            unique_numbers = list(dict.fromkeys(policy_numbers))
            detail_amounts = amounts[:-1]
            complete = bool(unique_numbers) and len(detail_amounts) == len(unique_numbers)
            line_items = []
            if complete:
                line_items = [
                    {
                        "policy_number": policy_number,
                        "amount": _number(amount),
                        "source_page": source_page,
                        "source": "parser",
                    }
                    for policy_number, amount in zip(unique_numbers, detail_amounts, strict=True)
                ]
            schedules.append(
                normalize_schedule(
                    {
                        "month": match.group(1),
                        "amount": _number(amounts[-1]),
                        "policy_numbers": unique_numbers,
                        "line_items": line_items,
                        "line_items_complete": complete,
                        "source_pages": [source_page] if source_page else [],
                    }
                )
            )
    return total, schedules


def _parse_annual_premiums(pages: list[str]) -> tuple[float, float, list[dict[str, Any]]]:
    text = "\n".join(value for value in pages if "未来年度交费明细" in value)
    ten_year_total = _number(_first(r"未来\s*10年\s*的年度待交费金额合计为\s*([\d,.]+)元", text))
    future_total = _number(_first(r"未来各年度待交费金额合计为\s*([\d,.]+)元", text))
    annual: list[dict[str, Any]] = []
    for match in re.finditer(r"年度\s+((?:20\d{2}年\s*)+)\s*保费\s+((?:[\d,.]+\s*)+)", text):
        years = re.findall(r"20\d{2}年", match.group(1))
        amounts = re.findall(r"[\d,]+(?:\.\d+)?", match.group(2))
        for year, amount in zip(years, amounts, strict=False):
            annual.append({"year": year, "amount": _number(amount)})
    deduplicated = {item["year"]: item for item in annual}
    return ten_year_total, future_total, list(deduplicated.values())


def parse_pdf(path: Path, password: str, source_file_id: str = "source-1") -> ParsedReport:
    reader = _reader(path, password)
    pages = _extract_pages(path, password, reader)
    summary, overview_page = _parse_summary(pages)
    policies, issues = _parse_policies(pages)
    summary["coverage"] = _parse_coverage(pages)
    reported_next_year_premium, schedules = _parse_schedules(pages)
    policies_by_number = {item["policy_number"]: item for item in policies}
    for schedule in schedules:
        for line_item in schedule.get("line_items") or []:
            policy = policies_by_number.get(line_item.get("policy_number")) or {}
            line_item["insurer"] = policy.get("insurer")
            line_item["product_name"] = policy.get("product_name")
    reconciliation = build_reconciliation(reported_next_year_premium, schedules)
    summary["reported_next_year_premium"] = reconciliation["reported_total"]
    summary["calculated_next_year_premium"] = reconciliation["schedule_total"]
    summary["next_year_premium"] = reconciliation["selected_premium"]
    summary["premium_reconciliation"] = reconciliation
    (
        summary["future_ten_year_premium"],
        summary["future_total_premium"],
        summary["annual_premiums"],
    ) = _parse_annual_premiums(pages)
    summary["evidence"] = [
        _evidence(source_file_id, overview_page, "保单概览", pages[overview_page - 1])
    ]
    if summary["policy_count"] != len(policies):
        issues.append(
            {
                "code": "POLICY_COUNT_MISMATCH",
                "severity": "important",
                "message": (
                    f"概览显示 {summary['policy_count']} 张，明细识别 {len(policies)} 张，"
                    "发布前必须人工确认。"
                ),
            }
        )
    issues = sync_premium_issues(issues, reconciliation)
    return ParsedReport(summary=summary, policies=policies, schedules=schedules, issues=issues)


def merge_reports(reports: list[ParsedReport]) -> ParsedReport:
    if not reports:
        raise ValueError("至少需要一份报告")
    if len(reports) == 1:
        return reports[0]

    normalized_names = [
        re.sub(
            r"[\s·•._-]+",
            "",
            str(report.summary.get("customer_name") or ""),
        ).casefold()
        for report in reports
    ]
    unknown_names = {"", "待确认", "待确认客户", "未知", "未知客户"}
    if any(name in unknown_names for name in normalized_names):
        raise ValueError("多份 PDF 中有报告未识别出可靠客户姓名，不能自动合并")
    if len(set(normalized_names)) > 1:
        raise ValueError("多份 PDF 的客户姓名不一致，不能合并到同一份保单检视")
    policies: dict[str, dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []
    conflicting_policy_numbers: set[str] = set()
    schedules: dict[str, dict[str, Any]] = {}
    conflict_fields = (
        "insurer",
        "product_name",
        "applicant",
        "insured",
        "effective_date",
        "expiry_date",
        "total_paid",
        "cash_value",
        "account_value",
    )
    for report in reports:
        issues.extend(report.issues)
        for policy in report.policies:
            policy_number = policy["policy_number"]
            existing = policies.get(policy_number)
            if existing:
                conflicts = [
                    field
                    for field in conflict_fields
                    if existing.get(field) not in (None, "")
                    and policy.get(field) not in (None, "")
                    and existing.get(field) != policy.get(field)
                ]
                if conflicts and policy_number not in conflicting_policy_numbers:
                    issues.append(
                        {
                            "code": "DUPLICATE_POLICY_CONFLICT",
                            "severity": "important",
                            "message": (
                                f"多份报告中的保单 {policy_number} 存在字段冲突，"
                                "已暂存置信度较高版本，发布前必须核对。"
                            ),
                            "policy_number": policy_number,
                            "conflicting_fields": conflicts,
                        }
                    )
                    conflicting_policy_numbers.add(policy_number)
                selected = (
                    policy
                    if policy.get("confidence", 0) > existing.get("confidence", 0)
                    else existing
                )
                selected = dict(selected)
                selected["source_pages"] = sorted(
                    set(existing.get("source_pages", [])) | set(policy.get("source_pages", []))
                )
                policies[policy_number] = selected
            else:
                policies[policy_number] = dict(policy)
        for schedule in report.schedules:
            month = schedule["month"]
            existing_schedule = schedules.get(month)
            if not existing_schedule:
                schedules[month] = dict(schedule)
                continue
            same_amount = abs(
                float(existing_schedule.get("amount") or 0) - float(schedule.get("amount") or 0)
            ) <= 0.01
            if same_amount:
                existing_schedule["policy_numbers"] = sorted(
                    set(existing_schedule.get("policy_numbers", []))
                    | set(schedule.get("policy_numbers", []))
                )
            else:
                issues.append(
                    {
                        "code": "PREMIUM_SCHEDULE_CONFLICT",
                        "severity": "important",
                        "message": f"多份报告的 {month} 待缴保费金额不一致，发布前必须人工核对。",
                        "month": month,
                        "amounts": [existing_schedule.get("amount"), schedule.get("amount")],
                    }
                )
    summary = dict(reports[0].summary)
    merged_policies = list(policies.values())
    summary["policy_count"] = len(merged_policies)
    summary["total_paid"] = round(
        sum(float(item.get("total_paid") or 0) for item in merged_policies), 2
    )
    summary["cash_value"] = round(
        sum(float(item.get("cash_value") or 0) for item in merged_policies), 2
    )
    summary["account_value"] = round(
        sum(float(item.get("account_value") or 0) for item in merged_policies), 2
    )
    # Exact duplicate reports are already de-duplicated at policy/schedule level,
    # so their overview premium must not be counted twice either. Distinct source
    # reports keep distinct signatures and remain additive (with conflicts exposed).
    reported_by_source: dict[tuple, float] = {}
    for report in reports:
        signature = (
            tuple(sorted(item.get("policy_number") or "" for item in report.policies)),
            tuple(
                sorted(
                    (item.get("month") or "", round(float(item.get("amount") or 0), 2))
                    for item in report.schedules
                )
            ),
        )
        reported_by_source.setdefault(
            signature,
            float(
                report.summary.get("reported_next_year_premium")
                or report.summary.get("next_year_premium")
                or 0
            ),
        )
    reported_total = round(sum(reported_by_source.values()), 2)
    merged_schedules = [normalize_schedule(item) for item in schedules.values()]
    reconciliation = build_reconciliation(reported_total, merged_schedules)
    summary["reported_next_year_premium"] = reconciliation["reported_total"]
    summary["calculated_next_year_premium"] = reconciliation["schedule_total"]
    summary["next_year_premium"] = reconciliation["selected_premium"]
    summary["premium_reconciliation"] = reconciliation
    issues = sync_premium_issues(issues, reconciliation)
    issues.append(
        {
            "code": "MULTI_SOURCE_MERGED",
            "severity": "info",
            "message": (
                f"已合并 {len(reports)} 份同一客户报告；保单按保单号去重，汇总金额已重新勾稽。"
            ),
        }
    )
    return ParsedReport(
        summary=summary,
        policies=merged_policies,
        schedules=merged_schedules,
        issues=issues,
        source_count=len(reports),
    )
