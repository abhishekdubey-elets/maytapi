'use client';

import { useMemo, useState } from 'react';
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Check, Copy, Globe, Pencil, Plus, Trash2, Wrench, Package } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import type { AgentToolInfo, ContactRole, HttpToolIn, HttpToolUpdate, ToolRisk } from '@/lib/agent-types';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input, Label } from '@/components/ui/input';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader, Spinner } from '@/components/ui/misc';
import { formatDate } from '@/lib/utils';
import {
  AgentStatusBadge,
  JsonView,
  QueryError,
  RISK_LABEL,
  ReadOnlyNotice,
  RiskBadge,
  Toggle,
  formatLatency,
  selectCls,
  textareaCls,
  useAgentPerms,
  useMutationError,
} from '@/components/agent/shared';

const NAME_RE = /^[a-z][a-z0-9_]{1,63}$/;
const RISKS: ToolRisk[] = ['read_only', 'low_risk_write', 'high_risk_write'];
const ROLES: ContactRole[] = ['customer', 'operator'];
const CALL_STATUSES = ['succeeded', 'failed', 'timeout', 'invalid', 'denied', 'approval_required'];
const DEFAULT_SCHEMA = JSON.stringify(
  { type: 'object', properties: { order_id: { type: 'string', description: 'The order number' } }, required: ['order_id'] },
  null,
  2,
);

export default function AgentToolsPage() {
  const qc = useQueryClient();
  const { canWrite } = useAgentPerms();
  const onError = useMutationError('write');
  const tools = useQuery({ queryKey: ['agent', 'tools'], queryFn: api.agent.tools });
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<AgentToolInfo | null>(null);
  const [deleting, setDeleting] = useState<AgentToolInfo | null>(null);
  const [secret, setSecret] = useState<{ name: string; secret: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ['agent', 'tools'] });
    qc.invalidateQueries({ queryKey: ['agent', 'config'] });
  };

  const toggle = useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) => api.agent.updateHttpTool(id, { enabled }),
    onSuccess: (t) => {
      toast.success(`${t.name} ${t.enabled ? 'enabled' : 'disabled'}`);
      refresh();
    },
    onError,
  });

  const remove = useMutation({
    mutationFn: (id: string) => api.agent.deleteHttpTool(id),
    onSuccess: (r) => {
      toast.success(r.message);
      setDeleting(null);
      refresh();
    },
    onError,
  });

  const builtin = tools.data?.filter((t) => t.kind === 'builtin') ?? [];
  const http = tools.data?.filter((t) => t.kind === 'http') ?? [];

  return (
    <div>
      <PageHeader
        title="Tools"
        description="Actions the agent can take. Built-in tools ship with the platform; HTTP tools call your own endpoints."
        action={
          <Button onClick={() => setCreating(true)} disabled={!canWrite}>
            <Plus className="h-4 w-4" /> Add HTTP tool
          </Button>
        }
      />
      {!canWrite && <ReadOnlyNotice what="create or edit tools" />}

      {tools.isLoading ? (
        <PageLoader />
      ) : tools.error ? (
        <QueryError error={tools.error} onRetry={() => tools.refetch()} />
      ) : (
        <div className="space-y-8">
          <section>
            <h2 className="mb-3 flex items-center gap-2 text-sm font-medium text-muted-foreground">
              <Globe className="h-4 w-4" /> HTTP tools
            </h2>
            {http.length === 0 ? (
              <EmptyState
                icon={<Globe className="h-8 w-8" />}
                title="No HTTP tools"
                description="Connect the agent to your own systems — order lookup, booking, CRM — via signed HTTPS calls."
                action={
                  canWrite && (
                    <Button onClick={() => setCreating(true)}>
                      <Plus className="h-4 w-4" /> Add HTTP tool
                    </Button>
                  )
                }
              />
            ) : (
              <div className="space-y-3">
                {http.map((t) => (
                  <ToolCard
                    key={t.name}
                    tool={t}
                    actions={
                      <>
                        <Toggle
                          label="Enabled"
                          checked={t.available}
                          disabled={!canWrite || toggle.isPending}
                          onChange={(v) => t.http_tool_id && toggle.mutate({ id: t.http_tool_id, enabled: v })}
                        />
                        <Button size="sm" variant="outline" disabled={!canWrite} onClick={() => setEditing(t)}>
                          <Pencil className="h-4 w-4" /> Edit
                        </Button>
                        <Button size="sm" variant="ghost" disabled={!canWrite} onClick={() => setDeleting(t)} aria-label="Delete tool">
                          <Trash2 className="h-4 w-4 text-destructive" />
                        </Button>
                      </>
                    }
                  />
                ))}
              </div>
            )}
          </section>

          <section>
            <h2 className="mb-3 flex items-center gap-2 text-sm font-medium text-muted-foreground">
              <Package className="h-4 w-4" /> Built-in tools
            </h2>
            <div className="space-y-3">
              {builtin.map((t) => (
                <ToolCard key={t.name} tool={t} />
              ))}
            </div>
          </section>

          <ToolCallsCard toolNames={(tools.data ?? []).map((t) => t.name)} />
        </div>
      )}

      <HttpToolDialog
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(name, s) => {
          setCreating(false);
          setCopied(false);
          setSecret({ name, secret: s });
          refresh();
        }}
      />
      <HttpToolDialog
        key={editing?.name ?? 'none'}
        open={!!editing}
        tool={editing ?? undefined}
        onClose={() => setEditing(null)}
        onUpdated={() => {
          setEditing(null);
          refresh();
        }}
      />

      <Dialog
        open={!!deleting}
        onClose={() => setDeleting(null)}
        title="Delete tool?"
        description={deleting ? `The agent will no longer be able to call "${deleting.name}".` : ''}
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setDeleting(null)}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            loading={remove.isPending}
            onClick={() => deleting?.http_tool_id && remove.mutate(deleting.http_tool_id)}
          >
            Delete
          </Button>
        </div>
      </Dialog>

      <Dialog
        open={!!secret}
        onClose={() => setSecret(null)}
        title="Signing secret"
        description={secret ? `For "${secret.name}". Copy it now — it is shown only once.` : ''}
        className="max-w-xl"
      >
        <div className="space-y-4">
          <div className="flex items-center gap-2 rounded-md border border-border bg-muted p-3">
            <code className="flex-1 break-all text-xs">{secret?.secret}</code>
            <Button
              size="icon"
              variant="ghost"
              aria-label="Copy secret"
              onClick={() => {
                void navigator.clipboard.writeText(secret?.secret ?? '');
                setCopied(true);
                toast.success('Copied');
              }}
            >
              {copied ? <Check className="h-4 w-4 text-emerald-500" /> : <Copy className="h-4 w-4" />}
            </Button>
          </div>
          <div className="space-y-2 text-sm text-muted-foreground">
            <p>Every request the agent makes to your endpoint carries a signature header:</p>
            <pre className="overflow-x-auto rounded-md border border-border bg-muted/40 p-3 font-mono text-xs text-foreground">
              X-OM-Signature: t=&lt;unix&gt;,v1=&lt;hmac-sha256&gt;
            </pre>
            <p>
              Verify it exactly like webhooks: compute HMAC-SHA256 of <code className="text-foreground">{'{t}.{raw body}'}</code> with
              this secret, compare to <code className="text-foreground">v1</code> in constant time, and reject stale timestamps.
            </p>
          </div>
          <Button className="w-full" onClick={() => setSecret(null)}>
            I&apos;ve saved it
          </Button>
        </div>
      </Dialog>
    </div>
  );
}

function ToolCard({ tool: t, actions }: { tool: AgentToolInfo; actions?: React.ReactNode }) {
  return (
    <Card className="p-4">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Wrench className="h-4 w-4 text-muted-foreground" />
            <span className="font-mono text-sm font-medium">{t.name}</span>
            <Badge tone="muted">{t.kind}</Badge>
            <RiskBadge risk={t.risk_level} />
            <Badge tone={t.enabled ? 'success' : 'muted'}>{t.enabled ? 'active for agent' : 'not active'}</Badge>
            {!t.available && <Badge tone="warning">unavailable</Badge>}
          </div>
          <p className="mt-2 text-sm text-muted-foreground">{t.description}</p>
          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
            Allowed roles:
            {t.allowed_roles.length ? t.allowed_roles.map((r) => <Badge key={r} tone="default">{r}</Badge>) : <span>none</span>}
          </div>
          <div className="mt-2">
            <JsonView label="Input schema" value={t.input_schema} />
          </div>
        </div>
        {actions && <div className="flex shrink-0 items-center gap-3">{actions}</div>}
      </div>
    </Card>
  );
}

// ============================================================================ create / edit HTTP tool
function HttpToolDialog({
  open,
  onClose,
  tool,
  onCreated,
  onUpdated,
}: {
  open: boolean;
  onClose: () => void;
  /** When set, the dialog edits this tool (PATCH); otherwise it creates one. */
  tool?: AgentToolInfo;
  onCreated?: (name: string, secret: string) => void;
  onUpdated?: () => void;
}) {
  const editing = !!tool;
  const onError = useMutationError('write');
  const [name, setName] = useState('');
  const [description, setDescription] = useState(tool?.description ?? '');
  const [url, setUrl] = useState('');
  const [risk, setRisk] = useState<ToolRisk>((tool?.risk_level as ToolRisk) ?? 'read_only');
  const [roles, setRoles] = useState<ContactRole[]>((tool?.allowed_roles as ContactRole[]) ?? ['customer', 'operator']);
  const [timeout, setTimeoutS] = useState(editing ? '' : '10');
  const [enabled, setEnabled] = useState(true);
  const [schema, setSchema] = useState(tool ? JSON.stringify(tool.input_schema, null, 2) : DEFAULT_SCHEMA);

  const schemaResult = useMemo((): { ok: true; value: Record<string, unknown> } | { ok: false; error: string } => {
    try {
      const v = JSON.parse(schema) as unknown;
      if (!v || typeof v !== 'object' || Array.isArray(v)) return { ok: false, error: 'Schema must be a JSON object.' };
      const o = v as Record<string, unknown>;
      if ((o.type ?? 'object') !== 'object') return { ok: false, error: 'Top-level "type" must be "object".' };
      if (o.properties !== undefined && (typeof o.properties !== 'object' || o.properties === null || Array.isArray(o.properties)))
        return { ok: false, error: '"properties" must be an object.' };
      return { ok: true, value: o };
    } catch (e) {
      return { ok: false, error: `Invalid JSON: ${(e as Error).message}` };
    }
  }, [schema]);

  const errors = useMemo(() => {
    const out: string[] = [];
    if (!editing && !NAME_RE.test(name)) out.push('Name: lowercase letters, digits and underscores, starting with a letter (2–64 chars).');
    if (description.trim().length < 10) out.push('Description: at least 10 characters.');
    if (!editing || url.trim()) {
      try {
        if (new URL(url.trim()).protocol !== 'https:') out.push('URL must use https://');
      } catch {
        out.push('URL must be a valid https:// URL.');
      }
    }
    if (!roles.length) out.push('Select at least one allowed role.');
    if (!editing || timeout.trim()) {
      const t = Number(timeout);
      if (!(t >= 1 && t <= 30)) out.push('Timeout must be between 1 and 30 seconds.');
    }
    if (!schemaResult.ok) out.push(schemaResult.error);
    return out;
  }, [editing, name, description, url, roles, timeout, schemaResult]);

  const save = useMutation({
    mutationFn: async () => {
      if (!schemaResult.ok) throw new Error(schemaResult.error);
      if (editing) {
        const body: HttpToolUpdate = {
          description: description.trim(),
          risk_level: risk,
          allowed_roles: roles,
          input_schema: schemaResult.value,
        };
        if (url.trim()) body.url = url.trim();
        if (timeout.trim()) body.timeout_seconds = Number(timeout);
        await api.agent.updateHttpTool(tool!.http_tool_id!, body);
        return null;
      }
      const body: HttpToolIn = {
        name,
        description: description.trim(),
        url: url.trim(),
        risk_level: risk,
        allowed_roles: roles,
        timeout_seconds: Number(timeout),
        enabled,
        input_schema: schemaResult.value,
      };
      return api.agent.createHttpTool(body);
    },
    onSuccess: (created) => {
      if (created) {
        onCreated?.(created.name, created.secret);
        setName('');
        setDescription('');
        setUrl('');
        setSchema(DEFAULT_SCHEMA);
      } else {
        toast.success('Tool updated');
        onUpdated?.();
      }
    },
    onError,
  });

  function toggleRole(r: ContactRole) {
    setRoles((p) => (p.includes(r) ? p.filter((x) => x !== r) : [...p, r]));
  }

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={editing ? `Edit ${tool?.name}` : 'Add HTTP tool'}
      description={
        editing
          ? 'Leave URL or timeout empty to keep the current value.'
          : 'The agent will POST the arguments as JSON to your HTTPS endpoint, signed with a per-tool secret.'
      }
      className="max-h-[90vh] max-w-2xl overflow-y-auto scrollbar-thin"
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (errors.length) return toast.error(errors[0]);
          save.mutate();
        }}
      >
        {!editing && (
          <div className="space-y-2">
            <Label htmlFor="ht-name">Name</Label>
            <Input
              id="ht-name"
              value={name}
              onChange={(e) => setName(e.target.value.toLowerCase())}
              placeholder="lookup_order"
              className="font-mono"
              autoFocus
            />
            {name && !NAME_RE.test(name) && (
              <p className="text-xs text-destructive">Use lowercase letters, digits and underscores; start with a letter.</p>
            )}
          </div>
        )}
        <div className="space-y-2">
          <Label htmlFor="ht-desc">Description</Label>
          <textarea
            id="ht-desc"
            rows={3}
            maxLength={2000}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className={textareaCls}
            placeholder="Look up an order's status and delivery date by order number. Use when a customer asks where their order is."
          />
          <p className="text-xs text-muted-foreground">The model reads this to decide when to call the tool — be specific.</p>
        </div>
        <div className="space-y-2">
          <Label htmlFor="ht-url">Endpoint URL</Label>
          <Input
            id="ht-url"
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder={editing ? 'Unchanged' : 'https://api.yourapp.com/agent/lookup-order'}
          />
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="ht-risk">Risk level</Label>
            <select id="ht-risk" value={risk} onChange={(e) => setRisk(e.target.value as ToolRisk)} className={`${selectCls} w-full`}>
              {RISKS.map((r) => (
                <option key={r} value={r}>
                  {RISK_LABEL[r]}
                </option>
              ))}
            </select>
            <p className="text-xs text-muted-foreground">High-risk writes require human approval before running.</p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="ht-timeout">Timeout (seconds)</Label>
            <Input
              id="ht-timeout"
              type="number"
              min={1}
              max={30}
              step="0.5"
              value={timeout}
              onChange={(e) => setTimeoutS(e.target.value)}
              placeholder={editing ? 'Unchanged' : '10'}
            />
          </div>
        </div>
        <div className="space-y-2">
          <Label>Allowed roles</Label>
          <div className="flex gap-4 text-sm">
            {ROLES.map((r) => (
              <label key={r} className="inline-flex items-center gap-2 capitalize">
                <input type="checkbox" checked={roles.includes(r)} onChange={() => toggleRole(r)} className="accent-[hsl(var(--primary))]" />
                {r}
              </label>
            ))}
          </div>
        </div>
        {!editing && <Toggle label="Enabled" checked={enabled} onChange={setEnabled} description="Make the tool available to the agent right away." />}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <Label htmlFor="ht-schema">Input schema (JSON Schema)</Label>
            {schemaResult.ok ? (
              <span className="text-xs text-emerald-500">Valid JSON</span>
            ) : (
              <span className="text-xs text-destructive">Invalid</span>
            )}
          </div>
          <textarea
            id="ht-schema"
            rows={10}
            spellCheck={false}
            value={schema}
            onChange={(e) => setSchema(e.target.value)}
            className={`${textareaCls} font-mono text-xs`}
          />
          {!schemaResult.ok && <p className="text-xs text-destructive">{schemaResult.error}</p>}
        </div>
        <Button type="submit" className="w-full" loading={save.isPending} disabled={errors.length > 0}>
          {editing ? 'Save changes' : 'Create tool'}
        </Button>
      </form>
    </Dialog>
  );
}

// ============================================================================ recent tool calls
function ToolCallsCard({ toolNames }: { toolNames: string[] }) {
  const [tool, setTool] = useState('');
  const [status, setStatus] = useState('');
  const q = useInfiniteQuery({
    queryKey: ['agent', 'tool-calls', tool, status],
    queryFn: ({ pageParam }) => api.agent.toolCalls({ tool: tool || undefined, status: status || undefined, cursor: pageParam, limit: 50 }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => (last.has_more ? last.next_cursor ?? undefined : undefined),
    refetchInterval: 15_000,
  });
  const rows = q.data?.pages.flatMap((p) => p.data) ?? [];

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0">
        <CardTitle>Recent tool calls</CardTitle>
        <div className="flex flex-wrap gap-2">
          <select value={tool} onChange={(e) => setTool(e.target.value)} className={`${selectCls} h-9`} aria-label="Tool">
            <option value="">All tools</option>
            {toolNames.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
          <select value={status} onChange={(e) => setStatus(e.target.value)} className={`${selectCls} h-9`} aria-label="Status">
            <option value="">All statuses</option>
            {CALL_STATUSES.map((s) => (
              <option key={s} value={s}>
                {s.replace(/_/g, ' ')}
              </option>
            ))}
          </select>
        </div>
      </CardHeader>
      <CardContent>
        {q.isLoading ? (
          <div className="py-8 text-center">
            <Spinner />
          </div>
        ) : q.error ? (
          <QueryError error={q.error} onRetry={() => q.refetch()} />
        ) : rows.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">No tool calls yet.</p>
        ) : (
          <>
            <Table>
              <THead>
                <TR>
                  <TH>Tool</TH>
                  <TH>Risk</TH>
                  <TH>Status</TH>
                  <TH>Latency</TH>
                  <TH>When</TH>
                  <TH>Details</TH>
                </TR>
              </THead>
              <tbody>
                {rows.map((c) => (
                  <TR key={c.id} className="align-top">
                    <TD className="font-mono text-xs">{c.tool_name}</TD>
                    <TD>
                      <RiskBadge risk={c.risk_level} />
                    </TD>
                    <TD>
                      <AgentStatusBadge status={c.status} />
                    </TD>
                    <TD className="text-muted-foreground">{formatLatency(c.latency_ms)}</TD>
                    <TD className="whitespace-nowrap text-muted-foreground">{formatDate(c.created_at)}</TD>
                    <TD className="min-w-[200px] space-y-1">
                      {c.error && <p className="text-xs text-destructive">{c.error}</p>}
                      <JsonView label="Arguments" value={c.arguments} />
                      {c.result != null && <JsonView label="Result" value={c.result} />}
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
            {q.hasNextPage && (
              <div className="flex justify-center pt-3">
                <Button size="sm" variant="outline" loading={q.isFetchingNextPage} onClick={() => q.fetchNextPage()}>
                  Load more
                </Button>
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
