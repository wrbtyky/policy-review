export const CATEGORY_META = [
  {key: "critical", label: "重疾险", description: "重大疾病与疾病保障", color: "#8B1E3F"},
  {key: "medical", label: "医疗险", description: "医疗费用与住院保障", color: "#2878B5"},
  {key: "life", label: "人寿险", description: "身故与定期寿险", color: "#223B67"},
  {key: "accident", label: "意外险", description: "意外伤害保障", color: "#E47A21"},
  {key: "wealth", label: "财富险", description: "年金、养老、教育与两全", color: "#B68B2E"},
  {key: "nursing", label: "护理险", description: "失能与护理保障", color: "#7652B5"},
  {key: "other", label: "其他", description: "暂未归入六大类", color: "#667085"},
] as const;

export type PolicyRow = PolicyRecord & {report_category?: string};

export function classifyPolicy(policy: PolicyRow) {
  const text = [policy.category, policy.product_name, policy.main_or_rider].filter(Boolean).join(" ");
  if (text.includes("护理")) return "nursing";
  if (["医疗", "住院", "特药", "质子"].some((value) => text.includes(value))) return "medical";
  if (["重大疾病", "重疾", "疾病保险", "防癌"].some((value) => text.includes(value))) return "critical";
  if (text.includes("意外")) return "accident";
  if (["年金", "养老", "教育", "两全", "分红", "财富"].some((value) => text.includes(value))) return "wealth";
  if (["寿险", "长寿", "身故"].some((value) => text.includes(value))) return "life";
  return "other";
}

function memberRank(name: string) {
  const relation = name.split("-", 1)[0];
  return ({本人: 0, 配偶: 1, 子女: 2, 父母: 3} as Record<string, number>)[relation] ?? 9;
}

export function buildReportView(policies: PolicyRow[]) {
  const grouped = new Map<string, PolicyRow[]>();
  const members = new Map<string, {policies: PolicyRow[]; categories: Record<string, number>}>();
  policies.forEach((source) => {
    const policy: PolicyRow = {...source, report_category: classifyPolicy(source)};
    const category = policy.report_category || "other";
    grouped.set(category, [...(grouped.get(category) || []), policy]);
    const memberName = policy.insured || "被保险人待确认";
    const member = members.get(memberName) || {policies: [], categories: {}};
    member.policies.push(policy);
    member.categories[category] = (member.categories[category] || 0) + 1;
    members.set(memberName, member);
  });
  return {
    categories: CATEGORY_META.filter((meta) => grouped.has(meta.key)).map((meta) => ({
      ...meta,
      policies: grouped.get(meta.key) || [],
      count: grouped.get(meta.key)?.length || 0,
      memberCount: new Set((grouped.get(meta.key) || []).map((policy) => policy.insured || "待确认")).size,
    })),
    members: [...members.entries()]
      .sort(([a], [b]) => memberRank(a) - memberRank(b) || a.localeCompare(b, "zh-CN"))
      .map(([name, value]) => ({name, ...value, policyCount: value.policies.length})),
    matrixCategories: CATEGORY_META.filter((meta) => meta.key !== "other"),
  };
}
import type {PolicyRecord} from "./types";
