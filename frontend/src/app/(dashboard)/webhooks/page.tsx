'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Plus, Webhook, Send, Trash2, Copy, Check } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input, Label } from '@/components/ui/input';
import { Badge, StatusBadge } from '@/components/ui/badge';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { formatDate } from '@/lib/utils';

export default function WebhooksPage() {
  const qc = useQueryClient();
  const endpoints = useQuery({ queryKey: ['webhooks'], queryFn: api.webhookEndpoints });
  const deliveries = useQuery({ queryKey: ['deliveries'], queryFn: api.webhookDeliveries, refetchInterval: 8000 });
  const [open, setOpen] = useState(false);
  const [url, setUrl] = useState('');
  const [secret, setSecret] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const create = useMutation({
    mutationFn: () => api.createWebhook({ url, events: ['*'] }),
    onSuccess: (d) => {
      setOpen(false);
      setUrl('');
      setSecret(d.secret);
      qc.invalidateQueries({ queryKey: ['webhooks'] });
    },
    onError: (e: any) => toast.error(e?.message ?? 'Failed'),
  });

  async function run(fn: () => Promise<unknown>, ok: string) {
    try {
      await fn();
      toast.success(ok);
      qc.invalidateQueries({ queryKey: ['webhooks'] });
      qc.invalidateQueries({ queryKey: ['deliveries'] });
    } catch (e: any) {
      toast.error(e?.message ?? 'Failed');
    }
  }

  return (
    <div>
      <PageHeader
        title="Webhooks"
        description="Receive events at your endpoints, signed with HMAC-SHA256"
        action={<Button onClick={() => setOpen(true)}><Plus className="h-4 w-4" /> Add endpoint</Button>}
      />

      {endpoints.isLoading ? (
        <PageLoader />
      ) : !endpoints.data?.length ? (
        <EmptyState icon={<Webhook className="h-8 w-8" />} title="No endpoints" description="Add an endpoint to receive message and connection events." />
      ) : (
        <div className="space-y-3">
          {endpoints.data.map((e) => (
            <Card key={e.id} className="flex flex-wrap items-center justify-between gap-4 p-4">
              <div className="min-w-0">
                <p className="truncate font-medium">{e.url}</p>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <StatusBadge status={e.is_active ? 'active' : 'disconnected'} />
                  <Badge tone="muted">{e.events.includes('*') ? 'all events' : `${e.events.length} events`}</Badge>
                  {e.failure_count > 0 && <Badge tone="warning">{e.failure_count} failures</Badge>}
                </div>
              </div>
              <div className="flex gap-2">
                <Button size="sm" variant="outline" onClick={() => run(() => api.testWebhook(e.id), 'Test event sent')}>
                  <Send className="h-4 w-4" /> Test
                </Button>
                <Button size="sm" variant="ghost" onClick={() => run(() => api.deleteWebhook(e.id), 'Deleted')}>
                  <Trash2 className="h-4 w-4 text-destructive" />
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}

      <Card className="mt-8">
        <CardHeader>
          <CardTitle>Recent deliveries</CardTitle>
        </CardHeader>
        <CardContent>
          {deliveries.isLoading ? (
            <PageLoader />
          ) : !deliveries.data?.data.length ? (
            <p className="py-8 text-center text-sm text-muted-foreground">No deliveries yet.</p>
          ) : (
            <Table>
              <THead>
                <TR><TH>Status</TH><TH>HTTP</TH><TH>Attempt</TH><TH>Latency</TH><TH>When</TH></TR>
              </THead>
              <tbody>
                {deliveries.data.data.map((d) => (
                  <TR key={d.id}>
                    <TD><StatusBadge status={d.status} /></TD>
                    <TD className="text-muted-foreground">{d.response_status ?? '—'}</TD>
                    <TD className="text-muted-foreground">{d.attempt}</TD>
                    <TD className="text-muted-foreground">{d.duration_ms != null ? `${d.duration_ms}ms` : '—'}</TD>
                    <TD className="text-muted-foreground">{formatDate(d.created_at)}</TD>
                  </TR>
                ))}
              </tbody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Dialog open={open} onClose={() => setOpen(false)} title="Add webhook endpoint">
        <div className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="url">Endpoint URL</Label>
            <Input id="url" type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://api.yourapp.com/webhooks/whatsapp" autoFocus />
          </div>
          <Button className="w-full" loading={create.isPending} onClick={() => create.mutate()}>Add endpoint</Button>
        </div>
      </Dialog>

      <Dialog open={!!secret} onClose={() => { setSecret(null); setCopied(false); }} title="Signing secret" description="Use this to verify webhook signatures. Shown once.">
        <div className="flex items-center gap-2 rounded-md border border-border bg-muted p-3">
          <code className="flex-1 break-all text-xs">{secret}</code>
          <Button size="icon" variant="ghost" onClick={() => { navigator.clipboard.writeText(secret ?? ''); setCopied(true); }}>
            {copied ? <Check className="h-4 w-4 text-emerald-500" /> : <Copy className="h-4 w-4" />}
          </Button>
        </div>
      </Dialog>
    </div>
  );
}
