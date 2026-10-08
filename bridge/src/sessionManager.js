// Owns the live WhatsApp (Baileys) sockets, one per device, and translates between them and the protocol.

import makeWASocket, {
  DisconnectReason,
  fetchLatestBaileysVersion,
  downloadMediaMessage,
  Browsers,
} from '@whiskeysockets/baileys';
import axios from 'axios';
import pino from 'pino';
import { rm, readFile, writeFile, readdir } from 'fs/promises';
import { join } from 'path';

import { config } from './config.js';
import { logger } from './logger.js';
import { useEncryptedAuthState } from './encryptedAuthState.js';
import { emitEvent, sendHeartbeat, storeMedia } from './eventBus.js';
import { normalizeInbound, buildOutboundContent, isStatusBroadcast } from './mapper.js';

// Baileys' internal logs (BRIDGE_BAILEYS_LOG_LEVEL=info|warn to debug sync/pairing). Silent by default.
const silentLogger = pino({ level: process.env.BRIDGE_BAILEYS_LOG_LEVEL || 'silent' });
const RECEIPT_STATUS = { 1: 'sent', 2: 'delivered', 3: 'read', 4: 'read' };

/** @type {Map<string, object>} deviceId -> session */
const sessions = new Map();

function jidToPhone(jid) {
  if (!jid) return null;
  return jid.split(':')[0].split('@')[0];
}

async function fetchBuffer(url) {
  const resp = await axios.get(url, { responseType: 'arraybuffer', timeout: 30000 });
  return Buffer.from(resp.data);
}

function credsDir(deviceId) {
  return join(config.sessionsDir, deviceId);
}

export function getStatus(deviceId) {
  const s = sessions.get(deviceId);
  if (!s) return { status: 'disconnected' };
  return { status: s.status, phone: s.phone, wa_jid: s.jid, qr: s.qr };
}

export async function startSession(deviceId, orgId) {
  const existing = sessions.get(deviceId);
  if (existing?.sock && existing.status === 'connected') return getStatus(deviceId);

  const prev = sessions.get(deviceId);
  const { state, saveCreds } = await useEncryptedAuthState(credsDir(deviceId));
  // Remember the org so the session can be auto-restored (with saved creds) after a bridge restart.
  await writeFile(join(credsDir(deviceId), 'meta.json'), JSON.stringify({ orgId, deviceId })).catch(() => {});
  const { version } = await fetchLatestBaileysVersion();

  const sock = makeWASocket({
    version,
    auth: state,
    logger: silentLogger,
    printQRInTerminal: false,
    browser: Browsers.appropriate('Chrome'),
    markOnlineOnConnect: false,
    syncFullHistory: false,
    // Process the RECENT history + contact sync WhatsApp sends to a linked device. Baileys disables it whenever this
    // is left unset and syncFullHistory is false - and app-state sync (saved contact names) only runs after it.
    // The control plane keeps the data only for devices that mirror their WhatsApp.
    shouldSyncHistoryMessage: () => true,
    generateHighQualityLinkPreview: false,
  });

  // Carry the previous QR forward so a reconnect doesn't briefly expose a null QR (avoids churn/flicker).
  const session = { sock, orgId, status: 'connecting', phone: null, jid: null, qr: prev?.qr || null, stopping: false, heartbeat: null };
  sessions.set(deviceId, session);

  sock.ev.on('creds.update', saveCreds);
  sock.ev.on('connection.update', (u) => handleConnection(deviceId, u).catch((e) => logger.error({ e: e.message }, 'conn handler')));
  sock.ev.on('messages.upsert', (u) => handleUpsert(deviceId, u).catch((e) => logger.error({ e: e.message }, 'upsert handler')));
  sock.ev.on('messages.update', (u) => handleReceipts(deviceId, u).catch((e) => logger.error({ e: e.message }, 'receipt handler')));
  sock.ev.on('messaging-history.set', (h) => handleHistory(deviceId, h).catch((e) => logger.error({ e: e.message }, 'history handler')));
  sock.ev.on('contacts.upsert', (c) => forwardContacts(deviceId, c).catch((e) => logger.error({ e: e.message }, 'contacts handler')));
  sock.ev.on('contacts.update', (c) => forwardContacts(deviceId, c).catch((e) => logger.error({ e: e.message }, 'contacts handler')));

  return getStatus(deviceId);
}

async function handleConnection(deviceId, update) {
  const session = sessions.get(deviceId);
  if (!session) return;
  const { connection, lastDisconnect, qr } = update;

  if (qr) {
    session.qr = qr;
    session.status = 'qr';
    await emitEvent({ type: 'qr.updated', device_id: deviceId, org_id: session.orgId, data: { qr } });
  }

  if (connection === 'open') {
    session.status = 'connected';
    session.qr = null;
    session.jid = session.sock.user?.id || null;
    session.phone = jidToPhone(session.jid);
    await emitEvent({
      type: 'connection.update',
      device_id: deviceId,
      org_id: session.orgId,
      data: { status: 'connected', phone: session.phone, wa_jid: session.jid },
    });
    startHeartbeat(deviceId);
  }

  if (connection === 'close') {
    stopHeartbeat(deviceId);
    const code = lastDisconnect?.error?.output?.statusCode;
    const loggedOut = code === DisconnectReason.loggedOut;
    if (loggedOut) {
      session.status = 'disconnected';
      await emitEvent({
        type: 'connection.update',
        device_id: deviceId,
        org_id: session.orgId,
        data: { status: 'disconnected', reason: 'logged_out' },
      });
      await wipe(deviceId);
    } else if (!session.stopping) {
      // Transient drop — reconnect silently; the control-plane reaper covers prolonged outages.
      setTimeout(() => startSession(deviceId, session.orgId).catch((e) => logger.error({ e: e.message }, 'reconnect')), 2500);
    }
  }
}

async function handleUpsert(deviceId, { messages, type }) {
  if (type !== 'notify') return;
  const session = sessions.get(deviceId);
  if (!session) return;

  for (const msg of messages) {
    if (!msg.message || isStatusBroadcast(msg.key?.remoteJid)) continue;
    const normalized = normalizeInbound(msg);
    if (!normalized) continue;
    const { data, mediaNode } = normalized;

    if (msg.key?.fromMe) {
      // Sent by the account owner from their phone (or another linked device). The control plane decides,
      // per device, whether to keep it. Media isn't downloaded for these - type and caption are enough.
      if (!data.chat_jid) continue;
      delete data.media_meta;
      await emitEvent({ type: 'message.sent_from_phone', device_id: deviceId, org_id: session.orgId, data });
      continue;
    }

    if (mediaNode) {
      try {
        const buffer = await downloadMediaMessage(
          msg,
          'buffer',
          {},
          { logger: silentLogger, reuploadRequest: session.sock.updateMediaMessage },
        );
        const stored = await storeMedia(deviceId, data.media_meta?.mime, data.media_meta?.filename, buffer);
        data.media = {
          storage_key: stored.storage_key,
          mime: stored.mime,
          size: stored.size,
          sha256: stored.sha256,
          filename: data.media_meta?.filename,
          width: data.media_meta?.width,
          height: data.media_meta?.height,
          duration_ms: data.media_meta?.duration_ms,
        };
      } catch (err) {
        logger.warn({ err: err.message, deviceId }, 'inbound media download failed');
      }
    }
    await emitEvent({ type: 'message.received', device_id: deviceId, org_id: session.orgId, data });
  }
}

// WhatsApp pushes a copy of recent chat history right after a device is linked. Forward it (text/captions and
// message types only - no media downloads) in batches; the control plane keeps it only for devices that opted in
// to mirroring, and never runs agents or webhooks on it.
const HISTORY_BATCH = 200;

// Contact names as the phone knows them: `name` = saved in the address book ("Brother"), `notify` = the person's
// own profile name. WhatsApp sends these to a linked device (app-state sync / history); the control plane keeps
// them only for devices that mirror their WhatsApp.
function toContactRow(c) {
  const ids = [c.id, c.jid, c.lid, c.phoneNumber].filter((x) => typeof x === 'string');
  const phoneJid = ids.find((x) => x.endsWith('@s.whatsapp.net'));
  const lid = ids.find((x) => x.endsWith('@lid'));
  const jid = phoneJid || lid;
  if (!jid || isStatusBroadcast(jid) || jid.endsWith('@g.us')) return null;
  return {
    jid,
    lid: lid || null,
    phone: phoneJid ? phoneJid.split('@')[0].split(':')[0] : null,
    saved_name: c.name || null,
    push_name: c.notify || c.verifiedName || null,
  };
}

async function forwardContacts(deviceId, contacts) {
  const session = sessions.get(deviceId);
  if (!session) return;
  const rows = (contacts || []).map(toContactRow).filter((r) => r && (r.saved_name || r.push_name || r.phone));
  for (let i = 0; i < rows.length; i += 500) {
    await emitEvent({ type: 'contacts.sync', device_id: deviceId, org_id: session.orgId, data: { contacts: rows.slice(i, i + 500) } });
  }
}

async function handleHistory(deviceId, { chats, contacts, messages, isLatest, progress }) {
  const session = sessions.get(deviceId);
  if (!session) return;
  if (contacts?.length) await forwardContacts(deviceId, contacts);
  const names = new Map((chats || []).filter((c) => c.id && c.name).map((c) => [c.id, c.name]));
  const rows = [];
  for (const msg of messages || []) {
    if (!msg.message || isStatusBroadcast(msg.key?.remoteJid)) continue;
    const normalized = normalizeInbound(msg);
    if (!normalized?.data?.chat_jid) continue;
    const { data } = normalized;
    delete data.media_meta;
    data.from_me = Boolean(msg.key?.fromMe);
    const chatName = names.get(data.chat_jid);
    if (chatName) data.chat_name = chatName;
    rows.push(data);
  }
  logger.info({ deviceId, messages: rows.length, chats: names.size, progress, isLatest }, 'history sync received');
  for (let i = 0; i < rows.length; i += HISTORY_BATCH) {
    await emitEvent({
      type: 'history.sync',
      device_id: deviceId,
      org_id: session.orgId,
      data: { messages: rows.slice(i, i + HISTORY_BATCH) },
    });
  }
}

async function handleReceipts(deviceId, updates) {
  const session = sessions.get(deviceId);
  if (!session) return;
  for (const u of updates) {
    const status = u.update?.status;
    if (status == null || !u.key?.fromMe) continue;
    const mapped = RECEIPT_STATUS[status];
    if (!mapped) continue;
    await emitEvent({
      type: 'message.status',
      device_id: deviceId,
      org_id: session.orgId,
      data: { wa_message_id: u.key.id, status: mapped },
    });
  }
}

function startHeartbeat(deviceId) {
  const session = sessions.get(deviceId);
  if (!session || session.heartbeat) return;
  session.heartbeat = setInterval(() => sendHeartbeat(deviceId), config.heartbeatMs);
}

function stopHeartbeat(deviceId) {
  const session = sessions.get(deviceId);
  if (session?.heartbeat) {
    clearInterval(session.heartbeat);
    session.heartbeat = null;
  }
}

async function wipe(deviceId) {
  stopHeartbeat(deviceId);
  sessions.delete(deviceId);
  try {
    await rm(credsDir(deviceId), { recursive: true, force: true });
  } catch {
    /* ignore */
  }
}

export async function reconnect(deviceId) {
  const session = sessions.get(deviceId);
  const orgId = session?.orgId;
  if (session?.sock) {
    try {
      session.sock.end(undefined);
    } catch {
      /* ignore */
    }
  }
  sessions.delete(deviceId);
  return startSession(deviceId, orgId);
}

export async function logout(deviceId) {
  const session = sessions.get(deviceId);
  if (session?.sock) {
    session.stopping = true;
    try {
      await session.sock.logout();
    } catch {
      /* ignore */
    }
  }
  await wipe(deviceId);
  return { ok: true };
}

export async function removeSession(deviceId) {
  const session = sessions.get(deviceId);
  if (session?.sock) {
    session.stopping = true;
    try {
      session.sock.end(undefined);
    } catch {
      /* ignore */
    }
  }
  await wipe(deviceId);
  return { ok: true };
}

export async function sendMessage(deviceId, command) {
  const session = sessions.get(deviceId);
  if (!session || session.status !== 'connected') {
    const err = new Error('device not connected');
    err.statusCode = 409;
    throw err;
  }
  let mediaBuffer = null;
  if (command.media?.url) {
    mediaBuffer = await fetchBuffer(command.media.url);
  }
  const content = buildOutboundContent(command, mediaBuffer);
  const result = await session.sock.sendMessage(command.to, content);
  return { wa_message_id: result?.key?.id || null, status: 'sent' };
}

export async function setPresence(deviceId, to, state) {
  const session = sessions.get(deviceId);
  if (!session?.sock) return { ok: false };
  const map = { typing: 'composing', recording: 'recording', paused: 'paused' };
  await session.sock.presenceSubscribe(to).catch(() => {});
  await session.sock.sendPresenceUpdate(map[state] || 'available', to);
  return { ok: true };
}

export async function markRead(deviceId, chatJid, messageIds) {
  const session = sessions.get(deviceId);
  if (!session?.sock) return { ok: false };
  const keys = (messageIds || []).map((id) => ({ remoteJid: chatJid, id }));
  if (keys.length) await session.sock.readMessages(keys);
  return { ok: true };
}

// Create a WhatsApp group, then add the remaining members one-by-one with a delay between each (to avoid
// WhatsApp flagging rapid additions), and finally post the welcome message. The HTTP call returns as soon as
// the group exists; the paced additions + message run in the background.
export async function createGroup(deviceId, subject, participants, message, minDelayMs = 0, maxDelayMs = 0) {
  const session = sessions.get(deviceId);
  if (!session?.sock || session.status !== 'connected') {
    const err = new Error('device not connected');
    err.statusCode = 409;
    throw err;
  }
  const sock = session.sock;
  const jids = (participants || []).map((p) =>
    String(p).includes('@') ? p : `${String(p).replace(/\D/g, '')}@s.whatsapp.net`,
  );
  const first = jids.slice(0, 1);
  const rest = jids.slice(1);

  // Random wait in [min, max] ms — an organic, non-uniform cadence looks less like automation than a fixed gap.
  const lo = Math.max(0, minDelayMs);
  const hi = Math.max(lo, maxDelayMs);
  const nextWait = () => (hi > 0 ? lo + Math.floor(Math.random() * (hi - lo + 1)) : 0);

  const group = await sock.groupCreate(subject, first); // creates the group (creator + first member)
  const jid = group.id;

  (async () => {
    for (const p of rest) {
      try {
        await sock.groupParticipantsUpdate(jid, [p], 'add');
      } catch (err) {
        logger.warn({ err: err.message, participant: p, deviceId }, 'group add failed');
      }
      const wait = nextWait();
      if (wait > 0) await new Promise((r) => setTimeout(r, wait));
    }
    // Only after the group exists AND every member has been added: wait one more random interval, then
    // post the welcome message. This guarantees the message never precedes group creation/membership.
    if (message) {
      const wait = nextWait();
      if (wait > 0) await new Promise((r) => setTimeout(r, wait));
      try {
        await sock.sendMessage(jid, { text: message });
      } catch (err) {
        logger.warn({ err: err.message, deviceId }, 'group welcome message failed');
      }
    }
    logger.info({ jid, added: jids.length, deviceId }, 'group provisioning complete');
  })().catch((e) => logger.error({ e: e.message, deviceId }, 'group post-create tasks failed'));

  return { id: jid, subject, total: jids.length, added_now: first.length, pending: rest.length };
}

export async function listGroups(deviceId) {
  const session = sessions.get(deviceId);
  if (!session?.sock || session.status !== 'connected') return [];
  try {
    const groups = await session.sock.groupFetchAllParticipating();
    return Object.values(groups || {}).map((g) => ({
      id: g.id,
      subject: g.subject || g.id,
      size: Array.isArray(g.participants) ? g.participants.length : 0,
    }));
  } catch (err) {
    logger.warn({ err: err.message, deviceId }, 'listGroups failed');
    return [];
  }
}

export function healthSummary() {
  return {
    ok: true,
    node: config.nodeName,
    sessions: sessions.size,
    connected: [...sessions.values()].filter((s) => s.status === 'connected').length,
  };
}

// On boot, reconnect any device that has persisted (authenticated) credentials — no QR re-scan needed.
export async function restoreSessions() {
  let entries;
  try {
    entries = await readdir(config.sessionsDir, { withFileTypes: true });
  } catch {
    return; // no sessions dir yet
  }
  for (const entry of entries) {
    if (!entry.isDirectory()) continue;
    const deviceId = entry.name;
    try {
      await readFile(join(config.sessionsDir, deviceId, 'creds.json')); // throws if the device never authed
      let orgId;
      try {
        orgId = JSON.parse(await readFile(join(config.sessionsDir, deviceId, 'meta.json'), 'utf-8')).orgId;
      } catch {
        /* meta optional */
      }
      logger.info({ deviceId }, 'restoring persisted session');
      await startSession(deviceId, orgId);
    } catch {
      /* no creds — nothing to restore */
    }
  }
}
