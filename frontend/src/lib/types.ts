// API response types mirroring the backend Pydantic schemas.

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface MfaChallenge {
  mfa_required: true;
  mfa_token: string;
}

export interface UserPublic {
  id: string;
  email: string;
  full_name: string;
  avatar_url: string | null;
  is_email_verified: boolean;
  is_superadmin: boolean;
  has_mfa: boolean;
  last_login_at: string | null;
  created_at: string;
}

export interface Membership {
  organization_id: string;
  organization_name: string;
  organization_slug: string;
  role: string;
  status: string;
}

export interface MeResponse {
  user: UserPublic;
  memberships: Membership[];
}

export type DeviceStatus =
  | 'initializing'
  | 'qr'
  | 'connected'
  | 'disconnected'
  | 'banned'
  | 'expired';

export interface Device {
  id: string;
  name: string;
  phone_number: string | null;
  wa_jid: string | null;
  status: DeviceStatus;
  meta: Record<string, unknown>;
  last_seen_at: string | null;
  created_at: string;
}

export interface QrResponse {
  device_id: string;
  status: string;
  qr: string | null;
  qr_svg: string | null;
  expires_in: number | null;
  message: string | null;
}

export interface ApiKey {
  id: string;
  name: string;
  prefix: string;
  scopes: string[];
  ip_allowlist: string[];
  rate_limit_per_min: number | null;
  expires_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface ApiKeyCreated extends ApiKey {
  secret: string;
}

export interface Message {
  id: string;
  device_id: string;
  wa_message_id: string | null;
  direction: 'inbound' | 'outbound';
  type: string;
  chat_jid: string | null;
  from_jid: string | null;
  to_jid: string | null;
  payload: Record<string, any>;
  status: string;
  error: string | null;
  timestamp: string | null;
  created_at: string;
}

export interface MessageAccepted {
  message_id: string;
  wa_message_id: string | null;
  status: string;
  to: string;
}

export interface Page<T> {
  data: T[];
  next_cursor: string | null;
  has_more: boolean;
}

export interface WebhookEndpoint {
  id: string;
  url: string;
  events: string[];
  is_active: boolean;
  failure_count: number;
  created_at: string;
}

export interface WebhookEndpointCreated extends WebhookEndpoint {
  secret: string;
}

export interface WebhookDelivery {
  id: string;
  endpoint_id: string;
  event_id: string;
  attempt: number;
  status: string;
  response_status: number | null;
  duration_ms: number | null;
  next_retry_at: string | null;
  delivered_at: string | null;
  created_at: string;
}

export interface Overview {
  messages_sent_today: number;
  messages_received_today: number;
  messages_sent_month: number;
  active_devices: number;
  total_devices: number;
  webhook_deliveries_today: number;
  api_requests_today: number;
  error_rate: number;
}

export interface TimeseriesPoint {
  day: string;
  value: number;
}

export interface Timeseries {
  metric: string;
  points: TimeseriesPoint[];
}

export interface Usage {
  plan: string;
  period_start: string;
  period_end: string;
  messages_used: number;
  messages_included: number;
  devices_used: number;
  devices_limit: number;
  team_used: number;
  team_limit: number;
  storage_bytes: number;
  storage_limit: number;
}

export interface Plan {
  id: string;
  code: string;
  name: string;
  price_cents_month: number;
  included_messages: number;
  max_devices: number;
  max_team: number;
  rate_limit_per_min: number;
  webhook_endpoints: number;
  storage_bytes: number;
  features: Record<string, unknown>;
}

export interface Subscription {
  id: string;
  status: string;
  plan: Plan;
  trial_end: string | null;
  current_period_start: string | null;
  current_period_end: string | null;
  cancel_at_period_end: boolean;
}

export interface Member {
  user_id: string;
  email: string;
  full_name: string;
  role: string;
  status: string;
  joined_at: string;
}

export interface BulkJob {
  id: string;
  device_id: string;
  name: string;
  status: string;
  total: number;
  processed: number;
  succeeded: number;
  failed: number;
  rate_per_min: number;
  progress_pct: number;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface BulkJobItem {
  id: string;
  to: string;
  status: string;
  message_id: string | null;
  error: string | null;
  attempt: number;
  processed_at: string | null;
}

export interface CsvValidation {
  valid: boolean;
  row_count: number;
  columns: string[];
  errors: string[];
  sample: Record<string, string>[];
}

export interface MediaItem {
  id: string;
  message_id: string | null;
  storage_key: string;
  mime_type: string;
  size_bytes: number;
  sha256: string | null;
  filename: string | null;
  width: number | null;
  height: number | null;
  duration_ms: number | null;
  status: string;
  created_at: string;
}

export interface AuditLog {
  id: string;
  action: string;
  actor_user_id: string | null;
  target_type: string | null;
  target_id: string | null;
  ip: string | null;
  user_agent: string | null;
  metadata_: Record<string, unknown>;
  created_at: string;
}

export interface AdminOrg {
  id: string;
  name: string;
  slug: string;
  status: string;
  created_at: string;
}

export interface AdminUser {
  id: string;
  email: string;
  status: string;
  is_superadmin: boolean;
  created_at: string;
}

export interface AdminDevice {
  id: string;
  organization_id: string;
  name: string;
  status: string;
  phone: string | null;
  last_seen_at: string | null;
}

export interface AdminAnalytics {
  organizations: number;
  users: number;
  devices: number;
  connected_devices: number;
  messages_sent_today: number;
}

export interface ApiError {
  error: { code: string; message: string; request_id: string | null; details: Record<string, unknown> };
}
