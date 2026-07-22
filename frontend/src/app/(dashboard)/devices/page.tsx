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

  async function createDevice(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      const d = await api.createDevice(name || 'My Phone');
      setAddOpen(false);
      setName('');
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
                <Button size="sm" variant="ghost" onClick={() => act(() => api.deleteDevice(d.id), 'Deleted')}>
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
