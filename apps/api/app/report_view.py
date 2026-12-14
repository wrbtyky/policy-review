from __future__ import annotations

import re
from collections import defaultdict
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
    top_items = [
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
    top_items.sort(key=lambda entry: rank_map.get(entry["priority"], 9))
    sections = [
        {"number": "一", "key": "overview", "title": "一页看懂与保单结构"},
        {"number": "二", "key": "matrix", "title": "家庭成员 × 险种矩阵"},
        {"number": "三", "key": "cashflow", "title": "未来缴费与家庭现金流"},
        {"number": "四", "key": "insights", "title": "家庭保障状况梳理与长期资金说明"},
        {"number": "五", "key": "details", "title": "分类保单明细表"},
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
