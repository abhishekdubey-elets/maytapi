'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Plus, KeyRound, Copy, Check, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input, Label } from '@/components/ui/input';
import { Badge } from '@/components/ui/badge';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { formatDate, relativeTime } from '@/lib/utils';

const SCOPES = [
  'messages:send',
  'messages:read',
  'devices:read',
  'devices:write',
  'media:read',
  'media:write',
  'webhooks:read',
  'webhooks:write',
  'bulk:write',
  'analytics:read',
];

export default function ApiKeysPage() {
  const qc = useQueryClient();
  const keys = useQuery({ queryKey: ['apikeys'], queryFn: api.apiKeys });
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [selected, setSelected] = useState<string[]>(['messages:send', 'devices:read']);
  const [secret, setSecret] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const create = useMutation({
    mutationFn: () => api.createApiKey({ name: name || 'API key', scopes: selected }),
    onSuccess: (data) => {
      setOpen(false);
      setName('');
      setSecret(data.secret);
      qc.invalidateQueries({ queryKey: ['apikeys'] });
    },
    onError: (e: any) => toast.error(e?.message ?? 'Failed to create key'),
  });

  async function revoke(id: string) {
    try {
      await api.revokeApiKey(id);
      toast.success('Key revoked');
      qc.invalidateQueries({ queryKey: ['apikeys'] });
    } catch (e: any) {
      toast.error(e?.message ?? 'Failed');
    }
  }

  function toggle(scope: string) {
    setSelected((s) => (s.includes(scope) ? s.filter((x) => x !== scope) : [...s, scope]));
  }

  return (
    <div>
      <PageHeader
        title="API Keys"
        description="Authenticate the REST API and SDKs"
        action={<Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" /> Create key</Button>}
      />

      {keys.isLoading ? (
        <PageLoader />
      ) : !keys.data?.length ? (
        <EmptyState icon={<KeyRound className="h-8 w-8" />} title="No API keys" description="Create a key to start using the API." />
      ) : (
        <Card>
          <Table>
            <THead>
              <TR>
                <TH>Name</TH>
                <TH>Prefix</TH>
                <TH>Scopes</TH>
                <TH>Last used</TH>
                <TH>Created</TH>
                <TH></TH>
              </TR>
            </THead>
            <tbody>
              {keys.data.map((k) => (
                <TR key={k.id} className={k.revoked_at ? 'opacity-50' : ''}>
                  <TD className="font-medium">{k.name}</TD>
                  <TD><code className="rounded bg-muted px-1.5 py-0.5 text-xs">{k.prefix}…</code></TD>
                  <TD>
                    <div className="flex flex-wrap gap-1">
                      {k.scopes.slice(0, 3).map((s) => <Badge key={s} tone="muted">{s}</Badge>)}
                      {k.scopes.length > 3 && <Badge tone="muted">+{k.scopes.length - 3}</Badge>}
                    </div>
                  </TD>
                  <TD className="text-muted-foreground">{relativeTime(k.last_used_at)}</TD>
                  <TD className="text-muted-foreground">{formatDate(k.created_at)}</TD>
                  <TD>
                    {!k.revoked_at && (
                      <Button size="sm" variant="ghost" onClick={() => revoke(k.id)}>
                        <Trash2 className="h-4 w-4 text-destructive" />
                      </Button>
                    )}
                  </TD>
                </TR>
              ))}
            </tbody>
          </Table>
        </Card>
      )}

      {/* Create dialog */}
      <Dialog open={open} onClose={() => setOpen(false)} title="Create API key">
        <div className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="kn">Name</Label>
            <Input id="kn" value={name} onChange={(e) => setName(e.target.value)} placeholder="Production server" autoFocus />
          </div>
          <div className="space-y-2">
            <Label>Scopes</Label>
            <div className="grid grid-cols-2 gap-2">
              {SCOPES.map((s) => (
                <label key={s} className="flex cursor-pointer items-center gap-2 rounded-md border border-border px-3 py-2 text-sm">
                  <input type="checkbox" checked={selected.includes(s)} onChange={() => toggle(s)} className="accent-[hsl(var(--primary))]" />
                  <code className="text-xs">{s}</code>
                </label>
              ))}
            </div>
          </div>
          {selected.length === 0 && (
            <p className="text-xs text-destructive">
              Select at least one scope — a key with no scopes can authenticate but is denied on every endpoint.
            </p>
          )}
          <Button
            className="w-full"
            loading={create.isPending}
            disabled={selected.length === 0}
            onClick={() => create.mutate()}
          >
            Create key
          </Button>
        </div>
      </Dialog>

      {/* Reveal-once secret */}
      <Dialog open={!!secret} onClose={() => { setSecret(null); setCopied(false); }} title="Copy your API key" description="This is the only time you'll see it. Store it securely.">
        <div className="flex items-center gap-2 rounded-md border border-border bg-muted p-3">
          <code className="flex-1 break-all text-xs">{secret}</code>
          <Button
            size="icon"
            variant="ghost"
            onClick={() => { navigator.clipboard.writeText(secret ?? ''); setCopied(true); }}
          >
            {copied ? <Check className="h-4 w-4 text-emerald-500" /> : <Copy className="h-4 w-4" />}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
