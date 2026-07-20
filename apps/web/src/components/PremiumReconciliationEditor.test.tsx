import {fireEvent, render, screen} from "@testing-library/react";
import {describe, expect, it, vi} from "vitest";
import PremiumReconciliationEditor from "./PremiumReconciliationEditor";
import type {Review} from "../types";

const review: Review = {
  id: "review-1", customer_id: "customer-1", customer_name: "示例客户", status: "draft",
  schema_version: 2, revision: 4, created_at: "2026-07-20T00:00:00Z",
  summary: {
    policy_count: 1, total_paid: 1000, cash_value: 500, account_value: 0,
    next_year_premium: 53304.3,
    premium_reconciliation: {
      reported_total: 53304.3, schedule_total: 51504.3, difference: 1800,
      status: "source_inconsistent", selected_basis: null, requires_confirmation: true,
      missing_months: [], source_pages: [15],
    },
  },
  policies: [], issues: [],
  schedules: [{
    month: "2026年7月", amount: 2093.25, policy_numbers: ["C904**3210"],
    line_items: [{policy_number: "C904**3210", product_name: "测试医疗保险", amount: 1800, source_page: 15}],
    line_items_complete: true, calculated_amount: 1800, difference: 293.25, source_pages: [15],
  }],
  view: {
    categories: [], members: [], matrixCategoryKeys: [], matrixCategoryLabels: {},
    coverageRows: [], scheduleRows: [], annualRows: [], educationCards: [], allocationCards: [],
    rateContext: {title: "", subtitle: "", accounts: [], observations: [], disclaimer: ""},
    insights: {checklist: [], highlights: [], memberAttention: [], primaryConcern: null},
  },
};

describe("PremiumReconciliationEditor", () => {
  it("清楚显示两套金额、差额、页码和逐保单金额", () => {
    render(<PremiumReconciliationEditor review={review} saving={false} onSave={vi.fn()} />);

    expect(screen.getByText("原报告自身不一致")).toBeInTheDocument();
    expect(screen.getAllByText("¥53,304.30").length).toBeGreaterThan(0);
    expect(screen.getAllByText("¥2,093.25").length).toBeGreaterThan(0);
    expect(screen.getByText("¥51,211.05")).toBeInTheDocument();
    expect(screen.getByText("¥1,800.00")).toBeInTheDocument();
    expect(screen.getAllByText(/P15/).length).toBeGreaterThan(0);
    expect(screen.getByDisplayValue("C904**3210")).toBeInTheDocument();
  });

  it("差异报告必须选择口径并填写核对说明后才能保存", () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<PremiumReconciliationEditor review={review} saving={false} onSave={onSave} />);
    const save = screen.getByRole("button", {name: "保存修正并确认缴费口径"});

    expect(save).toBeDisabled();
    fireEvent.click(screen.getByLabelText(/采用当前逐月合计/));
    expect(save).toBeDisabled();
    fireEvent.change(screen.getByPlaceholderText(/已对照原 PDF/), {target: {value: "已核对逐月表。"}});
    fireEvent.click(save);

    expect(onSave).toHaveBeenCalledWith(
      expect.any(Array), "schedule", "已核对逐月表。", 53304.3,
    );
  });
});
