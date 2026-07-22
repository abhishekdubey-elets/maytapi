'use client';

import { useQuery } from '@tanstack/react-query';
import { useEffect } from 'react';
import { Smartphone } from 'lucide-react';
import { api } from '@/lib/api';
import { Dialog } from '../ui/dialog';
import { Spinner } from '../ui/misc';
import type { RealtimeEvent } from '@/lib/ws';

export function QrDialog({
  deviceId,
  open,
  onClose,
  onConnected,
  lastEvent,
}: {
  deviceId: string | null;
  open: boolean;
  onClose: () => void;
  onConnected: () => void;
  lastEvent: RealtimeEvent | null;
}) {
  const qr = useQuery({
    queryKey: ['qr', deviceId],
    queryFn: () => api.deviceQr(deviceId!),
    enabled: open && !!deviceId,
    refetchInterval: open ? 15000 : false,
  });

  // React to realtime events for this device.
  useEffect(() => {
    if (!open || !deviceId || !lastEvent || lastEvent.device_id !== deviceId) return;
    if (lastEvent.type === 'qr.updated') void qr.refetch();
    if (lastEvent.type === 'connection.update' && lastEvent.data?.status === 'connected') {
      onConnected();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lastEvent, open, deviceId]);

  const connected = qr.data?.status === 'connected';

  return (
    <Dialog open={open} onClose={onClose} title="Connect WhatsApp" description="Open WhatsApp → Linked devices → Link a device, then scan.">
      <div className="flex flex-col items-center gap-4 py-2">
        {qr.isLoading && <Spinner />}
        {connected && (
          <div className="flex flex-col items-center gap-2 py-8 text-emerald-500">
            <Smartphone className="h-10 w-10" />
            <p className="font-medium">Device connected!</p>
          </div>
        )}
        {!connected && qr.data?.qr_svg && (
          <div
            className="rounded-lg bg-white p-4 [&_svg]:h-56 [&_svg]:w-56"
            dangerouslySetInnerHTML={{ __html: qr.data.qr_svg }}
          />
        )}
        {!connected && qr.data && !qr.data.qr_svg && (
          <p className="py-8 text-sm text-muted-foreground">{qr.data.message ?? 'Waiting for QR…'}</p>
        )}
        {!connected && (
          <p className="text-xs text-muted-foreground">The code refreshes automatically. Keep this open while scanning.</p>
        )}
      </div>
    </Dialog>
  );
}
