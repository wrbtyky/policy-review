import {useEffect, useMemo, useState} from "react";
import type {PolicyRecord, Review, ReviewSummary, SourceTarget} from "../types";

type Props = {
  review: Review;
  saving: boolean;
  onSave: (policies: PolicyRecord[], context?: Partial<ReviewSummary>) => Promise<void>;
  onInspectSource?: (target: SourceTarget) => void;
};

const textFields: Array<{key: keyof PolicyRecord; label: string; placeholder?: string}> = [
  {key: "product_name", label: "产品名称"},
  {key: "applicant", label: "投保人"},
  {key: "insured", label: "被保险人"},
  {key: "effective_date", label: "生效日期", placeholder: "YYYY-MM-DD"},
  {key: "expiry_date", label: "到期日", placeholder: "YYYY-MM-DD 或终身"},
  {key: "payment_period", label: "缴费期", placeholder: "例如：20年"},
  {key: "payment_frequency", label: "缴费频率", placeholder: "例如：年交"},
];

const amountFields: Array<{key: "total_paid" | "cash_value" | "account_value"; label: string}> = [
  {key: "total_paid", label: "累计已交"},
  {key: "cash_value", label: "现金价值"},
  {key: "account_value", label: "账户价值"},
];

function editablePolicies(policies: PolicyRecord[]): PolicyRecord[] {
  return policies.map((policy) => ({
    ...policy,
    coverage_details: policy.coverage_details ?? "",
  }));
}

export default function PolicyEditor({review, saving, onSave, onInspectSource}: Props) {
  const [policies, setPolicies] = useState(() => editablePolicies(review.policies));
  const [onlyPending, setOnlyPending] = useState(false);
  const [roster, setRoster] = useState((review.summary.household_members || []).join("\n"));
  const [rosterConfirmed, setRosterConfirmed] = useState(Boolean(review.summary.family_roster_confirmed));
  useEffect(() => setPolicies(editablePolicies(review.policies)), [review.id, review.revision, review.policies]);
  useEffect(() => {
    setRoster((review.summary.household_members || []).join("\n"));
    setRosterConfirmed(Boolean(review.summary.family_roster_confirmed));
  }, [review.id, review.revision, review.summary]);

  const changed = useMemo(
    () => JSON.stringify(policies) !== JSON.stringify(editablePolicies(review.policies))
      || roster !== (review.summary.household_members || []).join("\n")
      || rosterConfirmed !== Boolean(review.summary.family_roster_confirmed),
    [policies, review.policies, roster, rosterConfirmed, review.summary],
  );
  useEffect(() => {
    const guard = (event: BeforeUnloadEvent) => { if (changed) { event.preventDefault(); event.returnValue = ""; } };
    window.addEventListener("beforeunload", guard);
    return () => window.removeEventListener("beforeunload", guard);
  }, [changed]);

  function source(policy: PolicyRecord, key?: string, label = "保单原文") {
    const evidence = key ? policy.field_evidence?.[key]?.[0] : undefined;
    onInspectSource?.({
      source_file_id: evidence?.source_file_id || policy.source_file_id,
      page: evidence?.page || policy.source_pages?.[0] || 1, label, bbox: evidence?.bbox,
    });
  }

  function patchPolicy(index: number, patch: Partial<PolicyRecord>) {
    setPolicies((current) => current.map((policy, policyIndex) => (
      policyIndex === index ? {...policy, ...patch, review_state: "edited"} : policy
    )));
  }

  return <section className="policy-editor" aria-labelledby="policy-editor-title">
    <div className="policy-editor-heading">
      <div><h3 id="policy-editor-title">逐保单校验</h3></div>
      <p>修改后先保存并重新计算汇总，再确认正式快照。保单号只用于定位，不能在这里修改。</p>
    </div>
    <div className="family-context-editor">
      <label>补充未列入保单的家庭成员（每行一位，可只填称谓）
        <textarea rows={2} value={roster} onChange={(event) => {setRoster(event.target.value); setRosterConfirmed(false);}} placeholder="例如：配偶、子女-甲；不要求填写真实姓名" />
      </label>
      <label className="inline-checkbox"><input type="checkbox" checked={rosterConfirmed} onChange={(event) => setRosterConfirmed(event.target.checked)} />已向客户核对家庭成员名单；这不代表已核实全部保障或保障足额</label>
    </div>
    <label className="inline-checkbox"><input type="checkbox" checked={onlyPending} onChange={(event) => setOnlyPending(event.target.checked)} />只看缺少产品名、被保险人或日期的保单</label>
    <div className="policy-editor-list">
      {policies.map((policy, index) => (onlyPending && policy.product_name && policy.insured && policy.effective_date && policy.expiry_date) ? null : <details key={`${policy.policy_number}-${index}`} open={index === 0}>
        <summary><span>{index + 1}</span><b>{policy.product_name || "产品名称待确认"}</b><code>{policy.policy_number}</code></summary>
        <p className="policy-source-note">{(policy.source_pages || []).map((page) => `来源 P${page}`).join("、") || "来源页码待核实"} · {policy.review_state === "edited" ? "人工修改" : "自动识别，需对照"}
          {onInspectSource && <button type="button" onClick={() => source(policy)}>查看原文</button>}
        </p>
        <div className="policy-editor-grid">
          {textFields.map((field) => <div className="policy-field" key={String(field.key)}>
            <div className="policy-field-heading"><label htmlFor={`policy-${index}-${String(field.key)}`}>{field.label}</label>
              {onInspectSource && <button type="button" className="field-source-button" aria-label={`查看${field.label}原文`} onClick={() => source(policy, String(field.key), field.label)}>原文</button>}
            </div>
            <input
              id={`policy-${index}-${String(field.key)}`}
              value={String(policy[field.key] ?? "")}
              placeholder={field.placeholder}
              onChange={(event) => patchPolicy(index, {[field.key]: event.target.value || null})}
            />
          </div>)}
          <label className="coverage-editor">保障内容
            <textarea
              rows={3}
              value={policy.coverage_details || ""}
              placeholder="仅填写已核对的责任及来源；附加险名称不等于完整保障内容"
              onChange={(event) => patchPolicy(index, {coverage_details: event.target.value || null})}
            />
          </label>
          {amountFields.map((field) => <label key={field.key}>{field.label}
            <input
              type="number"
              min="0"
              step="0.01"
              inputMode="decimal"
              value={policy[field.key] ?? ""}
              placeholder="未取得；不是 0"
              onChange={(event) => patchPolicy(index, {[field.key]: event.target.value === "" ? null : Number(event.target.value)})}
            />
          </label>)}
        </div>
      </details>)}
    </div>
    <div className="policy-editor-actions">
      <span>{changed ? "有尚未保存的修改" : "当前校验内容已保存"}</span>
      <button disabled={!changed || saving} onClick={() => onSave(policies, {
        household_members: [...new Set(roster.split(/\n/).map((name) => name.trim()).filter(Boolean))],
        family_roster_confirmed: rosterConfirmed,
      })}>{saving ? "正在保存并重算…" : "保存全部修改并重新计算"}</button>
    </div>
  </section>;
}
