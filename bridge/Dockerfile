# OpenMaytapi WhatsApp bridge image.
FROM node:20-slim AS base
ENV NODE_ENV=production
WORKDIR /app
# git is required: @whiskeysockets/baileys pulls libsignal from a GitHub URL transitively.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git \
    && rm -rf /var/lib/apt/lists/*

COPY package.json ./
RUN npm install --omit=dev && npm cache clean --force

COPY . .
RUN useradd -r -u 10002 bridgeuser && mkdir -p /app/.sessions && chown -R bridgeuser /app
USER bridgeuser

EXPOSE 9100
HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=5 \
    CMD node -e "fetch('http://localhost:'+ (process.env.BRIDGE_PORT||9100) +'/health').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "src/server.js"]
