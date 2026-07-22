'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Send, MessageSquare, ArrowDownLeft, ArrowUpRight } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input, Label } from '@/components/ui/input';
import { StatusBadge } from '@/components/ui/badge';
import { Table, THead, TR, TH, TD } from '@/components/ui/table';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { formatDate } from '@/lib/utils';

export default function MessagesPage() {
  const qc = useQueryClient();
  const devices = useQuery({ queryKey: ['devices'], queryFn: api.devices });
  const [deviceId, setDeviceId] = useState<string>('');
  const messages = useQuery({
    queryKey: ['messages', deviceId],
    queryFn: () => api.messages(deviceId ? { device_id: deviceId, limit: '50' } : { limit: '50' }),
    refetchInterval: 10000,
  });

  const [open, setOpen] = useState(false);
  const [form, setForm] = useState({ to: '', text: '' });

  const connected = devices.data?.filter((d) => d.status === 'connected') ?? [];

  const send = useMutation({
    mutationFn: () => api.sendMessage({ device_id: deviceId || connected[0]?.id || '', to: form.to, text: form.text }),
    onSuccess: () => {
      setOpen(false);
      setForm({ to: '', text: '' });
      toast.success('Message queued');
      qc.invalidateQueries({ queryKey: ['messages'] });
    },
    onError: (e: any) => toast.error(e?.message ?? 'Failed to send'),
  });

  return (
    <div>
      <PageHeader
        title="Messages"
        description="Send and browse WhatsApp messages"
        action={
          <Button onClick={() => setOpen(true)} disabled={!connected.length}>
            <Send className="h-4 w-4" /> Send message
          </Button>
        }
      />

      <div className="mb-4 flex items-center gap-2">
        <select
          value={deviceId}
          onChange={(e) => setDeviceId(e.target.value)}
          className="h-10 rounded-md border border-input bg-background px-3 text-sm"
        >
          <option value="">All devices</option>
          {devices.data?.map((d) => (
            <option key={d.id} value={d.id}>{d.name}</option>
          ))}
        </select>
      </div>

      {messages.isLoading ? (
        <PageLoader />
      ) : !messages.data?.data.length ? (
        <EmptyState icon={<MessageSquare className="h-8 w-8" />} title="No messages" description="Send your first message to see it here." />
      ) : (
        <Card>
          <Table>
            <THead>
              <TR><TH></TH><TH>Chat</TH><TH>Type</TH><TH>Preview</TH><TH>Status</TH><TH>Time</TH></TR>
            </THead>
            <tbody>
              {messages.data.data.map((m) => (
                <TR key={m.id}>
                  <TD>
                    {m.direction === 'inbound' ? (
                      <ArrowDownLeft className="h-4 w-4 text-emerald-500" />
                    ) : (
                      <ArrowUpRight className="h-4 w-4 text-primary" />
                    )}
                  </TD>
                  <TD className="max-w-[160px] truncate text-muted-foreground">{(m.chat_jid ?? '').split('@')[0]}</TD>
                  <TD>{m.type}</TD>
                  <TD className="max-w-[280px] truncate">{m.payload?.text ?? m.payload?.caption ?? '—'}</TD>
                  <TD><StatusBadge status={m.status} /></TD>
                  <TD className="text-muted-foreground">{formatDate(m.created_at)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        </Card>
      )}

      <Dialog open={open} onClose={() => setOpen(false)} title="Send message">
        <div className="space-y-4">
          <div className="space-y-2">
            <Label>From device</Label>
            <select
              value={deviceId || connected[0]?.id || ''}
              onChange={(e) => setDeviceId(e.target.value)}
              className="h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
            >
              {connected.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </div>
          <div className="space-y-2">
            <Label htmlFor="to">To (phone number)</Label>
            <Input id="to" value={form.to} onChange={(e) => setForm({ ...form, to: e.target.value })} placeholder="14155551234" />
          </div>
          <div className="space-y-2">
            <Label htmlFor="text">Message</Label>
            <textarea
              id="text"
              value={form.text}
              onChange={(e) => setForm({ ...form, text: e.target.value })}
              rows={3}
              className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              placeholder="Hello from OpenMaytapi 👋"
            />
          </div>
          <Button className="w-full" loading={send.isPending} onClick={() => send.mutate()}>Send</Button>
        </div>
      </Dialog>
    </div>
  );
}
