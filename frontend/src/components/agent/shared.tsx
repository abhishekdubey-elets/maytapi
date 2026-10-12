'use client';

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronRight, ShieldOff, AlertTriangle } from 'lucide-react';
import { toast } from 'sonner';
import { api, ApiError } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { cn } from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import { EmptyState } from '@/components/ui/misc';

// ============================================================================ permissions
// The membership role gives an upfront hint (mirrors backend ROLE_PERMISSIONS); a 403 from the API is
// authoritative and flips the capability off for the rest of the session (custom roles, API-key scopes…).
type Capability = 'write' | 'approve';

const WRITE_ROLES = new Set(['owner', 'admin', 'developer']);
const APPROVE_ROLES = new Set(['owner', 'admin']);
const KNOWN_ROLES = new Set(['owner', 'admin', 'developer', 'member', 'viewer']);

interface AgentPerms {
  canWrite: boolean;
  canApprove: boolean;
  /** Record a 403 for a capability so write controls disable themselves. */
  markForbidden: (cap: Capability) => void;
}

const PermsContext = createContext<AgentPerms | undefined>(undefined);

export function AgentPermsProvider({ children }: { children: ReactNode }) {
  const { memberships, activeOrg } = useAuth();
  const role = (memberships.find((m) => m.organization_id === activeOrg) ?? memberships[0])?.role?.toLowerCase();
  const [denied, setDenied] = useState<Record<Capability, boolean>>({ write: false, approve: false });

  const markForbidden = useCallback((cap: Capability) => setDenied((d) => (d[cap] ? d : { ...d, [cap]: true })), []);

  const value = useMemo<AgentPerms>(() => {
    // Unknown (custom) roles: allow in the UI and let the API decide.
    const known = role ? KNOWN_ROLES.has(role) : false;
    return {
      canWrite: !denied.write && (!known || WRITE_ROLES.has(role!)),
      canApprove: !denied.approve && (!known || APPROVE_ROLES.has(role!)),
      markForbidden,
    };
  }, [role, denied, markForbidden]);

  return <PermsContext.Provider value={value}>{children}</PermsContext.Provider>;
}

export function useAgentPerms(): AgentPerms {
  const ctx = useContext(PermsContext);
  if (!ctx) throw new Error('useAgentPerms must be used within AgentPermsProvider');
  return ctx;
}

export function isForbidden(e: unknown): boolean {
  return e instanceof ApiError && e.status === 403;
}

export function errorMessage(e: unknown, fallback = 'Something went wrong'): string {
  return e instanceof Error && e.message ? e.message : fallback;
}

/** Standard mutation error handler: toasts, and on 403 disables the matching controls. */
export function useMutationError(cap: Capability = 'write') {
  const { markForbidden } = useAgentPerms();
  return useCallback(
    (e: unknown) => {
      if (isForbidden(e)) {
        markForbidden(cap);
        toast.error(`You don't have permission to do this (agent:${cap}).`);
        return;
      }
      toast.error(errorMessage(e, 'Request failed'));
    },
    [cap, markForbidden],
  );
}

/** Error block for a failed query — distinguishes a missing permission from other failures. */
export function QueryError({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (isForbidden(error)) {
    return (
      <EmptyState
        icon={<ShieldOff className="h-8 w-8" />}
        title="No access"
        description="Your role doesn't include the agent:read permission. Ask an organization admin for access."
      />
    );
  }
  return (
    <EmptyState
      icon={<AlertTriangle className="h-8 w-8" />}
      title="Couldn't load this"
      description={errorMessage(error)}
      action={
        onRetry && (
          <button onClick={onRetry} className="text-sm font-medium text-primary hover:underline">
            Try again
          </button>
        )
      }
    />
  );
}

export function ReadOnlyNotice({ what = 'change agent settings', cap = 'write' }: { what?: string; cap?: Capability }) {
  return (
    <div className="mb-4 flex items-center gap-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-600 dark:text-amber-400">
      <ShieldOff className="h-4 w-4 shrink-0" />
      Read-only: your role can&apos;t {what} (requires agent:{cap}).
    </div>
  );
}

// ============================================================================ badges
type Tone = 'default' | 'success' | 'warning' | 'destructive' | 'muted';

const AGENT_TONE: Record<string, Tone> = {
  // runs
  running: 'default',
  completed: 'success',
  awaiting_approval: 'warning',
  limit_reached: 'warning',
  failed: 'destructive',
  // tool calls
  succeeded: 'success',
  timeout: 'destructive',
  invalid: 'destructive',
  denied: 'destructive',
  approval_required: 'warning',
  // approvals
  pending: 'warning',
  approved: 'default',
  executed: 'success',
  rejected: 'destructive',
  cancelled: 'muted',
  expired: 'muted',
  // knowledge / conversations
  processing: 'warning',
  ready: 'success',
  active: 'success',
  archived: 'muted',
};

export function AgentStatusBadge({ status }: { status: string }) {
  return <Badge tone={AGENT_TONE[status] ?? 'muted'}>{status.replace(/_/g, ' ')}</Badge>;
}

const RISK_TONE: Record<string, Tone> = {
  read_only: 'success',
  low_risk_write: 'warning',
  high_risk_write: 'destructive',
};

export const RISK_LABEL: Record<string, string> = {
  read_only: 'read only',
  low_risk_write: 'low-risk write',
  high_risk_write: 'high-risk write',
};

export function RiskBadge({ risk }: { risk: string }) {
  return <Badge tone={RISK_TONE[risk] ?? 'muted'}>{RISK_LABEL[risk] ?? risk}</Badge>;
}

// ============================================================================ small UI helpers
export const selectCls = 'h-10 rounded-md border border-input bg-background px-3 text-sm';
export const textareaCls =
  'w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50';

export function Toggle({
  checked,
  onChange,
  disabled,
  label,
  description,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  disabled?: boolean;
  label: string;
  description?: string;
}) {
  return (
    <label className={cn('flex items-start justify-between gap-4', disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer')}>
      <span>
        <span className="text-sm font-medium">{label}</span>
        {description && <span className="mt-0.5 block text-xs text-muted-foreground">{description}</span>}
      </span>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        onClick={() => onChange(!checked)}
        className={cn(
          'relative mt-0.5 inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors',
          checked ? 'bg-primary' : 'bg-muted-foreground/30',
        )}
      >
        <span
          className={cn(
            'inline-block h-4 w-4 rounded-full bg-background shadow transition-transform',
            checked ? 'translate-x-[18px]' : 'translate-x-0.5',
          )}
        />
      </button>
    </label>
  );
}

/** Collapsible JSON viewer (collapsed by default). */
export function JsonView({ label, value, defaultOpen = false }: { label: string; value: unknown; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="text-xs">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-1 font-medium text-muted-foreground hover:text-foreground"
      >
        <ChevronRight className={cn('h-3 w-3 transition-transform', open && 'rotate-90')} />
        {label}
      </button>
      {open && (
        <pre className="mt-1 max-h-72 overflow-auto rounded-md border border-border bg-muted/40 p-3 font-mono text-[11px] leading-relaxed scrollbar-thin">
          {JSON.stringify(value, null, 2)}
        </pre>
      )}
    </div>
  );
}

// ============================================================================ formatting
export function formatCost(n: number | null | undefined): string {
  return `$${(n ?? 0).toFixed(4)}`;
}

export function formatLatency(ms: number | null | undefined): string {
  if (ms == null) return '—';
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)}s` : `${ms}ms`;
}

export function shortJid(jid: string | null | undefined): string {
  if (!jid) return '—';
  return jid.split('@')[0];
}

/** Split a comma/newline separated textarea into a clean string array. */
export function parseList(text: string): string[] {
  return text
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

// ============================================================================ data
export function useDevices() {
  return useQuery({ queryKey: ['devices'], queryFn: api.devices });
}
