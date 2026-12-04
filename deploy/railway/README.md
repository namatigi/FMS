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
  in this repository.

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
| `proxy` | `deploy/railway/proxy/Dockerfile` | **Yes: the only public domain** |
| `mock-vsdc` (staging only) | `services/edge-gateway/Dockerfile` | No. A stand-in for ZRA's VSDC |

**Use exactly these service names.** The proxy reaches the others as `<name>.railway.internal`. If
you name them differently, set `CORE_API_HOST`, `INGEST_API_HOST`, `ANALYTICS_HOST` or `WEB_HOST` on
the proxy.

Not deployed here:
- **The edge gateway** runs on hardware at each station; point its `CLOUD_INGEST_URL` at the proxy's
  domain.
- **The PTS simulators and Mailpit** are dev tools.
- **Prometheus and Grafana**: use Railway's built-in metrics and logs.

The proxy (`deploy/railway/proxy`) has the same routes and limits as the local one
(`deploy/nginx/nginx.conf`):
- `/api` goes to core-api, `/ingest` to ingest-api, `/analytics` to analytics, and everything else to web;
- it uses the visitor address that Railway's edge adds to `X-Forwarded-For`, so the login limit
  (10 a minute) applies per visitor, not to everyone at once;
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

**mock-vsdc** (staging only)
- Root Directory: `/`. Variable `RAILWAY_DOCKERFILE_PATH=services/edge-gateway/Dockerfile`.
- Start command: `node /repo/packages/zra-client/bin/mock-vsdc.js`.
- Own variables: `PORT=8200`.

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
- **Not yet checked on Railway:** the visitor address recorded for logins. It was tested locally
  against the same proxy image.
