// Encrypted, file-based Baileys auth-state store.
//
// Mirrors Baileys' useMultiFileAuthState but encrypts every file at rest with AES-256-GCM using the shared
// OPENMAYTAPI_ENCRYPTION_KEY. On restart the session reconnects without a re-scan. If no key is configured
// (local dev), files are written as plaintext JSON.

import { proto, initAuthCreds, BufferJSON } from '@whiskeysockets/baileys';
import { mkdir, readFile, writeFile, unlink } from 'fs/promises';
import { join } from 'path';
import crypto from 'crypto';
import { encryptionKeyBytes } from './config.js';

const MAGIC = Buffer.from('OMK1'); // versioned header for encrypted blobs

function encrypt(key, plaintext) {
  const iv = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
  const ct = Buffer.concat([cipher.update(plaintext), cipher.final()]);
  const tag = cipher.getAuthTag();
  return Buffer.concat([MAGIC, iv, tag, ct]);
}

function decrypt(key, blob) {
  if (blob.length < 4 + 12 + 16 || !blob.subarray(0, 4).equals(MAGIC)) {
    // Not our format — assume plaintext (e.g. key added later).
    return blob;
  }
  const iv = blob.subarray(4, 16);
  const tag = blob.subarray(16, 32);
  const ct = blob.subarray(32);
  const decipher = crypto.createDecipheriv('aes-256-gcm', key, iv);
  decipher.setAuthTag(tag);
  return Buffer.concat([decipher.update(ct), decipher.final()]);
}

const fixName = (file) => file.replace(/\//g, '__').replace(/:/g, '-');

export async function useEncryptedAuthState(folder) {
  const key = encryptionKeyBytes();
  await mkdir(folder, { recursive: true });

  const writeData = async (data, file) => {
    const json = Buffer.from(JSON.stringify(data, BufferJSON.replacer));
    const payload = key ? encrypt(key, json) : json;
    await writeFile(join(folder, fixName(file)), payload);
  };

  const readData = async (file) => {
    try {
      const raw = await readFile(join(folder, fixName(file)));
      const json = key ? decrypt(key, raw) : raw;
      return JSON.parse(json.toString('utf-8'), BufferJSON.reviver);
    } catch {
      return null;
    }
  };

  const removeData = async (file) => {
    try {
      await unlink(join(folder, fixName(file)));
    } catch {
      /* ignore */
    }
  };

  const creds = (await readData('creds.json')) || initAuthCreds();

  return {
    state: {
      creds,
      keys: {
        get: async (type, ids) => {
          const data = {};
          await Promise.all(
            ids.map(async (id) => {
              let value = await readData(`${type}-${id}.json`);
              if (type === 'app-state-sync-key' && value) {
                value = proto.Message.AppStateSyncKeyData.fromObject(value);
              }
              data[id] = value;
            }),
          );
          return data;
        },
        set: async (data) => {
          const tasks = [];
          for (const category in data) {
            for (const id in data[category]) {
              const value = data[category][id];
              const file = `${category}-${id}.json`;
              tasks.push(value ? writeData(value, file) : removeData(file));
            }
          }
          await Promise.all(tasks);
        },
      },
    },
    saveCreds: () => writeData(creds, 'creds.json'),
  };
}
