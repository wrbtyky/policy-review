import {useEffect, useMemo, useState} from "react";
import type {PremiumLineItem, Review, ScheduleRecord, SourceTarget} from "../types";
import {money, sumAmounts} from "../currency";

type Basis = "reported" | "schedule" | "no_upcoming";

type Props = {
  review: Review;
  saving: boolean;
  onSave: (
    schedules: ScheduleRecord[], selectedBasis: Basis, note: string, reportedTotal: number | null,
  ) => Promise<void>;
  onInspectSource?: (target: SourceTarget) => void;
};

const STATUS_COPY: Record<string, {label: string; detail: string}> = {
  matched: {label: "已识别金额勾稽一致", detail: "概览、月度与逐保单金额已勾稽；仍须核实期间边界、漏页和原文。滚动一年可能跨 13 个自然月份。"},
  source_inconsistent: {label: "差异原因待核实", detail: "已识别的概览与月度表金额不同。请排查漏页、错行、重复、期间及原报告差异，不能直接归责原报告。"},
  unavailable: {label: "金额资料不足", detail: "缺少概览或月度金额，不能判定一致；请先核对原文并补齐。"},
  totals_only: {label: "仅总额相等，逐单未核验", detail: "总额相等不代表逐保单明细完整，请对照原文并保留未核实说明。"},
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

export default function PremiumReconciliationEditor({review, saving, onSave, onInspectSource}: Props) {
  const reconciliation = review.summary.premium_reconciliation;
  const [schedules, setSchedules] = useState(() => editableSchedules(review.schedules));
  const [selectedBasis, setSelectedBasis] = useState<Basis | "">(
    reconciliation?.selected_basis || "",
  );
  const [note, setNote] = useState(reconciliation?.confirmation_note || "");
  const [reportedTotal, setReportedTotal] = useState<number | null>(reconciliation?.reported_total ?? null);

  useEffect(() => {
    setSchedules(editableSchedules(review.schedules));
    setSelectedBasis(review.summary.premium_reconciliation?.selected_basis || "");
    setNote(review.summary.premium_reconciliation?.confirmation_note || "");
    setReportedTotal(review.summary.premium_reconciliation?.reported_total ?? null);
  }, [review.id, review.revision, review.schedules, review.summary.premium_reconciliation]);

  const calculatedScheduleTotal = useMemo(
    () => sumAmounts(schedules.map((row) => row.amount)),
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
      line_items: [...(row.line_items || []), {policy_number: "", amount: null, source: "manual"}],
      line_items_complete: false,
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
        month, amount: null, policy_numbers: [], line_items: [], line_items_complete: false,
        calculated_amount: null, difference: null, source_pages: [], review_state: "edited" as const,
      }));
    setSchedules((current) => [...current, ...additions].sort((a, b) => a.month.localeCompare(b.month, "zh-CN", {numeric: true})));
    setSelectedBasis("");
  }

  const noteRequired = reconciliation.status !== "matched";
  const isNoUpcoming = selectedBasis === "no_upcoming" && reconciliation.status === "unavailable";
  const canSave = Boolean(selectedBasis)
    && (isNoUpcoming || (reportedTotal !== null && calculatedScheduleTotal !== null))
    && (!noteRequired || note.trim().length > 0);

  return <section className={`premium-reconciliation status-${reconciliation.status}`} aria-labelledby="premium-reconciliation-title">
    <div className="reconciliation-heading">
      <div><h4 id="premium-reconciliation-title">未来一年缴费核对</h4></div>
      <span className="reconciliation-status">{status.label}</span>
    </div>
    <p className="reconciliation-explainer">{status.detail}</p>
    <div className="reconciliation-metrics">
      <div><span>原报告概览</span><b>{money(reportedTotal)}</b><small>PDF 顶部汇总</small></div>
      <div><span>逐月明细合计</span><b>{money(calculatedScheduleTotal)}</b><small>当前表格计算值</small></div>
      <div><span>两者差额</span><b>{money(reportedTotal == null || calculatedScheduleTotal == null ? null : Math.round((reportedTotal - calculatedScheduleTotal) * 100) / 100)}</b><small>概览减逐月；不是原因判断</small></div>
      <div><span>来源页码</span><b>{(reconciliation.source_pages || []).map((page) => `P${page}`).join("、") || "待确认"}</b><small>原 PDF 月度章节</small></div>
    </div>
    {missingMonths.length > 0 && <div className="missing-months">
      <div><b>缺少月份：{missingMonths.join("、")}</b><p>系统没有在已解析页面中找到这些月份，常见原因是月度表跨页。</p></div>
      {review.status === "draft" && <button onClick={addMissingMonths}>补充缺失月份</button>}
    </div>}
    <div className="premium-month-list">
      {schedules.map((row, rowIndex) => {
        const lineTotal = sumAmounts((row.line_items || []).map((item) => item.amount));
        const lineDifference = row.amount == null || lineTotal == null ? null : Math.round((row.amount - lineTotal) * 100) / 100;
        return <details key={`${row.month}-${rowIndex}`} open={lineDifference !== null && Math.abs(lineDifference) >= 0.01}>
          <summary>
            <b>{row.month}</b><span>{money(row.amount)}</span>
            <em>{(row.policy_numbers || []).length} 张保单</em>
            <small>{(row.source_pages || []).map((page) => `原文 P${page}`).join("、") || "人工补充"}</small>
          </summary>
          {onInspectSource && <button type="button" className="source-open-button" onClick={() => onInspectSource({source_file_id: row.source_file_id, page: row.source_pages?.[0] || 1, label: `${row.month}月度原表`})}>对照原始页面</button>}
          <div className="month-total-editor">
            <label>月度表金额<input type="number" min="0" step="0.01" disabled={review.status !== "draft"}
              value={row.amount ?? ""} placeholder="未取得，不是 0" onChange={(event) => patchSchedule(rowIndex, {amount: event.target.value === "" ? null : Number(event.target.value)})} /></label>
            <div><span>逐保单合计</span><b>{row.line_items_complete ? money(lineTotal) : "明细待补充"}</b></div>
            {row.line_items_complete && lineDifference !== null && Math.abs(lineDifference) >= 0.01 && <strong>本月相差 {money(lineDifference)}</strong>}
          </div>
          <div className="premium-line-items">
            {(row.line_items || []).map((item, itemIndex) => <div className="premium-line-item" key={`${item.policy_number}-${itemIndex}`}>
              <label>保单号<input disabled={review.status !== "draft"} value={item.policy_number}
                onChange={(event) => patchLineItem(rowIndex, itemIndex, {policy_number: event.target.value})} /></label>
              <label>产品名称<input disabled={review.status !== "draft"} value={item.product_name || ""}
                onChange={(event) => patchLineItem(rowIndex, itemIndex, {product_name: event.target.value || null})} /></label>
              <label>本月金额<input type="number" min="0" step="0.01" disabled={review.status !== "draft"} value={item.amount ?? ""}
                onChange={(event) => patchLineItem(rowIndex, itemIndex, {amount: event.target.value === "" ? null : Number(event.target.value)})} /></label>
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
        <input type="number" min="0" step="0.01" value={reportedTotal ?? ""} placeholder="未取得，不是 0"
          onChange={(event) => { setReportedTotal(event.target.value === "" ? null : Number(event.target.value)); setSelectedBasis(""); }} />
      </label>
      <div className="basis-options">
        <label><input type="radio" name="premium-basis" checked={selectedBasis === "reported"} onChange={() => setSelectedBasis("reported")} />
          <span>采用原报告概览<b>{money(reportedTotal)}</b></span></label>
        <label><input type="radio" name="premium-basis" checked={selectedBasis === "schedule"} onChange={() => setSelectedBasis("schedule")} />
          <span>采用当前逐月合计<b>{money(calculatedScheduleTotal)}</b></span></label>
        {reconciliation.status === "unavailable" && <label><input type="radio" name="premium-basis" checked={selectedBasis === "no_upcoming"} onChange={() => setSelectedBasis("no_upcoming")} />
          <span>确认无未来一年待缴<b>¥0.00</b></span></label>}
      </div>
      <p>采用口径只决定展示金额，不代表差异原因已经解释或逐单核验完成。</p>
      <label className="reconciliation-note">核对说明{noteRequired && "（必填）"}
        <textarea rows={3} value={note} onChange={(event) => setNote(event.target.value)} placeholder="例如：已对照原 PDF，确认采用逐月明细合计。" />
      </label>
      <button className="save-reconciliation" disabled={!canSave || saving}
        onClick={() => selectedBasis && onSave(schedules, selectedBasis, note.trim(), reportedTotal)}>
        {saving ? "正在重新勾稽…" : "保存修正并确认缴费口径"}
      </button>
    </div>}
    {review.status !== "draft" && reconciliation.selected_basis && <p className="reconciliation-audit">
      正式采用：{reconciliation.selected_basis === "reported" ? "原报告概览" : reconciliation.selected_basis === "no_upcoming" ? "已确认无未来一年待缴保费" : "逐月明细合计"}
      {reconciliation.confirmed_by ? ` · 确认人 ${reconciliation.confirmed_by}` : ""}
      {reconciliation.confirmation_note ? ` · ${reconciliation.confirmation_note}` : ""}
    </p>}
  </section>;
}
