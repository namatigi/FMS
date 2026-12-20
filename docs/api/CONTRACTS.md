# FMS service contracts (source of truth for all teams)

Every cloud service shares PostgreSQL schema `fms` (see `db/migrations`). Every TypeScript service depends on `@fms/shared` (`packages/shared`, linked with `"@fms/shared": "file:../../packages/shared"`).

## Ports and routing

| Component | Port | Public path (behind reverse proxy) |
|---|---|---|
| core-api (TypeScript/Fastify) | 8080 | `/api/v1/*`, `/api/partner/v1/*` |
| ingest-api (TypeScript/Fastify) | 8081 | `/ingest/*` |
| analytics (Python/FastAPI) | 8090 | `/analytics/v1/*` |
| fiscal-worker (TypeScript) | metrics on 9464 | none |
| web app (React/Vite) | 5173 (dev) | `/` |
| edge-gateway (TypeScript, at each station) | 8100: PTS-2 upload listener; 8101: local admin UI | not public |
| mock ZRA VSDC (dev only) | 8200 | none |

### Common environment variables

`DATABASE_URL`, `DATABASE_URL_RO` (read replica, optional), `JWT_SECRET`, `LOG_LEVEL`, `PORT`.

### Health and metrics

Every service exposes:
- `GET /healthz` (liveness)
- `GET /readyz` (readiness, checks the database)
- `GET /metrics` (Prometheus text format)

## Authentication

- **Users:** JWT (HS256, `JWT_SECRET`), issued by core-api. Claims are defined in `FmsJwtClaims` in `@fms/shared`. Send it as `Authorization: Bearer <token>`. Access tokens expire after 15 minutes. Refresh tokens last 30 days and are opaque, stored hashed.
- **Partner API:** `X-API-Key: <prefix>.<secret>`. The key is looked up by prefix in `fms.api_clients`, and its sha256 must match `key_hash`. Access is limited by the client's scopes, province and company.
- **Edge gateways:** `Authorization: Bearer <gateway key>` plus `X-Gateway-Code`. The key's sha256 is stored in `edge_gateways.api_key_hash`.
- **PTS-2 in direct mode:** `POST /ingest/pts` with a jsonPTS body. The controller is identified by the body's `PtsId` or the `X-Pts-Id` header. If `controllers.hmac_secret` is set, the signature header `X-Pts-Signature` (HMAC-SHA256 of the raw body) is verified.

### Role scoping (enforced server-side on every query)

| Role | Sees |
|---|---|
| platform_admin | everything |
| owner | stations where `company_id` = the claim's company |
| manager | stations listed in `user_station_access` |
| operator | the one station in `user_station_access` (station operator / shift supervisor): read its data, run shifts, receive deliveries, acknowledge alerts; no prices, regulator or admin |
| erb_national | all stations, read-only, plus regulator endpoints |
| erb_provincial | stations where `province_id` = the claim's province, plus regulator endpoints scoped to that province |
| zra_auditor | fiscal receipts and sales, read-only, all stations |

## ingest-api (port 8081)

- `POST /ingest/pts` takes a jsonPTS request and replies with a jsonPTS response (`jsonPtsReply`). Each packet is stored raw in `ingest_raw` and normalised with `normalizeJsonPtsPacket`, then persisted idempotently. A packet must be replied `OK` only after its commit, because the PTS-2 re-sends anything not confirmed.
- `POST /ingest/v1/edge/batches` takes an `EdgeBatch` and returns an `EdgeBatchResponse`.
  - Pending commands for the station (`fms.edge_commands`) are piggy-backed in the response.
  - A command is redelivered every `COMMAND_REDELIVER_S` (120 s) until the gateway's `received` ack arrives.
  - The gateway acknowledges with `command_ack` records (`CommandAckRecord`: `received`, then `applied` / `partial` / `failed`) through its outbox.
  - Status only moves forward. A `failed` or `partial` ack raises an alert.
- `GET /ingest/v1/edge/commands?wait=<s>` (gateway key + `X-Gateway-Code`, like batches) returns `{commands: EdgeCommand[]}`. It answers as soon as the station has a command, or after `wait` seconds (at most `COMMAND_WAIT_MAX_S`, 25) with `commands: []`.
  - Commands are taken exactly as for batch replies (same delivery state and redelivery), so a command comes once, by whichever path asks first.
  - When the process already has `COMMAND_WAIT_MAX_WAITERS` requests waiting, it answers at once with `{commands: [], retry_after_s}`. The gateway waits that long and relies on batch replies meanwhile.
- **Persistence rules:**
  - pump_transaction:
    - Resolve `station_id` from the controller.
    - Resolve `product_code` from `fuel_grades`, and `tank_no` from `nozzles`.
    - Write with `ON CONFLICT DO NOTHING`.
    - In direct mode (no edge), enqueue a `jobs(kind='fiscalise')` row with dedupe_key `fiscalise:<station>:<pump>:<txno>:<ended_at>`.
    - Check totaliser continuity: if the previous `total_volume_l` for the same pump and nozzle, plus this sale's volume, is less than this `total_volume_l` minus 0.5 L, raise a `TotalizerMismatch` alert (critical), meaning possible manual-mode theft.
  - tank_measurement: insert, and upsert `tank_latest` if newer. Alarms become alerts through `alarmsToAlerts`.
  - tank_delivery: insert `ON CONFLICT DO NOTHING`.
  - alert: insert `ON CONFLICT DO NOTHING`. Critical alerts enqueue `jobs(kind='notify')` and `jobs(kind='webhook')`.
  - status: update `controllers.last_status` and `last_seen_at`.
  - heartbeat: update `edge_gateways.last_seen_at`, `last_backlog` and `version`.
  - fiscal_receipt: upsert `fiscal_receipts` by natural key, and set `pump_transactions.fiscal_status`.
  - Every accepted write to a station-day enqueues `jobs(kind='rollup', dedupe_key='rollup:<station>:<date>')`. The rollup is performed by `fms.rollup_station_day`.

## core-api (port 8080), base `/api/v1`

The JSON is in snake_case. List endpoints return `{ "items": [...], "next_cursor": string|null }` unless stated otherwise. Errors use `{ "error": { "code": string, "message": string } }`. Timestamps are ISO-8601 and amounts are JSON numbers.

### Auth

- `POST /auth/login` takes `{email, password}` and returns `{access_token, refresh_token, expires_in, user:{id,email,full_name,role,company_id,province_id}}`.
- `POST /auth/refresh` takes `{refresh_token}` and returns the same shape.
- `POST /auth/logout`
- `GET /me` (includes `avatar_version`: null when there is no profile picture)
- `PUT /me/avatar` takes `{data}` (base64 JPEG, PNG or WebP, at most 700 KB) and returns `{avatar_version}`; `GET /me/avatar` returns the image; `DELETE /me/avatar`
- `POST /me/devices` takes `{platform: 'ios'|'android', token}` and returns 204. It registers the phone for push (an Expo push token or a raw FCM/APNs token); a token belongs to one user, so registering it again under another sign-in moves it.
- `DELETE /me/devices/:token` returns 204 (on sign-out).
- `GET /me/notification-preferences` and `PUT /me/notification-preferences` use `{critical_alerts, warning_alerts, low_stock, daily_summary}`. With nothing saved, everything is on except `daily_summary`, which sends owners and managers yesterday's sales and stock at 00:15 by e-mail and push. Company owners and station managers are told about an alert when its kind is on: `LowStock` follows `low_stock`, other critical alerts `critical_alerts`, the rest `warning_alerts`. The company's contact email and phone are always told.

### Dashboard (scoped to the caller)

`GET /dashboard/overview` returns:

```
{ stations_total, stations_online, stations_offline,
  sales_today: { volume_l, amount, tx_count },
  by_product: [{ product_code, sales_today_l, sales_today_amount, stock_l, capacity_l }],
  low_stock_tanks: [{ station_id, station_name, tank_no, product_code, product_volume_l, capacity_l, fill_pct }],
  open_alerts: { critical, warning } }
```

### Stations

- `GET /stations?province_id=&company_id=&q=` returns items of `{id, code, name, company_id, company_name, province_id, province_name, district, town, latitude, longitude, status, connectivity, controller_last_seen_at}`.
- `GET /stations/:id` returns the station plus `{tanks:[...], fuel_grades:[...], nozzles:[...], health:{...}}`. Each fuel grade is `{id, pts_grade_id, name, product_code, zra_item_code, price, erb_cap}`. `erb_cap` is the ERB cap in force now for that product: the station's province first, then the national cap, the same rule `PUT /prices` enforces. It is `null` when no cap is set.
- `GET /stations/:id/pumps` returns `[{pump_no, configured, status, status_at, last_sale_at, today_volume_l, today_amount, today_tx, nozzles:[{nozzle_no, configured, pts_grade_id, grade_name, product_code, tank_no, price, total_volume_l, total_amount, last_sale_at, today_volume_l, today_amount, today_tx}]}]`. `total_volume_l` and `total_amount` are the nozzle's non-resettable electronic totalisers, as reported with its latest sale. A pump or nozzle that sold in the last 30 days but is missing from `nozzles` is listed with `configured: false`. `status` is the PTS-2 pump state from the controller's latest `UploadStatus` (`controllers.last_status`), lower-cased (`idle`, `filling`, `offline`, ...), or `unknown` when no controller has reported in the last 5 minutes; `status_at` is when that controller last reported.
- `GET /stations/:id/fiscal-device` (platform_admin, owner, manager, zra_auditor) returns the station's ZRA VSDC device: `{station_id, station_code, tpin, branch_id, connection_mode, configured, source: 'station'|'worker_environment', base_url, device_serial, has_cmc_key, updated_at}`. The communication key is never returned. `PUT` (platform_admin) takes `{base_url, device_serial, cmc_key?}`: omit `cmc_key` to keep it, `null` to remove it. `DELETE` (platform_admin) removes the station's own device, so the worker falls back to `ZRA_VSDC_DEVICES` or `ZRA_VSDC_URL`. The cloud worker reads it on every sale it signs, so a change applies without a restart.
- `GET /stations/:id/nozzle-baselines` returns every configured nozzle with its opening meter reading: `[{pump_no, nozzle_no, total_volume_l, total_amount, read_at, note, recorded_at, recorded_by_name}]` (nulls when none was recorded). `PUT` (owner, manager, platform_admin) takes `{readings: [{pump_no, nozzle_no, total_volume_l, total_amount?, read_at?, note?}]}` for configured nozzles only (400 `unknown_nozzle`). Ingest compares a nozzle's sale with the later of its previous sale and this reading; the `TotalizerMismatch` alert's `data.previous_from` is `sale` or `opening_reading`.
- `GET /stations/:id/tanks` returns `[{tank_no, product_code, capacity_l, product_volume_l, ullage_l, water_height_mm, temperature_c, fill_pct, measured_at, probe_status, alarms, avg_daily_sales_l, days_of_cover}]`.
- `GET /stations/:id/transactions?from=&to=&pump_no=&limit=&cursor=` returns items of `{id, ended_at, pump_no, nozzle_no, product_code, volume_l, price, amount, tag, fiscal_status, zra_rcpt_no}`.
- `GET /stations/:id/sales/summary?from=&to=&group=hour|day|product|pump` returns `[{bucket, product_code, pump_no?, volume_l, amount, tx_count}]`.
- `GET /stations/:id/deliveries?from=&to=`
- `PATCH /deliveries/:id` takes `{delivery_note_no, supplier, invoiced_volume_l}`. Allowed for owner, manager and operator.
- `GET /stations/:id/reconciliation?from=&to=` returns `daily_station_product` rows.
- `PUT /stations/:id/prices` takes `{prices:[{pts_grade_id, price}], effective_at?}`. Allowed for owner and platform_admin. It is rejected (422 `price_above_cap`) when a price is above the ERB cap for that product and province. It queues an edge `set_prices` command and returns `{station_id, effective_at, command_id, command_status:'queued', prices}`.
- `GET /stations/:id/commands?status=&limit=&cursor=` returns items of `{id, type, status, command, created_at, created_by_name, delivery_count, first_delivered_at, last_delivered_at, delivered_via, received_at, completed_at, expires_at, result}`. `status` is one of queued, delivered, received, applied, partial, failed, expired or cancelled.

### Shifts (owner, manager, operator, platform_admin)

A shift records every nozzle's electronic totalisers when it opens and closes: the operator's
value from the pump display where given (`source: manual`), otherwise the totaliser reported with
the nozzle's latest sale (`source: auto`). At most one shift is open per station.

- `GET /stations/:id/shifts/current` returns `{shift: ShiftDetail | null}`.
- `POST /stations/:id/shifts` takes `{readings?: Reading[], notes?}` and returns 201 `ShiftDetail`. 409 `shift_already_open`.
- `POST /shifts/:id/close` takes `{readings?: Reading[], cash_declared?, notes?}` and returns `ShiftDetail`. 409 `shift_not_open`.
- `GET /shifts/:id` returns `ShiftDetail`; `GET /stations/:id/shifts?limit=` returns `[{id, status, opened_at, opened_by_name, closed_at, closed_by_name, cash_declared}]`, newest first.
- `Reading` is `{pump_no, nozzle_no, total_volume_l, total_amount?}`.
- `ShiftDetail` is `{id, station_id, status, opened_at, opened_by:{id,name}, closed_at, closed_by, cash_declared, notes, readings:{open:[...], close:[...]}, summary:{nozzles:[{pump_no, nozzle_no, product_code, meter_volume_l, recorded_volume_l, recorded_amount, tx_count, unrecorded_l}], totals:{meter_volume_l, recorded_volume_l, recorded_amount, tx_count, unrecorded_l}, cash_difference}}`.
  - `meter_volume_l` = closing − opening volume totaliser (live from the latest sales while the shift is open).
  - `recorded_volume_l` / `recorded_amount` = sales recorded in the shift window.
  - `unrecorded_l` > 0 is fuel that left the nozzle without a recorded sale (manual mode).
  - `cash_difference` = `cash_declared` − `recorded_amount` (negative = short). Payment types are not recorded yet, so every sale counts as cash.
- Opening and closing are written to the audit log (`shift.open`, `shift.close`).

### Alerts

- `GET /alerts?station_id=&status=open|all&severity=`
- `GET /alerts/:id` returns one alert with the same fields as the list (404 when it does not exist or is outside the caller's scope). Push notifications carry `alert_id` so the app opens it.
- `POST /alerts/:id/ack` (owner, manager, operator, platform_admin)

### Fiscal

- `GET /fiscal/receipts?station_id=&status=&from=&to=&pump_no=&pts_transaction_no=&limit=&cursor=` returns a page of receipts, newest first (`limit` 100 by default, 500 at most).
- `GET /fiscal/receipts/summary` takes the same filters and returns `{total, pending, signed, printed, failed}` counted over every matching receipt in the caller's scope (`limit` and `cursor` are ignored). Use it for totals: counting a page undercounts.

### Station performance (owner, manager, erb_national, erb_provincial, zra_auditor, platform_admin)

`GET /performance/stations?period=today|7d|30d|custom&from=&to=&province_id=&company_id=&n=` ranks the active stations the caller may compare by a composite 0–100 score. `period=custom` needs `from` and `to` (business dates, at most 366 days; `to` is clipped to today). `n` (default 3) sizes the `top` and `bottom` lists; `items` always holds the full ranking. The scoring rules are in the docstring of `services/cloud/fms_cloud/core/routes/performance.py`.

| Role | Compared stations | Weighting (`lens`) | Filters |
|---|---|---|---|
| owner | their company's | `operator`: sales volume 20 %, revenue 15 %, growth 20 %, stock accuracy 25 %, cash accuracy 20 % | province |
| manager | their company's; stations they do not manage come back masked (`masked: true`, only rank and score) | `operator` | province |
| erb_national | all | `erb`: sales volume 30 %, stock accuracy 25 %, uptime 20 %, price compliance 25 % | province, company |
| erb_provincial | their province | `erb` | none (province forced) |
| zra_auditor | all | `zra`: fiscal compliance 60 %, revenue 40 % | province, company |
| platform_admin | all | any, with `lens=erb|zra|operator` | province, company |

Returns `{lens, period: {key, from, to, days, previous_from, previous_to}, scope: {province_id, company_id, can_filter_province, can_filter_company}, weights: [{metric, weight}], metrics: [{key, label, unit, scoring}], total, items, top, bottom}`. Each item: `{rank, station_id, code, name, province_id, province_name, company_id, company_name, masked, score, coverage, metrics, scores}`. `metrics` holds the raw values (`sales_volume_l`, `sales_amount`, `growth_pct`, `abs_variance_pct`, `fiscal_signed_pct`, `fiscal_failed`, `fiscal_unsigned`, `uptime_pct`, `over_cap_volume_pct`, `price_violations_now`, `critical_alerts`, `critical_alerts_per_kl`, `delivery_variance_pct`, `deliveries_checked`, and for owners/managers `cash_diff_pct`, `cash_diff_abs`, `shifts_closed`); `scores` the 0–100 score of each metric (`null` = no data, left out of the composite with the other weights scaled up; `coverage` is the share of the weight that had data). Uptime comes from `fms.station_uptime_hours` (migration 023): the clock hours in which the station's controller or gateway reported.

### Regulator (roles: erb_national, erb_provincial, platform_admin), base `/api/v1/regulator`

- `GET /overview` returns:
  ```
  { by_product:[{product_code, stock_l, capacity_l, sales_24h_l, days_of_cover}],
    stations:{total, online, offline}, alerts_open }
  ```
- `GET /provinces` returns `[{province_id, province_name, stations, online, by_product:[{product_code, stock_l, capacity_l, sales_24h_l, days_of_cover}]}]`.
- `GET /provinces/:id/stations` returns `[{station_id, code, name, company_name, connectivity, town, latitude, longitude, stock:[{product_code, stock_l, capacity_l}], last_price:[{product_code, price}]}]`.
- `GET /sales/daily?from=&to=&province_id=&product_code=` returns `v_province_daily` rows.
- `GET /stock?province_id=` returns `v_province_stock` rows.
- `GET /compliance?province_id=&limit=` returns `{price_violations:[...], offline_stations:[...], variance_anomalies:[...], fiscal_failures:[...], counts:{price_violations, offline_stations, variance_anomalies, fiscal_failures}}`. Each list stops at `limit` rows (200 by default, 5000 at most); `counts` holds every list's full size. `limit=0` returns the counts only, for dashboards.
- `GET /prices` returns the ERB cap prices currently in force. `POST /prices` takes `{product_code, province_id|null, price, effective_at}` and is allowed for erb_national only.
- `GET /export?date=&province_id=&format=csv|json` returns a daily per-station return for ERB.

### Admin (platform_admin), base `/api/v1/admin`

- CRUD for `companies`, `stations`, `tanks`, `fuel_grades`, `nozzles`, `controllers`, `users` and `api-clients`.
- `POST /gateways` returns the gateway API key once.
- `POST /api-clients` returns the API key once.
- `POST /webhooks`

### Partner API, base `/api/partner/v1` (X-API-Key)

- `GET /stations`
- `GET /stock`
- `GET /sales/daily`
- `GET /prices`
- `GET /alerts`

All of these are limited by the client's scopes, province and company. Webhooks carry the header `X-FMS-Signature: t=..,v1=..` (`signWebhook`). Events are `daily_summary`, `critical_alert` and `stock_low`.

## analytics (Python, port 8090), base `/analytics/v1`

It uses the same JWT; regulator roles are required except where noted.

- `GET /forecast/demand?province_id=&product_code=&horizon_days=14` returns `{history:[{date,value}], forecast:[{date,value,lower,upper}], model, mape}`.
- `GET /forecast/stockout?province_id=&product_code=` returns `[{station_id, station_name, product_code, stock_l, avg_daily_sales_l, days_of_cover, predicted_stockout_date, risk:"high"|"medium"|"low"}]`. Owners may call it for their own stations through the `station_id=` filter.
- `GET /reserve/national` returns `{as_of, by_product:[{product_code, stock_l, capacity_l, avg_daily_demand_l, days_of_cover, risk, by_province:[...]}]}`.
- `GET /anomalies?province_id=&from=&to=` returns `[{station_id, business_date, product_code, variance_l, variance_pct, zscore, kind:"stock_loss"|"totalizer"|"price"}]`.
- `POST /pricing/simulate` takes `{product_code, fob_usd_per_mt?, fx_rate?, freight?, taxes?, margins?, ...}` and returns `{indicative_price, breakdown:[...], model}`.
- `GET /models` returns the registered custom AI models.
- `POST /models/{name}/predict` takes `{inputs:{...}}` and returns `{outputs:{...}, model, version}`. It is the plug-in point for custom AI models.

## Edge gateway → ZRA VSDC

See `packages/zra-client`. Configure it with `ZRA_VSDC_URL`, `ZRA_TPIN`, `ZRA_BHF_ID` and `ZRA_DEVICE_SERIAL`.
