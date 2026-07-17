import {fireEvent, render, screen, waitFor} from "@testing-library/react";
import {describe, expect, it, vi} from "vitest";
import PolicyEditor from "./PolicyEditor";
import type {Review} from "../types";

const review = {
  id: "review-1", customer_id: "customer-1", customer_name: "测试客户",
  status: "draft", revision: 3, schemaVersion: "policy-review/v1",
  summary: {policy_count: 1, total_paid: 1000, cash_value: 500, account_value: 0, next_year_premium: 0},
  policies: [{
    policy_number: "P001", product_name: "原产品", applicant: "测试客户", insured: "测试客户",
    total_paid: 1000, cash_value: 500, account_value: 0,
  }],
  schedules: [], issues: [], created_at: "2026-07-17T00:00:00Z",
  view: {
    categories: [], members: [], matrixCategoryKeys: [], matrixCategoryLabels: {}, coverageRows: [],
    scheduleRows: [], annualRows: [], educationCards: [], allocationCards: [],
    rateContext: {title: "", subtitle: "", accounts: [], observations: [], disclaimer: ""},
    insights: {checklist: [], highlights: [], memberAttention: [], primaryConcern: null},
  },
} satisfies Review;

describe("PolicyEditor", () => {
  it("保存人工修改并将记录标记为 edited", async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<PolicyEditor review={review} saving={false} onSave={onSave} />);

    fireEvent.change(screen.getByLabelText("产品名称"), {target: {value: "人工确认产品"}});
    fireEvent.click(screen.getByRole("button", {name: "保存全部修改并重新计算"}));

    await waitFor(() => expect(onSave).toHaveBeenCalledOnce());
    expect(onSave.mock.calls[0][0][0]).toMatchObject({
      product_name: "人工确认产品",
      review_state: "edited",
    });
  });
});
