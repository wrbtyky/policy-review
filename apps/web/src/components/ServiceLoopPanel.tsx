import {FormEvent, useEffect, useState} from "react";
import {api} from "../api";
import {money} from "../currency";
import type {Review} from "../types";

type DeadlineItem = {
  id: string;
  customerId: string;
  customerName?: string | null;
  policyNumber?: string | null;
  deadlineType: string;
  title: string;
  dueDate: string;
  daysLeft: number;
  overdue: boolean;
  status: "pending" | "notified" | "client_confirmed" | "completed";
  notes?: string | null;
  evidenceNote?: string | null;
};

type ReviewDiff = {
  hasPrevious: boolean;
  previousReportDate?: string | null;
  addedPolicies: Array<{policyNumber: string; productName: string; insured: string}>;
  removedPolicies: Array<{policyNumber: string; productName: string; insured: string}>;
  changedPolicies: Array<{
    policyNumber: string;
    productName: string;
    changes: Array<{field: string; label: string; before: unknown; after: unknown}>;
  }>;
  summaryDeltas: Record<string, number | null>;
};

type GroupSummary = {
  hasGroupPolicies: boolean;
  count: number;
  policies: Array<{
    policyNumber: string;
    productName: string;
    insurer: string;
    expiryDate: string;
    daysUntilExpiry: number | null;
  }>;
  checklist: string[];
};

type ClauseItem = {
  id: string;
  clauseCode: string;
  productName: string;
  insurer?: string | null;
  versionYear?: string | null;
  wardStandard?: string | null;
  exclusions?: string | null;
  verified: boolean;
  verifiedBy?: string | null;
};

const DEADLINE_STATUS_LABEL: Record<string, string> = {
  pending: "待提醒",
  notified: "已通知（待确认）",
  client_confirmed: "客户已确认",
  completed: "已办妥",
};

const DEADLINE_TYPE_LABEL: Record<string, string> = {
  renewal: "续保/满期",
  payment_due: "应交保费",
  grace_period: "宽限期",
  group_expiry: "团险到期",
  medical_upgrade: "医疗险升级",
  custom: "自定义跟进",
};

type Props = {
  review: Review;
  onMessage: (msg: string) => void;
};

export default function ServiceLoopPanel({review, onMessage}: Props) {
  const [tab, setTab] = useState<"deadlines" | "diff" | "group" | "clauses">("deadlines");
  const [deadlines, setDeadlines] = useState<DeadlineItem[]>([]);
  const [diff, setDiff] = useState<ReviewDiff | null>(null);
  const [groupSummary, setGroupSummary] = useState<GroupSummary | null>(null);
  const [clauses, setClauses] = useState<ClauseItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [evidenceDrafts, setEvidenceDrafts] = useState<Record<string, string>>({});

  const [newDeadline, setNewDeadline] = useState({
    deadline_type: "medical_upgrade",
    title: "",
    due_date: "",
    notes: "",
  });
  const [newClause, setNewClause] = useState({
    clause_code: "",
    product_name: "",
    insurer: "",
    ward_standard: "",
    exclusions: "",
    verified: false,
  });

  useEffect(() => {
    void loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [review.id]);

  async function loadAll() {
    try {
      const [dl, df, grp, cls] = await Promise.all([
        api<DeadlineItem[]>(`/api/v1/deadlines?customer_id=${encodeURIComponent(review.customer_id)}`),
        api<ReviewDiff>(`/api/v1/reviews/${review.id}/diff`),
        api<GroupSummary>(`/api/v1/reviews/${review.id}/group-summary`),
        api<ClauseItem[]>("/api/v1/clauses"),
      ]);
      setDeadlines(dl);
      setDiff(df);
      setGroupSummary(grp);
      setClauses(cls);
    } catch {
      // Non-blocking: older mocks or offline states stay quiet
    }
  }

  async function syncFromReview() {
    setBusy(true);
    try {
      const res = await api<{created: number; total: number; items: DeadlineItem[]}>(
        `/api/v1/reviews/${review.id}/deadlines/sync`,
        {method: "POST"},
      );
      setDeadlines(res.items);
      onMessage(`已从保单提取关键时点：新增 ${res.created} 项，共 ${res.total} 项`);
    } catch (error) {
      onMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function advanceDeadline(item: DeadlineItem, nextStatus: DeadlineItem["status"]) {
    const evidence = (evidenceDrafts[item.id] ?? item.evidenceNote ?? "").trim();
    if (nextStatus === "completed" && !evidence) {
      onMessage("标记“已办妥”必须填写办理凭证或核实说明（已通知不等于已办妥）");
      return;
    }
    setBusy(true);
    try {
      const updated = await api<DeadlineItem>(`/api/v1/deadlines/${item.id}`, {
        method: "PATCH",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          status: nextStatus,
          ...(evidence ? {evidence_note: evidence} : {}),
        }),
      });
      setDeadlines((prev) => prev.map((row) => (row.id === updated.id ? updated : row)));
      onMessage(`提醒状态已更新为“${DEADLINE_STATUS_LABEL[nextStatus]}”`);
    } catch (error) {
      onMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function createManualDeadline(event: FormEvent) {
    event.preventDefault();
    if (!newDeadline.title.trim() || !newDeadline.due_date) return;
    setBusy(true);
    try {
      const created = await api<DeadlineItem>("/api/v1/deadlines", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          customer_id: review.customer_id,
          review_id: review.id,
          ...newDeadline,
        }),
      });
      setDeadlines((prev) => [...prev, created].sort((a, b) => a.dueDate.localeCompare(b.dueDate)));
      setNewDeadline({deadline_type: "medical_upgrade", title: "", due_date: "", notes: ""});
      onMessage("关键时点提醒已保存");
    } catch (error) {
      onMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function createClause(event: FormEvent) {
    event.preventDefault();
    if (!newClause.clause_code.trim() || !newClause.product_name.trim()) return;
    setBusy(true);
    try {
      const created = await api<ClauseItem>("/api/v1/clauses", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify(newClause),
      });
      setClauses((prev) => [...prev, created].sort((a, b) => a.clauseCode.localeCompare(b.clauseCode)));
      setNewClause({
        clause_code: "", product_name: "", insurer: "", ward_standard: "", exclusions: "", verified: false,
      });
      onMessage(`条款 ${created.clauseCode} 已加入对照库`);
    } catch (error) {
      onMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="panorama-section service-loop-panel" id="service-loop-view">
      <div className="panorama-title">
        <div>
          <span>闭环</span>
          <h3>长期服务追踪与核对工作台</h3>
        </div>
        <p>关键时点闭环追踪（已通知 ≠ 已办妥）、历史检视变更对比、团险衔接与合同条款编号核对。</p>
      </div>

      <div className="workspace-mode-tabs" role="tablist" aria-label="服务闭环模块">
        <button type="button" role="tab" aria-selected={tab === "deadlines"} className={tab === "deadlines" ? "active" : ""} onClick={() => setTab("deadlines")}>
          关键时点闭环 ({deadlines.length})
        </button>
        <button type="button" role="tab" aria-selected={tab === "diff"} className={tab === "diff" ? "active" : ""} onClick={() => setTab("diff")}>
          较上次变化 {diff?.hasPrevious ? "· 有历史" : ""}
        </button>
        <button type="button" role="tab" aria-selected={tab === "group"} className={tab === "group" ? "active" : ""} onClick={() => setTab("group")}>
          团险衔接 {groupSummary?.hasGroupPolicies ? `(${groupSummary.count})` : ""}
        </button>
        <button type="button" role="tab" aria-selected={tab === "clauses"} className={tab === "clauses" ? "active" : ""} onClick={() => setTab("clauses")}>
          条款编号对照 ({clauses.length})
        </button>
      </div>

      {tab === "deadlines" && (
        <div className="service-loop-body">
          <div className="service-loop-toolbar">
            <button type="button" disabled={busy} onClick={syncFromReview}>
              从当前保单提取续保/缴费/宽限期
            </button>
            <small>闭环原则：必须确认客户已完成点击、签署或扣款并留存凭证，才能标记“已办妥”。</small>
          </div>
          {deadlines.length === 0 ? (
            <p className="muted">暂无该客户的关键时点记录。可点击上方按钮自动提取，或在下方手动登记。</p>
          ) : (
            <div className="deadline-list">
              {deadlines.map((item) => (
                <article key={item.id} className={`deadline-card status-${item.status} ${item.overdue ? "overdue" : ""}`}>
                  <div className="deadline-head">
                    <div>
                      <span className="deadline-badge">{DEADLINE_TYPE_LABEL[item.deadlineType] || item.deadlineType}</span>
                      <b>{item.title}</b>
                    </div>
                    <span className={`deadline-state state-${item.status}`}>
                      {item.overdue ? "已逾期 · " : ""}
                      {DEADLINE_STATUS_LABEL[item.status]}
                    </span>
                  </div>
                  <p className="deadline-meta">
                    到期日：{item.dueDate}（{item.daysLeft < 0 ? `超期 ${Math.abs(item.daysLeft)} 天` : `剩余 ${item.daysLeft} 天`}）
                    {item.policyNumber ? ` · 保单号 ${item.policyNumber}` : ""}
                  </p>
                  {item.notes && <p className="deadline-notes">{item.notes}</p>}
                  {item.status !== "completed" ? (
                    <div className="deadline-actions">
                      <input
                        type="text"
                        placeholder="办理凭证/核实说明（标记“已办妥”必填）"
                        value={evidenceDrafts[item.id] ?? item.evidenceNote ?? ""}
                        onChange={(event) => setEvidenceDrafts({...evidenceDrafts, [item.id]: event.target.value})}
                      />
                      <div>
                        {item.status === "pending" && (
                          <button type="button" disabled={busy} onClick={() => void advanceDeadline(item, "notified")}>
                            标为已通知
                          </button>
                        )}
                        {(item.status === "pending" || item.status === "notified") && (
                          <button type="button" disabled={busy} onClick={() => void advanceDeadline(item, "client_confirmed")}>
                            客户已确认
                          </button>
                        )}
                        <button type="button" className="done-btn" disabled={busy} onClick={() => void advanceDeadline(item, "completed")}>
                          确认已办妥
                        </button>
                      </div>
                    </div>
                  ) : (
                    <p className="deadline-evidence">✓ 办理凭证：{item.evidenceNote}</p>
                  )}
                </article>
              ))}
            </div>
          )}
          <form className="service-inline-form" onSubmit={createManualDeadline}>
            <h4>手动登记跟进时点（如团险到期、医疗险转换/升级）</h4>
            <div className="form-grid">
              <select value={newDeadline.deadline_type} onChange={(e) => setNewDeadline({...newDeadline, deadline_type: e.target.value})}>
                <option value="medical_upgrade">医疗险升级/转换</option>
                <option value="group_expiry">团险到期</option>
                <option value="renewal">续保核对</option>
                <option value="payment_due">缴费提醒</option>
                <option value="grace_period">宽限期</option>
                <option value="custom">自定义跟进</option>
              </select>
              <input required placeholder="事项标题" value={newDeadline.title} onChange={(e) => setNewDeadline({...newDeadline, title: e.target.value})} />
              <input required type="date" value={newDeadline.due_date} onChange={(e) => setNewDeadline({...newDeadline, due_date: e.target.value})} />
              <input placeholder="备注（可选）" value={newDeadline.notes} onChange={(e) => setNewDeadline({...newDeadline, notes: e.target.value})} />
              <button type="submit" disabled={busy}>新增提醒</button>
            </div>
          </form>
        </div>
      )}

      {tab === "diff" && (
        <div className="service-loop-body">
          {!diff || !diff.hasPrevious ? (
            <p className="muted">该客户目前仅有本次检视记录；后续再次上传保单时，将自动对比新增、失效和金额变化。</p>
          ) : (
            <div className="diff-summary">
              <p>对比基准：上次检视（资料日期 {diff.previousReportDate || "未记录"}）</p>
              <div className="diff-metrics">
                <span>保单变化：{diff.summaryDeltas.policy_count ?? "—"} 张</span>
                <span>累计已交变化：{money(diff.summaryDeltas.total_paid)}</span>
                <span>现金价值变化：{money(diff.summaryDeltas.cash_value)}</span>
                <span>未来一年待交变化：{money(diff.summaryDeltas.next_year_premium)}</span>
              </div>
              {diff.addedPolicies.length > 0 && (
                <div><b>新增保单（{diff.addedPolicies.length}）</b><ul>{diff.addedPolicies.map((p) => <li key={p.policyNumber}>{p.policyNumber} · {p.productName}（{p.insured}）</li>)}</ul></div>
              )}
              {diff.removedPolicies.length > 0 && (
                <div><b>本次未见/可能满期或退保（{diff.removedPolicies.length}）</b><ul>{diff.removedPolicies.map((p) => <li key={p.policyNumber}>{p.policyNumber} · {p.productName}（{p.insured}）</li>)}</ul></div>
              )}
              {diff.changedPolicies.length > 0 && (
                <div><b>字段有变动的保单（{diff.changedPolicies.length}）</b><ul>{diff.changedPolicies.map((p) => <li key={p.policyNumber}>{p.policyNumber} · {p.productName}：{p.changes.map((c) => `${c.label}（${String(c.before ?? "空")} → ${String(c.after ?? "空")}）`).join("；")}</li>)}</ul></div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "group" && (
        <div className="service-loop-body">
          {groupSummary?.hasGroupPolicies ? (
            <>
              <p>已识别 <b>{groupSummary.count}</b> 张团体保单：</p>
              <ul>
                {groupSummary.policies.map((p) => (
                  <li key={p.policyNumber}>
                    {p.policyNumber} · {p.productName}（{p.insurer}）· 到期日 {p.expiryDate}
                    {p.daysUntilExpiry != null ? `（距到期 ${p.daysUntilExpiry} 天）` : ""}
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="muted">本次上传的保单中暂未识别到团体保单；若客户另有单位团险，建议对照下方清单沟通。</p>
          )}
          <div className="group-checklist">
            <b>团险到期与转换核对清单</b>
            <ul>{(groupSummary?.checklist || []).map((item) => <li key={item}>{item}</li>)}</ul>
          </div>
        </div>
      )}

      {tab === "clauses" && (
        <div className="service-loop-body">
          <p className="muted">按合同条款编号分别记录核对结论（不同版本条款严格区分，未核对条目自动标记“需核对合同原文”）。</p>
          {clauses.length > 0 && (
            <div className="data-table-wrap">
              <table>
                <thead><tr><th>条款编号</th><th>产品名称</th><th>病房/责任标准</th><th>除外责任要点</th><th>核对状态</th></tr></thead>
                <tbody>
                  {clauses.map((c) => (
                    <tr key={c.id}>
                      <td><code>{c.clauseCode}</code></td>
                      <td>{c.productName}{c.insurer ? `（${c.insurer}）` : ""}</td>
                      <td>{c.wardStandard || "需核对合同原文"}</td>
                      <td>{c.exclusions || "需核对合同原文"}</td>
                      <td>{c.verified ? `✓ 已核对（${c.verifiedBy || "顾问"}）` : "需核对合同原文"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <form className="service-inline-form" onSubmit={createClause}>
            <h4>登记合同条款核对卡</h4>
            <div className="form-grid">
              <input required placeholder="条款编号（如 H1048-02）" value={newClause.clause_code} onChange={(e) => setNewClause({...newClause, clause_code: e.target.value})} />
              <input required placeholder="产品全称与版本" value={newClause.product_name} onChange={(e) => setNewClause({...newClause, product_name: e.target.value})} />
              <input placeholder="病房/责任核对要点" value={newClause.ward_standard} onChange={(e) => setNewClause({...newClause, ward_standard: e.target.value})} />
              <input placeholder="明确排除项（如观察室/联合病房）" value={newClause.exclusions} onChange={(e) => setNewClause({...newClause, exclusions: e.target.value})} />
              <label className="inline-check"><input type="checkbox" checked={newClause.verified} onChange={(e) => setNewClause({...newClause, verified: e.target.checked})} />已对照原始条款核验</label>
              <button type="submit" disabled={busy}>保存条款卡</button>
            </div>
          </form>
        </div>
      )}
    </section>
  );
}
