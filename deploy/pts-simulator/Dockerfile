# PTS-2 simulator image for compose / load tests (build context: repo root).
# tools/pts-simulator has no Dockerfile of its own; this one builds
# @fms/shared first because the simulator links it with file:../../packages/shared.
FROM node:20-alpine
WORKDIR /app
COPY tsconfig.base.json ./
COPY packages/shared packages/shared
RUN cd packages/shared && (npm ci || npm install) && npm run build
COPY tools/pts-simulator tools/pts-simulator
RUN cd tools/pts-simulator && (npm ci || npm install) && npm run build --if-present
WORKDIR /app/tools/pts-simulator
# Security fixes for the base OS packages; npm is not needed to run the simulator.
RUN apk upgrade --no-cache && rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack
# --state-file lives here (a volume in compose); owned by node so the simulator can write it.
RUN mkdir -p /var/lib/pts-sim && chown node:node /var/lib/pts-sim
USER node
ENTRYPOINT ["node", "dist/cli.js"]
CMD ["--help"]
