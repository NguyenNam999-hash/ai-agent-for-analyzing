export type Role = 'admin' | 'manager';

export interface UserSummary {
  id: string;
  email: string;
  username: string;
  role: Role;
}

export interface Account extends UserSummary {
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  user: UserSummary;
}

export interface SignupPayload {
  email: string;
  username: string;
  password: string;
  confirm_password: string;
}

export interface ChangePasswordPayload {
  current_password: string;
  new_password: string;
  confirm_new_password: string;
}

// --- Analytics agent -------------------------------------------------------

export type GoalKey =
  | 'product_preferences'
  | 'seasonal_behavior'
  | 'customer_segmentation'
  | 'purchase_trends'
  | 'anomaly_detection'
  | 'market_basket';

export type GoalStatus = 'ok' | 'partial' | 'insufficient_data' | 'not_supported' | 'not_requested';
export type RunStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';

export interface DatasetArchitecture {
  orchestrator: string;
  graph_version: string;
  agents: string[];
  guardrails_version: string;
  agents_version: string;
}

export interface AnalyticsDataset {
  dataset_version: string;
  schema_version: string;
  date_from: string;
  date_to: string;
  clean_sales_rows: number;
  clean_invoice_count: number;
  clean_revenue_vnd: number;
  model: { provider: string; id: string; display_name: string; variant: string };
  architecture?: DatasetArchitecture;
  six_goals: GoalKey[];
}

export interface EvidenceCitation {
  evidence_id: string;
  path?: string;
  label: string;
}

export interface RenderedFinding {
  text: string;
  citations: EvidenceCitation[];
}

export interface TableBlock {
  kind: 'table';
  title: string;
  columns: string[];
  rows: Array<Array<string | number | boolean | null>>;
  evidence_id: string;
  path?: string;
}

export interface ChartSeries {
  name: string;
  values: Array<number | null>;
}

export interface ChartBlock {
  kind: 'chart';
  chart_type: 'bar' | 'line' | 'pie' | 'hbar';
  title: string;
  labels: string[];
  series: ChartSeries[];
  label_field?: string;
  value_fields?: string[];
  evidence_id: string;
  path?: string;
}

export type ReportBlock = TableBlock | ChartBlock;

export interface RenderedGoal {
  status: GoalStatus;
  summary: string;
  findings: RenderedFinding[];
  blocks: ReportBlock[];
  limitations: string[];
}

export interface RenderedReport {
  executive_summary: RenderedFinding[];
  goals: Record<GoalKey, RenderedGoal>;
  limitations: string[];
  methodology_notes: string[];
}

export interface PerAgentUsage {
  model_turns: number;
  input_tokens: number;
  cached_input_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export interface RunUsage {
  steps: number;
  model_calls?: number;
  tool_calls: number;
  repairs?: number;
  followups?: number;
  input_tokens: number;
  cached_input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  per_agent?: Record<string, PerAgentUsage>;
}

export interface RunVersions {
  graph: string | null;
  agents: string | null;
  guardrails: string | null;
  prompt: string;
  tools: string;
}

export interface RunQuality {
  verdict: 'pass' | 'revise' | 'block';
  score: number | null;
  issue_count: number | null;
}

export interface RunSummary {
  run_id: string;
  mode: 'full' | 'question';
  question: string;
  language: 'en' | 'vi';
  status: RunStatus;
  stage?: RunStatus;
  current_agent?: string | null;
  stage_label?: string;
  created_by: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error_code: string | null;
  duration_seconds: number | null;
  total_tokens: number | null;
  cost_usd: number | null;
}

export interface RunDetail extends RunSummary {
  dataset_version: string;
  model: { provider: string; id: string; variant: string };
  prompt_version: string;
  tools_version: string;
  report_schema_version: string;
  versions?: RunVersions;
  quality?: RunQuality | null;
  trace_id?: string | null;
  usage: RunUsage;
  report: Record<string, unknown> | null;
  rendered: RenderedReport | null;
  evidence_count: number;
  error: { code: string; message: string } | null;
}

export interface RunList {
  items: RunSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface EvidenceItem {
  evidence_id: string;
  seq: number;
  tool_name: string;
  arguments: Record<string, unknown>;
  status: 'ok' | 'error';
  error_code: string | null;
  elapsed_ms: number;
  row_count: number;
  truncated: boolean;
  agent_name?: string | null;
  node_name?: string | null;
  created_at: string;
}

export interface EvidenceDetail extends EvidenceItem {
  sql_hash: string | null;
  payload: Record<string, unknown>;
}

export interface RunEvent {
  seq: number;
  event_type: string;
  node_name: string | null;
  agent_name: string | null;
  code: string | null;
  decision: string | null;
  severity: string | null;
  elapsed_ms: number | null;
  payload?: Record<string, unknown>;
  created_at: string | null;
}

export interface RunEventList {
  items: RunEvent[];
  total: number;
  limit: number;
  offset: number;
}

export interface RunCreated {
  run_id: string;
  status: RunStatus;
  created_at: string;
  graph_version?: string | null;
}
