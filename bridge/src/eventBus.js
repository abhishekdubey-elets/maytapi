// Delivers events, heartbeats, and inbound media from the bridge to the control plane.

import axios from 'axios';
import crypto from 'crypto';
import { config } from './config.js';
import { logger } from './logger.js';

const http = axios.create({
  baseURL: config.controlPlaneUrl,
  timeout: 15000,
  headers: { Authorization: `Bearer ${config.internalToken}` },
});

async function withRetry(fn, { tries = 4, base = 300 } = {}) {
  let lastErr;
  for (let i = 0; i < tries; i++) {
    try {
      return await fn();
    } catch (err) {
      lastErr = err;
      const delay = base * 2 ** i;
      await new Promise((r) => setTimeout(r, delay));
    }
  }
  throw lastErr;
}

export async function emitEvent(event) {
  const payload = { id: `evt_${crypto.randomUUID()}`, ts: new Date().toISOString(), ...event };
  try {
    await withRetry(() => http.post('/internal/bridge/events', payload));
  } catch (err) {
    logger.error({ err: err?.message, type: event.type }, 'failed to deliver event to control plane');
  }
}

export async function sendHeartbeat(deviceId) {
  try {
    await http.post('/internal/bridge/heartbeat', { device_id: deviceId });
  } catch (err) {
    logger.warn({ err: err?.message, deviceId }, 'heartbeat failed');
  }
}

// Uploads inbound media bytes to the control plane; returns { storage_key, size, sha256, mime }.
export async function storeMedia(deviceId, mime, filename, buffer) {
  const resp = await withRetry(() =>
    http.post('/internal/bridge/media', {
      device_id: deviceId,
      mime,
      filename,
      data_base64: buffer.toString('base64'),
    }),
  );
  return resp.data;
}
