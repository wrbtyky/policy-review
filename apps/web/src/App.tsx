import { FormEvent, lazy, Suspense, useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import {api, ApiError, apiResponse, setUnauthorizedHandler} from "./api";
import ConsentScreen from "./components/ConsentScreen";
import ExportPanel, {type ExportFormat} from "./components/ExportPanel";
import PolicyEditor from "./components/PolicyEditor";
import PremiumReconciliationEditor from "./components/PremiumReconciliationEditor";
import ServiceLoopPanel from "./components/ServiceLoopPanel";
import Toast from "./components/Toast";
import WorkflowStepper from "./components/WorkflowStepper";
import {money} from "./currency";
import {pollDeletionJob, pollReviewJob} from "./polling";
import type {
  AccountInvitation, AdminAccount, AgentProfile, AIAnalysis, AIClaim, AIStatus,
  AppMeta, AuthAccount, AuthStatus, CandidateMatch, DeletionJob, HermesLinkStatus,
  PolicyRecord, Review, ReviewView,
  ReviewSummary, ScheduleRecord, SourceTarget,
} from "./types";

const SourcePDF = lazy(() => import("./components/SourcePDF"));

const BUILD_VERSION = (import.meta.env.VITE_APP_VERSION || "1.0.0").replace(/^v/, "");
const BUILD_RELEASED_AT = import.meta.env.VITE_RELEASED_AT || null;

const dateLabel = (value?: string | null, withTime = false) => {
  if (!value) return "开发构建";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Hong_Kong", year: "numeric", month: "2-digit", day: "2-digit",
    ...(withTime ? {hour: "2-digit", minute: "2-digit", hour12: false} : {}),
  }).format(parsed);
};

function VersionStamp({meta}: {meta: AppMeta | null}) {
  const version = (meta?.version || BUILD_VERSION).replace(/^v/, "");
  return <span className="version-stamp">v{version} · 发布于 {dateLabel(meta?.releasedAt || BUILD_RELEASED_AT)}</span>;
}

const CONSENT_VERSION = "privacy-v4";
const consentStorageKey = (accountId: string) => `policy-review-consent:${accountId}`;
const hasAccountConsent = (accountId: string) =>
  window.sessionStorage.getItem(consentStorageKey(accountId)) === CONSENT_VERSION;
const CONSENT_ITEMS = [
  {
    key: "privacy",
    title: "数据保留与保密责任",
    text: "原 PDF 在服务器临时内存盘处理，完成、失败或超时后清理；密码不落库。本机原文对照仅在浏览器内读取，关闭页面后需重新选择文件。本地结构化检视记录默认按七天期限清理，但不代表所有副本七天后消失。加密备份单独管理；当前备份自动清理停用，备份可能保留超过七天，暂不保证七天内删除。删除在线资料不会立即擦除历史备份。你主动下载、转发的副本不受服务器控制。Hermes/Nowledge 属于你确认写入的外部归档，不因本地七天到期自动撤回；主动删除会申请撤回并显示处理状态。各账号独立隔离；未绑定账号不能使用其他账号的 Hermes。服务器运维者在授权运维中具有潜在技术访问能力，不能保证任何人绝对无法读取或绝不泄露。平台不得将资料用于联系客户、营销或训练；操作人须获得客户授权并妥善保管副本。",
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

const STATUS_LABELS: Record<string, string> = {
  pending: "待处理", syncing: "同步中", synced: "已同步", needs_attention: "需处理",
  withdrawn: "已撤回", not_started: "未开始", not_requested: "未请求", disabled: "未启用", deleting: "删除中",
  completed: "已完成", failed: "失败", unknown: "待获取",
};
const statusLabel = (value?: string | null) => STATUS_LABELS[value || "unknown"] || value || "待获取";
const syncField = (sync: HermesLinkStatus["sync"], camel: "fileStatus" | "memoryStatus" | "withdrawalStatus") => {
  if (!sync) return "not_started";
  const snake = camel.replace(/[A-Z]/g, (letter) => `_${letter.toLowerCase()}`) as keyof typeof sync;
  return String(sync[camel] ?? sync[snake] ?? (camel === "fileStatus" ? sync.status : "unknown"));
};

export default function App() {
  const [appMeta, setAppMeta] = useState<AppMeta | null>(null);
  const [authLink, setAuthLink] = useState(() => {
    const params = new URLSearchParams(window.location.hash.replace(/^#/, ""));
    const result = {invite: params.get("invite") || "", reset: params.get("reset") || ""};
    if (result.invite || result.reset) window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
    return result;
  });
  const [reviews, setReviews] = useState<Review[]>([]);
  const [active, setActive] = useState<Review | null>(null);
  const [localSources, setLocalSources] = useState<{reviewId: string; files: Record<string, File>} | null>(null);
  const [sourceTarget, setSourceTarget] = useState<SourceTarget | null>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [passwords, setPasswords] = useState<Record<number, string>>({});
  const [customerName, setCustomerName] = useState("");
  const [exportPassword, setExportPassword] = useState("");
  const [exporting, setExporting] = useState<ExportFormat | null>(null);
  const [exportElapsed, setExportElapsed] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("基础检视无需 AI，也能完整解析与导出");
  const [showAgent, setShowAgent] = useState(false);
  const [agent, setAgent] = useState<AgentProfile>({
    display_name: "专属保险顾问", phone: null, wechat: null, qr_data_url: null,
  });
  const [authReady, setAuthReady] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [authDisabled, setAuthDisabled] = useState(true);
  const [account, setAccount] = useState<AuthAccount | null>(null);
  const [loginForm, setLoginForm] = useState({username: "", password: "", totp: ""});
  const [registerForm, setRegisterForm] = useState({username: "", displayName: "", password: ""});
  const [recoveryKey, setRecoveryKey] = useState("");
  const [resetPassword, setResetPassword] = useState("");
  const [resetRecoveryKey, setResetRecoveryKey] = useState("");
  const [passwordForm, setPasswordForm] = useState({current: "", next: ""});
  const [showAccountSettings, setShowAccountSettings] = useState(false);
  const [showDraftPreview, setShowDraftPreview] = useState(false);
  const [activeTab, setActiveTab] = useState<"overview" | "insights" | "cashflow" | "policies" | "service" | "all">("overview");
  const [adminAccounts, setAdminAccounts] = useState<AdminAccount[]>([]);
  const [adminInvitations, setAdminInvitations] = useState<AccountInvitation[]>([]);
  const [connectorOptions, setConnectorOptions] = useState<Array<{key: string; kind: string}>>([]);
  const [inviteLabel, setInviteLabel] = useState("");
  const [shareLink, setShareLink] = useState("");
  const [consentAccepted, setConsentAccepted] = useState(false);
  const [consents, setConsents] = useState<Record<string, boolean>>({});
  const [aiStatus, setAiStatus] = useState<AIStatus | null>(null);
  const [aiAnalysis, setAiAnalysis] = useState<AIAnalysis | null>(null);
  const [aiKey, setAiKey] = useState("");
  const [aiCurrentPassword, setAiCurrentPassword] = useState("");
  const [aiBusy, setAiBusy] = useState(false);
  const [hermesStatus, setHermesStatus] = useState<HermesLinkStatus | null>(null);
  const [hermesLoading, setHermesLoading] = useState(false);
  const [hermesLoadError, setHermesLoadError] = useState<string | null>(null);
  const [hermesCandidates, setHermesCandidates] = useState<CandidateMatch[]>([]);
  const [hermesBusy, setHermesBusy] = useState(false);
  const [policySaving, setPolicySaving] = useState(false);
  const [premiumSaving, setPremiumSaving] = useState(false);
  const pollController = useRef<AbortController | null>(null);
  const deletionController = useRef<AbortController | null>(null);
  const uploadInputRef = useRef<HTMLInputElement | null>(null);
  const activeReviewId = useRef<string | null>(null);
  activeReviewId.current = active?.id || null;
  const isAdmin = authDisabled || account?.role === "admin";
  const canUseHermes = Boolean(account?.hermesConnected);
  const updateAvailable = Boolean(appMeta?.version && appMeta.version.replace(/^v/, "") !== BUILD_VERSION);

  function resetAuthenticatedState() {
    pollController.current?.abort();
    deletionController.current?.abort();
    setFiles([]); if (uploadInputRef.current) uploadInputRef.current.value = "";
    setPasswords({}); setExportPassword(""); setAiCurrentPassword(""); setAiKey("");
    setRecoveryKey(""); setResetRecoveryKey(""); setResetPassword("");
    setAuthenticated(false); setReviews([]); setActive(null); setBusy(false); setExporting(null);
    setAccount(null); setAdminAccounts([]); setAdminInvitations([]); setShareLink("");
    setLocalSources(null); setSourceTarget(null);
    setConsentAccepted(false); setConsents({});
    setMessage("基础检视无需 AI，也能完整解析与导出");
  }

  function cancelProcessing() {
    if (!pollController.current) return;
    pollController.current.abort();
    setMessage("已停止在本页面等待；服务器会在任务完成或超时后自动清理原 PDF");
  }

  async function refresh(preferredId?: string) {
    const rows = await api<Review[]>("/api/v1/reviews");
    setReviews(rows);
    const target = rows.find((row) => row.id === (preferredId || active?.id)) || rows[0] || null;
    setActive(target);
  }

  useEffect(() => {
    setUnauthorizedHandler(resetAuthenticatedState);
    void api<AppMeta>("/api/v1/meta").then(setAppMeta).catch(() => undefined);
    void (async () => {
      try {
        const status = await api<AuthStatus>("/api/v1/auth/status");
        setAuthDisabled(status.authDisabled);
        const resolvedAccount = status.account || (status.authDisabled ? {id: "local", username: "admin", displayName: "管理员", role: "admin", hermesConnected: false} : null);
        const accepted = Boolean(resolvedAccount && hasAccountConsent(resolvedAccount.id));
        setAccount(resolvedAccount); setConsentAccepted(accepted);
        let signedIn = status.authenticated ?? status.authDisabled;
        // v0.5.x 兼容：旧接口没有 authenticated，使用受保护端点验证 Cookie。
        if (status.authenticated === undefined && !status.authDisabled) {
          try { await api<AgentProfile>("/api/v1/agent-profile"); signedIn = true; }
          catch (error) { if (!(error instanceof ApiError && error.status === 401)) throw error; }
        }
        setAuthenticated(signedIn);
        if (signedIn && accepted) await refresh();
        if (signedIn && accepted) {
          void api<AgentProfile>("/api/v1/agent-profile").then(setAgent).catch(() => undefined);
        }
      } catch { setAuthenticated(false); }
      finally { setAuthReady(true); }
    })();
    return () => {
      setUnauthorizedHandler(null);
      pollController.current?.abort();
      deletionController.current?.abort();
    };
  }, []);

  async function reloadForUpdate() {
    const registration = await navigator.serviceWorker?.getRegistration().catch(() => undefined);
    await registration?.update().catch(() => undefined);
    window.location.reload();
  }
  useEffect(() => { setCustomerName(active?.customer_name || ""); }, [active?.id]);
  useEffect(() => { setSourceTarget(null); }, [active?.id]);
  useEffect(() => {
    setAiAnalysis(null); setHermesCandidates([]); setHermesStatus(null); setHermesLoadError(null);
    if (!active?.id) { setHermesLoading(false); return; }
    if (isAdmin) void loadAI(active.id);
    if (canUseHermes) {
      setHermesLoading(true);
      void loadHermesStatus(active.id);
    } else {
      setHermesLoading(false);
    }
  }, [active?.id, isAdmin, canUseHermes]);

  async function loadAI(reviewId: string) {
    try {
      const [status, analysis] = await Promise.all([
        api<AIStatus>("/api/v1/ai/status"),
        api<AIAnalysis | null>(`/api/v1/reviews/${reviewId}/ai-analysis`),
      ]);
      if (activeReviewId.current !== reviewId) return;
      setAiStatus(status); setAiAnalysis(analysis);
    } catch {
      if (activeReviewId.current === reviewId) { setAiStatus(null); setAiAnalysis(null); }
    }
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

  async function loadHermesStatus(reviewId: string, throwOnError = false) {
    try {
      const status = await api<HermesLinkStatus>(`/api/v1/integrations/reviews/${reviewId}/link`);
      if (activeReviewId.current !== reviewId) return null;
      setHermesStatus(status);
      setHermesLoadError(null);
      return status;
    } catch (error) {
      if (activeReviewId.current === reviewId) {
        setHermesStatus(null);
        setHermesLoadError((error as Error).message || "Hermes 状态读取失败");
      }
      if (throwOnError) throw error;
      return null;
    } finally {
      if (activeReviewId.current === reviewId) setHermesLoading(false);
    }
  }

  async function searchHermes() {
    if (!active) return; setHermesBusy(true);
    try {
      const rows = await api<CandidateMatch[]>("/api/v1/integrations/customer-candidates", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({name: active.customer_name}),
      });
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
      setHermesCandidates([]); await loadHermesStatus(active.id, true);
      setMessage("已人工确认并关联 Hermes 客户；尚未写入检视结果");
    } catch (error) { setMessage((error as Error).message); }
    finally { setHermesBusy(false); }
  }

  async function syncHermes() {
    if (!active) return; setHermesBusy(true);
    try {
      await api(`/api/v1/integrations/reviews/${active.id}/sync`, {method: "POST"});
      await loadHermesStatus(active.id, true); setMessage("检视结果已追加到选定的 Hermes 客户资料");
    } catch (error) { setMessage((error as Error).message); }
    finally { setHermesBusy(false); }
  }

  async function refreshHermesStatus() {
    if (!active) return; setHermesBusy(true);
    try {
      await loadHermesStatus(active.id, true);
      setMessage("Hermes 客户文件、Nowledge Mem 与撤回状态已刷新");
    } catch (error) { setMessage((error as Error).message); }
    finally { setHermesBusy(false); }
  }

  async function withdrawHermes() {
    if (!active || !window.confirm("撤回后，Hermes 客户文件和 Nowledge Mem 中的这份检视将停止作为有效资料使用。确认撤回？")) return;
    setHermesBusy(true);
    try {
      await api(`/api/v1/integrations/reviews/${active.id}/sync`, {method: "DELETE"});
      await loadHermesStatus(active.id, true); setMessage("Hermes 检视资料已撤回");
    } catch (error) { setMessage((error as Error).message); }
    finally { setHermesBusy(false); }
  }

  async function unlinkHermes() {
    if (!active || !window.confirm("解除关联前请确认已撤回错误客户中的检视资料。解除后需要重新搜索并人工选择客户。")) return;
    setHermesBusy(true);
    try {
      await api(`/api/v1/integrations/customer-links/${active.customer_id}`, {method: "DELETE"});
      setHermesCandidates([]); await loadHermesStatus(active.id, true);
      setMessage("客户关联已解除，请重新搜索并人工选择");
    } catch (error) { setMessage((error as Error).message); }
    finally { setHermesBusy(false); }
  }

  async function deleteCustomer() {
    if (!active) return;
    const accepted = window.confirm(
      `确认删除“${active.customer_name}”的本地检视，并撤回 Hermes 与 Nowledge Mem 中的有效副本？此操作会进入可追踪的后台删除任务。`,
    );
    if (!accepted) return;
    setHermesBusy(true);
    try {
      const started = await api<DeletionJob>(`/api/v1/customers/${active.customer_id}`, {method: "DELETE"});
      const jobId = started.deletionJobId || started.deletion_job_id || started.id;
      if (!jobId || started.status === "completed") {
        await refresh(); setMessage("客户资料已删除并完成外部撤回"); return;
      }
      deletionController.current?.abort();
      const controller = new AbortController(); deletionController.current = controller;
      const result = await pollDeletionJob(jobId, controller.signal, (state) => {
        setMessage(state.message || `正在删除客户资料：${statusLabel(state.status)}`);
      });
      if (result.status === "completed") {
        setActive(null); await refresh(); setMessage("客户资料已删除并完成外部撤回");
      } else {
        setMessage(result.message || "删除任务需要人工处理，请查看同步状态");
      }
    } catch (error) {
      if ((error as Error).name !== "AbortError") setMessage((error as Error).message);
    } finally { setHermesBusy(false); deletionController.current = null; }
  }

  async function upload(event: FormEvent) {
    event.preventDefault();
    if (!consentAccepted || !files.length) return;
    pollController.current?.abort();
    const controller = new AbortController();
    pollController.current = controller;
    setBusy(true);
    try {
      const form = new FormData();
      files.forEach((file) => form.append("files", file));
      const job = await api<{id: string; files: Array<{id: string}>}>("/api/v1/review-jobs", {
        method: "POST", headers: {"X-Policy-Review-Consent": CONSENT_VERSION}, body: form,
        signal: controller.signal,
      });
      const passwordMap = Object.fromEntries(job.files.map((file, index) => [file.id, passwords[index] || ""]));
      await api(`/api/v1/review-jobs/${job.id}/unlock`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ passwords: passwordMap }), signal: controller.signal,
      });
      setPasswords({});
      setMessage("正在解析，原 PDF 完成后会自动删除…");
      const state = await pollReviewJob(job.id, controller.signal, (next) => {
        setMessage(`${next.message} · ${next.progress}%`);
      });
      if (state.status === "completed" && state.review_id) {
        setLocalSources({reviewId: state.review_id, files: Object.fromEntries(job.files.map((file, index) => [file.id, files[index]]))});
        await refresh(state.review_id);
        setFiles([]);
        if (uploadInputRef.current) uploadInputRef.current.value = "";
        setMessage("解析完成，请逐项核对保单字段");
      } else if (state.status === "awaiting_password") {
        setMessage("PDF 密码不正确，请重新选择文件并输入密码");
      } else {
        setMessage(state.error || state.message || "解析未完成，请重新上传");
      }
    } catch (error) {
      if ((error as Error).name !== "AbortError") setMessage((error as Error).message);
    } finally {
      setPasswords({});
      setBusy(false);
      if (pollController.current === controller) pollController.current = null;
    }
  }

  async function savePolicies(policies: PolicyRecord[], context?: Partial<ReviewSummary>) {
    if (!active) return;
    setPolicySaving(true);
    try {
      const updated = await api<Review>(`/api/v1/reviews/${active.id}/draft`, {
        method: "PATCH", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          schema_version: active.schema_version ?? active.schemaVersion ?? 1,
          revision: active.revision,
          policies,
          ...(context ? {summary: {...active.summary, ...context}} : {}),
        }),
      });
      setActive(updated); await refresh(updated.id);
      setMessage("逐保单修改已保存，汇总金额与分析模块已重新计算");
    } catch (error) {
      setMessage(error instanceof ApiError && error.status === 409
        ? "这份报告已在别处更新。请刷新后重新核对，系统没有覆盖较新的修改。"
        : (error as Error).message);
    } finally { setPolicySaving(false); }
  }

  async function savePremiumReconciliation(
    schedules: ScheduleRecord[], selectedBasis: "reported" | "schedule" | "no_upcoming", note: string,
    reportedTotal: number | null,
  ) {
    if (!active) return;
    setPremiumSaving(true);
    try {
      const updated = await api<Review>(`/api/v1/reviews/${active.id}/draft`, {
        method: "PATCH", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          schema_version: active.schema_version ?? active.schemaVersion ?? 1,
          revision: active.revision,
          summary: {...active.summary, reported_next_year_premium: reportedTotal},
          schedules,
          premium_reconciliation: {selected_basis: selectedBasis, confirmation_note: note || null},
        }),
      });
      setActive(updated); await refresh(updated.id);
      setMessage("未来一年缴费明细已重新勾稽，正式采用口径和核对记录已保存");
    } catch (error) {
      setMessage(error instanceof ApiError && error.status === 409
        ? "这份报告已在别处更新。请刷新后重新核对缴费明细。"
        : (error as Error).message);
    } finally { setPremiumSaving(false); }
  }

  async function saveCustomerName() {
    if (!active || !customerName.trim()) return;
    try {
      const updated = await api<Review>(`/api/v1/reviews/${active.id}/draft`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          customer_name: customerName.trim(),
          schema_version: active.schema_version ?? active.schemaVersion ?? 1,
          revision: active.revision,
        }),
      });
      setActive(updated); await refresh(updated.id); setMessage("客户姓名已保存");
    } catch (error) { setMessage((error as Error).message); }
  }

  async function resolveIssue(index: number) {
    if (!active) return;
    try {
      const updated = await api<Review>(`/api/v1/reviews/${active.id}/issues/${index}/resolve`, {
        method: "POST", headers: { "If-Match": String(active.revision) },
      });
      setActive(updated); await refresh(updated.id);
      setMessage("该项已标记为确认");
    } catch (error) {
      setMessage(error instanceof ApiError && error.status === 409
        ? "这份报告已在别处更新，请刷新后再确认。"
        : (error as Error).message);
    }
  }

  async function confirmReview() {
    if (!active) return;
    try {
      const updated = await api<Review>(`/api/v1/reviews/${active.id}/confirm`, {
        method: "POST", headers: { "If-Match": String(active.revision) },
      });
      setActive(updated); await refresh(updated.id); setMessage("人工确认完成，可以导出报告");
    } catch (error) { setMessage((error as Error).message); }
  }

  async function download(format: ExportFormat) {
    if (!active) return;
    if (format === "html" && exportPassword.length < 8) {
      setMessage("离线 HTML 必须设置至少 8 位导出密码"); return;
    }
    if (format === "pdf" && exportPassword && exportPassword.length < 8) {
      setMessage("PDF 导出密码至少 8 位；不加密时请清空密码框"); return;
    }
    if (format === "pdf" && !exportPassword && !window.confirm("此 PDF 未设置密码，下载后任何拿到文件的人都可以查看。确认继续导出未加密 PDF？")) return;
    if ((format === "png" || format === "summary_png") && !window.confirm("长图无法设置密码，保存或转发后可能被直接查看。确认继续导出未加密长图？")) return;

    const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent)
      || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    // iOS 必须在用户点击的同步阶段创建窗口，否则异步生成后会被当作弹窗拦截。
    const previewWindow = isIOS ? window.open("", "_blank") : null;
    setExporting(format);
    setExportElapsed(0);
    const progressTimer = window.setInterval(() => setExportElapsed((value) => value + 1), 1000);
    const formatTitle = format === "summary_png" ? "微信摘要长图" : format.toUpperCase();
    setMessage(`正在生成 ${formatTitle}，请稍候…`);
    try {
      const password = (format === "png" || format === "summary_png") ? null : exportPassword || null;
      const response = await apiResponse(`/api/v1/reviews/${active.id}/exports`, {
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
      const safeName = active.customer_name.replace(/[\\/:*?"<>|\s]+/g, "").replace(/^[-_]+|[-_]+$/g, "") || "客户";
      const reportDate = active.summary?.report_date && /^\d{4}-\d{2}-\d{2}$/.test(active.summary.report_date)
        ? `-${active.summary.report_date}`
        : "";
      if (previewWindow) {
        previewWindow.location.href = url;
      } else {
        const anchor = document.createElement("a");
        anchor.href = url;
        const formatLabel =
          format === "summary_png"
            ? "保单检视摘要"
            : format === "png"
              ? "保单检视长图"
              : format === "html"
                ? "保单检视离线版"
                : "保单检视报告";
        const ext = format === "summary_png" ? "png" : format;
        anchor.download = `衡见${formatLabel}-${safeName}${reportDate}.${ext}`;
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
      window.clearInterval(progressTimer);
      setExporting(null);
      setExportElapsed(0);
      setExportPassword("");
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
      const result = await api<{ok: boolean; account: AuthAccount}>("/api/v1/auth/login", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({...loginForm, totp: loginForm.totp || null}),
      });
      const accepted = hasAccountConsent(result.account.id);
      setAccount(result.account); setAuthenticated(true); setConsentAccepted(accepted);
      setLoginForm({...loginForm, password: "", totp: ""}); setMessage("登录成功");
      if (accepted) {
        await refresh();
        void api<AgentProfile>("/api/v1/agent-profile").then(setAgent).catch(() => undefined);
      }
    } catch (error) { setMessage((error as Error).message); }
  }

  async function registerAccount(event: FormEvent) {
    event.preventDefault();
    try {
      const result = await api<{ok: boolean; account: AuthAccount; recoveryKey: string}>("/api/v1/auth/register", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          invitation_code: authLink.invite,
          username: registerForm.username,
          display_name: registerForm.displayName,
          password: registerForm.password,
        }),
      });
      setAuthLink({invite: "", reset: ""});
      setAccount(result.account); setAuthenticated(true); setConsentAccepted(false);
      setRecoveryKey(result.recoveryKey);
      setRegisterForm({...registerForm, password: ""});
      setMessage("账号已创建，你的客户资料只有本账号能看到");
    } catch (error) { setMessage((error as Error).message); }
  }

  async function resetAccountPassword(event: FormEvent) {
    event.preventDefault();
    try {
      await api("/api/v1/auth/reset-password", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({
          reset_code: authLink.reset,
          recovery_key: resetRecoveryKey,
          new_password: resetPassword,
        }),
      });
      setAuthLink({invite: "", reset: ""});
      const status = await api<AuthStatus>("/api/v1/auth/status");
      const accepted = Boolean(status.account && hasAccountConsent(status.account.id));
      setAccount(status.account); setAuthenticated(true); setConsentAccepted(accepted);
      setResetPassword(""); setResetRecoveryKey("");
      setMessage("密码已重置，其他设备上的旧登录已失效");
    } catch (error) { setMessage((error as Error).message); }
  }

  async function changePassword(event: FormEvent) {
    event.preventDefault();
    try {
      await api("/api/v1/auth/change-password", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({current_password: passwordForm.current, new_password: passwordForm.next}),
      });
      setPasswordForm({current: "", next: ""}); setMessage("密码已修改，其他设备上的旧登录已失效");
    } catch (error) { setMessage((error as Error).message); }
  }

  async function deleteOwnAccount() {
    if (!window.confirm("确认删除测试账号及其全部客户检视？账号会立即停用，资料进入后台清除流程，无法恢复。")) return;
    try {
      await api("/api/v1/account", {method: "DELETE"});
      if (account) window.sessionStorage.removeItem(consentStorageKey(account.id));
      setConsentAccepted(false); setConsents({}); resetAuthenticatedState();
      setMessage("账号已停用，客户资料正在安全清除");
    } catch (error) { setMessage((error as Error).message); }
  }

  async function loadAdminSettings() {
    if (!isAdmin) return;
    try {
      const [accounts, invitations, connectors] = await Promise.all([
        api<AdminAccount[]>("/api/v1/admin/accounts"),
        api<AccountInvitation[]>("/api/v1/admin/invitations"),
        api<Array<{key: string; kind: string}>>("/api/v1/admin/hermes-connectors"),
      ]);
      setAdminAccounts(accounts); setAdminInvitations(invitations); setConnectorOptions(connectors);
    } catch (error) { setMessage((error as Error).message); }
  }

  async function createInvitation(event: FormEvent) {
    event.preventDefault();
    try {
      const created = await api<{registrationUrl: string}>("/api/v1/admin/invitations", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({label: inviteLabel || null, expires_in_days: 7}),
      });
      setShareLink(`${window.location.origin}${created.registrationUrl}`); setInviteLabel("");
      await loadAdminSettings();
    } catch (error) { setMessage((error as Error).message); }
  }

  async function toggleTester(item: AdminAccount) {
    try {
      await api(`/api/v1/admin/accounts/${item.id}`, {
        method: "PATCH", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({is_active: !item.isActive}),
      });
      await loadAdminSettings();
    } catch (error) { setMessage((error as Error).message); }
  }

  async function makeResetLink(item: AdminAccount) {
    try {
      const created = await api<{resetUrl: string}>(`/api/v1/admin/accounts/${item.id}/password-reset`, {method: "POST"});
      setShareLink(`${window.location.origin}${created.resetUrl}`);
    } catch (error) { setMessage((error as Error).message); }
  }

  async function assignConnector(item: AdminAccount, connectorKey: string) {
    try {
      await api(`/api/v1/admin/accounts/${item.id}/hermes-connector`, {
        method: "PUT", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({connector_key: connectorKey || null}),
      });
      await loadAdminSettings();
    } catch (error) { setMessage((error as Error).message); }
  }

  async function deleteTester(item: AdminAccount) {
    if (!window.confirm(`确认删除测试账号“${item.displayName}”及其全部客户检视？`)) return;
    try {
      await api(`/api/v1/admin/accounts/${item.id}`, {method: "DELETE"});
      await loadAdminSettings();
    } catch (error) { setMessage((error as Error).message); }
  }

  async function copyShareLink() {
    if (!shareLink) return;
    await navigator.clipboard.writeText(shareLink);
    setMessage("一次性链接已复制；使用后会自动失效");
  }

  async function copyRecoveryKey() {
    if (!recoveryKey) return;
    await navigator.clipboard.writeText(recoveryKey);
    setMessage("恢复密钥已复制，请保存在测试者本人可访问的安全位置");
  }

  async function signOut() {
    try { await api("/api/v1/auth/logout", {method: "POST"}); }
    finally {
      if (account) window.sessionStorage.removeItem(consentStorageKey(account.id));
      setConsentAccepted(false); setConsents({});
      resetAuthenticatedState();
    }
  }

  async function acceptConsent() {
    if (!CONSENT_ITEMS.every((item) => consents[item.key])) return;
    if (!account) return;
    window.sessionStorage.setItem(consentStorageKey(account.id), CONSENT_VERSION);
    setConsentAccepted(true);
    setMessage("声明已确认，可以上传 PDF 开始检视");
    await refresh();
    void api<AgentProfile>("/api/v1/agent-profile").then(setAgent).catch(() => undefined);
  }

  const unresolved = active?.issues.filter((issue) => issue.severity !== "info" && !issue.resolved) || [];
  const reportView: ReviewView = active?.view || {
    categories: [], members: [], matrixCategoryKeys: [], matrixCategoryLabels: {},
    coverageRows: [], scheduleRows: [], annualRows: [], educationCards: [], allocationCards: [],
    rateContext: {title: "", subtitle: "", accounts: [], observations: [], disclaimer: ""},
    insights: {checklist: [], highlights: [], memberAttention: [], primaryConcern: null},
  };

  if (!authReady) return <main className="auth-screen"><div className="auth-card"><span className="eyebrow">POLICY REVIEW</span><h1>衡见</h1><p>正在检查私有服务…</p><VersionStamp meta={appMeta} /></div></main>;
  if (!authenticated && authLink.invite) return <main className="auth-screen"><form className="auth-card" onSubmit={registerAccount}><span className="eyebrow">ONE-TIME INVITATION</span><h1>创建测试账号</h1><p>{message}</p><label>账号名（英文、数字）<input autoComplete="username" required minLength={3} value={registerForm.username} onChange={(event) => setRegisterForm({...registerForm, username: event.target.value})} /></label><label>显示姓名<input required value={registerForm.displayName} onChange={(event) => setRegisterForm({...registerForm, displayName: event.target.value})} /></label><label>设置密码（至少 12 位）<input type="password" autoComplete="new-password" required minLength={12} value={registerForm.password} onChange={(event) => setRegisterForm({...registerForm, password: event.target.value})} /></label><button>创建独立账号</button><small>邀请码只能使用一次。账号默认不能访问 AI，也不会连接管理员的 Hermes。</small><VersionStamp meta={appMeta} /></form></main>;
  if (!authenticated && authLink.reset) return <main className="auth-screen"><form className="auth-card" onSubmit={resetAccountPassword}><span className="eyebrow">ONE-TIME RESET</span><h1>重置登录密码</h1><p>{message}</p><label>本人恢复密钥<input type="password" autoComplete="off" required minLength={32} value={resetRecoveryKey} onChange={(event) => setResetRecoveryKey(event.target.value)} /></label><label>新密码（至少 12 位）<input type="password" autoComplete="new-password" required minLength={12} value={resetPassword} onChange={(event) => setResetPassword(event.target.value)} /></label><button>重置并登录</button><small>必须同时具有管理员生成的一次性链接和测试者本人保存的恢复密钥。管理员单独不能重置或登录测试者账号。</small><VersionStamp meta={appMeta} /></form></main>;
  if (!authenticated) return <main className="auth-screen"><form className="auth-card" onSubmit={signIn}><span className="eyebrow">PRIVATE POLICY REVIEW</span><h1>登录衡见</h1><p>{message}</p><label>账号<input autoComplete="username" required value={loginForm.username} onChange={(event) => setLoginForm({...loginForm, username: event.target.value})} /></label><label>密码<input type="password" autoComplete="current-password" required value={loginForm.password} onChange={(event) => setLoginForm({...loginForm, password: event.target.value})} /></label><label>动态验证码（管理员如已配置）<input inputMode="numeric" autoComplete="one-time-code" value={loginForm.totp} onChange={(event) => setLoginForm({...loginForm, totp: event.target.value})} /></label><button>安全登录</button><VersionStamp meta={appMeta} /></form></main>;
  if (recoveryKey) return <main className="auth-screen"><section className="auth-card"><span className="eyebrow">ACCOUNT RECOVERY</span><h1>保存本人恢复密钥</h1><p>该密钥只显示这一次，服务器仅保存不可逆哈希，管理员也无法查看。以后重置密码时必须使用。</p><label>恢复密钥<input aria-label="恢复密钥" readOnly value={recoveryKey} /></label><button type="button" onClick={copyRecoveryKey}>复制恢复密钥</button><button type="button" onClick={() => setRecoveryKey("")}>我已安全保存，继续</button><small>不要把恢复密钥发给管理员；若同时遗失密码和恢复密钥，只能删除旧账号后重新邀请。</small><VersionStamp meta={appMeta} /></section></main>;
  if (!consentAccepted) return <ConsentScreen checks={consents} onToggle={(key, checked) => setConsents({...consents, [key]: checked})} onAccept={() => void acceptConsent()} versionStamp={<VersionStamp meta={appMeta} />} />;

  return <main>
    <header className="topbar">
      <div><span className="eyebrow">衡见 · 独立保单检视</span><h1>衡见</h1></div>
      <div className="top-actions"><VersionStamp meta={appMeta} /><span className="privacy">{account?.displayName || account?.username} · 账号独立隔离</span><button onClick={() => setShowAgent(!showAgent)}>顾问信息</button>{!authDisabled && <button onClick={() => { const next = !showAccountSettings; setShowAccountSettings(next); if (next && isAdmin) void loadAdminSettings(); }}>账号设置</button>}{!authDisabled && <button className="subtle" onClick={signOut}>退出</button>}</div>
    </header>
    {updateAvailable && <div className="update-banner" role="status"><span>系统已发布 v{appMeta?.version}，当前页面仍是 v{BUILD_VERSION}。</span><button onClick={reloadForUpdate}>更新并刷新</button></div>}
    {showAccountSettings && <section className="account-settings">
      <div className="workbench-heading"><span>ACCOUNT SECURITY</span><h3>{isAdmin ? "测试账号与独立 Hermes" : "我的账号"}</h3><p>{isAdmin ? "管理员只管理账号状态和连接归属，默认不查看测试者的客户内容。每个账号必须单独绑定 Hermes；未绑定时没有导入入口。" : "你只能访问自己上传的客户资料；账号默认不连接管理员的 Hermes。"}</p><small className="deployment-time">当前版本 v{appMeta?.version || BUILD_VERSION} · 本服务器上线于 {dateLabel(appMeta?.deployedAt, true)}</small></div>
      {!isAdmin && <><form className="password-form" onSubmit={changePassword}><label>当前密码<input type="password" required value={passwordForm.current} onChange={(event) => setPasswordForm({...passwordForm, current: event.target.value})} /></label><label>新密码（至少 12 位）<input type="password" required minLength={12} value={passwordForm.next} onChange={(event) => setPasswordForm({...passwordForm, next: event.target.value})} /></label><button>修改密码</button></form><button className="delete-account" onClick={deleteOwnAccount}>删除我的账号和全部检视</button></>}
      {isAdmin && <><form className="invite-form" onSubmit={createInvitation}><label>邀请备注<input value={inviteLabel} onChange={(event) => setInviteLabel(event.target.value)} placeholder="例如：张先生测试" /></label><button>生成 7 天一次性邀请链接</button></form>{shareLink && <div className="share-link"><input readOnly value={shareLink} /><button onClick={copyShareLink}>复制链接</button></div>}<div className="account-list">{adminAccounts.filter((item) => item.role !== "admin").map((item) => <article key={item.id}><div><b>{item.displayName}</b><span>@{item.username} · {item.customerCount} 位客户 · {item.isActive ? "可登录" : item.deletedAt ? "已删除" : "已停用"}</span></div>{!item.deletedAt && <><label>独立 Hermes<select value={item.hermesConnectorKey || ""} onChange={(event) => void assignConnector(item, event.target.value)}><option value="">未连接（不会显示导入入口）</option>{connectorOptions.filter((option) => option.kind === "account").map((option) => <option key={option.key} value={option.key}>{option.key}</option>)}</select></label><button onClick={() => void toggleTester(item)}>{item.isActive ? "停用账号" : "重新启用"}</button>{item.isActive && <button onClick={() => void makeResetLink(item)}>生成重置链接</button>}<button className="danger" onClick={() => void deleteTester(item)}>删除账号</button></>}</article>)}</div><div className="invitation-list"><b>最近邀请</b>{adminInvitations.slice(0, 8).map((item) => <span key={item.id}>{item.label || "未命名邀请"} · {item.status}</span>)}</div></>}
    </section>}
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
      <div><p className="eyebrow">让复杂保单回到清晰事实</p><h2>保单检视工作台</h2><p className="hero-subtitle">上传 PDF，核对数据并导出清晰报告。</p><p aria-live="polite" role="status">{message}</p></div>
      <form className="upload" onSubmit={upload}>
        <label>选择加密 PDF<input ref={uploadInputRef} type="file" accept="application/pdf" multiple onChange={(event) => setFiles(Array.from(event.target.files || []))} /></label>
        {files.map((file, index) => <label key={`${file.name}-${index}`}>PDF 打开密码 · {file.name}<input type="password" value={passwords[index] || ""} onChange={(event) => setPasswords({...passwords, [index]: event.target.value})} placeholder="密码只在本次任务内存中使用" /></label>)}
        <button disabled={busy || !files.length}>{busy ? "正在处理" : "开始检视"}</button>
        {busy && <button className="cancel-processing" type="button" onClick={cancelProcessing}>停止等待</button>}
      </form>
    </section>
    <section className="workspace">
      <aside><h3>最近检视</h3>{reviews.length === 0 && <p className="muted">还没有报告</p>}{reviews.map((review) => <button className={active?.id === review.id ? "selected" : ""} onClick={() => setActive(review)} key={review.id}><b>{review.customer_name}</b><span>{review.summary.policy_count == null ? "保单件数待核实" : `${review.summary.policy_count} 张保单`}</span></button>)}</aside>
      <article>
        {!active ? <div className="empty"><span>01</span><h3>从原始 PDF 开始</h3><p>上传保单 PDF，系统先读出金额和日期，你核对无误后再出报告。</p></div> : <>
          <div className="report-head"><div><span className="eyebrow">保障全景</span><h2>{active.customer_name}</h2></div><div className="report-head-actions"><span className={`status ${active.status}`}>{active.status === "confirmed" ? "已确认" : "待校验"}</span><button className="delete-customer" disabled={hermesBusy} onClick={deleteCustomer}>删除客户资料</button></div></div>
          <WorkflowStepper status={active.status} unresolvedCount={unresolved.length} synced={hermesStatus?.sync?.status === "synced"} />
          <div className="metrics"><div><small>本次列示保单</small><strong>{active.summary.policy_count ?? "待核实"}</strong>{active.summary.policy_count != null && <span>张</span>}</div><div><small>累计已交</small><strong>{money(active.summary.total_paid)}</strong></div><div><small>现金价值</small><strong>{money(active.summary.cash_value)}</strong></div><div><small>账户价值</small><strong>{money(active.summary.account_value)}</strong></div><div><small>未来一年待交</small><strong>{money(active.summary.next_year_premium)}</strong></div></div>
          {active.status === "draft" && <div className="review-controls"><div><label>确认客户姓名<input value={customerName} onChange={(event) => setCustomerName(event.target.value)} /></label><button onClick={saveCustomerName}>保存姓名</button></div><p>解析结果必须由营销员确认后才能导出。</p></div>}
          {active.status === "draft" && <PolicyEditor review={active} saving={policySaving} onSave={savePolicies} onInspectSource={setSourceTarget} />}
          {active.issues.length > 0 && <div className="issues"><b>发布前请核对</b>{active.issues.map((issue, index) => <div className={issue.resolved ? "issue resolved" : "issue"} key={index}><p>{issue.message}</p>{issue.source_pages?.length ? <button type="button" onClick={() => setSourceTarget({source_file_id: issue.source_file_id, page: issue.source_pages![0], label: "待核实事项来源"})}>查看问题原文 P{issue.source_pages[0]}</button> : null}{active.status === "draft" && !issue.resolved && issue.severity !== "info" && <button onClick={() => resolveIssue(index)}>已对照原报告确认</button>}{issue.resolved && <span>已确认</span>}</div>)}</div>}
          {active.status === "draft" && <button className="confirm" disabled={unresolved.length > 0} onClick={confirmReview}>{unresolved.length ? `还有 ${unresolved.length} 项待确认` : "确认数据并生成快照"}</button>}
          {active.status === "confirmed" && <ExportPanel exportPassword={exportPassword} onPasswordChange={setExportPassword} exporting={exporting} exportElapsed={exportElapsed} onDownload={(fmt) => void download(fmt)} />}
          {active.status === "draft" && (active.schedules.length > 0 || active.summary.premium_reconciliation) && <section className="panorama-section" id="payment-view">
            <div className="panorama-title"><div><span>校验</span><h3>未来一年缴费核对</h3></div><p>请先确认缴费口径，再点击确认快照。</p></div>
            <PremiumReconciliationEditor review={active} saving={premiumSaving} onSave={savePremiumReconciliation} onInspectSource={setSourceTarget} />
          </section>}
          {active.status === "draft" && <div className="draft-preview-toggle">
            <span>当前处于“逐单校验”草稿阶段；下方报告预览默认收起以减少翻页，可随时展开。</span>
            <button type="button" onClick={() => setShowDraftPreview((open) => !open)}>{showDraftPreview ? "收起报告预览" : "展开完整报告预览"}</button>
          </div>}
          {(active.status === "confirmed" || showDraftPreview) && <>
          <nav className="report-tabs" role="tablist" aria-label="保单检视视角">
            <button type="button" role="tab" aria-selected={activeTab === "overview"} className={activeTab === "overview" ? "active" : ""} onClick={() => setActiveTab("overview")}>全景总览</button>
            <button type="button" role="tab" aria-selected={activeTab === "insights"} className={activeTab === "insights" ? "active" : ""} onClick={() => setActiveTab("insights")}>保障解读与利率说明</button>
            <button type="button" role="tab" aria-selected={activeTab === "cashflow"} className={activeTab === "cashflow" ? "active" : ""} onClick={() => setActiveTab("cashflow")}>缴费与现金流</button>
            <button type="button" role="tab" aria-selected={activeTab === "policies"} className={activeTab === "policies" ? "active" : ""} onClick={() => setActiveTab("policies")}>保单明细 ({active.policies.length})</button>
            <button type="button" role="tab" aria-selected={activeTab === "service"} className={activeTab === "service" ? "active" : ""} onClick={() => setActiveTab("service")}>长期服务闭环</button>
            <button type="button" role="tab" aria-selected={activeTab === "all"} className={activeTab === "all" ? "active" : ""} onClick={() => setActiveTab("all")}>全部展开</button>
          </nav>

          {(activeTab === "overview" || activeTab === "all") && <>
          <section className="panorama-section" id="portfolio-view">
            <div className="panorama-title"><div><span>01</span><h3>保单结构总览</h3></div><p>按主险名称与类别进行确定性归类，仅表示存在相关保单，不代表保障额度充足。</p></div>
            <div className="category-grid">{reportView.categories.map((category) => <div className="category-card" style={{"--category-color": category.color} as CSSProperties} key={category.key}><b>{category.label}</b><small>{category.description}</small><strong>{category.count} 张</strong><span>涉及 {category.memberCount} 位家庭成员</span></div>)}</div>
            {reportView.coverageRows.length > 0 && <><div className="subsection-title"><h4>保障责任汇总</h4><span>来自原报告汇总页</span></div><div className="coverage-grid">{reportView.coverageRows.map((item) => <div key={item.key}><span>{item.label}</span><b>{String(item.value)}</b></div>)}</div></>}
            <div className="subsection-title"><h4>按保障功能看现有保单</h4><span>按功能分层的检视框架，不提供具体产品方案或个性化保额</span></div>
            <div className="allocation-grid">{reportView.allocationCards.map((item) => <div className={`allocation-card ${item.status}`} key={item.key}><div><span>{item.account}</span><b>{item.label}</b></div><p>{item.purpose}</p><strong>{item.evidence}</strong>{item.pending > 0 && <em>{item.pending} 位出现原报告记为 0，需优先核对</em>}<small>{item.reviewFocus}</small></div>)}</div>
            <details className="appendix-block"><summary>附录：六类保障分别解决什么问题（通用知识）</summary><div className="education-grid">{reportView.educationCards.map((item) => <div className="education-card" style={{"--category-color": reportView.categories.find((category) => category.key === item.key)?.color || "#667085"} as CSSProperties} key={item.key}><div><b>{item.label}</b><span>{item.slogan}</span></div><ul>{item.functions.map((value) => <li key={value}>{value}</li>)}</ul><p>{item.verify}</p></div>)}</div></details>
          </section>

          <section className="panorama-section" id="family-view">
            <div className="panorama-title"><div><span>02</span><h3>家庭成员 × 险种矩阵</h3></div><p>同时扫描主险与附加险；“—”表示本次资料未见对应保单，不代表没有其他保障。</p></div>
            <div className="matrix-legend"><span className="confirmed">明确金额</span><span className="present">有保单，保额待确认</span><span className="reported_zero">原报告记为 0，待核实</span><span className="not_seen">— 本次资料未见</span></div>
            <div className="data-table-wrap"><table className="matrix-table"><thead><tr><th>家庭成员</th>{reportView.matrixCategoryKeys.map((key) => <th key={key}>{reportView.matrixCategoryLabels[key]}</th>)}</tr></thead><tbody>{reportView.members.map((member) => <tr key={member.name}><th>{member.name}<small>{member.policyCount} 张</small></th>{reportView.matrixCategoryKeys.map((key) => <td key={key} className={member.coverage[key].status}>{member.coverage[key].status === "not_seen" ? "—" : member.coverage[key].label}</td>)}</tr>)}</tbody></table></div>
          </section>
          </>}

          {(activeTab === "insights" || activeTab === "all") && <section className="panorama-section" id="analysis-view">
            <div className="panorama-title"><div><span>03</span><h3>家庭保障自动解读</h3></div><p>{reportView.insights.method}。结论均来自已识别字段，并保留“待确认”状态。</p></div>
            <p className="assessment-boundary">{reportView.insights.assessment?.label || "资料不足，尚不能判断保障是否充足"} · 资料时点：{active.summary.report_date || "待确认"}。下列内容是识别事实与待核实事项，不是购买建议。</p>
            {reportView.insights.primaryConcern && <div className={`primary-concern priority-${reportView.insights.primaryConcern.priority.toLowerCase()}`}><span>{reportView.insights.primaryConcern.priorityLabel || "先核对"}</span><b>{reportView.insights.primaryConcern.member}</b><p>{reportView.insights.primaryConcern.text}</p></div>}
            <div className="subsection-title"><h4>家庭保障状况梳理</h4><span>不使用总分，避免把资料缺失误判为保障不足</span></div>
            <div className="checklist-grid">{reportView.insights.checklist.map((item, index) => <div className={`checklist-card ${item.status}`} key={item.key}><div><span>{String(index + 1).padStart(2, "0")}</span><b>{item.title}</b><em>{({good: "已确认", attention: "需关注", pending: "待评估", info: "已识别"} as Record<string, string>)[item.status]}</em></div><strong>{item.finding}</strong><p>{item.basis}</p></div>)}</div>
            <div className="subsection-title"><h4>已确认的情况</h4><span>仅展示有保单资料依据的事实</span></div>
            <div className="highlight-list">{reportView.insights.highlights.map((item: string) => <p key={item}>{item}</p>)}</div>
            <div className="subsection-title"><h4>建议先核对的事项</h4><span>按家庭成员排列：先核对 · 再确认 · 后续留意</span></div>
            <div className="attention-grid">{reportView.insights.memberAttention.map((member) => <div className="attention-card" key={member.name}><div><b>{member.name}</b><span>{member.relation}</span></div>{member.items.map((item) => <p key={`${item.priority}-${item.text}`}><em className={item.priority.toLowerCase()}>{item.priorityLabel || "再确认"}</em>{item.text}</p>)}</div>)}</div>
            <p className="analysis-disclaimer">{reportView.insights.disclaimer}</p>
            <div className="rate-context"><div className="rate-context-head"><span>长期规划知识</span><h4>{reportView.rateContext.title}</h4><p>{reportView.rateContext.subtitle}</p></div><div className="account-grid">{reportView.rateContext.accounts.map((item, index) => <div key={item.key}><span>账户 {index + 1}</span><b>{item.label}</b><p>{item.purpose}</p><small>{item.boundary}</small></div>)}</div><ul>{reportView.rateContext.observations.map((item) => <li key={item}>{item}</li>)}</ul><p className="rate-disclaimer">{reportView.rateContext.disclaimer}</p></div>
            {aiAnalysis?.approved && <div className="approved-ai"><div><span>已由保险顾问人工确认</span><h4>AI 补充解读</h4><p>{aiAnalysis.draft.summary}</p></div><div className="approved-ai-claims">{aiAnalysis.draft.claims.map((claim, index) => <article key={`${claim.title}-${index}`}><span>{({info: "提示", attention: "需关注", important: "重要"} as const)[claim.severity]}</span><b>{claim.title}</b><p>{claim.content}</p>{claim.uncertainty && <em>待确认：{claim.uncertainty}</em>}</article>)}</div><p className="analysis-disclaimer">{aiAnalysis.draft.disclaimer}</p></div>}
          </section>}

          {(activeTab === "cashflow" || activeTab === "all") && active.status === "confirmed" && <section className="panorama-section" id="payment-view">
            <div className="panorama-title"><div><span>04</span><h3>未来缴费与家庭现金流</h3></div><p>同时展示未来一年和未来十年待交费，是否形成压力仍需结合家庭收入与负债。</p></div>
            <div className="cashflow-metrics"><div><span>未来一年待交</span><b>{money(active.summary.next_year_premium)}</b></div><div><span>未来十年待交</span><b>{money(active.summary.future_ten_year_premium)}</b></div><div><span>未来全部待交</span><b>{money(active.summary.future_total_premium)}</b></div></div>
            {active.schedules.length > 0 ? <PremiumReconciliationEditor review={active} saving={premiumSaving} onSave={savePremiumReconciliation} onInspectSource={setSourceTarget} /> : <p className="muted">本次资料暂无月度缴费明细。</p>}
            {reportView.annualRows.length > 0 && <><div className="subsection-title"><h4>未来十年年度待交</h4><span>数据来自原报告“未来年度交费明细”</span></div><div className="annual-bars">{reportView.annualRows.map((item) => { const max = Math.max(...reportView.annualRows.map((row) => Number(row.amount) || 0), 1); return <div key={item.year}><span>{item.year}</span><i><u style={{width: `${Math.max(3, Number(item.amount) / max * 100)}%`}} /></i><b>{money(item.amount)}</b></div>; })}</div></>}
          </section>}

          {(activeTab === "policies" || activeTab === "all") && <section className="panorama-section" id="policy-list-view">
            <div className="panorama-title"><div><span>05</span><h3>分类保单明细表</h3></div><p>按险种快速查找每一张保单。</p></div>
            {reportView.categories.map((category) => <details className="policy-group" open key={category.key} style={{"--category-color": category.color} as CSSProperties}><summary>{category.label}（共 {category.count} 张）<span>{category.description}</span></summary><div className="data-table-wrap"><table className="policy-table"><thead><tr><th>被保人</th><th>投保人</th><th>保单号</th><th>保单名称</th><th>保险公司</th><th>生效日期</th><th>满期日期</th><th>交费频率</th><th>交费期间</th><th>累计已交</th><th>现金价值</th></tr></thead><tbody>{category.policies.map((policy) => <tr key={policy.policy_number}><td>{policy.insured || "待确认"}</td><td>{policy.applicant || "待确认"}</td><td><code>{policy.policy_number}</code></td><td>{policy.product_name || "产品名称待确认"}</td><td>{policy.insurer || "待确认"}</td><td>{policy.effective_date || "待确认"}</td><td>{policy.expiry_date || "待确认"}</td><td>{policy.payment_frequency || "待确认"}</td><td>{policy.payment_period || "待确认"}</td><td className="number-cell">{money(policy.total_paid)}</td><td className="number-cell">{money(policy.cash_value)}</td></tr>)}</tbody></table></div></details>)}
          </section>}

          {(activeTab === "service" || activeTab === "all") && <ServiceLoopPanel review={active} onMessage={setMessage} />}
          </>}
          {isAdmin && <section className="ai-workbench">
            <div className="workbench-heading"><span>可选增值 · 授权后使用</span><h3>AI 补充解读</h3><p>只把已审核的去标识化结构化数据发送到 Hermes；原 PDF、PDF 密码和页面图片不会发送。</p></div>
            {!aiStatus?.configured && <div className="feature-notice"><b>AI 服务尚未连接</b><p>基础解析、校验和导出不受影响。服务器配置 Hermes 模型网关后即可启用授权。</p></div>}
            {aiStatus?.configured && !aiStatus.authorized && <form className="license-form" onSubmit={activateAI}><label>AI 授权 Key<input type="password" required value={aiKey} onChange={(event) => setAiKey(event.target.value)} placeholder="粘贴获得的授权 Key" /></label><label>当前登录密码<input type="password" autoComplete="current-password" required value={aiCurrentPassword} onChange={(event) => setAiCurrentPassword(event.target.value)} placeholder="用于确认绑定当前账号" /></label><button disabled={aiBusy}>{aiBusy ? "正在验证…" : "验证并绑定当前账号"}</button><small>服务器只保存 Key 指纹和绑定账号，不保存 Key 明文，也不会另存登录密码。</small></form>}
            {aiStatus?.authorized && <div className="ai-entitlement"><div><b>已授权：{aiStatus.username}</b><span>{aiStatus.model} · reasoning={aiStatus.reasoningEffort}</span><small>有效期至 {aiStatus.expiresAt ? new Date(aiStatus.expiresAt).toLocaleDateString("zh-CN") : "待确认"}</small></div><button disabled={aiBusy || active.status !== "confirmed"} onClick={generateAI}>{aiBusy ? "处理中…" : aiAnalysis ? "重新生成草稿" : "生成 AI 解读草稿"}</button></div>}
            {aiStatus?.authorized && aiAnalysis && <div className="ai-editor"><div className="editor-status"><b>{aiAnalysis.approved ? "已人工确认并进入正式报告" : "AI 草稿：尚未进入正式报告"}</b><span>{aiAnalysis.model} · 快照 {aiAnalysis.snapshot_id}</span></div><label>综合摘要<textarea rows={6} value={aiAnalysis.draft.summary} onChange={(event) => setAiAnalysis({...aiAnalysis, approved: false, draft: {...aiAnalysis.draft, summary: event.target.value}})} /></label><div className="claim-editor-list">{aiAnalysis.draft.claims.map((claim, index) => <div className="claim-editor" key={index}><label>标题<input value={claim.title} onChange={(event) => updateAIClaim(index, {title: event.target.value})} /></label><label>重要程度<select value={claim.severity} onChange={(event) => updateAIClaim(index, {severity: event.target.value as AIClaim["severity"]})}><option value="info">提示</option><option value="attention">关注</option><option value="important">重要</option></select></label><label>解读内容<textarea rows={4} value={claim.content} onChange={(event) => updateAIClaim(index, {content: event.target.value})} /></label><label>不确定性/待确认<input value={claim.uncertainty || ""} onChange={(event) => updateAIClaim(index, {uncertainty: event.target.value || null})} /></label><small>证据已在后台校验并随审核快照保留，不在客户报告中展示。</small></div>)}</div><label>AI 声明<textarea rows={3} value={aiAnalysis.draft.disclaimer} onChange={(event) => setAiAnalysis({...aiAnalysis, approved: false, draft: {...aiAnalysis.draft, disclaimer: event.target.value}})} /></label><div className="editor-actions"><button disabled={aiBusy} onClick={saveAI}>保存草稿</button><button className="approve-ai" disabled={aiBusy || aiAnalysis.approved} onClick={approveAI}>{aiAnalysis.approved ? "已确认" : "人工确认并加入报告"}</button></div></div>}
          </section>}

          {canUseHermes && <section className="hermes-workbench">
            <div className="workbench-heading"><span>HERMES 客户资料</span><h3>关联并追加客户保单检视</h3><p>姓名只用于搜索候选人；同名时必须人工核对后选择。确认后会在对应客户文件夹生成“保单检视.md”，并更新 Nowledge Mem，且不写入 AI 解读。</p></div>
            {hermesLoading && <div className="feature-notice"><b>正在读取 Hermes 客户状态…</b></div>}
            {!hermesLoading && hermesLoadError && <div className="feature-notice integration-error"><b>Hermes 状态暂时无法读取</b><p>{hermesLoadError}</p><button disabled={hermesBusy} onClick={refreshHermesStatus}>重新读取</button></div>}
            {!hermesLoading && !hermesLoadError && !hermesStatus?.enabled && <div className="feature-notice"><b>Hermes 客户资料连接器尚未启用</b><p>启用后可搜索客户，并把已审核保单资料追加到对应客户目录。</p></div>}
            {!hermesLoading && !hermesLoadError && hermesStatus?.enabled && !hermesStatus.linked && <><button className="search-hermes" disabled={hermesBusy} onClick={searchHermes}>{hermesBusy ? "正在查询…" : `按姓名“${active.customer_name}”查找 Hermes 客户`}</button>{hermesCandidates.length > 1 && <p className="duplicate-warning">发现多个同名或近似候选，请逐项核对后选择，系统不会自动关联。</p>}<div className="candidate-list">{hermesCandidates.map((match) => <article key={match.candidate.external_customer_id}><div><b>{match.candidate.display_name}</b><span>匹配规则：{match.evidence.rule} · 分数 {match.evidence.score}</span></div><p>手机后四位：{match.candidate.phone_suffix || "未提供"} · 出生日期：{match.candidate.birth_date || "未提供"} · 证件后四位：{match.candidate.id_suffix || "未提供"}</p><button disabled={hermesBusy} onClick={() => linkHermes(match)}>确认是此客户</button></article>)}</div></>}
            {hermesStatus?.linked && <div className="hermes-linked-panel">
              <div className="hermes-linked">
                <div><b>已人工关联 Hermes 客户</b><span>ID：{hermesStatus.externalCustomerId}</span><small>关联人：{hermesStatus.confirmedBy || "当前用户"}</small></div>
                <button
                  disabled={hermesBusy || active.status !== "confirmed" || (
                    !hermesStatus.sync?.external_review_id
                    && ["pending", "syncing"].includes(hermesStatus.sync?.status || "")
                  )}
                  onClick={hermesStatus.sync?.external_review_id ? refreshHermesStatus : syncHermes}
                >{hermesBusy ? "正在处理…" : hermesStatus.sync?.external_review_id ? "刷新同步状态" : "确认并写入客户资料"}</button>
              </div>
              <div className="sync-status-grid" aria-label="Hermes 同步状态">
                <div><span>客户文件</span><b className={`sync-${syncField(hermesStatus.sync, "fileStatus")}`}>{statusLabel(syncField(hermesStatus.sync, "fileStatus"))}</b></div>
                <div><span>Nowledge Mem</span><b className={`sync-${syncField(hermesStatus.sync, "memoryStatus")}`}>{statusLabel(syncField(hermesStatus.sync, "memoryStatus"))}</b></div>
                <div><span>撤回状态</span><b className={`sync-${syncField(hermesStatus.sync, "withdrawalStatus")}`}>{statusLabel(syncField(hermesStatus.sync, "withdrawalStatus"))}</b></div>
              </div>
              {hermesStatus.sync?.error_code && <p className="sync-error">需处理：{hermesStatus.sync.error_code}</p>}
              <div className="hermes-danger-actions">
                <button disabled={
                  hermesBusy
                  || !hermesStatus.sync?.external_review_id
                  || hermesStatus.sync?.status === "withdrawn"
                  || ["pending", "syncing"].includes(syncField(hermesStatus.sync, "withdrawalStatus"))
                } onClick={withdrawHermes}>撤回本次检视</button>
                <button disabled={hermesBusy} onClick={unlinkHermes}>解除关联并改选客户</button>
              </div>
            </div>}
          </section>}
        </>}
      </article>
    </section>
    {active && sourceTarget && <Suspense fallback={<p role="status">正在加载本机原文对照…</p>}><SourcePDF key={`${active.id}-${sourceTarget.source_file_id || ""}-${sourceTarget.page}`} documents={active.summary.source_documents || []} files={localSources?.reviewId === active.id ? localSources.files : {}} target={sourceTarget} onClose={() => setSourceTarget(null)} /></Suspense>}
    {active && <div className="mobile-sticky-bar" aria-label="快捷操作">
      {active.status === "draft" ? (
        <button type="button" disabled={unresolved.length > 0} onClick={confirmReview}>
          {unresolved.length ? `还有 ${unresolved.length} 项待确认` : "确认数据并生成快照"}
        </button>
      ) : (
        <>
          <button type="button" className="secondary" disabled={exporting !== null} onClick={() => void download("summary_png")}>微信摘要图</button>
          <a href="#export-panel">更多导出</a>
        </>
      )}
    </div>}
    <Toast message={message} onDismiss={() => setMessage("")} />
    <footer className="app-footer"><VersionStamp meta={appMeta} /><span>非保险公司官方系统 · 结论仅供参考与研究</span></footer>
  </main>;
}
