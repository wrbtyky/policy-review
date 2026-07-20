import {useEffect, useMemo, useState} from "react";
import type {PremiumLineItem, Review, ScheduleRecord} from "../types";

type Basis = "reported" | "schedule";

type Props = {
  review: Review;
  saving: boolean;
  onSave: (
    schedules: ScheduleRecord[], selectedBasis: Basis, note: string, reportedTotal: number,
  ) => Promise<void>;
};

const money = (value: number) => new Intl.NumberFormat("zh-CN", {
  style: "currency", currency: "CNY", minimumFractionDigits: 2,
}).format(Number(value) || 0);

const STATUS_COPY: Record<string, {label: string; detail: string}> = {
  matched: {label: "金额一致", detail: "原报告概览与逐月明细已经勾稽一致。"},
  source_inconsistent: {label: "原报告自身不一致", detail: "PDF 概览与 PDF 逐月表给出了不同的金额。"},
  incomplete: {label: "月份不完整", detail: "月度表可能存在续页漏读，请补充缺失月份后再确认。"},
  month_mismatch: {label: "月内明细不平", detail: "部分月份的总额与逐保单金额合计不一致。"},
};

function editableSchedules(rows: ScheduleRecord[]): ScheduleRecord[] {
  return rows.map((row) => ({
    ...row,
    policy_numbers: [...(row.policy_numbers || [])],
    source_pages: [...(row.source_pages || [])],
    line_items: (row.line_items || []).map((item) => ({...item})),
  }));
}

export default function PremiumReconciliationEditor({review, saving, onSave}: Props) {
  const reconciliation = review.summary.premium_reconciliation;
  const [schedules, setSchedules] = useState(() => editableSchedules(review.schedules));
  const [selectedBasis, setSelectedBasis] = useState<Basis | "">(
    reconciliation?.selected_basis || "",
  );
  const [note, setNote] = useState(reconciliation?.confirmation_note || "");
  const [reportedTotal, setReportedTotal] = useState(reconciliation?.reported_total || 0);

  useEffect(() => {
    setSchedules(editableSchedules(review.schedules));
    setSelectedBasis(review.summary.premium_reconciliation?.selected_basis || "");
    setNote(review.summary.premium_reconciliation?.confirmation_note || "");
    setReportedTotal(review.summary.premium_reconciliation?.reported_total || 0);
  }, [review.id, review.revision, review.schedules, review.summary.premium_reconciliation]);

  const calculatedScheduleTotal = useMemo(
    () => schedules.reduce((total, row) => total + (Number(row.amount) || 0), 0),
    [schedules],
  );
  if (!reconciliation || (review.schema_version ?? review.schemaVersion ?? 1) < 2) {
    return <div className="legacy-premium-note">
      <b>旧版缴费数据</b>
      <p>这份报告只保留月度合计。重新上传原 PDF 后，可查看逐保单金额、来源页码和缺失月份。</p>
    </div>;
  }

  const status = STATUS_COPY[reconciliation.status] || STATUS_COPY.source_inconsistent;
  const missingMonths = reconciliation.missing_months || [];

  function patchSchedule(index: number, patch: Partial<ScheduleRecord>) {
    setSchedules((current) => current.map((row, rowIndex) => rowIndex === index
      ? {...row, ...patch, review_state: "edited"}
      : row));
    setSelectedBasis("");
  }

  function patchLineItem(rowIndex: number, itemIndex: number, patch: Partial<PremiumLineItem>) {
    const row = schedules[rowIndex];
    const lineItems = (row.line_items || []).map((item, index) => index === itemIndex
      ? {...item, ...patch, source: "manual" as const}
      : item);
    patchSchedule(rowIndex, {line_items: lineItems, line_items_complete: true});
  }

  function addLineItem(rowIndex: number) {
    const row = schedules[rowIndex];
    patchSchedule(rowIndex, {
      line_items: [...(row.line_items || []), {policy_number: "", amount: 0, source: "manual"}],
      line_items_complete: true,
    });
  }

  function removeLineItem(rowIndex: number, itemIndex: number) {
    const row = schedules[rowIndex];
    patchSchedule(rowIndex, {
      line_items: (row.line_items || []).filter((_, index) => index !== itemIndex),
      line_items_complete: true,
    });
  }

  function addMissingMonths() {
    const additions = missingMonths
      .filter((month) => !schedules.some((row) => row.month === month))
      .map((month) => ({
        month, amount: 0, policy_numbers: [], line_items: [], line_items_complete: false,
        calculated_amount: 0, difference: 0, source_pages: [], review_state: "edited" as const,
      }));
    setSchedules((current) => [...current, ...additions].sort((a, b) => a.month.localeCompare(b.month, "zh-CN")));
    setSelectedBasis("");
  }

  const noteRequired = reconciliation.status !== "matched";
  const canSave = Boolean(selectedBasis) && (!noteRequired || note.trim().length > 0);

  return <section className={`premium-reconciliation status-${reconciliation.status}`} aria-labelledby="premium-reconciliation-title">
    <div className="reconciliation-heading">
      <div><span className="eyebrow">PREMIUM RECONCILIATION</span><h4 id="premium-reconciliation-title">未来一年缴费核对</h4></div>
      <span className="reconciliation-status">{status.label}</span>
    </div>
    <p className="reconciliation-explainer">{status.detail}</p>
    <div className="reconciliation-metrics">
      <div><span>原报告概览</span><b>{money(reportedTotal)}</b><small>PDF 顶部汇总</small></div>
      <div><span>逐月明细合计</span><b>{money(calculatedScheduleTotal)}</b><small>当前表格计算值</small></div>
      <div><span>两者差额</span><b>{money(reportedTotal - calculatedScheduleTotal)}</b><small>概览减逐月</small></div>
      <div><span>来源页码</span><b>{(reconciliation.source_pages || []).map((page) => `P${page}`).join("、") || "待确认"}</b><small>原 PDF 月度章节</small></div>
    </div>
    {missingMonths.length > 0 && <div className="missing-months">
      <div><b>缺少月份：{missingMonths.join("、")}</b><p>系统没有在已解析页面中找到这些月份，常见原因是月度表跨页。</p></div>
      {review.status === "draft" && <button onClick={addMissingMonths}>补充缺失月份</button>}
    </div>}
    <div className="premium-month-list">
      {schedules.map((row, rowIndex) => {
        const lineTotal = (row.line_items || []).reduce((total, item) => total + (Number(item.amount) || 0), 0);
        const lineDifference = Number(row.amount) - lineTotal;
        return <details key={`${row.month}-${rowIndex}`} open={Math.abs(lineDifference) > 0.01}>
          <summary>
            <b>{row.month}</b><span>{money(row.amount)}</span>
            <em>{(row.policy_numbers || []).length} 张保单</em>
            <small>{(row.source_pages || []).map((page) => `原文 P${page}`).join("、") || "人工补充"}</small>
          </summary>
          <div className="month-total-editor">
            <label>月度表金额<input type="number" min="0" step="0.01" disabled={review.status !== "draft"}
              value={row.amount} onChange={(event) => patchSchedule(rowIndex, {amount: Math.max(0, Number(event.target.value) || 0)})} /></label>
            <div><span>逐保单合计</span><b>{row.line_items_complete ? money(lineTotal) : "明细待补充"}</b></div>
            {row.line_items_complete && Math.abs(lineDifference) > 0.01 && <strong>本月相差 {money(lineDifference)}</strong>}
          </div>
          <div className="premium-line-items">
            {(row.line_items || []).map((item, itemIndex) => <div className="premium-line-item" key={`${item.policy_number}-${itemIndex}`}>
              <label>保单号<input disabled={review.status !== "draft"} value={item.policy_number}
                onChange={(event) => patchLineItem(rowIndex, itemIndex, {policy_number: event.target.value})} /></label>
              <label>产品名称<input disabled={review.status !== "draft"} value={item.product_name || ""}
                onChange={(event) => patchLineItem(rowIndex, itemIndex, {product_name: event.target.value || null})} /></label>
              <label>本月金额<input type="number" min="0" step="0.01" disabled={review.status !== "draft"} value={item.amount}
                onChange={(event) => patchLineItem(rowIndex, itemIndex, {amount: Math.max(0, Number(event.target.value) || 0)})} /></label>
              <span>{item.source_page ? `原文 P${item.source_page}` : "人工补充"}</span>
              {review.status === "draft" && <button className="remove-line-item" onClick={() => removeLineItem(rowIndex, itemIndex)}>删除</button>}
            </div>)}
            {review.status === "draft" && <button className="add-line-item" onClick={() => addLineItem(rowIndex)}>添加本月保单</button>}
          </div>
        </details>;
      })}
    </div>
    {review.status === "draft" && <div className="premium-decision">
      <h5>选择正式报告采用口径</h5>
      <label className="reported-total-editor">原报告概览金额（识别错误时可修正）
        <input type="number" min="0" step="0.01" value={reportedTotal}
          onChange={(event) => { setReportedTotal(Math.max(0, Number(event.target.value) || 0)); setSelectedBasis(""); }} />
      </label>
      <div className="basis-options">
        <label><input type="radio" name="premium-basis" checked={selectedBasis === "reported"} onChange={() => setSelectedBasis("reported")} />
          <span>采用原报告概览<b>{money(reportedTotal)}</b></span></label>
        <label><input type="radio" name="premium-basis" checked={selectedBasis === "schedule"} onChange={() => setSelectedBasis("schedule")} />
          <span>采用当前逐月合计<b>{money(calculatedScheduleTotal)}</b></span></label>
      </div>
      <label className="reconciliation-note">核对说明{noteRequired && "（必填）"}
        <textarea rows={3} value={note} onChange={(event) => setNote(event.target.value)} placeholder="例如：已对照原 PDF，确认采用逐月明细合计。" />
      </label>
      <button className="save-reconciliation" disabled={!canSave || saving}
        onClick={() => selectedBasis && onSave(schedules, selectedBasis, note.trim(), reportedTotal)}>
        {saving ? "正在重新勾稽…" : "保存修正并确认缴费口径"}
      </button>
    </div>}
    {review.status !== "draft" && reconciliation.selected_basis && <p className="reconciliation-audit">
      正式采用：{reconciliation.selected_basis === "reported" ? "原报告概览" : "逐月明细合计"}
      {reconciliation.confirmed_by ? ` · 确认人 ${reconciliation.confirmed_by}` : ""}
      {reconciliation.confirmation_note ? ` · ${reconciliation.confirmation_note}` : ""}
    </p>}
  </section>;
}
