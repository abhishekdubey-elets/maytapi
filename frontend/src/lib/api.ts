// Typed API client for the OpenMaytapi control plane.
// Client-side only: tokens live in localStorage; a 401 triggers a single transparent refresh + retry.

import type {
  AdminAnalytics,
  AdminDevice,
  AdminOrg,
  AdminUser,
  ApiKey,
  ApiKeyCreated,
  AuditLog,
  BulkJob,
  BulkJobItem,
  CsvValidation,
  Device,
  MediaItem,
  MeResponse,
  Member,
  Message,
  MessageAccepted,
  MfaChallenge,
  Overview,
  Page,
  Plan,
  QrResponse,
  Subscription,
  Timeseries,
  TokenPair,
  Usage,
  WebhookDelivery,
  WebhookEndpoint,
  WebhookEndpointCreated,
} from './types';
import type {
  EmployeeDecision,
  EmployeeIdentity,
  EmployeeInvite,
  EmployeeMessage,
  EmployeePlaygroundReply,
  EmployeeSettings,
  EmployeeStatus,
  EmployeeTool,
  LinkCode,
} from './employee-types';
import type {
  Ack,
  AgentApproval,
  AgentConfig,
  AgentConfigBundle,
  AgentConfigIn,
  AgentContact,
  AgentConversation,
  AgentRun,
  AgentRunDetail,
  AgentStats,
  AgentToolCall,
  AgentToolInfo,
  ApprovalDecision,
  ContactUpdate,
  ConversationTimeline,
  HttpTool,
  HttpToolCreated,
  HttpToolIn,
  HttpToolUpdate,
  KnowledgeDocument,
  KnowledgeSearchResult,
  PlaygroundIn,
  PlaygroundOut,
} from './agent-types';

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || 'http://localhost:8000/api/v1';

const KEYS = { access: 'om_access', refresh: 'om_refresh', org: 'om_org' } as const;

export class ApiError extends Error {
  code: string;
  status: number;
  details: Record<string, unknown>;
  constructor(message: string, code: string, status: number, details: Record<string, unknown> = {}) {
    super(message);
    this.code = code;
    this.status = status;
    this.details = details;
  }
}

// --- token storage ---
export const tokens = {
  get access() {
    return typeof window === 'undefined' ? null : localStorage.getItem(KEYS.access);
  },
  get refresh() {
    return typeof window === 'undefined' ? null : localStorage.getItem(KEYS.refresh);
  },
  get org() {
    return typeof window === 'undefined' ? null : localStorage.getItem(KEYS.org);
  },
  setPair(pair: TokenPair) {
    localStorage.setItem(KEYS.access, pair.access_token);
    localStorage.setItem(KEYS.refresh, pair.refresh_token);
  },
  setOrg(orgId: string) {
    localStorage.setItem(KEYS.org, orgId);
  },
  clear() {
    localStorage.removeItem(KEYS.access);
    localStorage.removeItem(KEYS.refresh);
    localStorage.removeItem(KEYS.org);
  },
};

let refreshing: Promise<boolean> | null = null;

async function doRefresh(): Promise<boolean> {
  const rt = tokens.refresh;
  if (!rt) return false;
  try {
    const resp = await fetch(`${API_BASE}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: rt }),
    });
    if (!resp.ok) return false;
    tokens.setPair((await resp.json()) as TokenPair);
    return true;
  } catch {
    return false;
  }
}

interface RequestOpts {
  body?: unknown;
  auth?: boolean;
  headers?: Record<string, string>;
  raw?: boolean;
  _retried?: boolean;
}

async function request<T>(method: string, path: string, opts: RequestOpts = {}): Promise<T> {
  const { body, auth = true, headers = {}, raw = false } = opts;
  const h: Record<string, string> = { ...headers };
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) h['Content-Type'] = 'application/json';
  if (auth && tokens.access) h['Authorization'] = `Bearer ${tokens.access}`;
  if (auth && tokens.org) h['X-Org-Id'] = tokens.org;

  const resp = await fetch(`${API_BASE}${path}`, {
    method,
    headers: h,
    body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
  });

  if (resp.status === 401 && auth && !opts._retried) {
    refreshing = refreshing || doRefresh();
    const ok = await refreshing;
    refreshing = null;
    if (ok) return request<T>(method, path, { ...opts, _retried: true });
    tokens.clear();
    if (typeof window !== 'undefined' && !window.location.pathname.startsWith('/login')) {
      window.location.href = '/login';
    }
  }

  if (raw) return resp as unknown as T;
  const text = await resp.text();
  const data = text ? JSON.parse(text) : {};
  if (!resp.ok) {
    const err = data?.error || {};
    throw new ApiError(err.message || resp.statusText, err.code || 'error', resp.status, err.details || {});
  }
  return data as T;
}

export const api = {
  // --- auth ---
  register: (b: { email: string; password: string; full_name: string; organization_name: string }) =>
    request<TokenPair>('POST', '/auth/register', { body: b, auth: false }),
  login: (b: { email: string; password: string }) =>
    request<TokenPair | MfaChallenge>('POST', '/auth/login', { body: b, auth: false }),
  verifyMfa: (b: { mfa_token: string; code: string }) =>
    request<TokenPair>('POST', '/auth/mfa/verify', { body: b, auth: false }),
  logout: (refresh_token: string) => request('POST', '/auth/logout', { body: { refresh_token }, auth: false }),
  me: () => request<MeResponse>('GET', '/auth/me'),
  mfaSetup: () => request<{ secret: string; otpauth_uri: string; qr_svg: string; recovery_codes: string[] }>('POST', '/auth/mfa/setup'),
  mfaEnable: (code: string) => request('POST', '/auth/mfa/enable', { body: { mfa_token: '', code } }),
  mfaDisable: () => request('POST', '/auth/mfa/disable'),
  // Recovery + verification flows: all unauthenticated — the token in the emailed link is the credential.
  forgotPassword: (email: string) =>
    request<{ message: string }>('POST', '/auth/password/forgot', { body: { email }, auth: false }),
  resetPassword: (b: { token: string; new_password: string }) =>
    request<{ message: string }>('POST', '/auth/password/reset', { body: b, auth: false }),
  verifyEmail: (token: string) =>
    request<{ message: string }>('POST', '/auth/verify-email', { body: { token }, auth: false }),

  // --- orgs ---
  listOrgs: () => request<{ id: string; name: string; slug: string }[]>('GET', '/orgs'),
  members: () => request<Member[]>('GET', '/orgs/current/members'),
  invite: (b: { email: string; role: string }) => request('POST', '/orgs/current/invitations', { body: b }),
  acceptInvitation: (token: string) =>
    request<{ message: string; ok: boolean }>('POST', `/invitations/${encodeURIComponent(token)}/accept`),

  // --- devices ---
  devices: () => request<Device[]>('GET', '/devices'),
  createDevice: (name: string, mirrorChats = false) =>
    request<Device>('POST', '/devices', { body: { name, mirror_chats: mirrorChats } }),
  device: (id: string) => request<Device>('GET', `/devices/${id}`),
  deleteDevice: (id: string) => request('DELETE', `/devices/${id}`),
  updateDevice: (id: string, body: { name?: string; sync_phone_messages?: boolean }) =>
    request<Device>('PATCH', `/devices/${id}`, { body }),
  deviceQr: (id: string) => request<QrResponse>('GET', `/devices/${id}/qr`),
  reconnectDevice: (id: string) => request('POST', `/devices/${id}/reconnect`),
  logoutDevice: (id: string) => request('POST', `/devices/${id}/logout`),

  // --- messages ---
  sendMessage: (b: { device_id: string; to: string; text: string }) =>
    request<MessageAccepted>('POST', '/messages/sendMessage', { body: b }),
  messages: (params: Record<string, string | undefined> = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]);
    return request<Page<Message>>('GET', `/messages?${q.toString()}`);
  },
  conversations: (deviceId?: string) =>
    request<Message[]>('GET', `/messages/conversations${deviceId ? `?device_id=${deviceId}` : ''}`),
  groups: (deviceId: string) =>
    request<{ id: string; subject: string; size: number }[]>('GET', `/messages/groups?device_id=${deviceId}`),
  createGroup: (b: {
    device_id: string;
    name: string;
    members: { phone: string; first_name?: string; last_name?: string }[];
    message?: string;
    min_delay_seconds: number;
    max_delay_seconds: number;
  }) =>
    request<{ id: string; subject: string; total: number; added_now: number; pending: number; invalid: string[] }>(
      'POST',
      '/messages/groups',
      { body: b },
    ),

  // --- api keys ---
  apiKeys: () => request<ApiKey[]>('GET', '/apikeys'),
  createApiKey: (b: { name: string; scopes: string[] }) => request<ApiKeyCreated>('POST', '/apikeys', { body: b }),
  rotateApiKey: (id: string) => request<ApiKeyCreated>('POST', `/apikeys/${id}/rotate`),
  revokeApiKey: (id: string) => request('DELETE', `/apikeys/${id}`),

  // --- webhooks ---
  webhookEndpoints: () => request<WebhookEndpoint[]>('GET', '/webhooks/endpoints'),
  createWebhook: (b: { url: string; events: string[] }) =>
    request<WebhookEndpointCreated>('POST', '/webhooks/endpoints', { body: b }),
  deleteWebhook: (id: string) => request('DELETE', `/webhooks/endpoints/${id}`),
  testWebhook: (id: string) => request('POST', `/webhooks/endpoints/${id}/test`),
  webhookDeliveries: () => request<Page<WebhookDelivery>>('GET', '/webhooks/deliveries'),

  // --- bulk jobs ---
  bulkJobs: () => request<BulkJob[]>('GET', '/bulk/jobs'),
  bulkJob: (id: string) => request<BulkJob>('GET', `/bulk/jobs/${id}`),
  bulkItems: (id: string, limit = 100) =>
    request<Page<BulkJobItem>>('GET', `/bulk/jobs/${id}/items?limit=${limit}`),
  bulkPause: (id: string) => request<BulkJob>('POST', `/bulk/jobs/${id}/pause`),
  bulkResume: (id: string) => request<BulkJob>('POST', `/bulk/jobs/${id}/resume`),
  bulkCancel: (id: string) => request<BulkJob>('POST', `/bulk/jobs/${id}/cancel`),
  bulkValidateCsv: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<CsvValidation>('POST', '/bulk/validate-csv', { body: fd });
  },
  bulkCreateFromCsv: (b: {
    device_id: string;
    name: string;
    template_text: string;
    rate_per_min: number;
    file: File;
    /** Attach media from the library. The worker re-resolves it per send, so links never expire. */
    media_id?: string;
    media_type?: 'image' | 'video' | 'audio' | 'document';
    media_filename?: string;
  }) => {
    const fd = new FormData();
    fd.append('device_id', b.device_id);
    fd.append('name', b.name);
    fd.append('template_text', b.template_text);
    fd.append('rate_per_min', String(b.rate_per_min));
    fd.append('file', b.file);
    if (b.media_id) fd.append('media_id', b.media_id);
    if (b.media_type) fd.append('media_type', b.media_type);
    if (b.media_filename) fd.append('media_filename', b.media_filename);
    return request<BulkJob>('POST', '/bulk/jobs/csv', { body: fd });
  },
  bulkCreate: (b: {
    device_id: string;
    name: string;
    template: { text: string };
    rate_per_min: number;
    recipients: { to: string; variables?: Record<string, string> }[];
  }) => request<BulkJob>('POST', '/bulk/jobs', { body: b }),

  // --- media ---
  mediaList: (mimePrefix?: string) =>
    request<Page<MediaItem>>('GET', `/media?limit=100${mimePrefix ? `&mime_prefix=${mimePrefix}` : ''}`),
  mediaUpload: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return request<{ media_id: string; mime: string; size: number; sha256: string; filename: string | null }>(
      'POST',
      '/media',
      { body: fd },
    );
  },
  // Downloads run through the authenticated client (the endpoint 302s to a signed URL), then are
  // handed to the browser as an object URL — so no token ever appears in a query string.
  mediaBlobUrl: async (id: string): Promise<string> => {
    const resp = await request<Response>('GET', `/media/${id}/download`, { raw: true });
    if (!resp.ok) throw new ApiError('Download failed', 'download_failed', resp.status);
    return URL.createObjectURL(await resp.blob());
  },

  // --- audit ---
  auditLogs: (params: { limit?: number; cursor?: string; action?: string } = {}) => {
    const q = new URLSearchParams();
    q.set('limit', String(params.limit ?? 100));
    if (params.cursor) q.set('cursor', params.cursor);
    if (params.action) q.set('action', params.action);
    return request<Page<AuditLog>>('GET', `/audit?${q.toString()}`);
  },

  // --- admin (superadmin only) ---
  adminOrgs: () => request<AdminOrg[]>('GET', '/admin/orgs'),
  adminUsers: () => request<AdminUser[]>('GET', '/admin/users'),
  adminDevices: () => request<AdminDevice[]>('GET', '/admin/devices'),
  adminAnalytics: () => request<AdminAnalytics>('GET', '/admin/analytics'),
  adminHealth: () => request<{ status: string; checks: Record<string, string> }>('GET', '/admin/health'),
  adminDisableUser: (id: string) => request('POST', `/admin/users/${id}/disable`),
  adminEnableUser: (id: string) => request('POST', `/admin/users/${id}/enable`),
  adminForceLogout: (id: string) => request('POST', `/admin/devices/${id}/force-logout`),

  // --- analytics / usage ---
  overview: () => request<Overview>('GET', '/analytics/overview'),
  timeseries: (metric: string, days = 30) =>
    request<Timeseries>('GET', `/analytics/timeseries?metric=${metric}&days=${days}`),
  usage: () => request<Usage>('GET', '/usage'),

  // --- billing ---
  plans: () => request<Plan[]>('GET', '/billing/plans'),
  subscription: () => request<Subscription>('GET', '/billing/subscription'),
  checkout: (plan_code: string) => request<{ checkout_url: string }>('POST', '/billing/checkout', { body: { plan_code } }),

  // --- AI agent ---
  employee: {
    status: () => request<EmployeeStatus>('GET', '/employee/settings'),
    saveSettings: (body: EmployeeSettings) => request<EmployeeSettings>('PUT', '/employee/settings', { body }),
    createLinkCode: (body?: { phone?: string; user_id?: string }) =>
      request<LinkCode>('POST', '/employee/link-codes', { body: body ?? {} }),
    invites: () => request<EmployeeInvite[]>('GET', '/employee/invites'),
    revokeInvite: (id: string) => request<Ack>('DELETE', `/employee/invites/${id}`),
    orgIdentities: () => request<EmployeeIdentity[]>('GET', '/employee/identities'),
    myIdentities: () => request<EmployeeIdentity[]>('GET', '/employee/identities/me'),
    unlink: (id: string) => request<Ack>('DELETE', `/employee/identities/${id}`),
    tools: () => request<EmployeeTool[]>('GET', '/employee/tools'),
    playgroundHistory: () => request<EmployeeMessage[]>('GET', '/employee/playground'),
    playground: (message: string) => request<EmployeePlaygroundReply>('POST', '/employee/playground', { body: { message } }),
    playgroundReset: () => request<Ack>('POST', '/employee/playground/reset'),
    decide: (id: string, decision: 'approve' | 'reject') =>
      request<EmployeeDecision>('POST', `/employee/approvals/${id}/decide`, { body: { decision } }),
  },
  agent: {
    config: () => request<AgentConfigBundle>('GET', '/agent/config'),
    saveConfig: (body: AgentConfigIn, deviceId?: string | null) =>
      request<AgentConfig>('PUT', `/agent/config${qs({ device_id: deviceId })}`, { body }),
    deleteOverride: (deviceId: string) => request<Ack>('DELETE', `/agent/config/devices/${deviceId}`),
    playground: (body: PlaygroundIn) => request<PlaygroundOut>('POST', '/agent/playground', { body }),
    contacts: (params: { device_id?: string; limit?: number; cursor?: string } = {}) =>
      request<Page<AgentContact>>('GET', `/agent/contacts${qs(params)}`),
    updateContact: (id: string, body: ContactUpdate) =>
      request<AgentContact>('PATCH', `/agent/contacts/${id}`, { body }),
    conversations: (params: { status?: string; device_id?: string; limit?: number; cursor?: string } = {}) =>
      request<Page<AgentConversation>>('GET', `/agent/conversations${qs(params)}`),
    timeline: (id: string) => request<ConversationTimeline>('GET', `/agent/conversations/${id}/timeline`),
    runs: (params: { status?: string; device_id?: string; limit?: number; cursor?: string } = {}) =>
      request<Page<AgentRun>>('GET', `/agent/runs${qs(params)}`),
    run: (id: string) => request<AgentRunDetail>('GET', `/agent/runs/${id}`),
    tools: () => request<AgentToolInfo[]>('GET', '/agent/tools'),
    toolCalls: (params: { tool?: string; status?: string; limit?: number; cursor?: string } = {}) =>
      request<Page<AgentToolCall>>('GET', `/agent/tool-calls${qs(params)}`),
    createHttpTool: (body: HttpToolIn) => request<HttpToolCreated>('POST', '/agent/http-tools', { body }),
    updateHttpTool: (id: string, body: HttpToolUpdate) =>
      request<HttpTool>('PATCH', `/agent/http-tools/${id}`, { body }),
    deleteHttpTool: (id: string) => request<Ack>('DELETE', `/agent/http-tools/${id}`),
    approvals: (params: { status?: string; limit?: number; cursor?: string } = {}) =>
      request<Page<AgentApproval>>('GET', `/agent/approvals${qs(params)}`),
    approve: (id: string) => request<ApprovalDecision>('POST', `/agent/approvals/${id}/approve`),
    reject: (id: string) => request<ApprovalDecision>('POST', `/agent/approvals/${id}/reject`),
    documents: (params: { limit?: number; cursor?: string } = {}) =>
      request<Page<KnowledgeDocument>>('GET', `/agent/knowledge/documents${qs(params)}`),
    uploadDocument: (file: File, title?: string) => {
      const fd = new FormData();
      fd.append('file', file);
      if (title) fd.append('title', title);
      return request<KnowledgeDocument>('POST', '/agent/knowledge/documents', { body: fd });
    },
    deleteDocument: (id: string) => request<Ack>('DELETE', `/agent/knowledge/documents/${id}`),
    searchKnowledge: (body: { query: string; top_k?: number; min_similarity?: number | null }) =>
      request<KnowledgeSearchResult>('POST', '/agent/knowledge/search', { body }),
    stats: (hours = 24) => request<AgentStats>('GET', `/agent/stats?hours=${hours}`),
  },
};

/** Build a query string from defined, non-empty params (includes the leading `?` when non-empty). */
function qs(params: Record<string, string | number | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== '') q.set(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : '';
}
