'use client';

import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Plus, Smartphone, RefreshCw, LogOut, Trash2, QrCode } from 'lucide-react';
import { toast } from 'sonner';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/auth';
import { useDeviceSocket } from '@/lib/ws';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog } from '@/components/ui/dialog';
import { Input, Label } from '@/components/ui/input';
import { StatusBadge } from '@/components/ui/badge';
import { EmptyState, PageHeader, PageLoader } from '@/components/ui/misc';
import { QrDialog } from '@/components/dashboard/qr-dialog';
import { relativeTime } from '@/lib/utils';

export default function DevicesPage() {
  const qc = useQueryClient();
  const { activeOrg } = useAuth();
  const devices = useQuery({ queryKey: ['devices'], queryFn: api.devices, refetchInterval: 10000 });
  const { connected, lastEvent } = useDeviceSocket(activeOrg, () => qc.invalidateQueries({ queryKey: ['devices'] }));

  const [addOpen, setAddOpen] = useState(false);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [qrDeviceId, setQrDeviceId] = useState<string | null>(null);
  const [mirror, setMirror] = useState(false);

  async function createDevice(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const d = await api.createDevice(name || 'My Phone', mirror);
      setAddOpen(false);
      setName('');
      setMirror(false);
      qc.invalidateQueries({ queryKey: ['devices'] });
      setQrDeviceId(d.id);
    } catch (err: any) {
      toast.error(err?.message ?? 'Could not create device');
    } finally {
      setBusy(false);
    }
  }

  async function act(fn: () => Promise<unknown>, ok: string) {
    try {
      await fn();
      toast.success(ok);
      qc.invalidateQueries({ queryKey: ['devices'] });
    } catch (err: any) {
      toast.error(err?.message ?? 'Action failed');
    }
  }

  return (
    <div>
      <PageHeader
        title="Devices"
        description={
          <>
            Connect and manage WhatsApp phones{' '}
            <span className={connected ? 'text-emerald-500' : 'text-muted-foreground'}>• realtime {connected ? 'live' : 'offline'}</span>
          </>
        }
        action={
          <Button onClick={() => setAddOpen(true)}>
            <Plus className="h-4 w-4" /> Add device
          </Button>
        }
      />

      {devices.isLoading ? (
        <PageLoader />
      ) : !devices.data?.length ? (
        <EmptyState
          icon={<Smartphone className="h-8 w-8" />}
          title="No devices yet"
          description="Add a device and scan the QR code with WhatsApp to start sending messages."
          action={<Button onClick={() => setAddOpen(true)}><Plus className="h-4 w-4" /> Add device</Button>}
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
          {devices.data.map((d) => (
            <Card key={d.id} className="p-5">
              <div className="flex items-start justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-primary/10 text-primary">
                    <Smartphone className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="font-medium">{d.name}</p>
                    <p className="text-xs text-muted-foreground">{d.phone_number ? `+${d.phone_number}` : 'Not linked'}</p>
                  </div>
                </div>
                <StatusBadge status={d.status} />
              </div>
              <p className="mt-4 text-xs text-muted-foreground">Last seen {relativeTime(d.last_seen_at)}</p>
              <label
                className="mt-3 flex items-start gap-2 text-xs text-muted-foreground"
                title="Also store messages typed on this phone (and the chat history WhatsApp sends when the device is linked), so Messages and the AI employee see your real WhatsApp. Off: only messages sent through OpenMaytapi are stored."
              >
                <input
                  type="checkbox"
                  className="mt-0.5"
                  checked={Boolean(d.meta?.sync_phone_messages)}
                  onChange={(e) =>
                    act(
                      () => api.updateDevice(d.id, { sync_phone_messages: e.target.checked }),
                      e.target.checked ? 'Syncing messages sent from the phone' : 'Phone message sync off',
                    )
                  }
                />
                <span>Mirror this WhatsApp (messages typed on the phone; history is imported only when linked with this on)</span>
              </label>
              <div className="mt-4 flex flex-wrap gap-2">
                {d.status !== 'connected' && (
                  <Button size="sm" variant="secondary" onClick={() => setQrDeviceId(d.id)}>
                    <QrCode className="h-4 w-4" /> Show QR
                  </Button>
                )}
                <Button size="sm" variant="outline" onClick={() => act(() => api.reconnectDevice(d.id), 'Reconnecting')}>
                  <RefreshCw className="h-4 w-4" /> Reconnect
                </Button>
                {d.status === 'connected' && (
                  <Button size="sm" variant="outline" onClick={() => act(() => api.logoutDevice(d.id), 'Logged out')}>
                    <LogOut className="h-4 w-4" /> Logout
                  </Button>
                )}
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Delete ${d.name}`}
                  title="Delete device"
                  onClick={() => {
                    if (
                      window.confirm(
                        `Delete "${d.name}"? This logs the WhatsApp session out; you'd have to scan the QR again.`,
                      )
                    )
                      act(() => api.deleteDevice(d.id), 'Deleted');
                  }}
                >
                  <Trash2 className="h-4 w-4 text-destructive" />
                </Button>
              </div>
            </Card>
          ))}
        </div>
      )}

      <Dialog open={addOpen} onClose={() => setAddOpen(false)} title="Add a device">
        <form onSubmit={createDevice} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="name">Device name</Label>
            <Input id="name" value={name} onChange={(e) => setName(e.target.value)} placeholder="Support line" autoFocus />
          </div>
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" checked={mirror} onChange={(e) => setMirror(e.target.checked)} />
            <span>
              Mirror this WhatsApp
              <span className="block text-xs text-muted-foreground">
                Import the recent chat history WhatsApp sends when you scan the QR, and keep messages you type on the
                phone, so Messages and the AI employee can answer about your real WhatsApp. History is only sent at
                link time, so choose this now. Messages are stored in this organization.
              </span>
            </span>
          </label>
          <Button type="submit" className="w-full" loading={busy}>Create & show QR</Button>
        </form>
      </Dialog>

      <QrDialog
        deviceId={qrDeviceId}
        open={!!qrDeviceId}
        lastEvent={lastEvent}
        onClose={() => setQrDeviceId(null)}
        onConnected={() => {
          toast.success('Device connected');
          setQrDeviceId(null);
          qc.invalidateQueries({ queryKey: ['devices'] });
        }}
      />
    </div>
  );
}
