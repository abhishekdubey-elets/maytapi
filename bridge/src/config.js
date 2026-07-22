// Bridge configuration from environment.
export const config = {
  port: parseInt(process.env.BRIDGE_PORT || '9100', 10),
  controlPlaneUrl: (process.env.BRIDGE_CONTROL_PLANE_URL || 'http://backend:8000').replace(/\/$/, ''),
  internalToken: process.env.OPENMAYTAPI_BRIDGE_INTERNAL_TOKEN || 'dev-bridge-shared-secret-change-me',
  sessionsDir: process.env.BRIDGE_SESSIONS_DIR || './.sessions',
  // urlsafe base64, 32 bytes — same key contract as the control plane.
  encryptionKey: process.env.OPENMAYTAPI_ENCRYPTION_KEY || '',
  heartbeatMs: parseInt(process.env.BRIDGE_HEARTBEAT_MS || '45000', 10),
  nodeName: process.env.BRIDGE_NODE_NAME || 'bridge-1',
  logLevel: process.env.OPENMAYTAPI_LOG_LEVEL?.toLowerCase() || 'info',
};

export function encryptionKeyBytes() {
  if (!config.encryptionKey) return null;
  const buf = Buffer.from(config.encryptionKey, 'base64url');
  if (buf.length !== 32) {
    throw new Error('OPENMAYTAPI_ENCRYPTION_KEY must decode to 32 bytes');
  }
  return buf;
}
