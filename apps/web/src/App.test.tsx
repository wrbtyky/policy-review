import {fireEvent, render, screen, waitFor, within} from "@testing-library/react";
import {afterEach, describe, expect, it, vi} from "vitest";
import App from "./App";
import type {Review} from "./types";

const emptyView: Review["view"] = {
  categories: [], members: [], matrixCategoryKeys: [], matrixCategoryLabels: {}, coverageRows: [],
  scheduleRows: [], annualRows: [], educationCards: [], allocationCards: [],
  rateContext: {title: "", subtitle: "", accounts: [], observations: [], disclaimer: ""},
  insights: {checklist: [], highlights: [], memberAttention: [], primaryConcern: null},
};

function makeReview(status: "draft" | "confirmed" = "draft"): Review {
  return {
    id: "review-1", customer_id: "customer-1", customer_name: "测试客户",
    status, revision: 3, schema_version: 1,
    summary: {policy_count: 1, total_paid: 1000, cash_value: 500, account_value: 0, next_year_premium: 0},
    policies: [{
      policy_number: "P001", product_name: "原产品", applicant: "测试客户", insured: "测试客户",
      total_paid: 1000, cash_value: 500, account_value: 0,
    }],
    schedules: [], issues: [], view: emptyView, created_at: "2026-07-17T00:00:00Z",
  };
}

const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), {
  status, headers: {"Content-Type": "application/json"},
});

const acceptConsentFor = (accountId: string) =>
  window.sessionStorage.setItem(`policy-review-consent:${accountId}`, "privacy-v4");

function authenticatedFetch(
  initialReview: Review,
  link: unknown = {enabled: false, linked: false, sync: null},
  account = {id: "admin-1", username: "admin", displayName: "管理员", role: "admin", hermesConnected: true},
) {
  let currentReview = initialReview;
  const requests: Array<{path: string; init?: RequestInit}> = [];
  const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    requests.push({path, init});
    if (path.endsWith("/api/v1/auth/status")) return json({authDisabled: false, authenticated: true, account});
    if (path.endsWith("/api/v1/auth/login") && init?.method === "POST") return json({ok: true, account});
    if (path.endsWith("/api/v1/auth/logout") && init?.method === "POST") return json({ok: true});
    if (path.endsWith("/api/v1/reviews") && (!init?.method || init.method === "GET")) return json([currentReview]);
    if (path.endsWith("/api/v1/agent-profile")) return json({display_name: "顾问", phone: null, wechat: null, qr_data_url: null});
    if (path.endsWith("/api/v1/ai/status")) return json({configured: false, authorized: false, username: "", model: null, reasoningEffort: null, entitlements: [], expiresAt: null});
    if (path.endsWith("/ai-analysis")) return json(null);
    if (path.endsWith("/integrations/reviews/review-1/link")) return json(link);
    if (path.endsWith("/api/v1/integrations/customer-candidates") && init?.method === "POST") return json([]);
    if (path.endsWith("/api/v1/reviews/review-1/draft") && init?.method === "PATCH") {
      const body = JSON.parse(String(init.body));
      currentReview = {...currentReview, ...body, revision: currentReview.revision! + 1};
      return json(currentReview);
    }
    return json({detail: `unexpected ${path}`}, 404);
  });
  vi.stubGlobal("fetch", mock);
  return {mock, requests};
}

afterEach(() => {
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/");
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("旧声明不能沿用，重新同意前明确告知备份不保证七天删除", async () => {
    window.sessionStorage.setItem("policy-review-consent:admin-1", "privacy-v3");
    const {requests} = authenticatedFetch(makeReview());
    render(<App />);
    expect(await screen.findByRole("heading", {name: "使用前请确认"})).toBeInTheDocument();
    expect(screen.getByText(/数据保留与保密责任/)).toBeInTheDocument();
    expect(screen.getByText(/备份可能保留超过七天，暂不保证七天内删除/)).toBeInTheDocument();
    expect(screen.queryByText(/加密备份按独立七天窗口到期/)).not.toBeInTheDocument();
    expect(requests.some(({path}) => path.endsWith("/reviews"))).toBe(false);
    screen.getAllByRole("checkbox").forEach(checkbox => fireEvent.click(checkbox));
    fireEvent.click(screen.getByRole("button", {name: "我已阅读并同意以上三项声明"}));
    await screen.findByRole("heading", {name: "测试客户"});
    expect(window.sessionStorage.getItem("policy-review-consent:admin-1")).toBe("privacy-v4");
    expect(screen.queryByText(/私有 7 天/)).not.toBeInTheDocument();
  });

  it("未知保单件数显示待核实，不显示零或暗示当前有效", async () => {
    acceptConsentFor("admin-1");
    const review = makeReview();
    review.summary.policy_count = null;
    authenticatedFetch(review);
    render(<App />);

    expect(await screen.findByText("本次列示保单")).toBeInTheDocument();
    expect(screen.getByText("保单件数待核实")).toBeInTheDocument();
    expect(screen.queryByText("有效保单")).not.toBeInTheDocument();
    expect(screen.queryByText("0 张保单")).not.toBeInTheDocument();
  });

  it("以服务端 authenticated 状态为准，未登录时不读取客户报告", async () => {
    const mock = vi.fn().mockResolvedValue(json({authDisabled: false, authenticated: false}));
    vi.stubGlobal("fetch", mock);
    render(<App />);

    expect(await screen.findByRole("heading", {name: "登录衡见"})).toBeInTheDocument();
    const requestedPaths = mock.mock.calls.map((call) => String(call[0]));
    expect(requestedPaths.some((path) => path.includes("/api/v1/auth/status"))).toBe(true);
    expect(requestedPaths.some((path) => path.includes("/api/v1/reviews"))).toBe(false);
  });

  it("声明确认按账号隔离，不能沿用同一浏览器中其他账号的确认", async () => {
    acceptConsentFor("admin-1");
    const {requests} = authenticatedFetch(
      makeReview(),
      {enabled: false, linked: false, sync: null},
      {id: "tester-1", username: "friend", displayName: "朋友", role: "tester", hermesConnected: false},
    );
    render(<App />);

    expect(await screen.findByRole("heading", {name: "使用前请确认"})).toBeInTheDocument();
    expect(requests.some(({path}) => path.endsWith("/api/v1/reviews"))).toBe(false);
  });

  it("保存逐保单修改时发送后端要求的 schema_version 与 revision", async () => {
    acceptConsentFor("admin-1");
    const {requests} = authenticatedFetch(makeReview());
    render(<App />);

    fireEvent.change(await screen.findByLabelText("产品名称"), {target: {value: "人工确认产品"}});
    fireEvent.click(screen.getByRole("button", {name: "保存全部修改并重新计算"}));

    await waitFor(() => expect(requests.some(({path, init}) => path.endsWith("/draft") && init?.method === "PATCH")).toBe(true));
    const request = requests.find(({path, init}) => path.endsWith("/draft") && init?.method === "PATCH")!;
    expect(JSON.parse(String(request.init?.body))).toMatchObject({
      schema_version: 1,
      revision: 3,
      policies: [{product_name: "人工确认产品", review_state: "edited"}],
    });
  });

  it("分别展示 Hermes 三类状态，并在未加密导出前二次确认", async () => {
    acceptConsentFor("admin-1");
    const {requests} = authenticatedFetch(makeReview("confirmed"), {
      enabled: true, linked: true, externalCustomerId: "hermes-1", confirmedBy: "admin",
      confirmedAt: "2026-07-17T00:00:00Z",
      sync: {
        status: "needs_attention", external_review_id: "external-review-1", error_code: "MEMORY_TIMEOUT",
        file_status: "synced", memory_status: "needs_attention", withdrawal_status: "not_requested",
      },
    });
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<App />);

    const statusGrid = await screen.findByLabelText("Hermes 同步状态");
    expect(within(statusGrid).getByText("已同步")).toBeInTheDocument();
    expect(within(statusGrid).getByText("需处理")).toBeInTheDocument();
    expect(within(statusGrid).getByText("未请求")).toBeInTheDocument();

    const initialStatusReads = requests.filter(({path}) => path.endsWith("/integrations/reviews/review-1/link")).length;
    fireEvent.click(screen.getByRole("button", {name: "刷新同步状态"}));
    await waitFor(() => expect(
      requests.filter(({path}) => path.endsWith("/integrations/reviews/review-1/link")).length,
    ).toBe(initialStatusReads + 1));

    fireEvent.click(screen.getByRole("button", {name: "PDF（未加密）"}));
    fireEvent.click(screen.getByRole("button", {name: "长图（未加密）"}));
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(requests.some(({path}) => path.endsWith("/exports"))).toBe(false);
  });

  it("普通账号未绑定独立 Hermes 时不展示入口，也不读取管理员连接", async () => {
    acceptConsentFor("tester-1");
    const {requests} = authenticatedFetch(
      makeReview("confirmed"),
      {enabled: true, linked: false, sync: null},
      {id: "tester-1", username: "friend", displayName: "朋友", role: "tester", hermesConnected: false},
    );
    render(<App />);

    await screen.findByRole("heading", {name: "测试客户"});
    expect(screen.queryByText("关联并追加客户保单检视")).not.toBeInTheDocument();
    expect(screen.queryByText("AI 深度解读")).not.toBeInTheDocument();
    expect(requests.some(({path}) => path.includes("/integrations/"))).toBe(false);
  });

  it("普通账号仅在绑定自己的 Hermes 后显示导入区，仍不显示 AI", async () => {
    acceptConsentFor("tester-2");
    const {requests} = authenticatedFetch(
      makeReview("confirmed"),
      {enabled: true, linked: false, sync: null},
      {id: "tester-2", username: "friend2", displayName: "朋友二", role: "tester", hermesConnected: true},
    );
    render(<App />);

    expect(await screen.findByText("关联并追加客户保单检视")).toBeInTheDocument();
    expect(screen.queryByText("AI 深度解读")).not.toBeInTheDocument();
    await waitFor(() => expect(requests.some(({path}) => path.endsWith("/integrations/reviews/review-1/link"))).toBe(true));

    fireEvent.click(await screen.findByRole("button", {name: /查找 Hermes 客户/}));
    await waitFor(() => expect(
      requests.some(({path}) => path.endsWith("/api/v1/integrations/customer-candidates")),
    ).toBe(true));
    const search = requests.find(({path}) => path.endsWith("/api/v1/integrations/customer-candidates"))!;
    expect(search.path).not.toContain("?");
    expect(search.init?.method).toBe("POST");
    expect(JSON.parse(String(search.init?.body))).toEqual({name: makeReview("confirmed").customer_name});
  });

  it("退出登录时清除上一账号的状态提示", async () => {
    acceptConsentFor("admin-1");
    authenticatedFetch(makeReview());
    render(<App />);

    await screen.findByRole("heading", {name: "测试客户"});
    fireEvent.click(screen.getByRole("button", {name: "退出"}));

    expect(await screen.findByRole("heading", {name: "登录衡见"})).toBeInTheDocument();
    expect(screen.getByText("基础检视无需 AI，也能完整解析与导出")).toBeInTheDocument();
    expect(screen.queryByText("声明已确认，可以上传 PDF 开始检视")).not.toBeInTheDocument();
  });

  it("退出或认证失效时清除已选择的 PDF，下一账号不能沿用", async () => {
    acceptConsentFor("admin-1");
    authenticatedFetch(makeReview());
    render(<App />);

    const input = await screen.findByLabelText("选择加密 PDF");
    fireEvent.change(input, {
      target: {files: [new File(["private"], "previous-user.pdf", {type: "application/pdf"})]},
    });
    expect(screen.getByRole("button", {name: "开始检视"})).toBeEnabled();

    fireEvent.click(screen.getByRole("button", {name: "退出"}));
    await screen.findByRole("heading", {name: "登录衡见"});
    fireEvent.change(screen.getByLabelText("账号"), {target: {value: "admin"}});
    fireEvent.change(screen.getByLabelText("密码"), {target: {value: "password"}});
    fireEvent.click(screen.getByRole("button", {name: "安全登录"}));

    await screen.findByRole("heading", {name: "使用前请确认"});
    screen.getAllByRole("checkbox").forEach((checkbox) => fireEvent.click(checkbox));
    fireEvent.click(screen.getByRole("button", {name: "我已阅读并同意以上三项声明"}));
    await screen.findByRole("heading", {name: "测试客户"});
    expect(screen.getByRole("button", {name: "开始检视"})).toBeDisabled();
    expect(screen.queryByText("previous-user.pdf")).not.toBeInTheDocument();
  });

  it("从 URL 片段读取一次性邀请码并立即清除，邀请码不进入查询参数", async () => {
    window.history.replaceState(null, "", "/#invite=one-time-secret-code-that-is-long-enough");
    const requests: Array<{path: string; init?: RequestInit}> = [];
    const mock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      requests.push({path, init});
      if (path.endsWith("/api/v1/auth/status")) return json({authDisabled: false, authenticated: false, account: null});
      if (path.endsWith("/api/v1/auth/register")) return json({
        ok: true,
        account: {id: "tester-new", username: "newfriend", displayName: "新朋友", role: "tester", hermesConnected: false},
        recoveryKey: "tester-only-recovery-key-that-is-long-enough",
      }, 201);
      return json({detail: `unexpected ${path}`}, 404);
    });
    vi.stubGlobal("fetch", mock);
    render(<App />);

    expect(await screen.findByRole("heading", {name: "创建测试账号"})).toBeInTheDocument();
    expect(window.location.hash).toBe("");
    expect(window.location.search).toBe("");
    fireEvent.change(screen.getByLabelText("账号名（英文、数字）"), {target: {value: "newfriend"}});
    fireEvent.change(screen.getByLabelText("显示姓名"), {target: {value: "新朋友"}});
    fireEvent.change(screen.getByLabelText("设置密码（至少 12 位）"), {target: {value: "new-password-at-least-12"}});
    fireEvent.click(screen.getByRole("button", {name: "创建独立账号"}));

    expect(await screen.findByRole("heading", {name: "保存本人恢复密钥"})).toBeInTheDocument();
    expect(screen.getByLabelText("恢复密钥")).toHaveValue(
      "tester-only-recovery-key-that-is-long-enough",
    );
    fireEvent.click(screen.getByRole("button", {name: "我已安全保存，继续"}));
    expect(await screen.findByRole("heading", {name: "使用前请确认"})).toBeInTheDocument();
    const registration = requests.find(({path}) => path.endsWith("/api/v1/auth/register"));
    expect(registration).toBeDefined();
    expect(JSON.parse(String(registration!.init?.body))).toMatchObject({
      invitation_code: "one-time-secret-code-that-is-long-enough",
      username: "newfriend",
    });
    expect(registration!.path).not.toContain("one-time-secret-code-that-is-long-enough");
  });
});
