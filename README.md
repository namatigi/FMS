# Zambia National Fuel Monitoring System (FMS)

The FMS gives real-time monitoring of every filling station in Zambia:
- dispenser sales and ATG tank levels, collected by Technotrade **PTS-2** controllers
- every sale fiscalised through **ZRA Smart Invoice (VSDC)**, with signed receipts printed at the station
- web and mobile dashboards for owners and managers
- provincial and national analytics for the **ERB**, with forecasting and custom AI models
- partner APIs and webhooks for other authorities

Everything is stored in **PostgreSQL**.

- Design and architecture: [docs/DESIGN.md](docs/DESIGN.md)
- Showing the staging demo to ERB, ZRA or a station owner: [docs/demo-walkthrough.md](docs/demo-walkthrough.md)
- Service contracts: [docs/api/CONTRACTS.md](docs/api/CONTRACTS.md)
- Operations runbook: [deploy/README.md](deploy/README.md)

| Path | What |
|---|---|
| `db/` | Schema migrations, demo seed and migration runner (`node db/migrate.mjs [--seed]`) |
| `packages/shared` | jsonPTS normaliser, edge-to-cloud contracts, fiscal interfaces, security helpers |
| `packages/zra-client` | ZRA VSDC client and mock VSDC |
| `packages/fiscal-printer` | ESC/POS receipt printing with the ZRA QR code; fiscal-device plug-ins |
| `services/edge-gateway` | Runs at each station: PTS-2 listener, local outbox, ZRA signing and printing, cloud sync |
| `services/cloud` | Python/Django cloud services, one image with three roles: **core-api** (auth, RBAC, owner and manager API, ERB regulator API, partner API, admin), **ingest-api** (edge gateway batches and direct PTS-2 uploads) and **fiscal-worker** (cloud fiscalisation, roll-ups, webhooks, ERB exports, scheduler) |
| `services/analytics` | Python: forecasts, stock-out, national reserve, anomalies, pricing, AI model registry |
| `apps/web` | React portal: owners, ERB, ZRA, admin (installable PWA) |
| `apps/mobile` | Expo / React Native app for owners and managers |
| `tools/pts-simulator` | PTS-2 controller simulator for testing and load |
| `tools/e2e` | End-to-end test harness for the whole pipeline |
| `hardware/enclosure` | Station enclosure for the PTS-2 controller, Epson receipt printer and ATG interface: parametric FreeCAD model, drawing set, sheet-metal fabrication package (DXF flat patterns, cut list), 3D-printed receipt outlet |
| `deploy/` | Docker Compose, Kubernetes (CloudNativePG HA), station install kit, monitoring |

## Quick start

With Docker:

```powershell
docker compose -f deploy/docker-compose.yml --profile edge up -d --build
```

Without Docker:
1. Build each package. Run `npm install` then `npm run build` in each directory, starting with `packages/shared`.
2. Run the end-to-end test against a local Postgres:

```powershell
$env:PG_ADMIN_URL="postgres://postgres@localhost:5432"; node tools/e2e/e2e.mjs
```

The demo users are in `db/seed/001_demo.sql`; their password is `ChangeMe123!`, for development only.

## Run the CI checks locally

`scripts/ci-local.sh` runs the jobs of `.github/workflows/ci.yml` on your machine (Linux, macOS, or Git Bash on Windows) and prints a pass/fail summary, with logs in `.ci-local/`:

```bash
bash scripts/ci-local.sh              # every job
bash scripts/ci-local.sh cloud web    # only some: shared node edge cloud analytics web mobile deploy images
make ci JOBS="cloud web"              # the same, through make
```

The database suites create and drop their own `fms_ci_*` databases. By default they use the compose Postgres on port 15432 (start the stack with `PG_PORT=15432`). Point elsewhere with `CI_PG_ADMIN_URL=postgres://user:pass@host:port/postgres`. Set `CI_INSTALL=1` to install dependencies first, as CI does. Add the optional `scan` job (`bash scripts/ci-local.sh images scan`) to run CI's Trivy image scan through Docker. Each image's full build output goes to `.ci-local/image-<name>.log`, and a build that takes longer than `CI_IMAGE_TIMEOUT` seconds (default 1200) fails instead of hanging. Only image push and signing are left to CI.
