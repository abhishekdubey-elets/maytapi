// AI employee API types (mirror backend/app/schemas/employee.py).

export interface EmployeeSettings {
  enabled: boolean;
  instructions: string;
  allowed_tools: string[] | null;
  llm_provider: 'openai' | 'anthropic' | 'mock' | null;
  model: string | null;
  daily_token_limit: number | null;
  approval_policy: 'standard' | 'strict';
  memory_enabled: boolean;
  notifications_enabled: boolean;
  bridge_device_id: string | null;
  updated_at?: string;
}

export interface EmployeeDevice {
  id: string;
  name: string;
  phone_number: string | null;
  status: string;
}

export interface EmployeeStatus {
  settings: EmployeeSettings;
  channel_configured: boolean;
  whatsapp_number: string | null;
  device: EmployeeDevice | null;
}

export interface LinkCode {
  code: string;
  expires_at: string;
  instructions: string;
  whatsapp_link: string | null;
  phone: string | null;
  acts_as: string | null;
  share_text: string | null;
  share_link: string | null;
}

export interface EmployeeInvite {
  id: string;
  phone: string;
  acts_as: string;
  expires_at: string;
  created_at: string;
}

export interface EmployeeIdentity {
  id: string;
  user_id: string;
  channel: string;
  number: string;
  display_name: string | null;
  status: 'active' | 'revoked';
  linked_at: string;
  last_seen_at: string | null;
}

export interface EmployeeTool {
  name: string;
  description: string;
  risk_level: 'read_only' | 'low_risk_write' | 'high_risk_write' | 'critical';
  required_permissions: string[];
  enabled: boolean;
  you_can_use: boolean;
}

export interface EmployeeMessage {
  id: string;
  role: 'user' | 'assistant' | string;
  content: string;
  delivery_status: string;
  agent_run_id: string | null;
  created_at: string;
}

export interface EmployeePlaygroundApproval {
  id: string;
  code: string;
  tool: string;
  summary: string;
  risk: string;
  expires_at: string;
  kind: 'send_message' | 'action';
  details: { to: string; text: string; device: string | null; name: string | null; known: boolean } | null;
}

export interface EmployeePlaygroundReply {
  reply: string;
  run_id: string | null;
  status: string;
  tools_used: string[];
  approval: EmployeePlaygroundApproval | null;
}

export interface EmployeeDecision {
  ok: boolean;
  message: string;
  status: string;
}
