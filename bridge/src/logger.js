import pino from 'pino';
import { config } from './config.js';

export const logger = pino({
  level: config.logLevel,
  base: { service: 'openmaytapi-bridge', node: config.nodeName },
  timestamp: pino.stdTimeFunctions.isoTime,
});
