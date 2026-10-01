'use client';

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  Users,
  Coins,
  DollarSign,
  Timer,
  AlertTriangle,
  ShieldCheck,
  Plus,
  Pencil,
  Trash2,
  Smartphone,
  Bot,
} from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import type { AgentConfig, AgentPlatform, AgentToolInfo } from '@/lib/agent-types';
import { StatCard } from '@/components/dashboard/stat-card';
import { MessagesAreaChart } from '@/components/dashboard/area-chart';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Label } from '@/components/ui/input';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { cn, formatNumber, relativeTime } from '@/lib/utils';
import { AgentConfigForm } from '@/components/agent/config-form';
import { Playground } from '@/components/agent/playground';
import {
  QueryError,
  ReadOnlyNotice,
  formatCost,
  formatLatency,
  selectCls,
  useAgentPerms,
  useDevices,
  useMutationError,
} from '@/components/agent/shared';

const WINDOWS = [
  { label: '24h', hours: 24 },
  { label: '7d', hours: 168 },
  { label: '30d', hours: 720 },
] as const;

export default function AgentOverviewPage() {
  const { canWrite } = useAgentPerms();
  const config = useQuery({ queryKey: ['agent', 'config'], queryFn: api.agent.config });
  const tools = useQuery({ queryKey: ['agent', 'tools'], queryFn: api.agent.tools });

  const enabled = config.data?.default?.enabled;

  return (
    <div>
      <PageHeader
        title="AI Agent"
        description="An AI assistant that answers your WhatsApp chats using your instructions, tools and knowledge base"
        action={
          config.data && (
            <Badge tone={enabled ? 'success' : 'muted'} className="px-3 py-1 text-sm">
              <Bot className="h-4 w-4" /> {enabled ? 'Agent on' : 'Agent off'}
            </Badge>
          )
        }
      />

      <StatsSection />

      <div className="mt-8 grid gap-6 xl:grid-cols-5">
        <div className="space-y-6 xl:col-span-3">
          <Card>
            <CardHeader>
              <CardTitle>Configuration</CardTitle>
              <CardDescription>Organization default — applies to every device without its own override.</CardDescription>
            </CardHeader>
            <CardContent>
              {!canWrite && <ReadOnlyNotice />}
              {config.isLoading || tools.isLoading ? (
                <PageLoader />
              ) : config.error ? (
                <QueryError error={config.error} onRetry={() => config.refetch()} />
              ) : (
                <AgentConfigForm
                  // Remount when the server copy changes so the form reflects saved values.
                  key={config.data?.default?.updated_at ?? 'new'}
                  initial={config.data?.default}
                  tools={tools.data ?? []}
                  platform={config.data?.platform}
                />
              )}
            </CardContent>
          </Card>

          {config.data && (
            <OverridesCard
              overrides={config.data.overrides}
              defaultConfig={config.data.default}
              tools={tools.data ?? []}
              platform={config.data.platform}
            />
          )}
        </div>

        <div className="space-y-6 xl:col-span-2">
          <Playground />
          {config.data?.platform && <PlatformCard platform={config.data.platform} />}
        </div>
      </div>
    </div>
  );
}

// ============================================================================ stats
function StatsSection() {
  const [hours, setHours] = useState<number>(24);
  const [metric, setMetric] = useState<'runs' | 'tokens'>('runs');
  const stats = useQuery({ queryKey: ['agent', 'stats', hours], queryFn: () => api.agent.stats(hours) });
  const s = stats.data;
  const windowLabel = WINDOWS.find((w) => w.hours === hours)?.label ?? `${hours}h`;

  return (
    <section>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-medium text-muted-foreground">Activity — last {windowLabel}</h2>
        <Segmented
          options={WINDOWS.map((w) => ({ value: w.hours, label: w.label }))}
          value={hours}
          onChange={setHours}
        />
      </div>

      {stats.isLoading ? (
        <PageLoader />
      ) : stats.error ? (
        <QueryError error={stats.error} onRetry={() => stats.refetch()} />
      ) : s ? (
        <>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard label="Runs" value={formatNumber(s.runs)} icon={Activity} tone="primary" />
            <StatCard label="Contacts" value={formatNumber(s.contacts)} icon={Users} tone="emerald" />
            <StatCard
              label="Tokens"
              value={formatNumber(s.total_tokens)}
              icon={Coins}
              tone="amber"
              hint={`${formatNumber(s.input_tokens)} in · ${formatNumber(s.output_tokens)} out`}
            />
            <StatCard label="Estimated cost" value={formatCost(s.estimated_cost)} icon={DollarSign} tone="emerald" />
            <StatCard label="Avg latency" value={formatLatency(s.avg_latency_ms)} icon={Timer} tone="primary" />
            <StatCard label="Errors" value={formatNumber(s.errors)} icon={AlertTriangle} tone="rose" />
            <StatCard
              label="Pending approvals"
              value={formatNumber(s.pending_approvals)}
              icon={ShieldCheck}
              tone="amber"
              hint={s.pending_approvals > 0 ? 'Review in Approvals' : undefined}
            />
          </div>

          <Card className="mt-6">
            <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0">
              <CardTitle>{metric === 'runs' ? 'Runs' : 'Tokens'} over time</CardTitle>
              <Segmented
                options={[
                  { value: 'runs' as const, label: 'Runs' },
                  { value: 'tokens' as const, label: 'Tokens' },
                ]}
                value={metric}
                onChange={setMetric}
              />
            </CardHeader>
            <CardContent>
              {s.series.length === 0 ? (
                <p className="py-16 text-center text-sm text-muted-foreground">No agent runs in this window yet.</p>
              ) : (
                <MessagesAreaChart
                  gradientId="agent-fill"
                  name={metric === 'runs' ? 'Runs' : 'Tokens'}
                  granularity={hours <= 48 ? 'hour' : 'day'}
                  points={s.series.map((p) => ({ day: p.bucket, value: metric === 'runs' ? p.runs : p.tokens }))}
                />
              )}
            </CardContent>
          </Card>
        </>
      ) : null}
    </section>
  );
}

function Segmented<T extends string | number>({
  options,
  value,
  onChange,
}: {
  options: { value: T; label: string }[];
  value: T;
  onChange: (v: T) => void;
}) {
  return (
    <div className="flex gap-1 rounded-lg bg-muted p-1">
      {options.map((o) => (
        <button
          key={String(o.value)}
          type="button"
          onClick={() => onChange(o.value)}
          className={cn(
            'rounded-md px-3 py-1 text-xs font-medium transition-colors',
            value === o.value ? 'bg-card shadow-sm' : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

// ============================================================================ platform defaults
function PlatformCard({ platform }: { platform: AgentPlatform }) {
  const limits: [string, string][] = [
    ['Max steps per run', formatNumber(platform.limits.max_steps)],
    ['Max tool calls per run', formatNumber(platform.limits.max_tool_calls)],
    ['Max context tokens', formatNumber(platform.limits.max_context_tokens)],
    ['Max execution time', `${platform.limits.max_execution_seconds}s`],
    ['Max cost per run', `$${platform.limits.max_run_cost_usd}`],
    ['Org daily token limit', formatNumber(platform.limits.org_daily_token_limit)],
    ['Per-contact rate limit', `${platform.limits.contact_rate_limit_per_min}/min`],
    ['Human takeover pause', `${platform.limits.human_takeover_minutes} min`],
  ];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Platform defaults</CardTitle>
        <CardDescription>Used unless you override them in the configuration.</CardDescription>
      </CardHeader>
      <CardContent>
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
          <Def label="Provider" value={platform.llm_provider} mono />
          <Def label="Model" value={platform.model} mono />
          <Def label="Embedding model" value={platform.embedding_model} mono className="col-span-2" />
          {limits.map(([k, v]) => (
            <Def key={k} label={k} value={v} />
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}

function Def({ label, value, mono, className }: { label: string; value: string; mono?: boolean; className?: string }) {
  return (
    <div className={className}>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className={cn('mt-0.5 break-words font-medium', mono && 'font-mono text-xs')}>{value || '—'}</dd>
    </div>
  );
}

// ============================================================================ per-device overrides
function OverridesCard({
  overrides,
  defaultConfig,
  tools,
  platform,
}: {
  overrides: AgentConfig[];
  defaultConfig: AgentConfig | null;
  tools: AgentToolInfo[];
  platform: AgentPlatform;
}) {
  const qc = useQueryClient();
  const { canWrite } = useAgentPerms();
  const onError = useMutationError('write');
  const devices = useDevices();
  const [editing, setEditing] = useState<{ deviceId: string; initial: Partial<AgentConfig> | null } | null>(null);
  const [creating, setCreating] = useState(false);
  const [newDevice, setNewDevice] = useState('');
  const [deleting, setDeleting] = useState<AgentConfig | null>(null);

  const deviceName = (id: string | null) => devices.data?.find((d) => d.id === id)?.name ?? id?.slice(0, 8) ?? '—';
  const available = (devices.data ?? []).filter((d) => !overrides.some((o) => o.device_id === d.id));

  const remove = useMutation({
    mutationFn: (deviceId: string) => api.agent.deleteOverride(deviceId),
    onSuccess: (r) => {
      toast.success(r.message);
      setDeleting(null);
      qc.invalidateQueries({ queryKey: ['agent', 'config'] });
    },
    onError,
  });

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-2 space-y-0">
        <div>
          <CardTitle>Per-device overrides</CardTitle>
          <CardDescription className="mt-1.5">
            Give a device its own settings. Deleting an override falls back to the organization default.
          </CardDescription>
        </div>
        <Button
          size="sm"
          variant="outline"
          disabled={!canWrite || available.length === 0}
          onClick={() => {
            setNewDevice(available[0]?.id ?? '');
            setCreating(true);
          }}
        >
          <Plus className="h-4 w-4" /> Add override
        </Button>
      </CardHeader>
      <CardContent>
        {overrides.length === 0 ? (
          <EmptyState
            icon={<Smartphone className="h-8 w-8" />}
            title="No overrides"
            description="All devices use the organization default configuration."
          />
        ) : (
          <div className="space-y-2">
            {overrides.map((o) => (
              <div key={o.id} className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-border p-3">
                <div className="min-w-0">
                  <p className="truncate font-medium">{deviceName(o.device_id)}</p>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                    <Badge tone={o.enabled ? 'success' : 'muted'}>{o.enabled ? 'enabled' : 'disabled'}</Badge>
                    <span>{o.name}</span>
                    {o.model && <span className="font-mono">{o.model}</span>}
                    <span>updated {relativeTime(o.updated_at)}</span>
                  </div>
                </div>
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" onClick={() => setEditing({ deviceId: o.device_id!, initial: o })}>
                    <Pencil className="h-4 w-4" /> {canWrite ? 'Edit' : 'View'}
                  </Button>
                  <Button size="sm" variant="ghost" disabled={!canWrite} onClick={() => setDeleting(o)} aria-label="Delete override">
                    <Trash2 className="h-4 w-4 text-destructive" />
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>

      <Dialog
        open={creating}
        onClose={() => setCreating(false)}
        title="Add device override"
        description="Pick a device. The form starts from the organization default."
      >
        <div className="space-y-4">
          <div className="space-y-2">
            <Label>Device</Label>
            <select value={newDevice} onChange={(e) => setNewDevice(e.target.value)} className={`${selectCls} w-full`}>
              {available.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </div>
          <Button
            className="w-full"
            disabled={!newDevice}
            onClick={() => {
              setCreating(false);
              setEditing({ deviceId: newDevice, initial: defaultConfig });
            }}
          >
            Continue
          </Button>
        </div>
      </Dialog>

      <Dialog
        open={!!editing}
        onClose={() => setEditing(null)}
        title={editing ? `Override — ${deviceName(editing.deviceId)}` : ''}
        className="max-h-[90vh] max-w-3xl overflow-y-auto scrollbar-thin"
      >
        {editing && (
          <AgentConfigForm
            key={editing.deviceId}
            initial={editing.initial}
            tools={tools}
            platform={platform}
            deviceId={editing.deviceId}
            submitLabel="Save override"
            onSaved={() => setEditing(null)}
          />
        )}
      </Dialog>

      <Dialog
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title="Delete override?"
        description={deleting ? `${deviceName(deleting.device_id)} will fall back to the organization default configuration.` : ''}
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setDeleting(null)}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            loading={remove.isPending}
            onClick={() => deleting?.device_id && remove.mutate(deleting.device_id)}
          >
            Delete override
          </Button>
        </div>
      </Dialog>
    </Card>
  );
}
