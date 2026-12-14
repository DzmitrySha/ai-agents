export type AgentKind = "preset" | "plugin";
export type AgentVisibility = "private" | "shared";
export type AgentStatus = "draft" | "published" | "archived";
export type AgentScope = "owned" | "shared" | "all" | "archived";
export type RunStatus =
  | "queued"
  | "running"
  | "waiting_approval"
  | "succeeded"
  | "failed"
  | "cancelled";

export type AppRole = "superadmin" | "admin" | "user";

export interface MeUser {
  id: string;
  email: string | null;
  /** ФИО из Keycloak (`display_name`), фолбэк — email. */
  name: string | null;
  display_name?: string | null;
  is_superadmin: boolean;
  /** bootstrap-суперадмин (SUPERADMIN_EMAILS): может назначать суперадминов. */
  can_manage_superadmins?: boolean;
  roles: string[];
  app_role?: AppRole;
  daily_run_limit?: number | null;
}

export interface Me {
  authenticated: boolean;
  user: MeUser;
}

export interface AgentLlm {
  base_url: string | null;
  model: string | null;
  temperature: number | null;
}

export interface AgentLimits {
  max_steps: number;
  timeout_seconds: number;
  max_tokens?: number;
  max_attempts?: number;
  approval_mode?: string;
}

export interface AgentOwner {
  kind: string;
  id: string;
  email: string | null;
}

export interface Agent {
  id: string;
  slug: string;
  name: string;
  description: string;
  kind: AgentKind;
  plugin_name: string | null;
  system_prompt: string;
  tools: string[];
  skills: string[];
  sub_agents?: string[];
  /** Супервизоры, вызывающие этого агента: он не может иметь своих подагентов. */
  sub_agent_of?: string[];
  memory_enabled?: boolean;
  llm: AgentLlm;
  limits: AgentLimits;
  visibility: AgentVisibility;
  status: AgentStatus;
  published_version: number | null;
  /** Live skill body differs from published snapshot (runs already use live). */
  skills_stale?: boolean;
  /** Live custom-tool body differs from published snapshot. */
  tools_stale?: boolean;
  owner: AgentOwner;
  created_at: string;
  updated_at: string;
}

export interface AgentList {
  items: Agent[];
  total: number;
}

export interface AgentUpsert {
  slug: string;
  name: string;
  description: string;
  kind: AgentKind;
  plugin_name: string | null;
  system_prompt: string;
  tools: string[];
  skills: string[];
  sub_agents?: string[];
  memory_enabled?: boolean;
  llm: AgentLlm;
  limits: AgentLimits;
}

/** Автоблок субагентов, который backend добавляет к system_prompt при запуске. */
export interface PromptPreview {
  auto_prompt: string;
}

/** PATCH: те же поля, что и при создании, кроме `slug` (slug неизменяем). */
export type AgentPatch = Partial<Omit<AgentUpsert, "slug">> & {
  status?: AgentStatus;
};

export interface AgentVersion {
  id: string;
  version: number;
  created_by: string | null;
  created_at: string;
  snapshot: Record<string, unknown>;
}

export type ToolSource = "builtin" | "custom";
export type ToolMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
export type ToolParamType = "string" | "number" | "integer" | "boolean" | "date";

/** Описание инструмента в реестре агента (встроенный или свой). */
export interface ToolSpec {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
  source: ToolSource;
}

export interface ToolParam {
  name: string;
  type: ToolParamType;
  description: string;
  required: boolean;
  enum: string[] | null;
}

export interface TransformLevel {
  array_key: string | null;
  map_key_as: string | null;
  fields: Record<string, string>;
  dict_fields: Record<string, string>;
  recursive: boolean;
  children_key: string;
  leaf_only: boolean;
}

export interface RagSpec {
  enabled: boolean;
  group_by: string[];
  top_k: number;
  max_chunks: number;
}

export interface TransformConfig {
  mode: "raw" | "table";
  format: "tsv" | "csv";
  levels: TransformLevel[];
  max_rows: number;
  max_chars: number;
  dictionary: boolean;
  filter_columns: string[];
  agg_group_by: string[];
  agg_metrics: string[];
  cache_ttl_seconds: number;
  rag: RagSpec;
}

/** Свой HTTP-инструмент (`/v1/tools/custom`). */
export interface Tool {
  id: string;
  slug: string;
  name: string;
  description: string;
  kind: string;
  method: ToolMethod;
  url: string;
  header_names: string[];
  query: Record<string, string>;
  body_template: string | null;
  content_type: string;
  parameters: ToolParam[];
  timeout_seconds: number;
  /** null → системный лимит, -1 → без обрезки, >0 → символов. */
  max_output_chars: number | null;
  transform: TransformConfig | null;
  enabled: boolean;
  visibility: string;
  status: string;
  owner: AgentOwner;
  created_at: string;
  updated_at: string;
  /** Последний успешный тест из редактора (params/query/фраза AI). */
  last_test?: ToolTestState | null;
}

export interface ToolTestState {
  params: Record<string, unknown>;
  query: Record<string, string>;
  prompt?: string | null;
  ran_at?: string | null;
}

export interface ToolUpsert {
  slug: string;
  name: string;
  description: string;
  method: ToolMethod;
  url: string;
  headers: Record<string, string>;
  query: Record<string, string>;
  body_template: string | null;
  content_type: string;
  parameters: ToolParam[];
  timeout_seconds: number;
  max_output_chars: number | null;
  transform: TransformConfig | null;
  enabled: boolean;
}

/** PATCH: те же поля, что при создании; `slug` меняет только суперадмин. */
export type ToolPatch = Partial<ToolUpsert>;

export interface ToolList {
  items: Tool[];
  total: number;
}
export interface ToolExportData extends Omit<ToolUpsert, "headers"> {
  headers: Record<string, string> | null;
  header_names: string[];
}

export interface ToolBundle {
  format: "ai-agents.tool";
  version: 1;
  exported_at: string;
  secrets_included: boolean;
  tool: ToolExportData;
}

export interface AgentBundle {
  format: "ai-agents.agent";
  version: 1;
  exported_at: string;
  secrets_included: boolean;
  agent: AgentUpsert;
}

export interface SkillExportData {
  slug: string;
  name: string;
  description: string;
  source: string;
  source_id: string | null;
  source_url: string | null;
  hash: string | null;
  content: string;
  files: SkillFile[];
}

export interface SkillBundle {
  format: "ai-agents.skill";
  version: 1;
  exported_at: string;
  secrets_included: boolean;
  skill: SkillExportData;
}

export interface EntityImportResult {
  slug: string;
  action: "created" | "updated";
}

export interface ShapeStats {
  rows: number;
  total_rows: number;
  chars: number;
  est_tokens: number;
  truncated: boolean;
}

export interface ToolTestResult {
  ok: boolean;
  status: number | null;
  output: string;
  request_method: string | null;
  request_url: string | null;
  shape: ShapeStats | null;
}

export interface ToolAiCall {
  stage: "pick_args" | "analyze";
  prompt: string;
  response: string | null;
  error: string | null;
}

export interface ToolAiTestResult extends ToolTestResult {
  params: Record<string, unknown>;
  query: Record<string, string>;
  view: Record<string, string>;
  answer: string | null;
  answer_error: string | null;
  llm_calls: ToolAiCall[];
}

export interface EmbeddingProvider {
  id: string;
  name: string;
  base_url: string;
  model: string;
  api_key_set: boolean;
  api_key_hint: string | null;
  auth_type: "bearer" | "header" | "none";
  auth_header: string;
  auth_prefix: string;
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface EmbeddingProvidersState {
  items: EmbeddingProvider[];
  active_id: string | null;
}

export interface EmbeddingTestResult {
  ok: boolean;
  dimensions: number;
  model: string;
}

/** Глобальный бюджет ответа инструмента (DB override env). */
export interface ToolLimits {
  tool_output_max_chars: number | null;
  env_tool_output_max_chars: number;
  effective_tool_output_max_chars: number;
  updated_by: string | null;
  updated_at: string | null;
}

/** Проектные лимиты запусков (DB override env). */
export interface RunLimits {
  user_daily_run_limit: number | null;
  user_daily_token_limit: number | null;
  max_queued: number | null;
  max_subruns_per_run: number | null;
  env_user_daily_run_limit: number;
  env_user_daily_token_limit: number;
  env_max_queued: number;
  env_max_subruns_per_run: number;
  effective_user_daily_run_limit: number;
  effective_user_daily_token_limit: number;
  effective_max_queued: number;
  effective_max_subruns_per_run: number;
  bootstrap_daily_run_limit: number | null;
  bootstrap_daily_token_limit: number | null;
  env_bootstrap_daily_run_limit: number;
  env_bootstrap_daily_token_limit: number;
  effective_bootstrap_daily_run_limit: number;
  effective_bootstrap_daily_token_limit: number;
  updated_by: string | null;
  updated_at: string | null;
}

/** Подсказка LLM для формы агента (`POST /v1/assist/agent`). */
export interface SuggestedTool {
  slug: string;
  name: string;
  description: string;
  note: string;
}

export interface AgentSuggestion {
  name: string;
  slug: string;
  description: string;
  system_prompt: string;
  tools: string[];
  skills: string[];
  new_tools: SuggestedTool[];
  notes: string;
  warnings: string[];
}

/** Подсказка LLM для формы HTTP-инструмента (`POST /v1/assist/tool`). */
export interface ToolSuggestion {
  slug: string;
  name: string;
  description: string;
  method: ToolMethod;
  url: string;
  headers: Record<string, string>;
  query: Record<string, string>;
  body_template: string | null;
  content_type: string;
  parameters: ToolParam[];
  notes: string;
  warnings: string[];
}

/** Проектные настройки LLM (`/v1/settings/llm`). Ключ наружу не отдаётся. */
export interface LLMSettings {
  base_url: string;
  model: string;
  api_key_set: boolean;
  api_key_hint: string | null;
  source: "db" | "env" | "provider";
  auth_type: LLMAuthType;
  auth_header: string;
  auth_prefix: string;
  models_url?: string | null;
  session_header?: string | null;
  updated_by: string | null;
  updated_at: string | null;
}

export interface LLMModelsResult {
  base_url: string;
  models: string[];
}

export interface Skill {
  id: string;
  slug: string;
  name: string;
  description: string;
  source: string;
  source_id: string | null;
  source_url: string | null;
  hash: string | null;
  created_by: string;
  owner_kind: string;
  owner_id: string;
  visibility: string;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface SkillFile {
  path: string;
  contents: string;
}

export interface SkillDetail extends Skill {
  content: string;
  files: SkillFile[];
}

export interface SkillList {
  items: Skill[];
  total: number;
}

/** Результат поиска по skills.sh: `url` — ссылка для импорта. */
export interface SkillSuggestion {
  name: string;
  slug: string;
  description: string;
  content: string;
  notes: string;
  warnings: string[];
}

export interface SkillSearchItem {
  url: string;
  name?: string | null;
  description?: string | null;
  source_id?: string | null;
  [key: string]: unknown;
}

export interface SkillSearchResult {
  items: SkillSearchItem[];
  total?: number;
}

export interface SkillLocalFileEntry {
  path: string;
  content: string;
}

export interface SkillLocalImportResult {
  items: Skill[];
  created: number;
  updated: number;
  skipped: { path: string; reason: string }[];
}

export interface InstalledSkill {
  path: string;
  name: string;
  slug: string;
  description: string;
  root: string;
  source_id: string;
  status: "new" | "installed" | "conflict";
}

export interface InstalledSkillList {
  items: InstalledSkill[];
  roots: string[];
}

export interface Run {
  run_id: string;
  agent_id: string;
  agent_version: number | null;
  status: RunStatus;
  input: unknown;
  metadata: Record<string, unknown> | null;
  output: unknown;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  harness_hash: string | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  failure_kind: string | null;
  attempts: number | null;
  parent_run_id: string | null;
  depth: number;
  events_archived_at: string | null;
}

export interface HarnessSnapshot {
  v: number;
  agent: { slug: string; version: number };
  kind: string;
  plugin_name: string | null;
  system_prompt: string;
  tools: string[];
  skills: string[];
  sub_agents?: string[];
  llm: {
    model: string | null;
    base_url: string | null;
    temperature: number;
    auth_type: string | null;
    auth_header: string | null;
    auth_prefix: string | null;
    api_key_present: boolean;
  };
  limits: {
    max_steps: number;
    timeout_seconds: number;
    max_tokens?: number;
    max_attempts?: number;
    approval_mode?: string;
  };
  retry?: { fallback_model: string | null };
  context?: {
    max_tokens: number;
    tool_output_max_chars: number;
    skills_mode: string;
  };
  mcp: { ref: string; connection: string; tool: string }[];
  tool_defs: { slug: string; name: string }[];
  skill_defs: { slug: string; name: string }[];
}

export interface RunHarness {
  run_id: string;
  harness_hash: string | null;
  snapshot: HarnessSnapshot | null;
}

export interface RunApproval {
  id: string;
  run_id: string;
  tool: string;
  input: Record<string, unknown>;
  status: "pending" | "approved" | "rejected" | "expired";
  requested_at: string;
  resolved_at: string | null;
  resolved_by: string;
}

export type PreflightStatus = "ok" | "warn" | "error" | "skip";

export interface PreflightCheck {
  id: "agent" | "plugin" | "quota" | "tools" | "skills" | "mcp" | "llm" | "limits";
  status: PreflightStatus;
  message: string;
  details: Record<string, unknown>;
}

export interface PreflightEffective {
  agent_id: string;
  agent_version: number | null;
  model: string | null;
  base_url: string | null;
  max_steps: number;
  timeout_seconds: number;
  max_tokens: number;
  max_attempts: number;
  approval_mode: string;
  sub_agents: string[];
  tools: string[];
  skills: string[];
  mcp: string[];
}

export interface PreflightResult {
  ok: boolean;
  checks: PreflightCheck[];
  effective: PreflightEffective;
}

export interface RunCompareResult {
  left: Run;
  right: Run;
  left_digest: TrajectoryDigest;
  right_digest: TrajectoryDigest;
  diff: HarnessDiffItem[];
}

export interface HarnessDiffItem {
  field: string;
  left: unknown;
  right: unknown;
  changed: boolean;
}

export interface ToolCallDigest {
  tool: string;
  calls: number;
  errors: number;
}

export interface TrajectoryDigest {
  run_id: string;
  agent_id: string;
  agent_version: number | null;
  harness_hash: string | null;
  status: RunStatus;
  duration_ms: number | null;
  steps: number;
  events_total: number;
  tool_calls: ToolCallDigest[];
  total_tool_calls: number;
  failed_tool_calls: number;
  unfinished_tool_calls: number;
  output_chars: number;
  error: string | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  failure_kind: string | null;
  attempts: number | null;
}

export interface RunList {
  items: Run[];
  total: number;
}

export type RunEventName =
  | "run.started"
  | "message.delta"
  | "tool.call"
  | "tool.result"
  | "agent.step"
  | "token.usage"
  | "run.retry"
  | "run.approval_required"
  | "run.approval_resolved"
  | "subrun.started"
  | "subrun.completed"
  | "run.completed"
  | "run.failed"
  | "run.cancelled";

export interface RunEvent {
  seq: number;
  event: RunEventName | string;
  data: Record<string, unknown>;
}

export const TERMINAL_RUN_STATUSES: RunStatus[] = ["succeeded", "failed", "cancelled"];

export function isTerminalRun(status: RunStatus): boolean {
  return TERMINAL_RUN_STATUSES.includes(status);
}

/** Суточный расход ключа: запуски и токены с UTC-полуночи, время сброса. */
export interface UsageToday {
  runs: number;
  tokens: number;
  reset_at: string;
}

export interface ServiceKey {
  id: string;
  name: string;
  scopes: string[];
  agent_slugs: string[];
  tool_slugs: string[];
  skill_slugs: string[];
  enabled: boolean;
  created_at: string;
  last_used_at: string | null;
  daily_runs: number | null;
  daily_tokens: number | null;
  runs_per_minute: number | null;
  max_concurrent: number | null;
  expires_at: string | null;
  limits_note: string | null;
  usage_today: UsageToday;
}

export interface ServiceKeyCreated extends ServiceKey {
  key: string;
}

export const SERVICE_KEY_SCOPES = [
  "agents:read",
  "agents:write",
  "tools:read",
  "tools:execute",
  "tools:write",
  "skills:read",
  "skills:write",
  "runs:read",
  "runs:execute",
  "admin",
] as const;

export type ServiceKeyScope = (typeof SERVICE_KEY_SCOPES)[number];

/** Preset packs by trust level (least → most privilege). */
export const SERVICE_KEY_SCOPE_PRESETS = {
  /** External app / factory: catalog + invoke + runs, no CRUD. */
  consume: [
    "agents:read",
    "tools:read",
    "tools:execute",
    "skills:read",
    "runs:read",
    "runs:execute",
  ],
  /** Automations that also mutate catalog (still no admin). */
  manage: [
    "agents:read",
    "agents:write",
    "tools:read",
    "tools:execute",
    "tools:write",
    "skills:read",
    "skills:write",
    "runs:read",
    "runs:execute",
  ],
  /** Full machine access including admin settings. */
  full: [...SERVICE_KEY_SCOPES],
} as const satisfies Record<string, readonly ServiceKeyScope[]>;

export type ServiceKeyScopePreset = keyof typeof SERVICE_KEY_SCOPE_PRESETS;

export interface IdentityUser {
  sub: string;
  username: string;
  email: string | null;
  display_name: string | null;
  enabled: boolean;
}

export interface IdentityUserPage {
  items: IdentityUser[];
  has_more: boolean;
}

export interface AdminUser {
  id: string;
  email: string | null;
  display_name: string | null;
  is_superadmin: boolean;
  is_bootstrap: boolean;
  roles: string[];
  app_role: AppRole;
  daily_run_limit: number | null;
  runs_today: number;
  last_login_at: string | null;
}

export interface RunsDailyPoint {
  date: string;
  succeeded: number;
  failed: number;
  cancelled: number;
  other: number;
}

export interface ToolDailyPoint {
  date: string;
  calls: number;
}

export interface ApiDailyPoint {
  date: string;
  calls: number;
  errors: number;
}

export interface AgentUsage {
  slug: string;
  runs: number;
  succeeded: number;
  failed: number;
  success_rate: number;
  avg_duration_ms: number | null;
  tokens: number;
}

export interface ToolUsage {
  slug: string;
  calls: number;
}

export interface EndpointUsage {
  method: string;
  path: string;
  calls: number;
  errors: number;
  p95_ms: number | null;
}

export interface StatsOverview {
  days: number;
  since: string;
  runs_total: number;
  runs_succeeded: number;
  success_rate: number;
  runs_daily: RunsDailyPoint[];
  tokens_total: number;
  queued_runs: number;
  oldest_queued_seconds: number | null;
  tools_total: number;
  tools_daily: ToolDailyPoint[];
  api_total: number;
  api_errors: number;
  api_latency: { p50_ms: number | null; p95_ms: number | null };
  api_daily: ApiDailyPoint[];
  top_agents: AgentUsage[];
  top_tools: ToolUsage[];
  top_endpoints: EndpointUsage[];
}

export interface StatsUsageTotals {
  runs: number;
  succeeded: number;
  failed: number;
  cancelled: number;
  tokens: number;
  avg_duration_ms: number | null;
}

export interface StatsUsageBucket {
  key: string;
  label: string;
  principal_kind: string | null;
  principal_id: string | null;
  agent_slug: string | null;
  runs: number;
  succeeded: number;
  failed: number;
  cancelled: number;
  tokens: number;
  avg_duration_ms: number | null;
}

export type StatsGroupBy = "day" | "principal" | "agent" | "principal_agent";

export interface StatsUsage {
  from_date: string;
  to_date: string;
  group_by: StatsGroupBy;
  totals: StatsUsageTotals;
  buckets: StatsUsageBucket[];
}

export interface StatsPrincipalRow {
  kind: string;
  id: string;
  label: string;
  runs: number;
  tokens: number;
  failed: number;
  last_run_at: string | null;
}

export interface StatsPrincipals {
  items: StatsPrincipalRow[];
  total: number;
}

export interface StatsQuotaItem {
  kind: string;
  id: string;
  label: string;
  enabled: boolean;
  expires_at: string | null;
  daily_runs: number | null;
  daily_tokens: number | null;
  runs_per_minute: number | null;
  max_concurrent: number | null;
  runs_today: number;
  tokens_today: number;
  remaining_runs: number | null;
  remaining_tokens: number | null;
  reset_at: string;
}

export interface StatsQuota {
  day: string;
  items: StatsQuotaItem[];
}

export interface MyLimits {
  kind: string;
  id: string;
  label: string;
  daily_runs: number | null;
  daily_tokens: number | null;
  runs_per_minute: number | null;
  max_concurrent: number | null;
  expires_at: string | null;
  runs_today: number;
  tokens_today: number;
  reset_at: string;
}

export interface KeyAudit {
  id: string;
  target_kind: "service" | "mcp";
  target_id: string;
  actor: string;
  action: "create" | "update" | "revoke" | "delete" | "rotate";
  changes: Record<string, unknown> | null;
  created_at: string;
}

export interface QuotaAlertDelivery {
  channel: string;
  status: string;
  attempts: number;
}

export interface QuotaAlert {
  id: string;
  principal_kind: string;
  principal_id: string;
  principal_label: string;
  quota: string;
  day: string;
  threshold: number;
  used: number;
  limit: number;
  created_at: string;
  deliveries: QuotaAlertDelivery[];
}

export interface DoctorCheck {
  id: string;
  status: "ok" | "warn" | "error" | "skip";
  message: string;
  details: Record<string, unknown>;
  duration_ms: number;
}

export interface DoctorResult {
  ok: boolean;
  generated_at: string;
  checks: DoctorCheck[];
}

export interface Schedule {
  id: string;
  name: string;
  agent_slug: string;
  input: unknown;
  cron: string;
  timezone: string;
  enabled: boolean;
  next_run_at: string | null;
  last_run_at: string | null;
  last_run_id: string | null;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface ScheduleList {
  items: Schedule[];
  total: number;
}

export interface NotificationChannel {
  id: string;
  name: string;
  kind: "webhook" | "telegram";
  url: string | null;
  chat_id: string | null;
  enabled: boolean;
  secret_configured: boolean;
  created_at: string;
  updated_at: string;
}

export interface Delivery {
  id: string;
  run_id: string;
  channel_id: string;
  status: "pending" | "sent" | "failed";
  attempts: number;
  next_attempt_at: string | null;
  last_error: string | null;
  created_at: string;
  sent_at: string | null;
}

export interface DeliveryList {
  items: Delivery[];
  total: number;
}

export interface AgentMemory {
  id: string;
  agent_id: string;
  namespace: string;
  key: string;
  content: string;
  tags: string[];
  created_at: string;
  updated_at: string;
  expires_at: string | null;
}

export interface PackChange {
  entity: "agent";
  ref: string;
  action: "create" | "update" | "noop";
}

export interface Pack {
  name: string;
  version: string;
  description: string;
  source: "code" | "custom";
  agents: string[];
  skills: string[];
  tools: string[];
  installed_versions: string[];
}

export interface PackInstallResult {
  name: string;
  version: string;
  dry_run: boolean;
  installed: boolean;
  already_installed: boolean;
  changes: PackChange[];
}

export interface ToolUserAgent {
  slug: string;
  name: string;
  status: string;
  published_version: number | null;
}

export interface ToolUsage {
  slug: string;
  total: number;
  agents: ToolUserAgent[];
}

export interface ToolDeleteResult {
  slug: string;
  detached_agents: string[];
}

export type LLMAuthType = "bearer" | "header" | "none";

export interface LLMProvider {
  id: string;
  name: string;
  base_url: string;
  model: string;
  api_key_set: boolean;
  api_key_hint: string | null;
  auth_type: LLMAuthType;
  auth_header: string;
  auth_prefix: string;
  models_url: string | null;
  session_header: string | null;
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface LLMProvidersState {
  items: LLMProvider[];
  active_id: string | null;
  effective: LLMSettings;
}

/** SSRF egress allowlist; editable part is `items`, `env_items` comes from env. */
export interface EgressSettings {
  items: string[];
  env_items: string[];
  updated_by: string | null;
  updated_at: string | null;
}

export interface McpServer {
  id: string;
  slug: string;
  name: string;
  description: string;
  enabled: boolean;
  /** Allowlist published+shared agent slugs; empty → no agents in tools/list. */
  agent_slugs: string[];
  /** Atomic tools (builtin/custom); empty → none. MCP names: tool__{slug}. */
  tool_slugs: string[];
  /** Skills for get_skill; empty → get_skill absent. */
  skill_slugs: string[];
  created_by: string;
  created_at: string;
  updated_at: string;
  last_used_at: string | null;
  url: string;
  daily_runs: number | null;
  daily_tokens: number | null;
  runs_per_minute: number | null;
  max_concurrent: number | null;
  expires_at: string | null;
  limits_note: string | null;
  usage_today: UsageToday;
}

export interface McpServerCreated extends McpServer {
  api_key: string;
}

export interface McpServerList {
  items: McpServer[];
  total: number;
}

export interface McpToolInfo {
  name: string;
  description: string;
}

export interface McpConnection {
  id: string;
  slug: string;
  name: string;
  description: string;
  url: string;
  header_names: string[];
  timeout_seconds: number;
  enabled: boolean;
  owner: AgentOwner;
  tools_cache: McpToolInfo[];
  tools_cached_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface McpConnectionList {
  items: McpConnection[];
  total: number;
}

export interface McpConnectionTestResult {
  ok: boolean;
  tools: McpToolInfo[];
  error: string | null;
}

export interface McpConnectionDeleteResult {
  slug: string;
  detached_agents: string[];
}

/** Auth schemes for LLM providers. UI labels come from i18n (`llmSettings.authTypes`). */
export const LLM_AUTH_TYPES: { value: LLMAuthType; label: string; hint: string }[] = [
  {
    value: "bearer",
    label: "Authorization: Bearer <key>",
    hint: "Standard OpenAI-compatible APIs",
  },
  {
    value: "header",
    label: "Custom header and prefix",
    hint: "e.g. x-api-key with empty prefix",
  },
  { value: "none", label: "No auth", hint: "Local LM Studio / Ollama" },
];

/** Provider presets: known base_url + auth; all fields editable. UI via i18n. */
export const LLM_PROVIDER_PRESETS: {
  value: string;
  label: string;
  base_url: string;
  auth_type: LLMAuthType;
  auth_header: string;
  auth_prefix: string;
  models_url?: string;
  session_header?: string;
  note: string;
}[] = [
  {
    value: "openai",
    label: "OpenAI-compatible",
    base_url: "",
    auth_type: "bearer",
    auth_header: "Authorization",
    auth_prefix: "Bearer ",
    note: "Any /v1 OpenAI API (vLLM, gateways, clouds)",
  },
  {
    value: "lmstudio",
    label: "LM Studio",
    base_url: "http://host.docker.internal:1234/v1",
    auth_type: "none",
    auth_header: "Authorization",
    auth_prefix: "Bearer ",
    note: "Local host server, no key required",
  },
  {
    value: "ollama",
    label: "Ollama",
    base_url: "http://host.docker.internal:11434/v1",
    auth_type: "none",
    auth_header: "Authorization",
    auth_prefix: "Bearer ",
    note: "OpenAI-compatible /v1 Ollama",
  },
  {
    value: "anthropic-gateway",
    label: "Anthropic-compatible gateway",
    base_url: "https://api.anthropic.com/v1",
    auth_type: "header",
    auth_header: "x-api-key",
    auth_prefix: "",
    note: "Needs an OpenAI-compatible gateway: key goes to x-api-key",
  },
  {
    value: "opencode_go",
    label: "OpenCode Go (subscription)",
    base_url: "https://opencode.ai/inference/go/v1",
    auth_type: "bearer",
    auth_header: "Authorization",
    auth_prefix: "Bearer ",
    models_url: "https://opencode.ai/inference/go/v1/models",
    session_header: "x-opencode-session",
    note: "OpenCode Go: OpenAI-compatible chat, separate models URL, session header",
  },
];
