// OpenMaytapi WhatsApp bridge — HTTP server implementing the command side of docs/BRIDGE_PROTOCOL.md.

import express from 'express';
import { config } from './config.js';
import { logger } from './logger.js';
import {
  startSession,
  getStatus,
  reconnect,
  logout,
  removeSession,
  sendMessage,
  setPresence,
  markRead,
  listGroups,
  createGroup,
  healthSummary,
  restoreSessions,
} from './sessionManager.js';

const app = express();
app.use(express.json({ limit: '2mb' }));

// --- auth (all routes except /health) ---
app.use((req, res, next) => {
  if (req.path === '/health') return next();
  const token = (req.headers.authorization || '').replace(/^Bearer\s+/i, '').trim();
  if (token !== config.internalToken) {
    return res.status(401).json({ error: 'unauthorized' });
  }
  return next();
});

const wrap = (fn) => (req, res) => {
  Promise.resolve(fn(req, res)).catch((err) => {
    const status = err.statusCode || 500;
    logger.error({ err: err.message, path: req.path }, 'request failed');
    res.status(status).json({ error: err.message });
  });
};

app.get('/health', (_req, res) => res.json(healthSummary()));

app.post(
  '/sessions',
  wrap(async (req, res) => {
    const { device_id, org_id } = req.body || {};
    if (!device_id) return res.status(400).json({ error: 'device_id required' });
    const status = await startSession(device_id, org_id);
    return res.json(status);
  }),
);

app.get(
  '/sessions/:deviceId',
  wrap(async (req, res) => res.json(getStatus(req.params.deviceId))),
);

app.post(
  '/sessions/:deviceId/reconnect',
  wrap(async (req, res) => res.json(await reconnect(req.params.deviceId))),
);

app.post(
  '/sessions/:deviceId/logout',
  wrap(async (req, res) => res.json(await logout(req.params.deviceId))),
);

app.delete(
  '/sessions/:deviceId',
  wrap(async (req, res) => res.json(await removeSession(req.params.deviceId))),
);

app.post(
  '/sessions/:deviceId/send',
  wrap(async (req, res) => {
    const result = await sendMessage(req.params.deviceId, req.body || {});
    return res.json(result);
  }),
);

app.post(
  '/sessions/:deviceId/presence',
  wrap(async (req, res) => {
    const { to, state } = req.body || {};
    return res.json(await setPresence(req.params.deviceId, to, state));
  }),
);

app.post(
  '/sessions/:deviceId/read',
  wrap(async (req, res) => {
    const { chat_jid, message_ids } = req.body || {};
    return res.json(await markRead(req.params.deviceId, chat_jid, message_ids));
  }),
);

app.get(
  '/sessions/:deviceId/groups',
  wrap(async (req, res) => {
    const groups = await listGroups(req.params.deviceId);
    return res.json({ groups });
  }),
);

app.post(
  '/sessions/:deviceId/groups',
  wrap(async (req, res) => {
    const { subject, participants, message, min_delay_ms, max_delay_ms } = req.body || {};
    const result = await createGroup(
      req.params.deviceId,
      subject,
      participants || [],
      message,
      min_delay_ms || 0,
      max_delay_ms || 0,
    );
    return res.json(result);
  }),
);

app.use((_req, res) => res.status(404).json({ error: 'not found' }));

const server = app.listen(config.port, () => {
  logger.info({ port: config.port, controlPlane: config.controlPlaneUrl }, 'bridge listening');
  // Reconnect any previously-authenticated devices so a restart is transparent.
  restoreSessions().catch((err) => logger.warn({ err: err.message }, 'restoreSessions failed'));
});

for (const sig of ['SIGTERM', 'SIGINT']) {
  process.on(sig, () => {
    logger.info({ sig }, 'shutting down');
    server.close(() => process.exit(0));
    setTimeout(() => process.exit(0), 5000).unref();
  });
}
