export type JsonValue = string | number | boolean | null | JsonObject | JsonValue[];
export type JsonObject = { [key: string]: JsonValue };

export type Issue = {
  code?: string;
  message: string;
  severity: "info" | "warning" | "error" | string;
  resolved?: boolean;
  source_file_id?: string;
  source_pages?: number[];
};

export type RiderRecord = {
  product_name?: string | null;
  [key: string]: unknown;
};

export type PolicyRecord = {
  policy_number: string;
  insurer?: string | null;
  product_name?: string | null;
  main_or_rider?: string | null;
  category?: string | null;
  applicant?: string | null;
  insured?: string | null;
  effective_date?: string | null;
  expiry_date?: string | null;
  payment_frequency?: string | null;
  payment_period?: string | null;
  coverage_details?: string | null;
  total_paid: number | null;
  cash_value: number | null;
  account_value?: number | null;
  source_file_id?: string;
  field_evidence?: Record<string, SourceEvidence[]>;
  beneficiary_type?: "法定" | "指定" | null;
  riders?: RiderRecord[];
  source_pages?: number[];
  confidence?: number;
  review_state?: "auto" | "needs_review" | "confirmed" | "edited";
};

export type ReviewSummary = {
  customer_name?: string;
  report_date?: string | null;
  policy_count: number | null;
  total_paid: number | null;
  cash_value: number | null;
  account_value: number | null;
  next_year_premium: number | null;
  reported_next_year_premium?: number | null;
  calculated_next_year_premium?: number | null;
  source_documents?: SourceDocument[];
  household_members?: string[];
  family_roster_confirmed?: boolean;
  premium_reconciliation?: PremiumReconciliation;
  future_ten_year_premium?: number | null;
  future_total_premium?: number | null;
  [key: string]: unknown;
};

export type ScheduleRecord = {
  month: string;
  amount: number | null;
  source_file_id?: string;
  policy_numbers?: string[];
  line_items?: PremiumLineItem[];
  line_items_complete?: boolean;
  calculated_amount?: number | null;
  difference?: number | null;
  source_pages?: number[];
  review_state?: "auto" | "edited";
  policyCount?: number;
  policyNumbers?: string[];
  lineItems?: PremiumLineItem[];
  lineItemsComplete?: boolean;
  calculatedAmount?: number | null;
  sourcePages?: number[];
};

export type PremiumLineItem = {
  policy_number: string;
  amount: number | null;
  source_file_id?: string;
  insurer?: string | null;
  product_name?: string | null;
  source_page?: number | null;
  source?: "parser" | "manual";
};

export type PremiumReconciliation = {
  reported_total: number | null;
  schedule_total: number | null;
  difference: number | null;
  verification_complete?: boolean;
  unverified_months?: string[];
  status: "matched" | "source_inconsistent" | "incomplete" | "month_mismatch" | string;
  expected_months?: string[];
  missing_months?: string[];
  month_differences?: string[];
  selected_basis?: "reported" | "schedule" | "no_upcoming" | null;
  selected_premium?: number | null;
  confirmed_by?: string | null;
  confirmed_at?: string | null;
  confirmation_note?: string | null;
  source_pages?: number[];
  requires_confirmation?: boolean;
};

export type SourceDocument = {source_file_id: string; sha256: string; page_count: number; report_date?: string | null};
export type SourceEvidence = {source_file_id: string; page: number; bbox?: number[] | null};
export type SourceTarget = {source_file_id?: string; page: number; label: string; bbox?: number[] | null};

export type CategoryView = {
  key: string;
  label: string;
  description: string;
  color: string;
  count: number;
  memberCount: number;
  policies: PolicyRecord[];
};

export type CoverageState = { status: string; label: string };
export type MemberView = {
  name: string;
  relation: string;
  policyCount: number;
  coverage: Record<string, CoverageState>;
};

export type ReviewView = {
  categories: CategoryView[];
  members: MemberView[];
  matrixCategoryKeys: string[];
  matrixCategoryLabels: Record<string, string>;
  coverageRows: Array<{key: string; label: string; value: string | number}>;
  scheduleRows: ScheduleRecord[];
  annualRows: Array<{year: string | number; amount: number}>;
  educationCards: Array<{key: string; label: string; slogan: string; functions: string[]; verify: string}>;
  allocationCards: Array<{
    key: string; account: string; label: string; purpose: string; evidence: string;
    status: string; pending: number; reviewFocus: string;
  }>;
  rateContext: {
    title: string; subtitle: string;
    accounts: Array<{key: string; label: string; purpose: string; boundary: string}>;
    observations: string[]; disclaimer: string;
  };
  insights: {
    method?: string;
    assessment?: {status: string; label: string; as_of?: string | null};
    checklist: Array<{key: string; status: string; title: string; finding: string; basis: string}>;
    highlights: string[];
    memberAttention: Array<{name: string; relation: string; items: Array<{priority: string; priorityLabel?: string; text: string}>}>;
    primaryConcern: {priority: string; priorityLabel?: string; member: string; text: string} | null;
    disclaimer?: string;
  };
};

export type Review = {
  id: string;
  customer_id: string;
  customer_name: string;
  status: "draft" | "confirmed" | string;
  // v0.6 API 使用 snake_case；camelCase 只保留给过渡期响应兼容。
  schemaVersion?: number;
  schema_version?: number;
  revision?: number;
  summary: ReviewSummary;
  policies: PolicyRecord[];
  schedules: ScheduleRecord[];
  issues: Issue[];
  view: ReviewView;
  source_count?: number;
  parser_version?: string;
  snapshot_id?: string | null;
  external_review_id?: string | null;
  created_at: string;
  updated_at?: string;
};

export type ReviewJob = {
  id: string;
  status: "queued" | "awaiting_password" | "processing" | "completed" | "failed" | "expired" | string;
  progress: number;
  message: string;
  review_id?: string | null;
  error?: string | null;
};

export type AgentProfile = {
  display_name: string;
  phone: string | null;
  wechat: string | null;
  qr_data_url: string | null;
};

export type AIClaim = {
  title: string; content: string; severity: "info" | "attention" | "important";
  field_refs: string[]; page_refs: number[]; uncertainty: string | null;
};
export type AIAnalysis = {
  id: string; review_id: string; snapshot_id: string | null; model: string;
  reasoning_effort: string; approved: boolean; approved_by: string | null;
  approved_at: string | null; created_at: string; updated_at: string;
  draft: {summary: string; claims: AIClaim[]; disclaimer: string};
};
export type AIStatus = {
  configured: boolean; authorized: boolean; username: string; model: string | null;
  reasoningEffort: string | null; entitlements: string[]; expiresAt: string | null;
};

export type CandidateMatch = {
  candidate: {
    external_customer_id: string; display_name: string; phone_suffix: string | null;
    birth_date: string | null; id_suffix: string | null;
  };
  evidence: {rule: string; score: number; allow_auto_link: boolean; field_results: Record<string, boolean>};
};

export type SyncState = {
  status: string;
  external_review_id: string | null;
  error_code: string | null;
  fileStatus?: string;
  file_status?: string;
  memoryStatus?: string;
  memory_status?: string;
  withdrawalStatus?: string;
  withdrawal_status?: string;
};

export type HermesLinkStatus = {
  enabled: boolean;
  linked: boolean;
  externalCustomerId: string | null;
  confirmedBy: string | null;
  confirmedAt: string | null;
  sync: SyncState | null;
};

export type DeletionJob = {
  deletionJobId?: string;
  deletion_job_id?: string;
  id?: string;
  status: string;
  message?: string;
};

export type AuthAccount = {
  id: string;
  username: string;
  displayName: string;
  role: "admin" | "tester" | string;
  hermesConnected: boolean;
};

export type AuthStatus = {
  authDisabled: boolean;
  authenticated: boolean;
  totpRequired?: boolean;
  account: AuthAccount | null;
};

export type AppMeta = {
  version: string;
  releasedAt: string | null;
  deployedAt: string | null;
};

export type AdminAccount = AuthAccount & {
  isActive: boolean;
  createdAt: string;
  lastLoginAt: string | null;
  deletionRequestedAt: string | null;
  deletedAt: string | null;
  customerCount: number;
  hermesConnectorKey: string | null;
};

export type AccountInvitation = {
  id: string;
  label: string | null;
  expiresAt: string;
  usedAt: string | null;
  revokedAt: string | null;
  status: "active" | "used" | "expired" | "revoked" | string;
};
