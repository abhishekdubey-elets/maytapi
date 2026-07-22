'use client';

import { useEffect, useRef, useState } from 'react';
import { tokens } from './api';

const WS_BASE = process.env.NEXT_PUBLIC_WS_BASE_URL || 'ws://localhost:8000';

export interface RealtimeEvent {
  type: string;
  device_id?: string;
  data?: Record<string, any>;
}

/**
 * Subscribe to the org realtime channel (QR frames, device status, inbound messages).
 * Reconnects with backoff. Returns the latest event and a connected flag.
 */
export function useDeviceSocket(orgId: string | null, onEvent?: (e: RealtimeEvent) => void) {
  const [connected, setConnected] = useState(false);
  const [lastEvent, setLastEvent] = useState<RealtimeEvent | null>(null);
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  useEffect(() => {
    if (!orgId) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout>;

    const connect = () => {
      const token = tokens.access;
      if (!token) return;
      ws = new WebSocket(`${WS_BASE}/api/v1/ws/devices?token=${encodeURIComponent(token)}&org_id=${orgId}`);

      ws.onopen = () => {
        attempt = 0;
        setConnected(true);
      };
      ws.onmessage = (msg) => {
        try {
          const evt = JSON.parse(msg.data) as RealtimeEvent;
          setLastEvent(evt);
          onEventRef.current?.(evt);
        } catch {
          /* ignore malformed */
        }
      };
      ws.onclose = () => {
        setConnected(false);
        if (!closed) {
          attempt += 1;
          timer = setTimeout(connect, Math.min(1000 * 2 ** attempt, 15000));
        }
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, [orgId]);

  return { connected, lastEvent };
}
