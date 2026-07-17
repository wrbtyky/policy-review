import { FormEvent, useEffect, useState } from "react";
import type { CSSProperties } from "react";

type Issue = { message: string; severity: string; resolved?: boolean };
type Review = {
  id: string;
  customer_id: string;
  customer_name: string;
  status: string;
  summary: Record<string, any>;
  policies: Array<Record<string, any>>;
  schedules: Array<Record<string, any>>;
  issues: Issue[];
  view: Record<string, any>;
  created_at: string;
};
type AgentProfile = {
  display_name: string;
  phone: string | null;
  wechat: string | null;
  qr_data_url: string | null;
};
type ExportFormat = "pdf" | "png" | "html";
type AIClaim = {
  title: string; content: string; severity: "info" | "attention" | "important";
  field_refs: string[]; page_refs: number[]; uncertainty: string | null;
};
type AIAnalysis = {
  id: string; review_id: string; snapshot_id: string | null; model: string;
  reasoning_effort: string; approved: boolean; approved_by: string | null;
  approved_at: string | null; created_at: string; updated_at: string;
  draft: {summary: string; claims: AIClaim[]; disclaimer: string};
};
type AIStatus = {
  configured: boolean; authorized: boolean; username: string; model: string | null;
  reasoningEffort: string | null; entitlements: string[]; expiresAt: string | null;
};
type CandidateMatch = {
  candidate: {
    external_customer_id: string; display_name: string; phone_suffix: string | null;
    birth_date: string | null; id_suffix: string | null;
  };
  evidence: {rule: string; score: number; allow_auto_link: boolean; field_results: Record<string, boolean>};
};
type HermesLinkStatus = {
  enabled: boolean; linked: boolean; externalCustomerId: string | null;
  confirmedBy: string | null; confirmedAt: string | null;
  sync: {status: string; external_review_id: string | null; error_code: string | null} | null;
};

const CONSENT_VERSION = "privacy-v2";
const CONSENT_ITEMS = [
  {
    key: "privacy",
    title: "数据安全与七天自动删除",
    text: "原始 PDF、解密副本、PDF 密码和页面预览仅用于本次处理，完成、失败或超时后自动删除。系统管理的检视资料最长保留 7 天，到期自动级联删除。只有操作人主动确认客户对应关系并点击写入时，已审核保单资料才会复制到 Hermes 客户文件夹及 Nowledge Mem，作为客户档案持续保存，直至操作人撤回或删除；这部分不属于七天临时资料。系统不会向未经授权的第三方提供资料，操作人应对下载、转发、备份及 Hermes 客户档案的保密性负责。",
  },
  {
    key: "reference",
    title: "结论来源与使用限制",
    text: "所有结论均基于操作人上传的 PDF 文档及系统当前解析规则生成。系统仍可能存在识别错误、资料缺失或可以继续优化的地方，所有结论仅供参考与研究，正式决定前必须对照保险合同并人工复核。",
  },
  {
    key: "unofficial",
    title: "非官方系统声明",
    text: "本系统并非任何保险公司的官方系统，不代表保险公司意见或承诺，仅用于保单资料整理、参考和研究。保险责任、金额、状态及最终解释均以保险合同和保险公司核定为准。",
  },
] as const;

const money = (value: number) => new Intl.NumberFormat("zh-CN", {
  style: "currency", currency: "CNY", maximumFractionDigits: 0,
}).format(value || 0);

async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(path, { credentials: "include", ...options });
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: "请求失败" }));
    throw new Error(body.detail || "请求失败");
  }
  return response.json();
}

export default function App() {
  const [reviews, setReviews] = useState<Review[]>([]);
  const [active, setActive] = useState<Review | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [passwords, setPasswords] = useState<Record<number, string>>({});
  const [customerName, setCustomerName] = useState("");
  const [exportPassword, setExportPassword] = useState("");
  const [exporting, setExporting] = useState<ExportFormat | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("基础检视无需 AI，也能完整解析与导出");
  const [showAgent, setShowAgent] = useState(false);
  const [agent, setAgent] = useState<AgentProfile>({
    display_name: "专属保险顾问", phone: null, wechat: null, qr_data_url: null,
  });
  const [authReady, setAuthReady] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [authDisabled, setAuthDisabled] = useState(true);
  const [loginForm, setLoginForm] = useState({username: "", password: "", totp: ""});
  const [consentAccepted, setConsentAccepted] = useState(
    () => window.sessionStorage.getItem("policy-review-consent") === CONSENT_VERSION,
  );
  const [consents, setConsents] = useState<Record<string, boolean>>({});
  const [aiStatus, setAiStatus] = useState<AIStatus | null>(null);
  const [aiAnalysis, setAiAnalysis] = useState<AIAnalysis | null>(null);
  const [aiKey, setAiKey] = useState("");
  const [aiCurrentPassword, setAiCurrentPassword] = useState("");
  const [aiBusy, setAiBusy] = useState(false);
  const [hermesStatus, setHermesStatus] = useState<HermesLinkStatus | null>(null);
  const [hermesCandidates, setHermesCandidates] = useState<CandidateMatch[]>([]);
  const [hermesBusy, setHermesBusy] = useState(false);

  async function refresh(preferredId?: string) {
    const rows = await api<Review[]>("/api/v1/reviews");
    setReviews(rows);
    const target = rows.find((row) => row.id === (preferredId || active?.id)) || rows[0] || null;
    setActive(target);
  }

  useEffect(() => {
    void (async () => {
      try {
        const status = await api<{authDisabled: boolean}>("/api/v1/auth/status");
        setAuthDisabled(status.authDisabled);
        if (consentAccepted) await refresh();
        setAuthenticated(true);
        if (consentAccepted) {
          void api<AgentProfile>("/api/v1/agent-profile").then(setAgent).catch(() => undefined);
        }
      } catch { setAuthenticated(false); }
      finally { setAuthReady(true); }
    })();
  }, []);
  useEffect(() => { setCustomerName(active?.customer_name || ""); }, [active?.id]);
  useEffect(() => {
    setAiAnalysis(null); setHermesCandidates([]);
    if (!active?.id) return;
    void loadAI(active.id);
    void loadHermesStatus(active.id);
  }, [active?.id]);

  async function loadAI(reviewId: string) {
    try {
      const [status, analysis] = await Promise.all([
        api<AIStatus>("/api/v1/ai/status"),
        api<AIAnalysis | null>(`/api/v1/reviews/${reviewId}/ai-analysis`),
      ]);
      setAiStatus(status); setAiAnalysis(analysis);
    } catch { setAiStatus(null); setAiAnalysis(null); }
  }

  async function activateAI(event: FormEvent) {
    event.preventDefault(); setAiBusy(true);
    try {
      const status = await api<AIStatus>("/api/v1/ai/activate", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({license_key: aiKey.trim(), current_password: aiCurrentPassword}),
      });
      setAiStatus(status); setAiKey(""); setAiCurrentPassword("");
      setMessage("AI 解读权限已绑定当前登录账号");
    } catch (error) { setMessage((error as Error).message); }
    finally { setAiBusy(false); }
  }

  async function generateAI() {
    if (!active) return; setAiBusy(true); setMessage("Hermes 正在生成 AI 解读草稿…");
    try {
      const analysis = await api<AIAnalysis>(`/api/v1/reviews/${active.id}/ai-analysis`, {method: "POST"});
      setAiAnalysis(analysis); setMessage("AI 草稿已生成，请编辑并人工确认");
    } catch (error) { setMessage((error as Error).message); }
    finally { setAiBusy(false); }
  }

  async function saveAI() {
    if (!aiAnalysis) return; setAiBusy(true);
    try {
      const saved = await api<AIAnalysis>(`/api/v1/ai-sessions/${aiAnalysis.id}/draft`, {
        method: "PATCH", headers: {"Content-Type": "application/json"},
        body: JSON.stringify(aiAnalysis.draft),
      });
      setAiAnalysis(saved); setMessage("AI 解读草稿已保存，修改后需重新确认");
    } catch (error) { setMessage((error as Error).message); }
    finally { setAiBusy(false); }
  }

  async function approveAI() {
    if (!aiAnalysis) return; setAiBusy(true);
    try {
      const saved = await api<AIAnalysis>(`/api/v1/ai-sessions/${aiAnalysis.id}/approve`, {method: "POST"});
      setAiAnalysis(saved); setMessage("AI 解读已人工确认，将进入网页和导出报告");
    } catch (error) { setMessage((error as Error).message); }
    finally { setAiBusy(false); }
  }

  function updateAIClaim(index: number, patch: Partial<AIClaim>) {
    if (!aiAnalysis) return;
    const claims = aiAnalysis.draft.claims.map((claim, claimIndex) => claimIndex === index ? {...claim, ...patch} : claim);
    setAiAnalysis({...aiAnalysis, approved: false, draft: {...aiAnalysis.draft, claims}});
  }

  async function loadHermesStatus(reviewId: string) {
    try { setHermesStatus(await api<HermesLinkStatus>(`/api/v1/integrations/reviews/${reviewId}/link`)); }
    catch { setHermesStatus(null); }
  }

  async function searchHermes() {
    if (!active) return; setHermesBusy(true);
    try {
      const rows = await api<CandidateMatch[]>(`/api/v1/integrations/customer-candidates?name=${encodeURIComponent(active.customer_name)}`);
      setHermesCandidates(rows);
      setMessage(rows.length ? `找到 ${rows.length} 个 Hermes 候选客户，请人工确认` : "Hermes 中未找到同名候选客户");
    } catch (error) { setMessage((error as Error).message); }
    finally { setHermesBusy(false); }
  }

  async function linkHermes(candidate: CandidateMatch) {
    if (!active) return; setHermesBusy(true);
    try {
      await api("/api/v1/integrations/customer-links", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({customer_id: active.customer_id, external_customer_id: candidate.candidate.external_customer_id, source_system: "hermes"}),
      });
      setHermesCandidates([]); await loadHermesStatus(active.id);
      setMessage("已人工确认并关联 Hermes 客户；尚未写入检视结果");
    } catch (error) { setMessage((error as Error).message); }
    finally { setHermesBusy(false); }
  }

  async function syncHermes() {
    if (!active) return; setHermesBusy(true);
    try {
      await api(`/api/v1/integrations/reviews/${active.id}/sync`, {method: "POST"});
      await loadHermesStatus(active.id); setMessage("检视结果已追加到选定的 Hermes 客户资料");
    } catch (error) { setMessage((error as Error).message); }
    finally { setHermesBusy(false); }
  }

  async function upload(event: FormEvent) {
    event.preventDefault();
    if (!consentAccepted || !files.length) return;
    setBusy(true);
    try {
      const form = new FormData();
      files.forEach((file) => form.append("files", file));
      const job = await api<{id: string; files: Array<{id: string}>}>("/api/v1/review-jobs", {
        method: "POST", headers: {"X-Policy-Review-Consent": CONSENT_VERSION}, body: form,
      });
      const passwordMap = Object.fromEntries(job.files.map((file, index) => [file.id, passwords[index] || ""]));
      await api(`/api/v1/review-jobs/${job.id}/unlock`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passwords: passwordMap }),
      });
      setMessage("正在解析，原 PDF 完成后会自动删除…");
      const timer = window.setInterval(async () => {
        const state = await api<any>(`/api/v1/review-jobs/${job.id}`);
        setMessage(`${state.message} · ${state.progress}%`);
        if (["completed", "failed", "expired", "awaiting_password"].includes(state.status)) {
          window.clearInterval(timer);
          setBusy(false);
          if (state.status === "completed") {
            await refresh(state.review_id);
            setFiles([]); setPasswords({});
          }
        }
      }, 1500);
    } catch (error) {
      setBusy(false); setMessage((error as Error).message);
    }
  }

  async function saveCustomerName() {
    if (!active || !customerName.trim()) return;
    const updated = await api<Review>(`/api/v1/reviews/${active.id}/draft`, {
      method: "PATCH", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ customer_name: customerName.trim() }),
    });
    setActive(updated); await refresh(updated.id); setMessage("客户姓名已保存");
  }

  async function resolveIssue(index: number) {
    if (!active) return;
    const updated = await api<Review>(`/api/v1/reviews/${active.id}/issues/${index}/resolve`, {
      method: "POST",
    });
    setActive(updated); await refresh(updated.id);
  }

  async function confirmReview() {
    if (!active) return;
    try {
      const updated = await api<Review>(`/api/v1/reviews/${active.id}/confirm`, { method: "POST" });
      setActive(updated); await refresh(updated.id); setMessage("人工确认完成，可以导出报告");
    } catch (error) { setMessage((error as Error).message); }
  }

  async function download(format: ExportFormat) {
    if (!active) return;
    if (format === "html" && exportPassword.length < 6) {
      setMessage("离线 HTML 必须设置至少 6 位导出密码"); return;
    }
    if (format === "pdf" && exportPassword && exportPassword.length < 6) {
      setMessage("PDF 导出密码至少 6 位；不加密时请清空密码框"); return;
    }

    const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent)
      || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    // iOS 必须在用户点击的同步阶段创建窗口，否则异步生成后会被当作弹窗拦截。
    const previewWindow = isIOS ? window.open("", "_blank") : null;
    setExporting(format);
    setMessage(`正在生成 ${format.toUpperCase()}，请稍候…`);
    try {
      const password = format === "png" ? null : exportPassword || null;
      const response = await fetch(`/api/v1/reviews/${active.id}/exports`, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ format, password }),
      });
      if (!response.ok) {
        const text = await response.text();
        let detail = `导出失败（HTTP ${response.status}）`;
        try { detail = JSON.parse(text).detail || detail; } catch { if (text) detail = text; }
        throw new Error(detail);
      }
      const blob = await response.blob();
      if (!blob.size) throw new Error("服务器返回了空文件，请查看 API 日志");

      const url = URL.createObjectURL(blob);
      const safeName = active.customer_name.replace(/[\\/:*?"<>|]/g, "_");
      if (previewWindow) {
        previewWindow.location.href = url;
      } else {
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `${safeName}-保单检视.${format}`;
        anchor.style.display = "none";
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
      }
      // 不能立即撤销：Safari 和部分移动浏览器会在 click 返回后才开始读取 Blob。
      window.setTimeout(() => URL.revokeObjectURL(url), isIOS ? 300_000 : 60_000);
      setMessage(
        isIOS
          ? `${format.toUpperCase()} 已生成，请在新页面中使用“分享/存储到文件”`
          : `${format.toUpperCase()} 已生成并开始下载`,
      );
    } catch (error) {
      previewWindow?.close();
      setMessage((error as Error).message || "导出失败，请查看服务器日志");
    } finally {
      setExporting(null);
    }
  }

  async function saveAgent(event: FormEvent) {
    event.preventDefault();
    try {
      const saved = await api<AgentProfile>("/api/v1/agent-profile", {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(agent),
      });
      setAgent(saved); setShowAgent(false); setMessage("顾问信息已保存，将用于后续导出报告");
    } catch (error) { setMessage((error as Error).message); }
  }

  function selectQr(file?: File) {
    if (!file) return;
    if (!file.type.match(/^image\/(png|jpeg)$/) || file.size > 1_500_000) {
      setMessage("二维码请使用 1.5 MB 以内的 PNG 或 JPEG 图片"); return;
    }
    const reader = new FileReader();
    reader.onload = () => setAgent({...agent, qr_data_url: String(reader.result)});
    reader.readAsDataURL(file);
  }

  async function signIn(event: FormEvent) {
    event.preventDefault();
    try {
      await api("/api/v1/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({...loginForm, totp: loginForm.totp || null}),
      });
      setAuthenticated(true); setLoginForm({...loginForm, password: "", totp: ""}); setMessage("登录成功");
      if (consentAccepted) {
        await refresh();
        void api<AgentProfile>("/api/v1/agent-profile").then(setAgent).catch(() => undefined);
      }
    } catch (error) { setMessage((error as Error).message); }
  }

  async function signOut() {
    await api("/api/v1/auth/logout", {method: "POST"});
    window.sessionStorage.removeItem("policy-review-consent");
    setConsentAccepted(false); setConsents({});
    setAuthenticated(false); setReviews([]); setActive(null);
  }

  async function acceptConsent(event: FormEvent) {
    event.preventDefault();
    if (!CONSENT_ITEMS.every((item) => consents[item.key])) return;
    window.sessionStorage.setItem("policy-review-consent", CONSENT_VERSION);
    setConsentAccepted(true);
    setMessage("声明已确认，可以上传 PDF 开始检视");
    await refresh();
    void api<AgentProfile>("/api/v1/agent-profile").then(setAgent).catch(() => undefined);
  }

  const unresolved = active?.issues.filter((issue) => issue.severity !== "info" && !issue.resolved) || [];
  const reportView = active?.view || {
    categories: [], members: [], matrixCategoryKeys: [], matrixCategoryLabels: {},
    coverageRows: [], scheduleRows: [], annualRows: [], educationCards: [], allocationCards: [],
    rateContext: {title: "", subtitle: "", accounts: [], observations: [], disclaimer: ""},
    insights: {checklist: [], highlights: [], memberAttention: [], primaryConcern: null},
  };

  if (!authReady) return <main className="auth-screen"><div className="auth-card"><span className="eyebrow">POLICY REVIEW</span><h1>衡见</h1><p>正在检查私有服务…</p></div></main>;
  if (!authenticated) return <main className="auth-screen"><form className="auth-card" onSubmit={signIn}><span className="eyebrow">PRIVATE POLICY REVIEW</span><h1>登录衡见</h1><p>{message}</p><label>账号<input autoComplete="username" required value={loginForm.username} onChange={(event) => setLoginForm({...loginForm, username: event.target.value})} /></label><label>密码<input type="password" autoComplete="current-password" required value={loginForm.password} onChange={(event) => setLoginForm({...loginForm, password: event.target.value})} /></label><label>动态验证码（如已配置）<input inputMode="numeric" autoComplete="one-time-code" value={loginForm.totp} onChange={(event) => setLoginForm({...loginForm, totp: event.target.value})} /></label><button>安全登录</button></form></main>;
  if (!consentAccepted) return <main className="consent-screen"><form className="consent-card" onSubmit={acceptConsent}><div className="consent-heading"><span className="eyebrow">BEFORE YOU START</span><h1>使用前请确认</h1><p>三项声明必须逐项阅读并勾选，确认后才能进入上传页面。本次确认只在当前浏览器会话内有效。</p></div><div className="consent-list">{CONSENT_ITEMS.map((item, index) => <label className={consents[item.key] ? "consent-item checked" : "consent-item"} key={item.key}><input type="checkbox" checked={Boolean(consents[item.key])} onChange={(event) => setConsents({...consents, [item.key]: event.target.checked})} /><span><b>{index + 1}. {item.title}</b><small>{item.text}</small></span></label>)}</div><button disabled={!CONSENT_ITEMS.every((item) => consents[item.key])}>我已阅读并同意以上三项声明</button></form></main>;

  return <main>
    <header className="topbar">
      <div><span className="eyebrow">POLICY REVIEW</span><h1>衡见</h1></div>
      <div className="top-actions"><span className="privacy">私有 · 最长保留 7 天</span><button onClick={() => setShowAgent(!showAgent)}>顾问信息</button>{!authDisabled && <button className="subtle" onClick={signOut}>退出</button>}</div>
    </header>
    {showAgent && <form className="agent-settings" onSubmit={saveAgent}>
      <div><span className="eyebrow">REPORT IDENTITY</span><h3>报告顾问信息</h3><p>保存后会进入 PDF、长图与加密离线 HTML。</p></div>
      <label>显示姓名<input required value={agent.display_name} onChange={(event) => setAgent({...agent, display_name: event.target.value})} /></label>
      <label>联系电话<input value={agent.phone || ""} onChange={(event) => setAgent({...agent, phone: event.target.value || null})} /></label>
      <label>微信号<input value={agent.wechat || ""} onChange={(event) => setAgent({...agent, wechat: event.target.value || null})} /></label>
      <label>微信二维码<input type="file" accept="image/png,image/jpeg" onChange={(event) => selectQr(event.target.files?.[0])} /></label>
      {agent.qr_data_url && <div className="qr-preview"><img src={agent.qr_data_url} alt="微信二维码预览" /><button type="button" onClick={() => setAgent({...agent, qr_data_url: null})}>移除二维码</button></div>}
      <button className="save-agent">保存顾问信息</button>
    </form>}
    <section className="hero">
      <div><p className="eyebrow">让复杂保单回到清晰事实</p><h2>上传一次，校验后直接交付。</h2><p>{message}</p></div>
      <form className="upload" onSubmit={upload}>
        <label>选择加密 PDF<input type="file" accept="application/pdf" multiple onChange={(event) => setFiles(Array.from(event.target.files || []))} /></label>
        {files.map((file, index) => <label key={`${file.name}-${index}`}>{file.name}<input type="password" value={passwords[index] || ""} onChange={(event) => setPasswords({...passwords, [index]: event.target.value})} placeholder="密码只在本次任务内存中使用" /></label>)}
        <button disabled={busy || !files.length}>{busy ? "正在处理" : "开始检视"}</button>
      </form>
    </section>
    <section className="workspace">
      <aside><h3>最近检视</h3>{reviews.length === 0 && <p className="muted">还没有报告</p>}{reviews.map((review) => <button className={active?.id === review.id ? "selected" : ""} onClick={() => setActive(review)} key={review.id}><b>{review.customer_name}</b><span>{review.summary.policy_count || 0} 张保单</span></button>)}</aside>
      <article>
        {!active ? <div className="empty"><span>01</span><h3>从原始 PDF 开始</h3><p>金额和日期由确定性解析器负责，AI 永远不是事实源。</p></div> : <>
          <div className="report-head"><div><span className="eyebrow">保障全景</span><h2>{active.customer_name}</h2></div><span className={`status ${active.status}`}>{active.status === "confirmed" ? "已确认" : "待校验"}</span></div>
          <div className="metrics"><div><small>有效保单</small><strong>{active.summary.policy_count}</strong><span>张</span></div><div><small>累计已交</small><strong>{money(active.summary.total_paid)}</strong></div><div><small>现金价值</small><strong>{money(active.summary.cash_value)}</strong></div><div><small>账户价值</small><strong>{money(active.summary.account_value)}</strong></div><div><small>未来一年待交</small><strong>{money(active.summary.next_year_premium)}</strong></div></div>
          {active.status === "draft" && <div className="review-controls"><div><label>确认客户姓名<input value={customerName} onChange={(event) => setCustomerName(event.target.value)} /></label><button onClick={saveCustomerName}>保存姓名</button></div><p>解析结果必须由营销员确认后才能导出。</p></div>}
          {active.issues.length > 0 && <div className="issues"><b>发布前请核对</b>{active.issues.map((issue, index) => <div className={issue.resolved ? "issue resolved" : "issue"} key={index}><p>{issue.message}</p>{active.status === "draft" && !issue.resolved && issue.severity !== "info" && <button onClick={() => resolveIssue(index)}>已对照原报告确认</button>}{issue.resolved && <span>已确认</span>}</div>)}</div>}
          {active.status === "draft" && <button className="confirm" disabled={unresolved.length > 0} onClick={confirmReview}>{unresolved.length ? `还有 ${unresolved.length} 项待确认` : "确认数据并生成快照"}</button>}
          {active.status === "confirmed" && <div className="exports"><div><h3>导出正式报告</h3><p>密码可用于 PDF；离线 HTML 必须设置密码。生成期间请不要重复点击。</p></div><input type="password" value={exportPassword} onChange={(event) => setExportPassword(event.target.value)} placeholder="可选导出密码（HTML 必填）" /><div><button disabled={exporting !== null} onClick={() => download("pdf")}>{exporting === "pdf" ? "正在生成…" : "PDF"}</button><button disabled={exporting !== null} onClick={() => download("png")}>{exporting === "png" ? "正在生成…" : "长图"}</button><button disabled={exporting !== null} onClick={() => download("html")}>{exporting === "html" ? "正在生成…" : "加密 HTML"}</button></div></div>}
          <nav className="report-tabs" aria-label="保单检视视角">
            <a href="#portfolio-view">保单结构</a><a href="#family-view">家庭成员</a><a href="#analysis-view">自动解读</a><a href="#payment-view">缴费计划</a><a href="#policy-list-view">保单清单</a>
          </nav>

          <section className="panorama-section" id="portfolio-view">
            <div className="panorama-title"><div><span>01</span><h3>保单结构总览</h3></div><p>按主险名称与类别进行确定性归类，仅表示存在相关保单，不代表保障额度充足。</p></div>
            <div className="category-grid">{reportView.categories.map((category: any) => <div className="category-card" style={{"--category-color": category.color} as CSSProperties} key={category.key}><b>{category.label}</b><small>{category.description}</small><strong>{category.count} 张</strong><span>涉及 {category.memberCount} 位家庭成员</span></div>)}</div>
            {reportView.coverageRows.length > 0 && <><div className="subsection-title"><h4>保障责任汇总</h4><span>来自原报告汇总页</span></div><div className="coverage-grid">{reportView.coverageRows.map((item: any) => <div key={item.key}><span>{item.label}</span><b>{String(item.value)}</b></div>)}</div></>}
            <div className="subsection-title"><h4>六类保障解决什么问题</h4><span>通用知识，不构成个性化投保建议</span></div>
            <div className="education-grid">{reportView.educationCards.map((item: any) => <div className="education-card" style={{"--category-color": reportView.categories.find((category: any) => category.key === item.key)?.color || "#667085"} as CSSProperties} key={item.key}><div><b>{item.label}</b><span>{item.slogan}</span></div><ul>{item.functions.map((value: string) => <li key={value}>{value}</li>)}</ul><p>{item.verify}</p></div>)}</div>
            <div className="subsection-title"><h4>家庭保险资产配置推荐</h4><span>按功能分层的检视框架，不推荐具体产品或个性化保额</span></div>
            <div className="allocation-grid">{reportView.allocationCards.map((item: any) => <div className={`allocation-card ${item.status}`} key={item.key}><div><span>{item.account}</span><b>{item.label}</b></div><p>{item.purpose}</p><strong>{item.evidence}</strong>{item.pending > 0 && <em>{item.pending} 位出现报告汇总为 0，需优先核对</em>}<small>{item.reviewFocus}</small></div>)}</div>
          </section>

          <section className="panorama-section" id="family-view">
            <div className="panorama-title"><div><span>02</span><h3>家庭成员保障视角</h3></div><p>先看每位家庭成员有哪些保单，再通过矩阵横向对比六大险种。</p></div>
            <div className="member-cards">{reportView.members.map((member: any) => <div className="member-card" key={member.name}><div><b>{member.name}</b><span>{member.policyCount} 张保单</span></div>{reportView.matrixCategoryKeys.map((key: string) => <p key={key}><span>{reportView.matrixCategoryLabels[key]}</span><b className={`coverage-status ${member.coverage[key].status}`}>{member.coverage[key].label}</b></p>)}</div>)}</div>
            <div className="subsection-title"><h4>家庭成员 × 险种矩阵</h4><span>可左右滑动查看</span></div>
            <div className="matrix-legend"><span className="confirmed">明确金额</span><span className="present">已有保单，额度待确认</span><span className="reported_zero">原报告汇总为 0</span><span className="not_seen">本次资料未见</span></div>
            <div className="data-table-wrap"><table className="matrix-table"><thead><tr><th>家庭成员</th>{reportView.matrixCategoryKeys.map((key: string) => <th key={key}>{reportView.matrixCategoryLabels[key]}</th>)}</tr></thead><tbody>{reportView.members.map((member: any) => <tr key={member.name}><th>{member.name}<small>{member.policyCount} 张</small></th>{reportView.matrixCategoryKeys.map((key: string) => <td key={key} className={member.coverage[key].status}>{member.coverage[key].label}</td>)}</tr>)}</tbody></table></div>
          </section>

          <section className="panorama-section" id="analysis-view">
            <div className="panorama-title"><div><span>03</span><h3>家庭保障自动解读</h3></div><p>{reportView.insights.method}。结论均来自已识别字段，并保留“待确认”状态。</p></div>
            {reportView.insights.primaryConcern && <div className={`primary-concern priority-${reportView.insights.primaryConcern.priority.toLowerCase()}`}><span>{reportView.insights.primaryConcern.priority} 首要关注</span><b>{reportView.insights.primaryConcern.member}</b><p>{reportView.insights.primaryConcern.text}</p></div>}
            <div className="subsection-title"><h4>家庭保障状况梳理</h4><span>不使用总分，避免把资料缺失误判为保障不足</span></div>
            <div className="checklist-grid">{reportView.insights.checklist.map((item: any, index: number) => <div className={`checklist-card ${item.status}`} key={item.key}><div><span>{String(index + 1).padStart(2, "0")}</span><b>{item.title}</b><em>{({good: "已确认", attention: "需关注", pending: "待评估", info: "已识别"} as Record<string, string>)[item.status]}</em></div><strong>{item.finding}</strong><p>{item.basis}</p></div>)}</div>
            <div className="subsection-title"><h4>家庭保障亮点</h4><span>仅展示有字段依据的积极事实</span></div>
            <div className="highlight-list">{reportView.insights.highlights.map((item: string) => <p key={item}>{item}</p>)}</div>
            <div className="subsection-title"><h4>保障优化建议</h4><span>按家庭成员排列：P0 优先核对 · P1 重要关注 · P2 后续完善</span></div>
            <div className="attention-grid">{reportView.insights.memberAttention.map((member: any) => <div className="attention-card" key={member.name}><div><b>{member.name}</b><span>{member.relation}</span></div>{member.items.map((item: any) => <p key={`${item.priority}-${item.text}`}><em className={item.priority.toLowerCase()}>{item.priority}</em>{item.text}</p>)}</div>)}</div>
            <p className="analysis-disclaimer">{reportView.insights.disclaimer}</p>
            <div className="rate-context"><div className="rate-context-head"><span>长期规划知识</span><h4>{reportView.rateContext.title}</h4><p>{reportView.rateContext.subtitle}</p></div><div className="account-grid">{reportView.rateContext.accounts.map((item: any, index: number) => <div key={item.key}><span>账户 {index + 1}</span><b>{item.label}</b><p>{item.purpose}</p><small>{item.boundary}</small></div>)}</div><ul>{reportView.rateContext.observations.map((item: string) => <li key={item}>{item}</li>)}</ul><p className="rate-disclaimer">{reportView.rateContext.disclaimer}</p></div>
            {aiAnalysis?.approved && <div className="approved-ai"><div><span>已由保险顾问人工确认</span><h4>AI 深度解读</h4><p>{aiAnalysis.draft.summary}</p></div><div className="approved-ai-claims">{aiAnalysis.draft.claims.map((claim, index) => <article key={`${claim.title}-${index}`}><span>{({info: "提示", attention: "需关注", important: "重要"} as const)[claim.severity]}</span><b>{claim.title}</b><p>{claim.content}</p>{claim.uncertainty && <em>待确认：{claim.uncertainty}</em>}</article>)}</div><p className="analysis-disclaimer">{aiAnalysis.draft.disclaimer}</p></div>}
          </section>

          {active.schedules.length > 0 && <section className="panorama-section" id="payment-view">
            <div className="panorama-title"><div><span>04</span><h3>未来缴费与家庭现金流</h3></div><p>同时展示未来一年和未来十年待交费，是否形成压力仍需结合家庭收入与负债。</p></div>
            <div className="cashflow-metrics"><div><span>未来一年待交</span><b>{money(active.summary.next_year_premium)}</b></div><div><span>未来十年待交</span><b>{money(active.summary.future_ten_year_premium)}</b></div><div><span>未来全部待交</span><b>{money(active.summary.future_total_premium)}</b></div></div>
            <div className="data-table-wrap"><table className="payment-table"><thead><tr><th>月份</th><th>预计待交</th><th>涉及保单</th><th>保单号</th></tr></thead><tbody>{active.schedules.map((item) => <tr key={item.month}><td>{item.month}</td><td className="number-cell">{money(item.amount)}</td><td>{(item.policy_numbers || []).length} 张</td><td>{(item.policy_numbers || []).join("、") || "—"}</td></tr>)}</tbody></table></div>
            {reportView.annualRows.length > 0 && <><div className="subsection-title"><h4>未来十年年度待交</h4><span>数据来自原报告“未来年度交费明细”</span></div><div className="annual-bars">{reportView.annualRows.map((item: any) => { const max = Math.max(...reportView.annualRows.map((row: any) => Number(row.amount) || 0), 1); return <div key={item.year}><span>{item.year}</span><i><u style={{width: `${Math.max(3, Number(item.amount) / max * 100)}%`}} /></i><b>{money(item.amount)}</b></div>; })}</div></>}
          </section>}

          <section className="panorama-section" id="policy-list-view">
            <div className="panorama-title"><div><span>05</span><h3>分类保单明细表</h3></div><p>采用原系统的表格式呈现，可按险种快速查找每一张保单。</p></div>
            {reportView.categories.map((category: any) => <details className="policy-group" open key={category.key} style={{"--category-color": category.color} as CSSProperties}><summary>{category.label}（共 {category.count} 张）<span>{category.description}</span></summary><div className="data-table-wrap"><table className="policy-table"><thead><tr><th>被保人</th><th>投保人</th><th>保单号</th><th>保单名称</th><th>保险公司</th><th>生效日期</th><th>满期日期</th><th>交费频率</th><th>交费期间</th><th>累计已交</th><th>现金价值</th></tr></thead><tbody>{category.policies.map((policy: any) => <tr key={policy.policy_number}><td>{policy.insured || "待确认"}</td><td>{policy.applicant || "待确认"}</td><td><code>{policy.policy_number}</code></td><td>{policy.product_name || "产品名称待确认"}</td><td>{policy.insurer || "待确认"}</td><td>{policy.effective_date || "待确认"}</td><td>{policy.expiry_date || "待确认"}</td><td>{policy.payment_frequency || "待确认"}</td><td>{policy.payment_period || "待确认"}</td><td className="number-cell">{money(policy.total_paid)}</td><td className="number-cell">{money(policy.cash_value)}</td></tr>)}</tbody></table></div></details>)}
          </section>
          <section className="ai-workbench">
            <div className="workbench-heading"><span>可选增值 · 授权后使用</span><h3>AI 深度解读</h3><p>只把已审核的去标识化结构化数据发送到 Hermes；原 PDF、PDF 密码和页面图片不会发送。模型固定为 gpt-5.6-sol，reasoning=medium。</p></div>
            {!aiStatus?.configured && <div className="feature-notice"><b>AI 服务尚未连接</b><p>基础解析、校验和导出不受影响。服务器配置 Hermes 模型网关后即可启用授权。</p></div>}
            {aiStatus?.configured && !aiStatus.authorized && <form className="license-form" onSubmit={activateAI}><label>AI 授权 Key<input type="password" required value={aiKey} onChange={(event) => setAiKey(event.target.value)} placeholder="粘贴获得的授权 Key" /></label><label>当前登录密码<input type="password" autoComplete="current-password" required value={aiCurrentPassword} onChange={(event) => setAiCurrentPassword(event.target.value)} placeholder="用于确认绑定当前账号" /></label><button disabled={aiBusy}>{aiBusy ? "正在验证…" : "验证并绑定当前账号"}</button><small>服务器只保存 Key 指纹和绑定账号，不保存 Key 明文，也不会另存登录密码。</small></form>}
            {aiStatus?.authorized && <div className="ai-entitlement"><div><b>已授权：{aiStatus.username}</b><span>{aiStatus.model} · reasoning={aiStatus.reasoningEffort}</span><small>有效期至 {aiStatus.expiresAt ? new Date(aiStatus.expiresAt).toLocaleDateString("zh-CN") : "待确认"}</small></div><button disabled={aiBusy || active.status !== "confirmed"} onClick={generateAI}>{aiBusy ? "处理中…" : aiAnalysis ? "重新生成草稿" : "生成 AI 解读草稿"}</button></div>}
            {aiStatus?.authorized && aiAnalysis && <div className="ai-editor"><div className="editor-status"><b>{aiAnalysis.approved ? "已人工确认并进入正式报告" : "AI 草稿：尚未进入正式报告"}</b><span>{aiAnalysis.model} · 快照 {aiAnalysis.snapshot_id}</span></div><label>综合摘要<textarea rows={6} value={aiAnalysis.draft.summary} onChange={(event) => setAiAnalysis({...aiAnalysis, approved: false, draft: {...aiAnalysis.draft, summary: event.target.value}})} /></label><div className="claim-editor-list">{aiAnalysis.draft.claims.map((claim, index) => <div className="claim-editor" key={index}><label>标题<input value={claim.title} onChange={(event) => updateAIClaim(index, {title: event.target.value})} /></label><label>重要程度<select value={claim.severity} onChange={(event) => updateAIClaim(index, {severity: event.target.value as AIClaim["severity"]})}><option value="info">提示</option><option value="attention">关注</option><option value="important">重要</option></select></label><label>解读内容<textarea rows={4} value={claim.content} onChange={(event) => updateAIClaim(index, {content: event.target.value})} /></label><label>不确定性/待确认<input value={claim.uncertainty || ""} onChange={(event) => updateAIClaim(index, {uncertainty: event.target.value || null})} /></label><small>证据已在后台校验并随审核快照保留，不在客户报告中展示。</small></div>)}</div><label>AI 声明<textarea rows={3} value={aiAnalysis.draft.disclaimer} onChange={(event) => setAiAnalysis({...aiAnalysis, approved: false, draft: {...aiAnalysis.draft, disclaimer: event.target.value}})} /></label><div className="editor-actions"><button disabled={aiBusy} onClick={saveAI}>保存草稿</button><button className="approve-ai" disabled={aiBusy || aiAnalysis.approved} onClick={approveAI}>{aiAnalysis.approved ? "已确认" : "人工确认并加入报告"}</button></div></div>}
          </section>

          <section className="hermes-workbench">
            <div className="workbench-heading"><span>HERMES 客户资料</span><h3>关联并追加客户保单检视</h3><p>姓名只用于搜索候选人；同名时必须人工核对后选择。确认后会在对应客户文件夹生成“保单检视.md”，并更新 Nowledge Mem，且不写入 AI 解读。</p></div>
            {!hermesStatus?.enabled && <div className="feature-notice"><b>Hermes 客户资料连接器尚未启用</b><p>启用后可搜索客户，并把已审核保单资料追加到对应客户目录。</p></div>}
            {hermesStatus?.enabled && !hermesStatus.linked && <><button className="search-hermes" disabled={hermesBusy} onClick={searchHermes}>{hermesBusy ? "正在查询…" : `按姓名“${active.customer_name}”查找 Hermes 客户`}</button>{hermesCandidates.length > 1 && <p className="duplicate-warning">发现多个同名或近似候选，请逐项核对后选择，系统不会自动关联。</p>}<div className="candidate-list">{hermesCandidates.map((match) => <article key={match.candidate.external_customer_id}><div><b>{match.candidate.display_name}</b><span>匹配规则：{match.evidence.rule} · 分数 {match.evidence.score}</span></div><p>手机后四位：{match.candidate.phone_suffix || "未提供"} · 出生日期：{match.candidate.birth_date || "未提供"} · 证件后四位：{match.candidate.id_suffix || "未提供"}</p><button disabled={hermesBusy} onClick={() => linkHermes(match)}>确认是此客户</button></article>)}</div></>}
            {hermesStatus?.linked && <div className="hermes-linked"><div><b>已人工关联 Hermes 客户</b><span>ID：{hermesStatus.externalCustomerId}</span><small>关联人：{hermesStatus.confirmedBy || "当前用户"}</small></div><button disabled={hermesBusy || active.status !== "confirmed" || hermesStatus.sync?.status === "synced"} onClick={syncHermes}>{hermesStatus.sync?.status === "synced" ? "已写入客户资料" : hermesBusy ? "正在写入…" : "确认并写入客户资料"}</button></div>}
          </section>
        </>}
      </article>
    </section>
  </main>;
}
