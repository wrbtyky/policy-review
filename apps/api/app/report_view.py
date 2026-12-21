from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Any

from .design_tokens import CATEGORY_COLORS
from .money import format_money, sum_money

CATEGORY_META = [
    ("critical", "重疾险", "重大疾病与疾病保障", CATEGORY_COLORS["critical"]),
    ("medical", "医疗险", "医疗费用与住院保障", CATEGORY_COLORS["medical"]),
    ("life", "人寿险", "身故与定期寿险", CATEGORY_COLORS["life"]),
    ("accident", "意外险", "意外伤害保障", CATEGORY_COLORS["accident"]),
    ("wealth", "年金/两全（储蓄类）", "年金、养老、教育与两全", CATEGORY_COLORS["wealth"]),
    ("nursing", "护理险", "失能与护理保障", CATEGORY_COLORS["nursing"]),
    ("other", "其他", "暂未归入六大类", CATEGORY_COLORS["other"]),
]
COVERAGE_META = [
    ("death", "身故责任"),
    ("death_accident", "意外身故责任"),
    ("total_disability", "全残/高残责任"),
    ("disability", "伤残责任"),
    ("disability_accident", "意外伤残责任"),
    ("critical_illness", "重大疾病"),
    ("medical", "医疗责任"),
    ("survival", "生存金责任"),
    ("nursing", "护理责任"),
    ("waiver", "保费豁免"),
]
INSIGHT_VERSION = "deterministic-v2"
EDUCATION_CARDS = [
    {
        "key": "life",
        "label": "人寿险",
        "slogan": "承担身故或全残后的家庭责任",
        "functions": ["家庭负债与持续生活支出", "子女教育与父母赡养责任"],
        "verify": "重点核对保额、保障期限和受益人安排",
    },
    {
        "key": "critical",
        "label": "重疾险",
        "slogan": "符合合同约定后给付一笔资金",
        "functions": ["收入中断期间的生活支持", "康复与长期照护支出"],
        "verify": "重点核对疾病定义、保额和多次给付条件",
    },
    {
        "key": "medical",
        "label": "医疗险",
        "slogan": "按合同约定补偿符合条件的医疗费用",
        "functions": ["住院及特定治疗费用", "社保目录外费用视条款而定"],
        "verify": "重点核对免赔额、医院范围、续保和既往症",
    },
    {
        "key": "accident",
        "label": "意外险",
        "slogan": "应对意外身故、伤残及医疗责任",
        "functions": ["意外伤残的长期影响", "意外医疗与特定交通责任"],
        "verify": "重点核对伤残等级、职业类别和除外责任",
    },
    {
        "key": "wealth",
        "label": "年金/两全（储蓄类）",
        "slogan": "通过年金、两全等合同安排长期现金流",
        "functions": ["养老或教育等长期目标", "确定领取与传承安排"],
        "verify": "累计交费不等于可领取金额，需核对利益演示和合同",
    },
    {
        "key": "nursing",
        "label": "护理险",
        "slogan": "符合失能或护理条件后提供约定给付",
        "functions": ["长期护理费用", "失能后的家庭照护压力"],
        "verify": "重点核对护理状态定义、等待期和给付方式",
    },
]

ALLOCATION_META = {
    "life": ("家庭责任", "用于核对负债、赡养、教育及持续生活责任"),
    "critical": ("收入补偿", "用于核对重大疾病后的收入中断与康复支出"),
    "medical": ("医疗费用", "用于核对住院、特定治疗、免赔额及续保条件"),
    "accident": ("意外风险", "用于核对意外伤残、身故、医疗及职业风险"),
    "wealth": ("长期目标", "用于核对养老、教育与长期领取现金流"),
    "nursing": ("失能护理", "用于核对长期护理、失能定义和持续给付"),
}

PRIORITY_LABELS = {
    "P0": "先核对",
    "P1": "再确认",
    "P2": "后续留意",
}

RATE_CONTEXT = {
    "title": "利率变化与长期资金安排",
    "subtitle": "利率会波动，本部分不做利率预测，只帮助理解长期资金的再投资风险与功能分层。",
    "accounts": [
        {
            "key": "liquidity",
            "label": "日常流动资金",
            "purpose": "覆盖日常开支和应急资金",
            "boundary": "强调随时可用，不以追求长期收益为首要目标",
        },
        {
            "key": "protection",
            "label": "风险保障资金",
            "purpose": "转移疾病、身故、意外和失能风险",
            "boundary": "重点核对保障责任、期限、除外责任与续保条件",
        },
        {
            "key": "goal",
            "label": "长期目标资金",
            "purpose": "安排教育、养老及确定性现金流",
            "boundary": "需核对合同保证利益、非保证利益和领取条件",
        },
        {
            "key": "growth",
            "label": "长期波动承接",
            "purpose": "承接可承受波动的长期规划资金",
            "boundary": "价值随市场波动，不承诺收益，不应挤占应急资金和基础保障预算",
        },
    ],
    "observations": [
        "长期资金需要关注续存或再投资时利率发生变化的风险。",
        "确定性领取与流动性通常不能同时最大化，应按用途分层规划。",
        "保险主要承担风险转移与合同现金流功能，不替代全部储蓄和投资工具。",
    ],
    "disclaimer": "知识说明不构成宏观预测、收益承诺或个性化投保建议。",
}


def classify_policy(policy: dict[str, Any]) -> str:
    text = " ".join(
        str(policy.get(key) or "") for key in ("category", "product_name", "main_or_rider")
    )
    if "护理" in text:
        return "nursing"
    if any(keyword in text for keyword in ("医疗", "住院", "特药", "质子")):
        return "medical"
    if any(keyword in text for keyword in ("重大疾病", "重疾", "疾病保险", "防癌")):
        return "critical"
    if "意外" in text:
        return "accident"
    if any(keyword in text for keyword in ("年金", "养老", "教育", "两全", "分红", "财富")):
        return "wealth"
    if any(keyword in text for keyword in ("寿险", "长寿", "身故")):
        return "life"
    return "other"


def _member_sort_key(name: str) -> tuple[int, str]:
    order = {"本人": 0, "配偶": 1, "子女": 2, "父母": 3}
    relation = name.split("-", 1)[0]
    return order.get(relation, 9), name


def _policy_category_keys(policy: dict[str, Any]) -> set[str]:
    keys = {classify_policy(policy)}
    for rider in policy.get("riders") or []:
        keys.add(classify_policy(rider))
    return {key for key in keys if key != "other"}


def _coverage_amount_text(raw: Any) -> str | None:
    if raw in (None, "", "否"):
        return None
    value = str(raw).replace(",", "")
    if not re.fullmatch(r"\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?\*?", value):
        return None
    numbers = [float(item) for item in re.findall(r"\d+(?:\.\d+)?", value)]
    if not numbers or max(numbers) <= 0:
        return None
    if "-" in value and len(numbers) >= 2:
        return f"¥{numbers[0]:,.2f}–¥{numbers[1]:,.2f}{'*' if '*' in value else ''}"
    return f"¥{numbers[0]:,.2f}"


def _coverage_state(
    category: str, count: int, summary_coverage: dict[str, Any], own: bool
) -> dict[str, Any]:
    mapping = {
        "critical": "critical_illness",
        "medical": "medical",
        "life": "death",
        "accident": "disability_accident",
        "wealth": "survival",
        "nursing": "nursing",
    }
    summary_key = mapping.get(category)
    raw = summary_coverage.get(summary_key) if own and summary_key else None
    amount = _coverage_amount_text(raw)
    if amount:
        return {"status": "confirmed", "label": amount, "count": count, "summaryKey": summary_key}
    if raw not in (None, "") and re.fullmatch(r"0+(?:\.0+)?", str(raw).replace(",", "")):
        return {
            "status": "reported_zero",
            "label": "原报告记为 0，待核实",
            "count": count,
            "summaryKey": summary_key,
        }
    if count:
        return {
            "status": "present",
            "label": f"有 {count} 张，保额待确认",
            "count": count,
            "summaryKey": None,
        }
    if raw not in (None, ""):
        return {
            "status": "needs_verification",
            "label": "责任字段待核实",
            "count": 0,
            "summaryKey": summary_key,
        }
    return {"status": "not_seen", "label": "本次资料未见", "count": 0, "summaryKey": None}


def _build_insights(
    members: list[dict[str, Any]],
    policies: list[dict[str, Any]],
    summary: dict[str, Any],
    missing: dict[str, int],
) -> dict[str, Any]:
    by_relation: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for member in members:
        by_relation[member["relation"]].append(member)
    own = next((member for member in members if member["name"] == "本人"), None)

    medical_seen = sum(
        1
        for member in members
        if member["coverage"]["medical"]["status"] in {"confirmed", "present"}
    )
    medical_missing = len(members) - medical_seen
    children = by_relation.get("子女", [])
    child_wealth = sum(1 for member in children if member["coverage"]["wealth"]["count"] > 0)
    parents = by_relation.get("父母", [])
    parent_medical = sum(1 for member in parents if member["coverage"]["medical"]["count"] > 0)
    parent_nursing = sum(1 for member in parents if member["coverage"]["nursing"]["count"] > 0)

    relevant_beneficiaries: list[str | None] = []
    for policy in policies:
        if classify_policy(policy) in {"life", "accident"}:
            relevant_beneficiaries.append(policy.get("beneficiary_type"))
        for rider in policy.get("riders") or []:
            if classify_policy(rider) in {"life", "accident"}:
                relevant_beneficiaries.append(
                    rider.get("beneficiary_type") or policy.get("beneficiary_type")
                )
    known_beneficiaries = [item for item in relevant_beneficiaries if item]
    specified = sum(item == "指定" for item in known_beneficiaries)
    legal = sum(item == "法定" for item in known_beneficiaries)

    own_critical = (
        own["coverage"]["critical"] if own else {"status": "not_seen", "label": "本次资料未见"}
    )
    own_life = own["coverage"]["life"] if own else {"status": "not_seen", "label": "本次资料未见"}
    own_accident = (
        own["coverage"]["accident"] if own else {"status": "not_seen", "label": "本次资料未见"}
    )
    own_wealth = (
        own["coverage"]["wealth"] if own else {"status": "not_seen", "label": "本次资料未见"}
    )

    checklist = [
        {
            "key": "family_medical",
            "title": "家庭成员医疗保障",
            "status": "pending",
            "finding": (
                f"本次列出的成员中，{medical_seen} 位已见医疗类保单，{medical_missing} 位未见"
            ),
            "basis": "家庭名单尚需客户确认；按名称归类不能证明医疗责任适合或保障足额。",
        },
        {
            "key": "own_critical",
            "title": "客户本人重疾责任",
            "status": "info" if own_critical["status"] == "confirmed" else "pending",
            "finding": own_critical["label"],
            "basis": "金额来自原报告中客户作为被保险人的保障责任汇总。",
        },
        {
            "key": "own_life",
            "title": "客户本人身故责任",
            "status": "info" if own_life["status"] == "confirmed" else "pending",
            "finding": own_life["label"],
            "basis": "区间值可能随出险原因变化，不等同于任一场景必然给付金额。",
        },
        {
            "key": "own_accident",
            "title": "客户本人意外保障",
            "status": "pending" if own_accident["status"] != "not_seen" else "attention",
            "finding": own_accident["label"],
            "basis": "已同时扫描主险和附加险；具体伤残及交通责任需核对合同。",
        },
        {
            "key": "child_wealth",
            "title": "子女教育与长期储备",
            "status": "info" if children and child_wealth else "pending",
            "finding": f"{child_wealth}/{len(children)} 位子女已见财富类保单"
            if children
            else "家庭成员中未识别到子女",
            "basis": "仅表示存在年金、教育或两全类保单；累计交费不作为教育金达标依据。",
        },
        {
            "key": "retirement",
            "title": "养老与长期现金流",
            "status": "info" if own_wealth["status"] != "not_seen" else "pending",
            "finding": own_wealth["label"],
            "basis": "生存金责任和累计交费含义不同，领取金额需结合合同或利益演示。",
        },
        {
            "key": "parents",
            "title": "父母医疗与护理保障",
            "status": "attention" if parents and parent_nursing < len(parents) else "info",
            "finding": (
                f"医疗类 {parent_medical}/{len(parents)} 位，"
                f"护理类 {parent_nursing}/{len(parents)} 位"
                if parents
                else "家庭成员中未识别到父母"
            ),
            "basis": "“本次资料未见”不代表客户一定没有其他保单或社会保障。",
        },
        {
            "key": "cashflow",
            "title": "未来缴费安排",
            "status": "pending",
            "finding": (
                f"未来一年 {format_money(summary.get('next_year_premium'))}；"
                f"未来十年 {format_money(summary.get('future_ten_year_premium'))}"
            ),
            "basis": "是否形成缴费压力仍需补充家庭收入、负债和可支配现金流。",
        },
        {
            "key": "beneficiary",
            "title": "受益人信息完整度",
            "status": "info"
            if relevant_beneficiaries
            and len(known_beneficiaries) == len(relevant_beneficiaries)
            and not legal
            else "pending",
            "finding": (
                f"识别 {len(relevant_beneficiaries)} 项身价/意外责任："
                f"指定 {specified}，法定 {legal}，"
                f"未记录 {len(relevant_beneficiaries) - len(known_beneficiaries)}"
                if relevant_beneficiaries
                else "本次资料未形成可判断记录"
            ),
            "basis": "受益人安排涉及法律和家庭关系，应以保险公司最新登记为准。",
        },
        {
            "key": "quality",
            "title": "分析资料完整度",
            "status": "info" if policies and not sum(missing.values()) else "pending",
            "finding": (
                "主险名称、被保险人和日期均已识别"
                if policies and not sum(missing.values())
                else (
                    f"仍有 {sum(missing.values())} 个核心字段待确认"
                    if policies
                    else "本次没有可核对的保单明细"
                )
            ),
            "basis": "成员级保障额度仍有较多待确认项，当前不进行个性化保额达标评分。",
        },
    ]

    highlights: list[str] = []
    if len(members) >= 2 and all(member["policyCount"] for member in members):
        highlights.append(f"本次资料覆盖 {len(members)} 位家庭成员，每位成员均识别到至少一张保单。")
    if any(
        policy.get("applicant") == "本人" and policy.get("insured") != "本人" for policy in policies
    ):
        highlights.append("已识别到本人为其他成员投保的记录，家庭成员范围仍需核实。")
    protected_family = sum(
        1
        for member in members
        if member["coverage"]["critical"]["status"] in {"confirmed", "present"}
        and member["coverage"]["medical"]["status"] in {"confirmed", "present"}
    )
    if protected_family:
        highlights.append(f"{protected_family} 位家庭成员同时已见重疾类和医疗类保单。")
    if own and own["coverage"]["wealth"]["count"] > 0:
        highlights.append("客户本人已见年金、养老或两全类保单，可进一步核对长期领取现金流。")
    if own and own["coverage"]["nursing"]["count"] > 0:
        highlights.append("本人已见护理类保障，可进一步核对失能定义和给付方式。")
    if not highlights:
        highlights.append("已完成保单结构整理，建议先补齐待确认信息后再评估保障缺口。")

    role_requirements = {
        "客户本人": [
            ("medical", "P0", "医疗"),
            ("critical", "P1", "重疾"),
            ("life", "P1", "身故"),
            ("accident", "P2", "意外"),
        ],
        "配偶": [
            ("medical", "P1", "医疗"),
            ("critical", "P1", "重疾"),
            ("life", "P1", "身故"),
            ("accident", "P2", "意外"),
        ],
        "子女": [
            ("medical", "P0", "医疗"),
            ("critical", "P1", "重疾"),
            ("accident", "P2", "意外"),
            ("wealth", "P2", "教育/财富"),
        ],
        "父母": [("medical", "P1", "医疗"), ("nursing", "P2", "护理"), ("accident", "P2", "意外")],
    }
    member_attention: list[dict[str, Any]] = []
    priority_rank = {"P0": 0, "P1": 1, "P2": 2}
    for member in members:
        requirements = role_requirements.get(
            member["relation"], role_requirements.get("客户本人", [])
        )
        items: list[dict[str, str]] = []
        for key, priority, label in requirements:
            state = member["coverage"][key]
            if state["status"] == "not_seen":
                items.append(
                    {
                        "priority": priority,
                        "priorityLabel": PRIORITY_LABELS[priority],
                        "category": key,
                        "text": (
                            f"本次资料未见{label}类主险或附加险，建议先核对是否另有保单或团体保障。"
                        ),
                    }
                )
            elif state["status"] == "reported_zero":
                p = "P0" if key == "medical" else priority
                items.append(
                    {
                        "priority": p,
                        "priorityLabel": PRIORITY_LABELS[p],
                        "category": key,
                        "text": (
                            f"原报告{label}责任记为 0，待核实；"
                            f"本次按名称识别到 {state['count']} 张相关保单，"
                            "需核实汇总口径、合同及其他保障，不能认定没有该责任。"
                        ),
                    }
                )
            elif state["status"] == "present":
                p = "P2" if priority == "P2" else "P1"
                items.append(
                    {
                        "priority": p,
                        "priorityLabel": PRIORITY_LABELS[p],
                        "category": key,
                        "text": f"已见{label}相关保单，但保额或责任范围待确认。",
                    }
                )
        items.sort(key=lambda item: priority_rank[item["priority"]])
        member_attention.append(
            {
                "name": member["name"],
                "relation": member["relation"],
                "items": items[:3]
                or [
                    {
                        "priority": "P2",
                        "priorityLabel": PRIORITY_LABELS["P2"],
                        "category": "review",
                        "text": "建议随家庭结构和保单变化定期复核。",
                    }
                ],
            }
        )
    all_attention = [
        {**item, "member": member["name"]}
        for member in member_attention
        for item in member["items"]
    ]
    all_attention.sort(key=lambda item: priority_rank[item["priority"]])
    primary = all_attention[0] if all_attention else None

    for item in checklist:
        item["fact_status"] = "identified" if item["status"] == "info" else "needs_verification"
        item["assessment_status"] = "insufficient_information"
        item["rule_version"] = INSIGHT_VERSION
        item["field_refs"] = ["summary.coverage", "policies"]
    return {
        "version": INSIGHT_VERSION,
        "method": "按保单资料逐项整理，不评分、不判断保额够不够",
        "assessment": {
            "status": "insufficient_information",
            "family_roster_confirmed": bool(summary.get("family_roster_confirmed")),
            "as_of": summary.get("report_date"),
            "label": "资料不足，尚不能判断保障是否充足",
            "missing": [
                "完整家庭名单与已有保障",
                "客户家庭责任与财务需求",
                "合同及最新缴费续保记录",
            ],
        },
        "checklist": checklist,
        "highlights": highlights[:6],
        "memberAttention": member_attention,
        "primaryConcern": primary,
        "disclaimer": (
            f"资料时点：{summary.get('report_date') or '未识别，待确认'}。"
            "以上是已识别的保单事实，不代表保障已经够了；排序只是核对顺序，不是加保顺序。"
            "家庭成员、合同和财务情况核实前，不判断缺口，也不提供具体产品方案。"
        ),
    }


def _parse_amount_range(raw: Any) -> tuple[float | None, float | None]:
    text = str(raw or "").replace(",", "").replace("*", "").strip()
    if not text:
        return None, None
    nums = [float(val) for val in re.findall(r"\d+(?:\.\d+)?", text)]
    if not nums:
        return None, None
    if len(nums) == 1:
        return nums[0], nums[0]
    return min(nums[0], nums[1]), max(nums[0], nums[1])


def _format_wan_clean(amount: float | None) -> str:
    if amount is None:
        return "待核实"
    if abs(amount) >= 10_000:
        wan = f"{amount / 10_000:.2f}".rstrip("0").rstrip(".")
        return f"¥{wan}万"
    if abs(amount - round(amount)) < 0.005:
        return f"¥{amount:,.0f}"
    return f"¥{amount:,.2f}"


def _parse_simple_date(raw: Any) -> date | None:
    match = re.search(r"(20\d{2}|19\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", str(raw or ""))
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _is_short_term_annual(effective_raw: Any, expiry_raw: Any) -> bool:
    eff = _parse_simple_date(effective_raw)
    exp = _parse_simple_date(expiry_raw)
    if not eff or not exp:
        return False
    return 0 < (exp - eff).days <= 375


def _build_advisory_diagnosis(
    policies: list[dict[str, Any]],
    summary: dict[str, Any],
    schedule_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Deterministic 4-pillar client summary and 5-dimension advisor gap diagnosis."""
    coverage = summary.get("coverage") or {}
    death_low, death_high = _parse_amount_range(coverage.get("death"))
    ci_low, _ = _parse_amount_range(coverage.get("critical_illness"))
    med_low, _ = _parse_amount_range(coverage.get("medical"))
    survival_low, _ = _parse_amount_range(coverage.get("survival"))

    # Collect main + rider entries with parent policy context
    ci_entries: list[dict[str, Any]] = []
    medical_entries: list[dict[str, Any]] = []
    short_term_medical: list[dict[str, Any]] = []
    high_end_medical = False
    parent_owned: list[dict[str, Any]] = []
    self_legal_beneficiary: list[dict[str, Any]] = []
    all_legal_beneficiary: list[dict[str, Any]] = []
    wealth_policies: list[dict[str, Any]] = []

    high_end_keywords = ("特需", "高端", "国际部", "尊享", "臻爱", "传世", "环球")
    for pol in policies:
        pno = str(pol.get("policy_number") or "")
        insurer = str(pol.get("insurer") or "")
        pname = str(pol.get("product_name") or "")
        applicant = str(pol.get("applicant") or "")
        benef = str(pol.get("beneficiary_type") or "")
        eff = pol.get("effective_date")
        exp = pol.get("expiry_date")

        if applicant and applicant != "本人" and (
            "父母" in applicant or applicant not in {"本人", "待确认"}
        ):
            parent_owned.append(pol)

        if benef == "法定":
            all_legal_beneficiary.append(pol)
            if applicant == "本人":
                self_legal_beneficiary.append(pol)

        if classify_policy(pol) == "wealth":
            wealth_policies.append(pol)

        items_to_scan = [
            {
                "policy_number": pno,
                "insurer": insurer,
                "product_name": pname,
                "category": pol.get("category"),
                "effective_date": eff,
                "expiry_date": exp,
                "applicant": applicant,
                "is_rider": False,
            }
        ]
        for rider in pol.get("riders") or []:
            items_to_scan.append(
                {
                    "policy_number": pno,
                    "insurer": insurer,
                    "product_name": str(rider.get("product_name") or ""),
                    "category": rider.get("category"),
                    "effective_date": rider.get("effective_date") or eff,
                    "expiry_date": rider.get("expiry_date") or exp,
                    "applicant": applicant,
                    "is_rider": True,
                }
            )

        for entry in items_to_scan:
            cat_key = classify_policy(entry)
            name = entry["product_name"]
            if cat_key == "critical" or "重疾" in name or "重大疾病" in name:
                if "豁免" not in name:
                    ci_entries.append(entry)
            if cat_key == "medical" or "医疗" in name:
                medical_entries.append(entry)
                if _is_short_term_annual(entry["effective_date"], entry["expiry_date"]):
                    short_term_medical.append(entry)
                if any(kw in name for kw in high_end_keywords):
                    high_end_medical = True

    accelerated_ci = [item for item in ci_entries if "提前给付" in item["product_name"]]
    legacy_ci = []
    for item in ci_entries:
        eff_date = _parse_simple_date(item.get("effective_date"))
        if eff_date and eff_date < date(2021, 2, 1):
            legacy_ci.append(item)

    # 1. Four-Pillar Client Summary Cards
    # Pillar 1: Critical Illness
    ci_notes: list[str] = []
    if ci_low is not None:
        if ci_low < 500_000:
            ci_notes.append("低于常见 50 万起配参考线，建议对照 3～5 年收入评估提额")
        else:
            ci_notes.append("已有基础重疾保额，建议结合收入与康复支出复核是否充足")
    else:
        ci_notes.append("原件未汇总重疾额度，需逐单核对")
    if accelerated_ci:
        ci_notes.append(
            f"其中 {len(accelerated_ci)} 项为「提前给付型」，理赔重疾后主险身故保额同步减少"
        )
    if legacy_ci:
        years = sorted({str(i["effective_date"])[:4] for i in legacy_ci if i.get("effective_date")})
        ci_notes.append(f"含 {'/'.join(years)} 年旧条款重疾，建议核对轻中症与多次赔付范围")
    ci_status = (
        "urgent"
        if ci_low is None or ci_low < 300_000
        else "attention"
        if ci_low < 500_000 or accelerated_ci or legacy_ci
        else "good"
    )

    # Pillar 2: Medical
    med_policy_count = len({item["policy_number"] for item in medical_entries})
    med_notes: list[str] = []
    if med_low is not None:
        med_notes.append(f"涉及 {med_policy_count} 张保单的医疗责任")
    else:
        med_notes.append("本次资料未见明确医疗额度，建议优先补齐")
    if short_term_medical:
        st_count = len({i["policy_number"] for i in short_term_medical})
        med_notes.append(f"含 {st_count} 张一年期医疗险，需盯紧续保与停售风险")
    if not high_end_medical and medical_entries:
        med_notes.append("以普通部医疗为主，未见特需/中高端病房层级")
    med_status = (
        "urgent"
        if not medical_entries
        else "attention"
        if short_term_medical or med_policy_count >= 2 or not high_end_medical
        else "good"
    )

    # Pillar 3: Life & Accident
    life_value = _format_wan_clean(death_low)
    life_notes: list[str] = []
    if death_low is not None and death_high is not None and death_high >= death_low * 1.8:
        life_value = f"疾病 {_format_wan_clean(death_low)}"
        life_notes.append(
            f"原报告峰值 {_format_wan_clean(death_high)} 含航空/轨道等意外叠加，非疾病身故保额"
        )
    elif death_low is not None:
        life_notes.append("建议对照家庭房贷、负债与子女抚养周期评估是否足额")
    else:
        life_notes.append("未识别到身故保额汇总，需结合家庭责任核对")
    if coverage.get("waiver") == "是":
        life_notes.append("已含保费豁免责任（具体触发条件以条款为准）")
    life_status = (
        "urgent"
        if death_low is None or death_low < 300_000
        else "attention"
        if (death_high and death_low and death_high >= death_low * 1.8) or death_low < 1_000_000
        else "good"
    )

    # Pillar 4: Cashflow & Long-term Reserve
    next_year = summary.get("next_year_premium")
    peak_month = max(
        schedule_rows, key=lambda r: float(r.get("amount") or 0), default=None
    )
    peak_amt = float(peak_month.get("amount") or 0) if peak_month else 0.0
    cf_notes: list[str] = []
    if peak_month and peak_amt > 0 and next_year and peak_amt / float(next_year) >= 0.5:
        cf_notes.append(f"交费集中在 {peak_month['month']}（{_format_wan_clean(peak_amt)}）")
    if survival_low and survival_low > 0:
        cf_notes.append(f"原报告列示生存金责任 {_format_wan_clean(survival_low)}")
    if wealth_policies:
        cf_notes.append(f"含 {len(wealth_policies)} 张两全/年金类保单，建议核对领取节奏与归属")
    if not cf_notes:
        cf_notes.append("建议结合家庭年收入与未来 10 年交费计划定期复核")
    cf_status = (
        "attention"
        if (peak_month and next_year and peak_amt / float(next_year) >= 0.7)
        else "good"
    )

    four_pillars = [
        {
            "key": "critical",
            "title": "大病 / 重疾防线",
            "value": _format_wan_clean(ci_low),
            "status": ci_status,
            "statusLabel": {"urgent": "优先补齐", "attention": "建议提额/升级", "good": "已有基础"}[
                ci_status
            ],
            "summary": "；".join(ci_notes[:2]),
        },
        {
            "key": "medical",
            "title": "看病 / 医疗防线",
            "value": _format_wan_clean(med_low),
            "status": med_status,
            "statusLabel": {"urgent": "优先补齐", "attention": "关注续保/层级", "good": "已有基础"}[
                med_status
            ],
            "summary": "；".join(med_notes[:2]),
        },
        {
            "key": "life_accident",
            "title": "身价 / 意外防线",
            "value": life_value,
            "status": life_status,
            "statusLabel": {"urgent": "优先核对", "attention": "拆解真假身价", "good": "已有基础"}[
                life_status
            ],
            "summary": "；".join(life_notes[:2]),
        },
        {
            "key": "cashflow",
            "title": "未来缴费 / 储备",
            "value": f"年缴 {_format_wan_clean(next_year)}" if next_year is not None else "待核实",
            "status": cf_status,
            "statusLabel": {"attention": "缴费集中提醒", "good": "结构清晰"}[cf_status],
            "summary": "；".join(cf_notes[:2]),
        },
    ]

    # 2. Five-Dimension Actionable Gap & Service Findings
    gap_findings: list[dict[str, Any]] = []

    if death_low is not None and death_high is not None and death_high >= death_low * 1.8:
        gap_findings.append(
            {
                "key": "life_illusion",
                "priority": "P0",
                "priorityLabel": "核心认知差",
                "title": "身故保障拆解：疾病身故基础额与特定意外峰值落差大",
                "clientSummary": (
                    f"原报告身故最高显示 {_format_wan_clean(death_high)}，"
                    "但其中包含航空/轨道等特定交通意外叠加；"
                    f"真正发生疾病身故时的基础保额约为 {_format_wan_clean(death_low)}。"
                ),
                "clientAction": (
                    "建议结合家庭房贷、负债与未来 5～10 年家庭生活开支，"
                    "核对基础身故保障是否足够覆盖家庭责任。"
                ),
                "advisorAction": (
                    "面谈时先用这组数据破除「已有几百万身价」的误解，"
                    "对照家庭负债与收入责任评估定寿/终身寿险缺口。"
                ),
            }
        )

    if ci_low is None or ci_low < 500_000 or accelerated_ci or legacy_ci:
        ci_detail_parts: list[str] = []
        if ci_low is not None:
            ci_detail_parts.append(f"当前重疾汇总保额 {_format_wan_clean(ci_low)}")
        if accelerated_ci:
            short_names = []
            for item in accelerated_ci:
                clean_name = item["product_name"].replace("提前给付重大疾病保险", "重疾")
                short_names.append(clean_name[:14])
            names = "、".join(dict.fromkeys(short_names))
            ci_detail_parts.append(
                f"且 {len(accelerated_ci)} 项为「提前给付型」（{names}），"
                "赔付重疾后主险身故保额同步扣减"
            )
        if legacy_ci:
            years = sorted(
                {str(i["effective_date"])[:4] for i in legacy_ci if i.get("effective_date")}
            )
            ci_detail_parts.append(
                f"含 {'/'.join(years)} 年投保的早年重疾条款，需核对轻中症与多次赔付范围"
            )
        gap_findings.append(
            {
                "key": "critical_gap",
                "priority": "P0" if (ci_low is None or ci_low < 500_000) else "P1",
                "priorityLabel": "重点缺口",
                "title": "重疾保额、提前给付扣减与老条款升级空间",
                "clientSummary": "；".join(ci_detail_parts) + "。",
                "clientAction": (
                    "建议按家庭年收入 3～5 倍评估大病康复与收入补偿需求，"
                    "结合合同核对轻中症与多次赔付覆盖，适时补充独立给付重疾。"
                ),
                "advisorAction": (
                    "按年收入 3～5 倍测算收入损失缺口，"
                    "重点沟通独立给付或多次赔付的新规重疾补充方案。"
                ),
            }
        )

    if short_term_medical or med_policy_count >= 2 or not high_end_medical:
        med_parts: list[str] = []
        if med_policy_count >= 2:
            med_parts.append(
                f"名下医疗责任分散在 {med_policy_count} 张保单中，存在同类普通医疗重叠或衔接问题"
            )
        if short_term_medical:
            exp_months = sorted(
                {
                    str(i["expiry_date"])[:7]
                    for i in short_term_medical
                    if i.get("expiry_date") and str(i["expiry_date"])[:4].isdigit()
                }
            )
            month_hint = f"（满期集中在 {'、'.join(exp_months[:3])}）" if exp_months else ""
            st_count = len({i["policy_number"] for i in short_term_medical})
            med_parts.append(
                f"含 {st_count} 张一年期医疗险{month_hint}，需核对是否保证续保及停售风险"
            )
        if not high_end_medical and medical_entries:
            med_parts.append("目前以公立普通部为主，未见特需/国际部/中高端医疗层级")
        if med_parts:
            gap_findings.append(
                {
                    "key": "medical_upgrade",
                    "priority": "P0" if short_term_medical else "P1",
                    "priorityLabel": "续保与升级",
                    "title": "医疗险续保稳定性、重复配置与就医层级升级",
                    "clientSummary": "；".join(med_parts) + "。",
                    "clientAction": (
                        "建议逐单核对保证续保条款与免赔额，精简重复的一年期小额医疗，"
                        "并结合就医体验需求评估长期保证续保或特需/中高端医疗。"
                    ),
                    "advisorAction": (
                        "逐单核对保证续保条款与免赔额，帮客户去掉重复低效的短期医疗，"
                        "切入长期保证续保或中高端医疗升级。"
                    ),
                }
            )

    if len(parent_owned) >= 2 and len(policies) > 0 and len(parent_owned) / len(policies) >= 0.4:
        gap_findings.append(
            {
                "key": "applicant_control",
                "priority": "P1",
                "priorityLabel": "保单权属",
                "title": f"{len(parent_owned)}/{len(policies)} 张保单由父母/他人投保，建议梳理权属",
                "clientSummary": (
                    f"本次列示保单中有 {len(parent_owned)} 张投保人为父母或他人"
                    "（原件未披露其已交保费与现金价值），"
                    "保单退保权、满期金领取权与投保人豁免均与投保人直接相关。"
                ),
                "clientAction": (
                    "建议与家人核对老保单的缴费状态、满期领取归属及投保人变更需求，"
                    "同时逐步完善由本人掌握控制权的核心保障。"
                ),
                "advisorAction": (
                    "引导客户与家人梳理老保单归属与投保人变更安排，"
                    "同时建立由本人掌握控制权的核心保障底座。"
                ),
            }
        )

    if self_legal_beneficiary or all_legal_beneficiary:
        target_list = self_legal_beneficiary or all_legal_beneficiary
        sample_names = "、".join(
            f"{p.get('insurer') or ''} {p.get('policy_number')}"
            for p in target_list[:3]
        )
        scope_label = "本人投保的" if self_legal_beneficiary else "有效保单中的"
        gap_findings.append(
            {
                "key": "beneficiary_service",
                "priority": "P1",
                "priorityLabel": "保全服务",
                "title": f"{len(target_list)} 张保单身故受益人为「法定」，建议改为「指定」",
                "clientSummary": (
                    f"{scope_label} {len(target_list)} 张保单（{sample_names}）"
                    "身故受益人登记为「法定」，理赔时需所有法定继承人共同配合公证与领款，"
                    "流程较繁琐。"
                ),
                "clientAction": (
                    "建议及时通过保险公司官方渠道办理「指定身故受益人」保全变更，"
                    "理赔流程更清晰顺畅（顾问可免费协助办理）。"
                ),
                "advisorAction": (
                    "无压力面谈切入点：以「免费协助将法定受益人改为指定受益人」邀约见面，"
                    "现场展开整份保单检视。"
                ),
            }
        )

    if peak_month and next_year and peak_amt / float(next_year) >= 0.7:
        gap_findings.append(
            {
                "key": "cashflow_concentration",
                "priority": "P2",
                "priorityLabel": "现金流提醒",
                "title": f"缴费高度集中在 {peak_month['month']}（{_format_wan_clean(peak_amt)}）",
                "clientSummary": (
                    f"未来一年预计待交 {_format_wan_clean(next_year)}，"
                    f"其中超过 70% 集中在 {peak_month['month']} 扣款。"
                ),
                "clientAction": (
                    f"建议在 {peak_month['month']} 前 30 天检查扣款银行卡余额；"
                    "后续如新增配置，可错开该月平滑全年现金流。"
                ),
                "advisorAction": (
                    f"提前 30 天提醒客户预留扣款账户资金；"
                    f"后续新增配置时可错开 {peak_month['month']} 缴费高峰。"
                ),
            }
        )

    return {
        "fourPillars": four_pillars,
        "gapFindings": gap_findings,
        "stats": {
            "totalPolicies": len(policies),
            "parentOwnedCount": len(parent_owned),
            "selfLegalBeneficiaryCount": len(self_legal_beneficiary),
            "shortTermMedicalCount": len({i["policy_number"] for i in short_term_medical}),
            "acceleratedCriticalCount": len(accelerated_ci),
            "legacyCriticalCount": len(legacy_ci),
        },
        "boundaryNote": (
            "以上诊断仅基于原件已识别的客观保单数据与通用家庭保障检视维度，"
            "不构成收益承诺或强制投保建议；具体保障范围、等待期、病房层级与理赔标准"
            "请以正式保险合同原文为准。"
        ),
    }


def build_report_view(data: dict[str, Any]) -> dict[str, Any]:
    policies = [dict(policy) for policy in data.get("policies") or []]
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    member_categories: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    member_policies: dict[str, list[dict[str, Any]]] = defaultdict(list)

    missing = {"product": 0, "insured": 0, "effectiveDate": 0, "expiryDate": 0}
    for policy in policies:
        category_key = classify_policy(policy)
        policy["report_category"] = category_key
        grouped[category_key].append(policy)
        member = str(policy.get("insured") or "被保险人待确认")
        for member_category in _policy_category_keys(policy) or {category_key}:
            member_categories[member][member_category] += 1
        member_policies[member].append(policy)
        missing["product"] += int(not policy.get("product_name"))
        missing["insured"] += int(not policy.get("insured"))
        missing["effectiveDate"] += int(not policy.get("effective_date"))
        missing["expiryDate"] += int(not policy.get("expiry_date"))

    categories = []
    for key, label, description, color in CATEGORY_META:
        items = grouped.get(key, [])
        if not items:
            continue
        categories.append(
            {
                "key": key,
                "label": label,
                "description": description,
                "color": color,
                "count": len(items),
                "memberCount": len({item.get("insured") or "待确认" for item in items}),
                "totalPaid": sum_money([item.get("total_paid") for item in items]),
                "cashValue": sum_money([item.get("cash_value") for item in items]),
                "policies": items,
            }
        )

    summary = data.get("summary") or {}
    for name in summary.get("household_members") or []:
        member_policies.setdefault(name, [])
    summary_coverage = summary.get("coverage") or {}
    members = []
    for name in sorted(member_policies, key=_member_sort_key):
        relation, _, masked_name = name.partition("-")
        counts = member_categories[name]
        normalized_relation = (
            relation if masked_name else "客户本人" if name == "本人" else relation
        )
        members.append(
            {
                "name": name,
                "relation": normalized_relation,
                "displayName": masked_name or name,
                "policyCount": len(member_policies[name]),
                "categories": {key: counts.get(key, 0) for key, *_ in CATEGORY_META},
                "coverage": {
                    key: _coverage_state(key, counts.get(key, 0), summary_coverage, name == "本人")
                    for key, *_ in CATEGORY_META
                    if key != "other"
                },
                "totalPaid": sum_money([item.get("total_paid") for item in member_policies[name]]),
                "cashValue": sum_money([item.get("cash_value") for item in member_policies[name]]),
            }
        )

    coverage = summary_coverage
    coverage_rows = [
        {
            "key": key,
            "label": label,
            "value": "待核实" if coverage[key] in (None, "") else coverage[key],
        }
        for key, label in COVERAGE_META
        if key in coverage
    ]
    allocation_cards = []
    for item in EDUCATION_CARDS:
        covered = sum(
            member["coverage"][item["key"]]["status"] in {"confirmed", "present"}
            for member in members
        )
        pending = sum(
            member["coverage"][item["key"]]["status"] == "reported_zero" for member in members
        )
        account, purpose = ALLOCATION_META[item["key"]]
        allocation_cards.append(
            {
                "key": item["key"],
                "label": item["label"],
                "account": account,
                "purpose": purpose,
                "evidence": (
                    f"{covered}/{len(members)} 位成员已见相关保单"
                    if members
                    else "本次资料未识别到家庭成员"
                ),
                "pending": pending,
                "reviewFocus": item["verify"],
                "status": "present" if covered else "not_seen",
            }
        )
    schedule_rows = []
    for item in data.get("schedules") or []:
        numbers = list(dict.fromkeys(item.get("policy_numbers") or []))
        schedule_rows.append(
            {
                "month": item.get("month") or "月份待确认",
                "amount": item.get("amount"),
                "policyCount": len(numbers),
                "policyNumbers": numbers,
                "lineItems": list(item.get("line_items") or []),
                "lineItemsComplete": bool(item.get("line_items_complete")),
                "calculatedAmount": item.get("calculated_amount"),
                "difference": item.get("difference"),
                "sourcePages": list(item.get("source_pages") or []),
            }
        )

    insights = _build_insights(members, policies, summary, missing)
    advisory = _build_advisory_diagnosis(policies, summary, schedule_rows)
    top_items = [
        {
            "member": finding["priorityLabel"],
            "priority": finding["priority"],
            "priorityLabel": finding["priorityLabel"],
            "title": finding["title"],
            "text": finding["clientSummary"],
            "advisorAction": finding["advisorAction"],
        }
        for finding in advisory["gapFindings"]
    ]
    if len(top_items) < 3:
        fallback_items = [
            {
                "member": member["name"],
                "priority": item["priority"],
                "priorityLabel": item.get("priorityLabel")
                or PRIORITY_LABELS.get(item["priority"], "再确认"),
                "text": item["text"],
            }
            for member in insights["memberAttention"]
            for item in member["items"]
        ]
        rank_map = {"P0": 0, "P1": 1, "P2": 2}
        fallback_items.sort(key=lambda entry: rank_map.get(entry["priority"], 9))
        top_items.extend(fallback_items)
    sections = [
        {"number": "一", "key": "overview", "title": "一页看懂与四大保障全景"},
        {"number": "二", "key": "matrix", "title": "家庭成员 × 险种矩阵"},
        {"number": "三", "key": "cashflow", "title": "未来缴费与家庭现金流"},
        {"number": "四", "key": "insights", "title": "保障缺口诊断与长期资金说明"},
        {"number": "五", "key": "details", "title": "分类保单明细表（含附加险）"},
        {"number": "六", "key": "appendix", "title": "附录：险种功能与核对说明"},
    ]
    return {
        "categories": categories,
        "members": members,
        "matrixCategoryKeys": [key for key, *_ in CATEGORY_META if key != "other"],
        "matrixCategoryLabels": {key: label for key, label, *_ in CATEGORY_META if key != "other"},
        "coverageRows": coverage_rows,
        "scheduleRows": schedule_rows,
        "annualRows": list(summary.get("annual_premiums") or []),
        "educationCards": EDUCATION_CARDS,
        "allocationCards": allocation_cards,
        "rateContext": RATE_CONTEXT,
        "insights": insights,
        "advisoryDiagnosis": advisory,
        "sections": sections,
        "executiveSummary": {
            "topItems": top_items[:3],
            "reportDate": summary.get("report_date") or "待确认",
            "policyCount": summary.get("policy_count"),
        },
        "dataQuality": missing,
        "classificationNote": (
            "险种结构按主险名称和类别归类；家庭矩阵同时扫描附加险。存在相关保单不代表保障额度充足。"
        ),
        "valueNote": (
            "金额按当前审核数据呈现；原报告概览与主险明细可能存在口径差异。"
            "待核实项不按零处理，也不据累计保费判断家庭资产。"
        ),
    }
