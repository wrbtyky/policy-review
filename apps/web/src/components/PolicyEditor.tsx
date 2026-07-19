import {useEffect, useMemo, useState} from "react";
import type {PolicyRecord, Review} from "../types";

type Props = {
  review: Review;
  saving: boolean;
  onSave: (policies: PolicyRecord[]) => Promise<void>;
};

const textFields: Array<{key: keyof PolicyRecord; label: string; placeholder?: string}> = [
  {key: "product_name", label: "产品名称"},
  {key: "applicant", label: "投保人"},
  {key: "insured", label: "被保险人"},
  {key: "effective_date", label: "生效日期", placeholder: "YYYY-MM-DD"},
  {key: "expiry_date", label: "到期日", placeholder: "YYYY-MM-DD 或终身"},
  {key: "payment_period", label: "缴费期", placeholder: "例如：20年"},
];

const amountFields: Array<{key: "total_paid" | "cash_value" | "account_value"; label: string}> = [
  {key: "total_paid", label: "累计已交"},
  {key: "cash_value", label: "现金价值"},
  {key: "account_value", label: "账户价值"},
];

function editablePolicies(policies: PolicyRecord[]): PolicyRecord[] {
  return policies.map((policy) => ({
    ...policy,
    coverage_details: policy.coverage_details
      ?? policy.riders?.map((rider) => rider.product_name).filter(Boolean).join("；")
      ?? "",
  }));
}

export default function PolicyEditor({review, saving, onSave}: Props) {
  const [policies, setPolicies] = useState(() => editablePolicies(review.policies));
  useEffect(() => setPolicies(editablePolicies(review.policies)), [review.id, review.revision, review.policies]);

  const changed = useMemo(
    () => JSON.stringify(policies) !== JSON.stringify(editablePolicies(review.policies)),
    [policies, review.policies],
  );

  function patchPolicy(index: number, patch: Partial<PolicyRecord>) {
    setPolicies((current) => current.map((policy, policyIndex) => (
      policyIndex === index ? {...policy, ...patch, review_state: "edited"} : policy
    )));
  }

  return <section className="policy-editor" aria-labelledby="policy-editor-title">
    <div className="policy-editor-heading">
      <div><span className="eyebrow">MANUAL VERIFICATION</span><h3 id="policy-editor-title">逐保单校验</h3></div>
      <p>修改后先保存并重新计算汇总，再确认正式快照。保单号只用于定位，不能在这里修改。</p>
    </div>
    <div className="policy-editor-list">
      {policies.map((policy, index) => <details key={`${policy.policy_number}-${index}`} open={index === 0}>
        <summary><span>{index + 1}</span><b>{policy.product_name || "产品名称待确认"}</b><code>{policy.policy_number}</code></summary>
        <div className="policy-editor-grid">
          {textFields.map((field) => <label key={String(field.key)}>{field.label}
            <input
              value={String(policy[field.key] ?? "")}
              placeholder={field.placeholder}
              onChange={(event) => patchPolicy(index, {[field.key]: event.target.value || null})}
            />
          </label>)}
          <label className="coverage-editor">保障内容
            <textarea
              rows={3}
              value={policy.coverage_details || ""}
              placeholder="填写主险或附加险保障责任摘要；请以原报告为准"
              onChange={(event) => patchPolicy(index, {coverage_details: event.target.value || null})}
            />
          </label>
          {amountFields.map((field) => <label key={field.key}>{field.label}
            <input
              type="number"
              min="0"
              step="0.01"
              inputMode="decimal"
              value={Number(policy[field.key] ?? 0)}
              onChange={(event) => patchPolicy(index, {[field.key]: Math.max(0, Number(event.target.value) || 0)})}
            />
          </label>)}
        </div>
      </details>)}
    </div>
    <div className="policy-editor-actions">
      <span>{changed ? "有尚未保存的修改" : "当前校验内容已保存"}</span>
      <button disabled={!changed || saving} onClick={() => onSave(policies)}>{saving ? "正在保存并重算…" : "保存全部修改并重新计算"}</button>
    </div>
  </section>;
}
