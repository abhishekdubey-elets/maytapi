'use client';

import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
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
  // Retain the latest QR SVG so a transient null/refetch never blanks the dialog to "waiting".
  const [svg, setSvg] = useState<string | null>(null);

  const qr = useQuery({
    queryKey: ['qr', deviceId],
    queryFn: () => api.deviceQr(deviceId!),
    enabled: open && !!deviceId,
    refetchInterval: open ? 3000 : false,
  });

  useEffect(() => {
    if (qr.data?.qr_svg) setSvg(qr.data.qr_svg);
  }, [qr.data?.qr_svg]);

  useEffect(() => {
    if (!open) setSvg(null);
  }, [open]);

  const connected = qr.data?.status === 'connected';

  useEffect(() => {
    if (connected) onConnected();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connected]);

  // Fast path: react to realtime bridge events for this device.
  useEffect(() => {
    if (!open || !deviceId || !lastEvent || lastEvent.device_id !== deviceId) return;
    if (lastEvent.type === 'qr.updated') void qr.refetch();
    if (lastEvent.type === 'connection.update' && lastEvent.data?.status === 'connected') onConnected();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lastEvent, open, deviceId]);

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title="Connect WhatsApp"
      description="Open WhatsApp → Linked devices → Link a device, then scan."
    >
      <div className="flex flex-col items-center gap-4 py-2">
        {connected ? (
          <div className="flex flex-col items-center gap-2 py-8 text-emerald-500">
            <Smartphone className="h-10 w-10" />
            <p className="font-medium">Device connected!</p>
          </div>
        ) : svg ? (
          <div
            className="rounded-lg bg-white p-4 [&_svg]:h-56 [&_svg]:w-56"
            dangerouslySetInnerHTML={{ __html: svg }}
          />
        ) : (
          <div className="flex flex-col items-center gap-3 py-10 text-muted-foreground">
            <Spinner />
            <p className="text-sm">Generating QR code…</p>
          </div>
        )}
        {!connected && (
          <p className="text-xs text-muted-foreground">
            The code refreshes automatically. Keep this open while scanning.
          </p>
        )}
      </div>
    </Dialog>
  );
}
