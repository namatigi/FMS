# Staging/demo simulator for Railway: the demo stations' PTS-2 controllers (services/cloud/fms_cloud/core/demo/zambia.json,
# loaded into the database by core-api's fms_load_demo) uploading to ingest-api over the private network.
# Build context: repo root (Railway Root Directory "/", RAILWAY_DOCKERFILE_PATH=deploy/railway/simulator/Dockerfile).
# Needs PTS_SIM_SECRET = core-api's FMS_DEMO_PTS_SECRET, and a volume at /var/lib/pts-sim. See deploy/railway/README.md.
FROM node:20-alpine
WORKDIR /app
COPY tsconfig.base.json ./
COPY packages/shared packages/shared
RUN cd packages/shared && (npm ci || npm install) && npm run build
COPY tools/pts-simulator tools/pts-simulator
RUN cd tools/pts-simulator && (npm ci || npm install) && npm run build
COPY services/cloud/fms_cloud/core/demo/zambia.json /app/demo/zambia.json
WORKDIR /app/tools/pts-simulator
RUN apk upgrade --no-cache && rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack
RUN mkdir -p /var/lib/pts-sim && chown node:node /var/lib/pts-sim
USER node
ENTRYPOINT ["node", "dist/cli.js"]
# - a week of history for controllers starting fresh (uploaded as a backlog), then live sales;
# - busier mornings and evenings, quiet nights; busier Fridays and Saturdays, quiet Sundays;
# - now and then a pump outage (about 1 a day per station) and a manual-mode sale (1 in 1 000: the theft pattern);
# - state (totalisers, tank contents) kept on the volume, so redeploys continue where they stopped.
CMD ["--station-map", "/app/demo/zambia.json", "--url", "http://ingest-api.railway.internal:8081/ingest/pts", \
     "--day-profile", "--week-profile", "--backfill-days", "7", "--fault-inject", "--fault-rate", "0.001", "--alert-probability", "0.00001", \
     "--status-interval", "30", "--upload-interval", "5000", "--state-file", "/var/lib/pts-sim/demo.json", "--quiet"]
