// AI agent API types mirroring backend/app/schemas/agent.py.
// Responses carry execution metadata only (statuses, step summaries, tool calls) — never model reasoning.

export type LlmProvider = 'openai' | 'anthropic' | 'mock';
export type ContactRole = 'customer' | 'operator';
export type ToolRisk = 'read_only' | 'low_risk_write' | 'high_risk_write';

export type AgentRunStatus = 'running' | 'completed' | 'awaiting_approval' | 'limit_reached' | 'failed';
export type ToolCallStatus = 'succeeded' | 'failed' | 'timeout' | 'invalid' | 'denied' | 'approval_required';
export type ApprovalStatus = 'pending' | 'approved' | 'executed' | 'failed' | 'rejected' | 'cancelled' | 'expired';
export type KnowledgeStatus = 'processing' | 'ready' | 'failed';

// ---------------------------------------------------------------------------- config
export interface AgentConfigIn {
  enabled: boolean;
  name: string;
  instructions: string;
  llm_provider: LlmProvider | null;
  model: string | null;
  reply_in_groups: boolean;
  allowed_jids: string[];
  blocked_jids: string[];
  operator_jids: string[];
  /** null = all default tools */
  enabled_tools: string[] | null;
  auto_knowledge: boolean;
  daily_token_limit: number | null;
}

export interface AgentConfig extends Omit<AgentConfigIn, 'llm_provider'> {
  id: string;
  device_id: string | null;
  llm_provider: string | null;
  created_at: string;
  updated_at: string;
}

export interface AgentPlatformLimits {
  max_steps: number;
  max_tool_calls: number;
  max_context_tokens: number;
  max_execution_seconds: number;
  max_run_cost_usd: number;
  org_daily_token_limit: number;
  contact_rate_limit_per_min: number;
  human_takeover_minutes: number;
  [key: string]: number;
}

export interface AgentPlatform {
  llm_provider: string;
  model: string;
  embedding_model: string;
  limits: AgentPlatformLimits;
  [key: string]: unknown;
}

export interface AgentConfigBundle {
  default: AgentConfig | null;
  overrides: AgentConfig[];
  platform: AgentPlatform;
}

// ---------------------------------------------------------------------------- playground
export interface PlaygroundTurn {
  role: 'user' | 'assistant';
  content: string;
}

export interface PlaygroundIn {
  message: string;
  history: PlaygroundTurn[];
  device_id?: string | null;
  role?: ContactRole;
}

export interface PlaygroundOut {
  reply: string;
  run_id: string;
  status: string;
  tools_used: string[];
  approval_id: string | null;
}

// ---------------------------------------------------------------------------- contacts & conversations
export interface AgentContact {
  id: string;
  device_id: string;
  jid: string;
  display_name: string | null;
  is_blocked: boolean;
  paused_until: string | null;
  pause_reason: string | null;
  last_seen_at: string | null;
  created_at: string;
}

export interface ContactUpdate {
  is_blocked?: boolean;
  /** 0 resumes the agent */
  pause_minutes?: number;
  display_name?: string;
}

export interface AgentConversation {
  id: string;
  device_id: string;
  contact_id: string;
  chat_jid: string;
  status: string;
  title: string | null;
  summary: string | null;
  message_count: number;
  last_message_at: string | null;
  created_at: string;
  contact_name: string | null;
}

// ---------------------------------------------------------------------------- runs, steps, tool calls
export interface AgentStep {
  id: string;
  step_index: number;
  step_type: string;
  summary: string;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number | null;
  meta: Record<string, unknown>;
  created_at: string;
}

export interface AgentToolCall {
  id: string;
  run_id: string | null;
  conversation_id: string | null;
  tool_name: string;
  risk_level: string;
  arguments: Record<string, unknown>;
  status: string;
  result: Record<string, unknown> | null;
  error: string | null;
  latency_ms: number | null;
  created_at: string;
}

export interface AgentRun {
  id: string;
  device_id: string | null;
  conversation_id: string | null;
  contact_id: string | null;
  trigger_message_id: string | null;
  reply_message_id: string | null;
  source: string;
  status: string;
  provider: string;
  model: string;
  steps_count: number;
  tool_calls_count: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost: number;
  latency_ms: number | null;
  error: string | null;
  reply_text: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface AgentRunDetail extends AgentRun {
  steps: AgentStep[];
  tool_calls: AgentToolCall[];
}

export interface TimelineMessage {
  id: string;
  direction: 'inbound' | 'outbound';
  type: string;
  text: string | null;
  status: string;
  from_agent: boolean;
  created_at: string;
}

export type TimelineItem =
  | { type: 'message'; message: TimelineMessage }
  | { type: 'agent_run'; run: AgentRun; steps: AgentStep[]; tool_calls: AgentToolCall[] };

export interface ConversationTimeline {
  conversation: AgentConversation;
  items: TimelineItem[];
}

// ---------------------------------------------------------------------------- tools
export interface AgentToolInfo {
  name: string;
  description: string;
  risk_level: string;
  allowed_roles: string[];
  kind: 'builtin' | 'http';
  available: boolean;
  enabled: boolean;
  input_schema: Record<string, unknown>;
  http_tool_id: string | null;
}

export interface HttpToolIn {
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  url: string;
  risk_level: ToolRisk;
  allowed_roles: ContactRole[];
  timeout_seconds: number;
  enabled: boolean;
}

export type HttpToolUpdate = Partial<Omit<HttpToolIn, 'name'>>;

export interface HttpTool {
  id: string;
  name: string;
  description: string;
  input_schema: Record<string, unknown>;
  url: string;
  risk_level: string;
  allowed_roles: string[];
  timeout_seconds: number;
  enabled: boolean;
  created_at: string;
}

export interface HttpToolCreated extends HttpTool {
  /** Returned once, on creation. */
  secret: string;
}

// ---------------------------------------------------------------------------- approvals & knowledge
export interface AgentApproval {
  id: string;
  device_id: string | null;
  conversation_id: string | null;
  contact_id: string | null;
  run_id: string | null;
  requester_role: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  summary: string;
  code: string;
  status: string;
  expires_at: string;
  decided_at: string | null;
  decided_by: string | null;
  result: Record<string, unknown> | null;
  created_at: string;
}

export interface ApprovalDecision {
  ok: boolean;
  message: string;
  approval: AgentApproval;
}

export interface KnowledgeDocument {
  id: string;
  title: string;
  filename: string | null;
  mime_type: string | null;
  source: string;
  size_bytes: number;
  status: string;
  error: string | null;
  chunk_count: number;
  created_at: string;
}

export interface KnowledgeHit {
  chunk_id: string;
  document_id: string;
  document_title: string;
  chunk_index: number;
  content: string;
  similarity: number;
  score: number;
}

export interface KnowledgeSearchResult {
  query: string;
  results: KnowledgeHit[];
}

// ---------------------------------------------------------------------------- stats
export interface AgentStatsPoint {
  bucket: string;
  runs: number;
  tokens: number;
  cost: number;
  errors: number;
  avg_latency_ms: number | null;
}

export interface AgentStats {
  window_hours: number;
  runs: number;
  contacts: number;
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost: number;
  avg_latency_ms: number | null;
  errors: number;
  pending_approvals: number;
  runs_by_status: Record<string, number>;
  by_model: { provider: string; model: string; runs: number; total_tokens: number; estimated_cost: number }[];
  tools: { tool: string; calls: number; failures: number }[];
  series: AgentStatsPoint[];
}

export interface Ack {
  message: string;
  ok: boolean;
}
