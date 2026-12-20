# Deploying the FMS cloud on Railway

This deploys the cloud side of the FMS (web portal, APIs, analytics, fiscal worker and database) to
[Railway](https://railway.com), building each service from this GitHub repository. It suits a
**staging or demo environment**. See [Before you start](#before-you-start) for what it does not give
you compared with the production design (`deploy/k8s`).

Everything is set in Railway's dashboard. The repository has no `railway.json` files: Railway has
deprecated those ("Config as Code") and they stop working for existing services on 2027-01-01.

## Before you start

- **Use a new Railway environment** (any project created after 16 October 2025). Its private network
  gives services IPv4 addresses, which the services and the proxy rely on. Older environments are
  IPv6-only.
- **Not production-grade for this system.** There is one Postgres with no synchronous standby, no
  30-day point-in-time recovery, no DR site and no autoscaling to 40 ingest instances. These are all
  in the Kubernetes design (`deploy/README.md`).
- **Data location.** Railway runs in the US, Europe and Asia, not in Zambia. Check whether ZRA or the
  client requires fiscal data to be hosted in-country before putting real station data here.
- **Never run the demo seed on a public environment.** It creates demo users with passwords that are
  in this repository. For demo stations and accounts on staging, use [Demo data](#demo-data-staging-only)
  instead: its passwords and secrets are never in the repository.

## What runs where

| Railway service | Source | Public? |
|---|---|---|
| `Postgres` | Railway's Postgres database | No |
| `migrate` | `deploy/migrate/Dockerfile` | No. Runs the schema migrations, then exits |
| `core-api` | `services/cloud/Dockerfile`, `FMS_SERVICE=core` | No |
| `ingest-api` | `services/cloud/Dockerfile`, `FMS_SERVICE=ingest` | No |
| `fiscal-worker` | `services/cloud/Dockerfile`, `FMS_SERVICE=worker` | No |
| `analytics` | `services/analytics/Dockerfile` | No |
| `web` | `apps/web/Dockerfile` | No |
| `proxy` | `deploy/railway/proxy/Dockerfile` | **Yes**: the API and the web portal |
| `mobile-web` (optional) | `deploy/railway/mobile-web/Dockerfile` | **Yes**: the mobile app in a browser, calling the proxy |
| `mock-vsdc` (staging only) | `services/edge-gateway/Dockerfile` | No. A stand-in for ZRA's VSDC |
| `pts-simulator` (staging only) | `deploy/railway/simulator/Dockerfile` | No. The demo stations' controllers: see [Demo data](#demo-data-staging-only) |
| `edge-gateway` + `edge-db` (staging only) | `services/edge-gateway/Dockerfile`, Railway Postgres | No. One demo station's on-site gateway: see [Demo data](#demo-data-staging-only) |

**Use exactly these service names.** The proxy reaches the others as `<name>.railway.internal`. If
you name them differently, set `CORE_API_HOST`, `INGEST_API_HOST`, `ANALYTICS_HOST` or `WEB_HOST` on
the proxy.

Not deployed here:
- **The edge gateway** runs on hardware at each station; point its `CLOUD_INGEST_URL` at the proxy's
  domain.
- **The dev PTS simulators and Mailpit** are dev tools. Staging has its own simulator for the demo
  stations (see [Demo data](#demo-data-staging-only)).
- **Prometheus and Grafana**: use Railway's built-in metrics and logs.

The proxy (`deploy/railway/proxy`) has the same routes and limits as the local one
(`deploy/nginx/nginx.conf`):
- `/api` goes to core-api, `/ingest` to ingest-api, `/analytics` to analytics, and everything else to web;
- it takes the visitor's address from `X-Real-IP`, which Railway's edge sets, so the login limit
  (10 a minute) applies per visitor, not to everyone at once. It does not use `X-Forwarded-For`: on
  Railway its last entry is an edge node, not the visitor;
- it passes only that address on to the APIs, so a visitor can't fake it.

## Steps

1. **Create the project.** In Railway: New Project → Deploy from GitHub repo → this repository. Delete
   any service Railway creates on its own, then add **Postgres** (New → Database → PostgreSQL).
2. **Add the shared variables.** Project Settings → Shared Variables (values below).
3. **Add each service** with New → GitHub Repo → this repository, then name it as in the table and
   fill in its **Settings** and **Variables** (per service below). Under Settings → Source:
   - **Root Directory** is the build context. Railway uses the `Dockerfile` at its root.
   - Where the Dockerfile is elsewhere, add the variable `RAILWAY_DOCKERFILE_PATH`.
   - **Watch Paths** limits which pushes redeploy the service.
4. **Deploy `migrate` first** and wait for it to finish ("Completed"). Then deploy the others.
5. **Give the proxy a public domain.** Proxy → Settings → Networking → Generate Domain, target port
   **8080**. The shared `CORS_ORIGINS` picks it up; redeploy core-api and analytics afterwards so they
   read it.
6. **Create the first admin user.** Without the demo seed the database has no users. On
   **core-api**, add these variables and redeploy it:

   ```env
   FMS_ADMIN_EMAIL=you@your-domain
   FMS_ADMIN_NAME=Your Name
   # 10 to 200 characters
   FMS_ADMIN_PASSWORD=<a strong password>
   ```

   - On start, core-api creates that user as a platform administrator; its log says
     "created platform administrator …".
   - Sign in, then **delete `FMS_ADMIN_PASSWORD`** from core-api's variables so the password isn't
     kept in Railway.
   - Leaving `FMS_ADMIN_EMAIL` set is harmless: once the user exists, core-api changes nothing (it
     never resets the password).
   - Add everyone else in the portal.
7. **Check it:**
   - `https://<domain>/healthz` answers `ok`;
   - the portal loads at `https://<domain>/`;
   - you can sign in.

### Shared variables

```env
NODE_ENV=production
TZ=Africa/Lusaka
LOG_LEVEL=info
# 64 random characters, e.g. from: openssl rand -hex 32. Keep it secret; changing it signs everyone out.
JWT_SECRET=<generate>
```

Shared variables don't reach a service by themselves: on each service, open **Variables** →
**Shared Variable** and add the ones it uses (listed below).

**The database and CORS settings go on each service, not here.** A shared variable that refers to
another service (`${{Postgres.DATABASE_URL}}`) reaches the services empty, and they then try a
database on `localhost`. Set these directly on every service that uses them (listed below):

```env
DATABASE_URL=${{Postgres.DATABASE_URL}}
# No read replica on Railway: reads go to the same database.
DATABASE_URL_RO=${{Postgres.DATABASE_URL}}
CORS_ORIGINS=https://${{proxy.RAILWAY_PUBLIC_DOMAIN}}
```

### Per service

**migrate**
- Root Directory: `/`. Variable `RAILWAY_DOCKERFILE_PATH=deploy/migrate/Dockerfile`.
- Restart policy: **Never**. Watch Paths: `db/**`.
- Own variables: `DATABASE_URL` only.
- Its default start runs the migrations only. For a private demo with sample data only, the start command `node db/migrate.mjs --seed`
  adds the demo stations and users. See the warning above.

**core-api**
- Root Directory: `services/cloud`. Healthcheck path: `/readyz`. Replicas: 2.
- Watch Paths: `services/cloud/**`.
- Shared variables: all of them.
- Own variables: `DATABASE_URL`, `DATABASE_URL_RO`, `CORS_ORIGINS` (as above), `FMS_SERVICE=core`
  and `PORT=8080`.

**ingest-api**
- Root Directory: `services/cloud`. Healthcheck path: `/readyz`. Replicas: 2.
- Watch Paths: `services/cloud/**`.
- Shared variables: all of them.
- Own variables: `DATABASE_URL`, `DATABASE_URL_RO`, `CORS_ORIGINS`, `FMS_SERVICE=ingest` and
  `PORT=8081`.

**fiscal-worker**
- Root Directory: `services/cloud`. No healthcheck path, since it serves no HTTP traffic.
- Watch Paths: `services/cloud/**`.
- Shared variables: all of them.
- Own variables: `DATABASE_URL`, `DATABASE_URL_RO`, `CORS_ORIGINS`, and:

```env
FMS_SERVICE=worker
METRICS_PORT=9464
# ZRA VSDC. Staging: the mock-vsdc service. Production: the VSDC address ZRA issues.
ZRA_VSDC_URL=http://mock-vsdc.railway.internal:8200
ZRA_TPIN=<taxpayer TPIN>
ZRA_BHF_ID=000
ZRA_DEVICE_SERIAL=<device serial>
# Alert e-mails: a real SMTP provider (starttls | ssl | none)
SMTP_HOST=<smtp host>
SMTP_PORT=587
SMTP_SECURITY=starttls
SMTP_USERNAME=<user>
SMTP_PASSWORD=<password>
SMTP_FROM=FMS Alerts <alerts@your-domain>
```

**analytics**
- Root Directory: `services/analytics`. Healthcheck path: `/healthz`.
- Watch Paths: `services/analytics/**`.
- Shared variables: all of them.
- Own variables: `DATABASE_URL`, `DATABASE_URL_RO`, `CORS_ORIGINS`, `PORT=8090` and
  `FORWARDED_ALLOW_IPS=*`. Only the proxy reaches analytics, and it
  sets the forwarded headers.

**web**
- Root Directory: `apps/web`. Watch Paths: `apps/web/**`.
- No variables. It serves the built portal on port 80, and the portal calls the API at `/api/v1`
  through the proxy.

**proxy**
- Root Directory: `deploy/railway/proxy`. Healthcheck path: `/healthz` (Railway refuses paths with
  a hyphen, such as `/nginx-health`).
- Watch Paths: `deploy/railway/proxy/**`.
- Public domain, target port 8080.
- No variables, unless the services have different names. If Railway sets `PORT` on this service,
  keep the domain's target port equal to it.

**mobile-web** (optional: the mobile app in a browser)
- The Expo app (`apps/mobile`) exported for the web and served by nginx: the same screens as the phone
  app, for testers without the APK.
- Root Directory: `/`. Variable `RAILWAY_DOCKERFILE_PATH=deploy/railway/mobile-web/Dockerfile`
  (`Dockerfile.dockerignore` next to it keeps the build context to `apps/mobile`).
- Watch Paths: `apps/mobile/**`, `deploy/railway/mobile-web/**`. Healthcheck path: `/healthz`.
- Own variables (used at build time; a change needs a redeploy):

  ```env
  # The proxy's public address: the app calls /api/v1 and /analytics/v1 there
  EXPO_PUBLIC_API_URL=https://${{proxy.RAILWAY_PUBLIC_DOMAIN}}
  ```

  If that reference resolves empty (see the note on shared variables), paste the proxy's address.
- Public domain, target port 8080.
- **Allow its origin on the API.** The app runs on its own domain and calls the proxy cross-origin:
  add its address to `CORS_ORIGINS` on **core-api** and **analytics**, comma-separated after the
  proxy's, and redeploy both, e.g.
  `CORS_ORIGINS=https://${{proxy.RAILWAY_PUBLIC_DOMAIN}},https://${{mobile-web.RAILWAY_PUBLIC_DOMAIN}}`.

**mock-vsdc** (staging only)
- Root Directory: `/`. Variable `RAILWAY_DOCKERFILE_PATH=services/edge-gateway/Dockerfile`.
- Start command: `node /repo/packages/zra-client/bin/mock-vsdc.js`.
- Own variables: `PORT=8200`.

## Demo data (staging only)

Staging can run 40 demo stations across all ten provinces:
- **Sites:** real fuel-station sites from OpenStreetMap.
- **Everything else is fictional:** the operators (five companies), station names, licences, prices
  and sales.
- **Accounts:** one demo account per role.
- **Live data:** a simulator plays each station's PTS-2 controller. It sends sales, tank readings,
  deliveries and the odd pump outage or theft pattern. It's busiest in the mornings and evenings,
  and on Fridays and Saturdays.
- **History:** the first start uploads a week of history, so the dashboards and reports aren't
  empty.

The data is `services/cloud/fms_cloud/core/demo/zambia.json`; `tools/demo-data/README.md` says how
it was made. **Never set any of this on production.**

1. **On core-api, add these variables and redeploy:**

   ```env
   FMS_DEMO_DATA=true
   # 32+ random characters, e.g. openssl rand -hex 32. The simulated controllers sign with it.
   FMS_DEMO_PTS_SECRET=<generate>
   # Optional: the password of every demo account (10 to 200 characters). Without it, no accounts.
   FMS_DEMO_PASSWORD=<choose one>
   ```

   - On start, core-api loads the stations; its log says
     "demo data: 40 station(s), … added".
   - The loader changes nothing that already exists, and never resets an account's password. That
     makes it safe to leave the variables set.
   - After that first start you can delete `FMS_DEMO_PASSWORD`.
2. **Add a `pts-simulator` service** (New → GitHub Repo → this repository):
   - Root Directory `/`. Variable `RAILWAY_DOCKERFILE_PATH=deploy/railway/simulator/Dockerfile`.
   - Variables: `PTS_SIM_SECRET=${{core-api.FMS_DEMO_PTS_SECRET}}`, plus `RAILWAY_RUN_UID=0` so the
     simulator can write to the volume, which Railway mounts as root.
   - A **volume** mounted at `/var/lib/pts-sim`. It keeps each controller's totalisers and tank
     contents, so a redeploy carries on where it stopped instead of starting again with jumping
     meters.
   - No domain, no healthcheck.
   - Watch Paths: `tools/pts-simulator/**`, `packages/shared/**`, `deploy/railway/simulator/**` and
     `services/cloud/fms_cloud/core/demo/**`.

   Its log says "backfill: 7 day(s) for 40 new controller(s), … packets to upload". The backlog
   takes a few minutes to upload, and the fiscal worker then signs every sale with mock-vsdc. Later
   starts say "restored 40 of 40 controller(s)" and continue live.

3. **The edge-mode station** (LUS-2009 Zambezi Lusaka Dedan Kimathi Road) shows the on-site part of the system. Its
   controller uploads to an **edge gateway** at the station, not straight to the cloud. The gateway
   signs each sale with the VSDC, prints the receipt (to its log on staging), keeps working through
   a WAN outage, and forwards everything to ingest-api.
   - **On core-api,** add `FMS_DEMO_GATEWAY_KEY` (32+ random characters) and redeploy. The loader
     then registers gateway `GW-LUS-2009`, storing only the key's SHA-256.
   - **Add a Postgres** named **`edge-db`**. It's the station's own database; the gateway migrates
     it on start.
   - **Add an `edge-gateway` service:**
     - Root Directory `/`, with `RAILWAY_DOCKERFILE_PATH=services/edge-gateway/Dockerfile`.
     - Watch Paths `services/edge-gateway/**`, `packages/**`.
     - Healthcheck path `/healthz`.
     - No domain.
     - Variables:

   ```env
   DATABASE_URL=${{edge-db.DATABASE_URL}}
   # Railway's healthcheck calls PORT; the gateway serves /healthz on its PTS port
   PORT=8100
   EDGE_PTS_PORT=8100
   EDGE_UI_PORT=8101
   TZ=Africa/Lusaka
   STATION_CODE=LUS-2009
   STATION_NAME=Zambezi Lusaka Dedan Kimathi Road
   GATEWAY_CODE=GW-LUS-2009
   GATEWAY_KEY=${{core-api.FMS_DEMO_GATEWAY_KEY}}
   PTS_ID=0D3E00000000000000000028
   PTS_SECRET=${{core-api.FMS_DEMO_PTS_SECRET}}
   # The gateway appends /ingest/v1/edge/batches itself
   CLOUD_INGEST_URL=http://ingest-api.railway.internal:8081
   FISCAL_DRIVER=zra
   ZRA_VSDC_URL=http://mock-vsdc.railway.internal:8200
   ZRA_TPIN=1000000000
   ZRA_BHF_ID=040
   ZRA_DEVICE_SERIAL=FMS-STAGING-EDGE-01
   PRINTER_DRIVER=console
   HA_MODE=always
   ```

   The simulator already sends this station's controller to
   `http://edge-gateway.railway.internal:8100/jsonPTS`, set in the data file.

**Load:**
- **Sales:** about 8,000 a day across the network.
- **Fuel:** about 11,000 L a day at a busy city station and 3,000 L at a small one.
- **Database growth:** roughly 0.5 to 1 GB a month, counting the raw uploads, receipts and jobs.

**Stopping it:** delete the `pts-simulator` service. The stations stay, and show as offline after 5
minutes.

### Demo accounts

To present the demo, follow [docs/demo-walkthrough.md](../../docs/demo-walkthrough.md).

All use `FMS_DEMO_PASSWORD`. `@demo.example` is a reserved domain, so no real mailbox gets their
alert e-mails.

| Account | Role | Sees |
|---|---|---|
| `owner.zambezi@demo.example` | owner | Zambezi Petroleum Ltd (all its stations) |
| `manager.zambezi@demo.example` | manager | LUS-2001, LUS-2003 |
| `operator.zambezi@demo.example` | operator | LUS-2001 |
| `owner.copperfuels@demo.example` | owner | Copper Fuels Ltd (all its stations) |
| `manager.copperfuels@demo.example` | manager | COP-2001, COP-2002 |
| `operator.copperfuels@demo.example` | operator | COP-2001 |
| `owner.kafueoil@demo.example` | owner | Kafue Oil Ltd (all its stations) |
| `manager.kafueoil@demo.example` | manager | LUS-2002, LUS-2004 |
| `operator.kafueoil@demo.example` | operator | LUS-2002 |
| `owner.luangwa@demo.example` | owner | Luangwa Energy Ltd (all its stations) |
| `manager.luangwa@demo.example` | manager | EAS-2001, EAS-2002 |
| `operator.luangwa@demo.example` | operator | EAS-2001 |
| `owner.barotse@demo.example` | owner | Barotse Petroleum Ltd (all its stations) |
| `manager.barotse@demo.example` | manager | SOU-2001, SOU-2002 |
| `operator.barotse@demo.example` | operator | SOU-2001 |
| `erb.national@demo.example` | erb national | all stations |
| `erb.copperbelt@demo.example` | erb provincial | Copperbelt province |
| `zra.auditor@demo.example` | zra auditor | all stations |

## Updating

- Pushing to the watched branch redeploys the services whose Watch Paths changed.
- **Database changes:** a push that changes `db/migrations` and the services redeploys them all at
  once, in no set order. That's safe:
  - new core-api and ingest-api code answers "not ready" on `/readyz` until its migration has run,
    so Railway keeps the previous version serving meanwhile;
  - the new fiscal worker claims no jobs until then; its log says "waiting for database migration …".
  If `migrate` fails, or takes longer than the healthcheck timeout (5 minutes by default), the new
  API deployments fail and the old ones keep running. Fix the migration, then redeploy `migrate`
  and the APIs.
- **Rolling back:** redeploy an earlier deployment from the service's Deployments list. Migrations
  are not rolled back, so a rollback across a schema change needs care.

## Confirmed on Railway (first staging deploy, December 2026)

- Migrations and the APIs reach Postgres through the private `DATABASE_URL` with no extra SSL
  settings.
- `mock-vsdc` starts with the custom start command above.
- The `/readyz` and `/healthz` healthchecks pass with `ALLOWED_HOSTS` at its default (any host).
- Through the public domain:
  - the portal loads;
  - `/api` answers from core-api and `/analytics` from analytics;
  - a wrong login is refused with 401.
- **Two settings work differently from what the dashboard suggests** (both reflected above):
  - shared variables that refer to another service arrive empty;
  - healthcheck paths can't contain a hyphen.
- **The visitor address.** Railway's edge sends `X-Forwarded-For: <visitor>, <edge node>`, so its
  last entry is the edge (46.151.193.x), not the visitor. The proxy reads `X-Real-IP` instead.
  Checked on staging (December 2026):
  - a visitor-sent `X-Real-IP` and `X-Forwarded-For` are both replaced;
  - nginx logs the real address;
  - the login limit answers 429 per visitor.
