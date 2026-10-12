// Translate between WhatsApp (Baileys) message shapes and the OpenMaytapi bridge protocol.

const MEDIA_NODES = {
  imageMessage: 'image',
  videoMessage: 'video',
  audioMessage: 'audio',
  documentMessage: 'document',
  stickerMessage: 'sticker',
};

// Containers WhatsApp wraps real content in (disappearing, view-once, edited, captioned documents).
const WRAPPERS = [
  'ephemeralMessage',
  'viewOnceMessage',
  'viewOnceMessageV2',
  'viewOnceMessageV2Extension',
  'documentWithCaptionMessage',
  'editedMessage',
];

function toNumber(v) {
  if (v == null) return null;
  const n = typeof v === 'object' && typeof v.toNumber === 'function' ? v.toNumber() : Number(v);
  return Number.isFinite(n) && n > 0 ? n : null;
}

function unwrap(message) {
  let m = message || {};
  for (let depth = 0; depth < 4; depth += 1) {
    const key = WRAPPERS.find((k) => m[k]?.message);
    if (!key) break;
    m = m[key].message;
  }
  return m;
}

// Status stories are not conversations; never ingest them (they are other people's posts).
export function isStatusBroadcast(jid) {
  return typeof jid === 'string' && (jid === 'status@broadcast' || jid.endsWith('@newsletter'));
}

// Normalize an inbound Baileys message into the message.received `data` payload.
// Returns { data, mediaNode } — mediaNode (if set) is the message node to download — or null when the
// message carries no user content (key distribution, protocol/revoke, receipts…) and should be skipped.
export function normalizeInbound(msg) {
  const m = unwrap(msg.message);
  const key = msg.key || {};
  const base = {
    wa_message_id: key.id,
    from: key.remoteJid,
    chat_jid: key.remoteJid,
    participant: key.participant || null,
    // Real phone-number JID of the sender when WhatsApp addresses them by a privacy ID (@lid).
    sender_pn: key.senderPn || key.remoteJidAlt || key.participantPn || key.participantAlt || null,
    timestamp: toNumber(msg.messageTimestamp),
    push_name: msg.pushName || null,
  };

  if (m.conversation || m.extendedTextMessage) {
    return {
      data: { ...base, type: 'text', text: m.conversation || m.extendedTextMessage?.text || '' },
      mediaNode: null,
    };
  }
  if (m.locationMessage) {
    return {
      data: {
        ...base,
        type: 'location',
        payload: {
          latitude: m.locationMessage.degreesLatitude,
          longitude: m.locationMessage.degreesLongitude,
          name: m.locationMessage.name,
          address: m.locationMessage.address,
        },
      },
      mediaNode: null,
    };
  }
  if (m.contactMessage || m.contactsArrayMessage) {
    return { data: { ...base, type: 'contact', payload: { vcard: m.contactMessage?.vcard } }, mediaNode: null };
  }
  if (m.pollCreationMessage || m.pollCreationMessageV3) {
    const poll = m.pollCreationMessage || m.pollCreationMessageV3;
    return {
      data: { ...base, type: 'poll', payload: { question: poll.name, options: (poll.options || []).map((o) => o.optionName) } },
      mediaNode: null,
    };
  }
  if (m.reactionMessage) {
    return {
      data: { ...base, type: 'reaction', payload: { emoji: m.reactionMessage.text, target: m.reactionMessage.key?.id } },
      mediaNode: null,
    };
  }

  for (const [node, type] of Object.entries(MEDIA_NODES)) {
    if (m[node]) {
      const media = m[node];
      return {
        data: {
          ...base,
          type,
          text: media.caption || null,
          media_meta: {
            mime: media.mimetype || 'application/octet-stream',
            filename: media.fileName || null,
            width: media.width || null,
            height: media.height || null,
            duration_ms: media.seconds ? media.seconds * 1000 : null,
          },
        },
        mediaNode: node,
      };
    }
  }

  // Nothing a person wrote (senderKeyDistributionMessage, protocolMessage, messageContextInfo only, …).
  return null;
}

// Build the Baileys content object for an outbound SendCommand. `mediaBuffer` is the fetched media (or null).
export function buildOutboundContent(command, mediaBuffer) {
  const mentions = command.mentions || undefined;
  switch (command.type) {
    case 'text':
      return { text: command.text || '', mentions };
    case 'image':
      return { image: mediaBuffer, caption: command.text || undefined, mentions };
    case 'video':
      return { video: mediaBuffer, caption: command.text || undefined, gifPlayback: !!command.gif_playback, mentions };
    case 'audio':
      return { audio: mediaBuffer, ptt: !!command.voice, mimetype: 'audio/ogg; codecs=opus' };
    case 'document':
      return {
        document: mediaBuffer,
        fileName: command.media?.filename || 'file',
        mimetype: command.media?.mime || 'application/octet-stream',
        caption: command.text || undefined,
      };
    case 'sticker':
      return { sticker: mediaBuffer };
    case 'location':
      return {
        location: {
          degreesLatitude: command.location.latitude,
          degreesLongitude: command.location.longitude,
          name: command.location.name || undefined,
          address: command.location.address || undefined,
        },
      };
    case 'contact': {
      const contacts = (command.contacts || []).map((c) => ({
        vcard: buildVCard(c.full_name || c.fullName, c.phone, c.organization),
      }));
      return { contacts: { displayName: contacts.length > 1 ? `${contacts.length} contacts` : (command.contacts?.[0]?.full_name || 'Contact'), contacts } };
    }
    case 'poll':
      return { poll: { name: command.poll.question, values: command.poll.options, selectableCount: command.poll.selectable_count || 1 } };
    case 'reaction':
      return { react: { text: command.reaction.emoji || '', key: { remoteJid: command.to, id: command.reaction.message_id, fromMe: false } } };
    default:
      return { text: command.text || '' };
  }
}

function buildVCard(name, phone, org) {
  const tel = String(phone || '').replace(/[^\d+]/g, '');
  return [
    'BEGIN:VCARD',
    'VERSION:3.0',
    `FN:${name || 'Contact'}`,
    org ? `ORG:${org}` : null,
    `TEL;type=CELL;waid=${tel.replace(/^\+/, '')}:${tel}`,
    'END:VCARD',
  ]
    .filter(Boolean)
    .join('\n');
}
