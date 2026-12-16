import { http, HttpResponse, delay, type PathParams } from 'msw';
import { PRODUCT_CODES, PROVINCES, type DashboardOverview, type User } from '../types';
import {
  ALERTS, CAPS, COMPANIES, GRADES, MANAGER_STATIONS, STATIONS, USERS, dayStart, deliveriesFor, isoDate, r01, receiptsFor,
  reconFor, tanksFor, transactionsFor, visibleStations,
} from './data';

const A = '*/api/v1';
const N = '*/analytics/v1';
const round = (n: number, d = 2) => Math.round(n * 10 ** d) / 10 ** d;
const DAY = 86400000;
const LAT = import.meta.env.MODE === 'test' ? 0 : 120;

// ---------------------------------------------------------------- auth ----
const sessions = new Map<string, { user: User; exp: number }>();
const refreshTokens = new Map<string, string>(); // refresh → user id
let seq = 0;

function issue(user: User) {
  const access = `mock-access.${user.role}.${++seq}.${Date.now()}`;
  const refresh = `mock-refresh.${user.id}.${seq}.${Math.random().toString(36).slice(2)}`;
  sessions.set(access, { user, exp: Date.now() + 15 * 60_000 });
  refreshTokens.set(refresh, user.id);
  return { access_token: access, refresh_token: refresh, expires_in: 900, user };
}
const pub = (u: (typeof USERS)[number]): User => ({ id: u.id, email: u.email, full_name: u.full_name, role: u.role, company_id: u.company_id, province_id: u.province_id });

const err = (status: number, code: string, message: string) => HttpResponse.json({ error: { code, message } }, { status });

function authed(request: Request): User | null {
  const h = request.headers.get('authorization') ?? '';
  const tok = h.replace(/^Bearer\s+/i, '');
  const s = sessions.get(tok);
  if (!s || s.exp < Date.now()) return null;
  return s.user;
}

type Handler = (args: { request: Request; params: PathParams; user: User; url: URL }) => Response | Promise<Response>;
/** Demo shifts: two balanced handovers, one short with a reason, one with sales before it and no approval. */
function shiftsFor(stationId: string) {
  const at = (h: number) => new Date(dayStart(0) + h * 3600_000).toISOString();
  const row = (id: number, o: number, c: number | null, extra: Record<string, unknown>) => ({
    id: Number(`${stationId.replace(/\D/g, '').slice(-3) || 1}${id}`), status: c == null ? 'open' : 'closed',
    opened_at: at(o), closed_at: c == null ? null : at(c), opened_by_name: 'Shift Supervisor', closed_by_name: c == null ? null : 'Shift Supervisor',
    cash_declared: null, mobile_money_declared: null, card_declared: null, close_approval: null, notes: null, has_notes: false,
    previous_shift_id: null, recorded_amount: 0, tx_count: 0, gap_tx_count: 0, gap_amount: 0, gap_volume_l: 0,
    cash_difference: null, cash_note_threshold: 50,
    tagged_cash: 0, tagged_mobile_money: 0, tagged_card: 0, tagged_tx_count: 0, reprint_count: 0, reprint_failed: 0, ...extra,
  });
  return [
    row(4, 18, null, { previous_shift_id: 3, recorded_amount: 2140.5, tx_count: 6 }),
    row(3, 12, 18, { previous_shift_id: 2, recorded_amount: 15820, tx_count: 41, cash_declared: 9820, mobile_money_declared: 4500, card_declared: 1500, close_approval: 'biometric', cash_difference: 0, tagged_mobile_money: 4500, tagged_card: 1500, tagged_tx_count: 14, reprint_count: 2 }),
    row(2, 7, 12, { recorded_amount: 12455.25, tx_count: 33, cash_declared: 10155.25, mobile_money_declared: 2100, close_approval: 'password', notes: 'K 200 float paid to the bank', has_notes: true, cash_difference: -200, gap_tx_count: 4, gap_amount: 1310.4, gap_volume_l: 41.1, tagged_mobile_money: 2600, tagged_cash: 300, tagged_tx_count: 9, reprint_count: 1, reprint_failed: 1 }),
    row(1, 0, 6.5, { recorded_amount: 3210, tx_count: 9, cash_declared: 3210, cash_difference: 0 }),
  ];
}

function guard(roles: User['role'][] | null, fn: Handler) {
  return async ({ request, params }: { request: Request; params: PathParams }) => {
    await delay(LAT);
    const user = authed(request);
    if (!user) return err(401, 'unauthorized', 'Access token missing or expired');
    if (roles && !roles.includes(user.role)) return err(403, 'forbidden', 'Your role cannot access this resource');
    return fn({ request, params, user, url: new URL(request.url) });
  };
}
const OWN: User['role'][] = ['owner', 'manager', 'operator', 'platform_admin'];
const REG: User['role'][] = ['erb_national', 'erb_provincial', 'platform_admin'];

function stationOr404(user: User, id: string) {
  return visibleStations(user).find((s) => s.id === id) ?? (user.role === 'zra_auditor' ? STATIONS.find((s) => s.id === id) : undefined);
}
function inRange(iso: string, from: string | null, to: string | null) {
  const t = new Date(iso).getTime();
  if (from && t < new Date(from.length === 10 ? `${from}T00:00:00+02:00` : from).getTime()) return false;
  if (to && t >= (to.length === 10 ? new Date(`${to}T00:00:00+02:00`).getTime() + DAY : new Date(to).getTime())) return false;
  return true;
}

function scopedProvince(user: User, url: URL): number | null {
  if (user.role === 'erb_provincial') return user.province_id;
  const p = url.searchParams.get('province_id');
  return p ? Number(p) : null;
}

// ------------------------------------------------------- regulator calc ----
function productAgg(stations: typeof STATIONS) {
  return PRODUCT_CODES.map((pc) => {
    let stock = 0, cap = 0, sales = 0;
    for (const s of stations) for (const t of tanksFor(s.id)) if (t.product_code === pc) {
      stock += t.product_volume_l ?? 0;
      cap += t.capacity_l;
      sales += t.avg_daily_sales_l ?? 0;
    }
    return { product_code: pc, stock_l: round(stock, 0), capacity_l: cap, sales_24h_l: round(sales, 0), days_of_cover: sales ? round(stock / sales, 1) : null };
  }).filter((p) => p.capacity_l > 0);
}

function dailyRows(provinceId: number | null, product: string | null, from: string, to: string) {
  const rows = [];
  const r = r01(42);
  for (let d = -60; d <= 0; d++) {
    const date = isoDate(dayStart(d));
    const dow = new Date(dayStart(d) + 2 * 3600_000).getUTCDay();
    for (const p of PROVINCES) {
      if (provinceId && p.id !== provinceId) continue;
      const st = STATIONS.filter((s) => s.province_id === p.id);
      if (!st.length) continue;
      for (const pc of ['PETROL', 'DIESEL', 'KEROSENE']) {
        const base = (pc === 'PETROL' ? 3800 : pc === 'DIESEL' ? 5200 : 400) * st.length;
        const v = base * (1 + 0.12 * Math.sin((d / 7) * 2 * Math.PI) + (dow === 5 || dow === 6 ? 0.15 : 0) + (r() - 0.5) * 0.12 + d * -0.001);
        if (date < from || date > to || (product && pc !== product)) continue;
        if (pc === 'KEROSENE' && !st.some((s) => tanksFor(s.id).some((t) => t.product_code === 'KEROSENE'))) continue;
        const price = pc === 'PETROL' ? 31.9 : pc === 'DIESEL' ? 29.95 : 26.5;
        rows.push({
          province_id: p.id, business_date: date, product_code: pc, reporting_stations: st.length, sales_volume_l: round(v, 0),
          sales_amount: round(v * price, 2), deliveries_l: r() < 0.3 ? round(18000 * st.length * r(), 0) : 0,
          closing_stock_l: round(base * 6 * (0.7 + r() * 0.6), 0), variance_l: round(v * (r() - 0.45) * 0.006, 1), avg_price: price,
        });
      }
    }
  }
  return rows;
}

// --------------------------------------------------------------- admin ----
const admin: Record<string, Record<string, unknown>[]> = {
  companies: COMPANIES.map((c) => ({ ...c, created_at: '2026-01-10T08:00:00Z' })),
  stations: STATIONS.map(({ connectivity: _c, controller_last_seen_at: _l, company_name: _n, province_name: _p, ...s }) => ({ ...s, tag_payments: false })),
  attendant_tags: [],
  pts_attendants: [],
  tanks: STATIONS.flatMap((s) => tanksFor(s.id).map((t) => ({ id: `tank-${s.id}-${t.tank_no}`, station_id: s.id, tank_no: t.tank_no, product_code: t.product_code, capacity_l: t.capacity_l, low_level_l: t.capacity_l * 0.2 }))),
  fuel_grades: STATIONS.flatMap((_s, i) => GRADES(i)),
  nozzles: STATIONS.flatMap((s, i) => [1, 2].flatMap((pump) => [1, 2].map((nz) => ({ id: `nz-${i}-${pump}-${nz}`, station_id: s.id, pump_no: pump, nozzle_no: nz, fuel_grade_id: `fg-${i}-${nz}`, tank_id: `tank-${s.id}-${nz}` })))),
  controllers: STATIONS.map((s, i) => ({ id: `ctl-${i}`, station_id: s.id, pts_id: `003B0026503050042030353${i.toString(16).toUpperCase()}`.slice(0, 24), firmware: '2026-04-10', last_seen_at: s.controller_last_seen_at })),
  users: USERS.map(({ password: _p, ...u }) => ({ ...u, is_active: true, last_login_at: new Date(Date.now() - 3600_000).toISOString(), station_ids: MANAGER_STATIONS[u.id] ?? [] })),
  gateways: [
    { id: 'gw-1', station_id: STATIONS[0].id, gateway_code: 'GW-LUS-0001', role: 'primary', version: '0.1.0', last_seen_at: new Date(Date.now() - 15_000).toISOString(), last_backlog: 0 },
    { id: 'gw-2', station_id: STATIONS[2].id, gateway_code: 'GW-COP-0001', role: 'primary', version: '0.1.0', last_seen_at: new Date(Date.now() - 40_000).toISOString(), last_backlog: 3 },
  ],
  'api-clients': [{ id: 'ac-1', name: 'ERB data exchange (demo)', organisation: 'Energy Regulation Board', key_prefix: 'erbdemo1', scopes: ['stations:read', 'stock:read', 'sales:read', 'prices:read', 'alerts:read'], province_id: null, company_id: null, rate_limit_rpm: 600, is_active: true }],
  'audit-log': [
    { id: 3, occurred_at: new Date(Date.now() - 600_000).toISOString(), actor_type: 'user', actor_id: 'u-owner', action: 'station.prices_set', entity: 'station', entity_id: STATIONS[0].id, details: { prices: [{ pts_grade_id: 1, price: 31.85 }] } },
    { id: 2, occurred_at: new Date(Date.now() - 3600_000).toISOString(), actor_type: 'user', actor_id: 'u-erb', action: 'regulator.export', entity: 'export', entity_id: null, details: { format: 'csv' } },
    { id: 1, occurred_at: new Date(Date.now() - 7200_000).toISOString(), actor_type: 'user', actor_id: 'u-admin', action: 'auth.login', entity: 'user', entity_id: 'u-admin', details: { mfa: false } },
  ],
  webhooks: [{ id: 'wh-1', api_client_id: 'ac-1', url: 'https://erb.example.gov.zm/fms/webhook', events: ['daily_summary', 'critical_alert'], is_active: true }],
};
const randKey = (prefix: string) => `${prefix}.${Array.from({ length: 32 }, () => 'abcdefghijkmnpqrstuvwxyz23456789'[Math.floor(Math.random() * 32)]).join('')}`;

// ------------------------------------------------- station performance ----
// A small port of services/cloud/fms_cloud/core/routes/performance.py over deterministic figures.
const PERF_WEIGHTS: Record<string, Record<string, number>> = {
  erb: { sales_volume: 0.3, stock_accuracy: 0.25, uptime: 0.2, price_compliance: 0.25 },
  zra: { fiscal_compliance: 0.6, revenue: 0.4 },
  operator: { sales_volume: 0.2, revenue: 0.15, growth: 0.2, stock_accuracy: 0.25, cash_accuracy: 0.2 },
};
const PERF_METRICS = [
  ['sales_volume', 'Sales volume', 'L', 'percentile rank within the compared stations'],
  ['revenue', 'Revenue', 'ZMW', 'percentile rank within the compared stations'],
  ['growth', 'Growth', '%', 'percentile rank of litres vs the previous period of equal length'],
  ['stock_accuracy', 'Stock accuracy', '%', '100 at 0 % absolute book variance, 0 at 2 % or more'],
  ['fiscal_compliance', 'Fiscal compliance', '%', 'share of sales signed by ZRA (or exempt)'],
  ['uptime', 'Uptime', '%', 'share of clock hours the controller or gateway reported'],
  ['price_compliance', 'Price compliance', '%', '100 minus the % of litres sold above the ERB cap; at most 50 while a pump price is above the cap'],
  ['alert_load', 'Alert load', 'per 1,000 L', '100 with no critical alerts, 0 at 1 per 1,000 L or more'],
  ['delivery_accuracy', 'Delivery accuracy', '%', '100 when received = invoiced, 0 at 2 % difference or more'],
  ['cash_accuracy', 'Cash accuracy', '%', '100 when declared takings = recorded sales, 0 at 2 % difference or more'],
].map(([key, label, unit, scoring]) => ({ key, label, unit, scoring }));

function percentiles(vals: Map<string, number | null>): Map<string, number | null> {
  const present = [...vals].filter(([, v]) => v != null).sort((a, b) => (a[1] as number) - (b[1] as number));
  const out = new Map<string, number | null>([...vals].filter(([, v]) => v == null).map(([k]) => [k, null]));
  present.forEach(([k, v], i) => {
    const same = present.map(([, x], j) => (x === v ? j : -1)).filter((j) => j >= 0);
    const mean = same.reduce((a, b) => a + b, 0) / same.length;
    out.set(k, present.length === 1 ? 100 : (100 * mean) / (present.length - 1));
    void i;
  });
  return out;
}
const bandScore = (pct: number | null, zeroAt: number) => (pct == null ? null : Math.max(0, 100 * (1 - Math.abs(pct) / zeroAt)));

function performanceFor(user: User, url: URL) {
  const period = (url.searchParams.get('period') ?? '7d') as 'today' | '7d' | '30d' | 'custom';
  let days = period === 'today' ? 1 : period === '30d' ? 30 : 7;
  let from = isoDate(dayStart(-(days - 1)));
  let to = isoDate(dayStart(0));
  if (period === 'custom') {
    const f = url.searchParams.get('from');
    const t = url.searchParams.get('to');
    if (!f || !t) return err(400, 'validation_error', 'from and to are required for period=custom');
    from = f;
    to = t;
    days = Math.round((Date.parse(t) - Date.parse(f)) / DAY) + 1;
  }
  const lensParam = url.searchParams.get('lens');
  const lens = user.role === 'platform_admin' && lensParam ? lensParam : user.role.startsWith('erb') ? 'erb' : user.role === 'zra_auditor' ? 'zra' : 'operator';
  const showCash = ['owner', 'manager', 'platform_admin'].includes(user.role);
  const canCompany = ['erb_national', 'zra_auditor', 'platform_admin'].includes(user.role);
  let cohort = user.role === 'manager' ? STATIONS.filter((s) => s.company_id === user.company_id) : visibleStations(user);
  const prov = user.role === 'erb_provincial' ? null : url.searchParams.get('province_id');
  if (prov) cohort = cohort.filter((s) => s.province_id === Number(prov));
  const comp = canCompany ? url.searchParams.get('company_id') : null;
  if (comp) cohort = cohort.filter((s) => s.company_id === comp);
  const managed = new Set(MANAGER_STATIONS[user.id] ?? []);

  const raw = cohort.map((s) => {
    const r = r01(Number(s.id.slice(-4)) * 97 + days);
    const vol = round((4000 + r() * 9000) * days, 0);
    const prevVol = round(vol * (0.75 + r() * 0.5), 0);
    const off = s.connectivity === 'offline';
    const m: Record<string, number | null> = {
      sales_volume_l: vol, sales_amount: round(vol * 31.6), tx_count: Math.round(vol / 28), prev_sales_volume_l: prevVol,
      growth_pct: round((100 * (vol - prevVol)) / prevVol), abs_variance_pct: round(r() * 1.6, 3),
      fiscal_signed_pct: round(off ? 88 + r() * 8 : 97 + r() * 3), fiscal_failed: Math.round(r() * 6), fiscal_unsigned: off ? Math.round(r() * 30) : 0,
      uptime_pct: round(off ? 55 + r() * 20 : s.connectivity === 'degraded' ? 85 + r() * 8 : 96 + r() * 4, 1),
      over_cap_volume_pct: r() < 0.15 ? round(r() * 8) : 0, price_violations_now: 0, critical_alerts: Math.round(r() * 3),
      critical_alerts_per_kl: null, delivery_variance_pct: round(r() * 1.2), deliveries_checked: Math.round(1 + r() * days),
    };
    m.critical_alerts_per_kl = round((m.critical_alerts as number) / (vol / 1000), 3);
    if (showCash) Object.assign(m, { cash_diff_pct: round(r() * 1.5), cash_diff_abs: round(r() * 900), shifts_closed: days * 3 });
    return { s, m };
  });
  const pv = percentiles(new Map(raw.map(({ s, m }) => [s.id, m.sales_volume_l])));
  const pr = percentiles(new Map(raw.map(({ s, m }) => [s.id, m.sales_amount])));
  const pg = percentiles(new Map(raw.map(({ s, m }) => [s.id, m.growth_pct])));
  const weights = PERF_WEIGHTS[lens];
  const keys = PERF_METRICS.map((x) => x.key).filter((k) => showCash || k !== 'cash_accuracy');
  const items = raw.map(({ s, m }) => {
    const sc: Record<string, number | null> = {
      sales_volume: pv.get(s.id)!, revenue: pr.get(s.id)!, growth: pg.get(s.id)!,
      stock_accuracy: bandScore(m.abs_variance_pct, 2), fiscal_compliance: m.fiscal_signed_pct, uptime: m.uptime_pct,
      price_compliance: 100 - (m.over_cap_volume_pct as number), alert_load: bandScore(m.critical_alerts_per_kl, 1),
      delivery_accuracy: bandScore(m.delivery_variance_pct, 2), cash_accuracy: bandScore(m.cash_diff_pct ?? null, 2),
    };
    const used = Object.entries(weights).filter(([k]) => sc[k] != null);
    const tot = used.reduce((a, [, w]) => a + w, 0);
    const score = tot ? used.reduce((a, [k, w]) => a + (sc[k] as number) * w, 0) / tot : null;
    const masked = user.role === 'manager' && !managed.has(s.id);
    return {
      rank: 0, station_id: masked ? null : s.id, code: masked ? null : s.code, name: masked ? null : s.name,
      province_id: masked ? null : s.province_id, province_name: masked ? null : s.province_name,
      company_id: s.company_id, company_name: s.company_name, masked, score: score == null ? null : round(score, 1), coverage: round(tot),
      metrics: masked ? {} : m, scores: masked ? {} : Object.fromEntries(keys.map((k) => [k, sc[k] == null ? null : round(sc[k] as number, 1)])),
    };
  });
  items.sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
  items.forEach((it, i) => (it.rank = i > 0 && items[i - 1].score === it.score ? items[i - 1].rank : i + 1));
  const n = Math.min(Number(url.searchParams.get('n') ?? 3), items.length);
  return HttpResponse.json({
    lens,
    period: { key: period, from, to, days, previous_from: isoDate(Date.parse(from) - days * DAY), previous_to: isoDate(Date.parse(from) - DAY) },
    scope: {
      province_id: user.role === 'erb_provincial' ? user.province_id : prov ? Number(prov) : null,
      company_id: ['owner', 'manager'].includes(user.role) ? user.company_id : comp,
      can_filter_province: user.role !== 'erb_provincial', can_filter_company: canCompany,
    },
    weights: Object.entries(weights).map(([metric, weight]) => ({ metric, weight })),
    metrics: PERF_METRICS.filter((x) => keys.includes(x.key)),
    total: items.length, items, top: items.slice(0, n), bottom: items.slice(Math.max(n, items.length - n)),
  });
}

// ------------------------------------------------------------ handlers ----
export const handlers = [
  http.post(`${A}/auth/login`, async ({ request }) => {
    await delay(LAT);
    const body = (await request.json()) as { email?: string; password?: string };
    const u = USERS.find((x) => x.email.toLowerCase() === String(body.email ?? '').toLowerCase());
    if (!u || u.password !== body.password) return err(401, 'invalid_credentials', 'Invalid email or password');
    return HttpResponse.json(issue(pub(u)));
  }),
  http.post(`${A}/auth/refresh`, async ({ request }) => {
    const body = (await request.json()) as { refresh_token?: string };
    // Mock state lives in page memory, so after a reload fall back to the user id embedded in the token.
    const rt = String(body.refresh_token);
    const uid = refreshTokens.get(rt) ?? (/^mock-refresh\.([^.]+)\./.exec(rt)?.[1] ?? null);
    const u = USERS.find((x) => x.id === uid);
    if (!u) return err(401, 'invalid_refresh', 'Refresh token invalid or expired');
    refreshTokens.delete(String(body.refresh_token)); // rotate
    return HttpResponse.json(issue(pub(u)));
  }),
  http.post(`${A}/auth/logout`, async ({ request }) => {
    const tok = (request.headers.get('authorization') ?? '').replace(/^Bearer\s+/i, '');
    sessions.delete(tok);
    return HttpResponse.json({ success: true });
  }),
  http.get(`${A}/me`, guard(null, ({ user }) => HttpResponse.json({ ...user, mfa_enabled: mfaUsers.has(user.id), avatar_version: avatars.get(user.id)?.version ?? null }))),
  // Profile picture, kept in memory for the session.
  http.put(`${A}/me/avatar`, guard(null, async ({ user, request }) => {
    const b = (await request.json()) as { data?: string };
    const m = /^data:(image\/(?:jpeg|png|webp));base64,(.+)$/.exec(b.data ?? '');
    if (!m) return err(400, 'unsupported_type', 'the picture must be a JPEG, PNG or WebP image');
    const bytes = Uint8Array.from(atob(m[2]), (c) => c.charCodeAt(0));
    const version = Date.now();
    avatars.set(user.id, { type: m[1], bytes, version });
    return HttpResponse.json({ avatar_version: version });
  })),
  http.get(`${A}/me/avatar`, guard(null, ({ user }) => {
    const a = avatars.get(user.id);
    if (!a) return err(404, 'not_found', 'profile picture not found');
    return new HttpResponse(a.bytes, { headers: { 'Content-Type': a.type } });
  })),
  http.delete(`${A}/me/avatar`, guard(null, ({ user }) => {
    avatars.delete(user.id);
    return HttpResponse.json({ success: true });
  })),
  // Station ZRA device (cmc_key is kept but never returned).
  http.get(`${A}/stations/:id/fiscal-device`, guard(['platform_admin', 'owner', 'manager', 'zra_auditor'], ({ user, params }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    return HttpResponse.json(fiscalDevice(s));
  })),
  http.put(`${A}/stations/:id/fiscal-device`, guard(['platform_admin'], async ({ user, params, request }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    const b = (await request.json()) as { base_url?: string; device_serial?: string; cmc_key?: string | null };
    if (!/^https?:\/\/\S+$/.test(b.base_url ?? '') || !b.device_serial) return err(400, 'validation_error', 'base_url and device_serial are required');
    const prev = vsdcDevices.get(s.id);
    vsdcDevices.set(s.id, {
      base_url: b.base_url!.replace(/\/+$/, ''),
      device_serial: b.device_serial,
      cmc_key: 'cmc_key' in b ? (b.cmc_key ?? null) : (prev?.cmc_key ?? null),
      updated_at: new Date().toISOString(),
    });
    return HttpResponse.json(fiscalDevice(s));
  })),
  http.delete(`${A}/stations/:id/fiscal-device`, guard(['platform_admin'], ({ user, params }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    vsdcDevices.delete(s.id);
    return HttpResponse.json(fiscalDevice(s));
  })),
  // Mock TOTP: any enrolment accepts the code 123456.
  http.post(`${A}/auth/mfa/enroll`, guard(REG, ({ user }) => HttpResponse.json({ secret: 'JBSWY3DPEHPK3PXP', otpauth_url: `otpauth://totp/FMS%20Zambia:${encodeURIComponent(user.email)}?secret=JBSWY3DPEHPK3PXP&issuer=FMS%20Zambia` }))),
  http.post(`${A}/auth/mfa/verify`, guard(REG, async ({ user, request }) => {
    const b = (await request.json()) as { code?: string };
    if (b.code !== '123456') return err(400, 'invalid_mfa_code', 'invalid TOTP code');
    mfaUsers.add(user.id);
    return HttpResponse.json({ mfa_enabled: true });
  })),
  http.post(`${A}/auth/mfa/disable`, guard(REG, async ({ user, request }) => {
    const b = (await request.json()) as { code?: string };
    if (b.code !== '123456') return err(400, 'invalid_mfa_code', 'invalid TOTP code');
    mfaUsers.delete(user.id);
    return HttpResponse.json({ mfa_enabled: false });
  })),
  http.get(`${A}/stream`, () => err(404, 'not_found', 'SSE not available in mock mode')),

  // ---- owner / manager ----
  http.get(`${A}/dashboard/overview`, guard(OWN, ({ user }) => {
    const st = visibleStations(user);
    const sod = dayStart(0);
    let vol = 0, amt = 0, n = 0;
    const byP: Record<string, { v: number; a: number }> = {};
    for (const s of st) for (const t of transactionsFor(s.id)) {
      if (new Date(t.ended_at).getTime() < sod) break;
      vol += t.volume_l; amt += t.amount; n++;
      byP[t.product_code] = { v: (byP[t.product_code]?.v ?? 0) + t.volume_l, a: (byP[t.product_code]?.a ?? 0) + t.amount };
    }
    const agg = productAgg(st);
    const low = st.flatMap((s) => tanksFor(s.id).filter((t) => (t.fill_pct ?? 100) < 20).map((t) => ({ station_id: s.id, station_name: s.name, tank_no: t.tank_no, product_code: t.product_code, product_volume_l: t.product_volume_l!, capacity_l: t.capacity_l, fill_pct: t.fill_pct! })));
    const ids = new Set(st.map((s) => s.id));
    const open = ALERTS.filter((a) => ids.has(a.station_id) && !a.acknowledged_at);
    const res: DashboardOverview = {
      stations_total: st.length, stations_online: st.filter((s) => s.connectivity === 'online').length, stations_offline: st.filter((s) => s.connectivity === 'offline').length,
      sales_today: { volume_l: round(vol, 1), amount: round(amt), tx_count: n },
      by_product: agg.map((p) => ({ product_code: p.product_code, sales_today_l: round(byP[p.product_code]?.v ?? 0, 1), sales_today_amount: round(byP[p.product_code]?.a ?? 0), stock_l: p.stock_l, capacity_l: p.capacity_l })),
      low_stock_tanks: low,
      open_alerts: { critical: open.filter((a) => a.severity === 'critical').length, warning: open.filter((a) => a.severity === 'warning').length },
    };
    return HttpResponse.json(res);
  })),
  http.get(`${A}/stations`, guard(null, ({ user, url }) => {
    const q = (url.searchParams.get('q') ?? '').toLowerCase();
    const p = url.searchParams.get('province_id');
    const c = url.searchParams.get('company_id');
    const items = (user.role === 'zra_auditor' ? STATIONS : visibleStations(user))
      .filter((s) => !q || `${s.name} ${s.code} ${s.town}`.toLowerCase().includes(q))
      .filter((s) => !p || s.province_id === Number(p))
      .filter((s) => !c || s.company_id === c)
      .map(({ connection_mode: _m, erb_licence_no: _e, zra_branch_id: _z, ...s }) => s);
    return HttpResponse.json({ items, next_cursor: null });
  })),
  http.get(`${A}/stations/:id`, guard(null, ({ user, params }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    const idx = STATIONS.indexOf(s);
    return HttpResponse.json({
      ...s, tanks: tanksFor(s.id),
      fuel_grades: GRADES(idx).map(({ station_id: _s, ...g }) => {
        const cap = CAPS.filter((c) => c.product_code === g.product_code && (c.province_id === s.province_id || c.province_id == null)).sort((a, b) => (b.province_id ?? 0) - (a.province_id ?? 0))[0];
        return { ...g, erb_cap: cap?.price ?? null };
      }),
      nozzles: (admin.nozzles as { station_id: string }[]).filter((n) => n.station_id === s.id),
      health: { controller_last_seen_at: s.controller_last_seen_at, gateway_last_seen_at: s.connection_mode === 'edge' ? s.controller_last_seen_at : null, gateway_backlog: idx === 3 ? 214 : 0, connectivity: s.connectivity },
    });
  })),
  http.get(`${A}/stations/:id/tanks`, guard(null, ({ user, params }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    return HttpResponse.json(tanksFor(s.id));
  })),
  http.get(`${A}/stations/:id/pumps`, guard(null, ({ user, params }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    const idx = STATIONS.indexOf(s);
    const grades = GRADES(idx);
    const tanks = tanksFor(s.id);
    const today = dayStart(0);
    const pumps = new Map<number, { pump_no: number; configured: boolean; last_sale_at: string | null; today_volume_l: number; today_amount: number; today_tx: number; nozzles: Map<number, Record<string, unknown>> }>();
    // Oldest first, so the running totals end at the latest sale (totalisers start from a per-nozzle base).
    for (const t of [...transactionsFor(s.id)].reverse()) {
      const p = pumps.get(t.pump_no) ?? { pump_no: t.pump_no, configured: true, last_sale_at: null, today_volume_l: 0, today_amount: 0, today_tx: 0, nozzles: new Map() };
      pumps.set(t.pump_no, p);
      const g = grades.find((x) => x.pts_grade_id === t.nozzle_no);
      const n = p.nozzles.get(t.nozzle_no) ?? {
        nozzle_no: t.nozzle_no, configured: true, pts_grade_id: g?.pts_grade_id ?? null, grade_name: g?.name ?? null, product_code: t.product_code,
        tank_no: tanks.find((k) => k.product_code === t.product_code)?.tank_no ?? null, price: g?.price ?? t.price,
        total_volume_l: 250000 * t.pump_no + 100000 * t.nozzle_no, total_amount: (250000 * t.pump_no + 100000 * t.nozzle_no) * t.price,
        last_sale_at: null, today_volume_l: 0, today_amount: 0, today_tx: 0,
      };
      p.nozzles.set(t.nozzle_no, n);
      n.total_volume_l = round((n.total_volume_l as number) + t.volume_l, 3);
      n.total_amount = round((n.total_amount as number) + t.amount, 2);
      n.last_sale_at = t.ended_at;
      p.last_sale_at = t.ended_at > (p.last_sale_at ?? '') ? t.ended_at : p.last_sale_at;
      if (new Date(t.ended_at).getTime() >= today) {
        n.today_volume_l = round((n.today_volume_l as number) + t.volume_l, 3);
        n.today_amount = round((n.today_amount as number) + t.amount, 2);
        n.today_tx = (n.today_tx as number) + 1;
        p.today_volume_l = round(p.today_volume_l + t.volume_l, 3);
        p.today_amount = round(p.today_amount + t.amount, 2);
        p.today_tx += 1;
      }
    }
    // Live pump state: unknown when the station is not reporting; pump 2 shown offline for demo purposes.
    const statusOf = (no: number) => (s.connectivity !== 'online' ? 'unknown' : no === 2 ? 'offline' : 'idle');
    return HttpResponse.json([...pumps.values()].sort((a, b) => a.pump_no - b.pump_no).map((p) => ({
      ...p, status: statusOf(p.pump_no), status_at: s.controller_last_seen_at ?? null, nozzles: [...p.nozzles.values()],
    })));
  })),
  http.get(`${A}/stations/:id/transactions`, guard(null, ({ user, params, url }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    const pump = url.searchParams.get('pump_no');
    const limit = Math.min(500, Number(url.searchParams.get('limit') ?? 50));
    const offset = Number(url.searchParams.get('cursor') ?? 0);
    const all = transactionsFor(s.id).filter((t) => inRange(t.ended_at, url.searchParams.get('from'), url.searchParams.get('to')) && (!pump || t.pump_no === Number(pump)));
    const items = all.slice(offset, offset + limit);
    return HttpResponse.json({ items, next_cursor: offset + limit < all.length ? String(offset + limit) : null });
  })),
  http.get(`${A}/stations/:id/sales/summary`, guard(null, ({ user, params, url }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    const group = url.searchParams.get('group') ?? 'day';
    const m = new Map<string, { bucket: string; product_code: string | null; pump_no?: number; volume_l: number; amount: number; tx_count: number }>();
    for (const t of transactionsFor(s.id)) {
      if (!inRange(t.ended_at, url.searchParams.get('from'), url.searchParams.get('to'))) continue;
      const lt = new Date(new Date(t.ended_at).getTime() + 2 * 3600_000);
      let bucket: string, key: string;
      let pc: string | null = t.product_code;
      let pump: number | undefined;
      if (group === 'hour') { bucket = new Date(Math.floor(lt.getTime() / 3600_000) * 3600_000 - 2 * 3600_000).toISOString(); key = `${bucket}|${pc}`; }
      else if (group === 'product') { bucket = t.product_code; key = bucket; }
      else if (group === 'pump') { pump = t.pump_no; bucket = String(t.pump_no); key = `${bucket}|${pc}`; }
      else { bucket = lt.toISOString().slice(0, 10); key = `${bucket}|${pc}`; }
      if (group === 'product') pc = t.product_code;
      const cur = m.get(key) ?? { bucket, product_code: pc, ...(pump ? { pump_no: pump } : {}), volume_l: 0, amount: 0, tx_count: 0 };
      cur.volume_l = round(cur.volume_l + t.volume_l, 2);
      cur.amount = round(cur.amount + t.amount, 2);
      cur.tx_count++;
      m.set(key, cur);
    }
    return HttpResponse.json([...m.values()]);
  })),
  http.get(`${A}/stations/:id/deliveries`, guard(null, ({ user, params, url }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    const items = deliveriesFor(s.id).filter((d) => inRange(d.ended_at, url.searchParams.get('from'), url.searchParams.get('to'))).map((d) => ({ ...d, ...(deliveryEdits.get(String(d.id)) ?? {}) }));
    return HttpResponse.json({ items, next_cursor: null });
  })),
  http.patch(`${A}/deliveries/:id`, guard(['owner', 'manager', 'operator', 'platform_admin'], async ({ request, params }) => {
    const body = (await request.json()) as Record<string, unknown>;
    deliveryEdits.set(String(params.id), body);
    return HttpResponse.json({ id: params.id, ...body });
  })),
  http.get(`${A}/stations/:id/shifts`, guard(['owner', 'manager', 'operator', 'platform_admin'], ({ user, params }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    return HttpResponse.json(shiftsFor(s.id));
  })),
  http.get(`${A}/stations/:id/attendants`, guard(['owner', 'manager', 'operator', 'platform_admin'], ({ user, params }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    const row = (attendant: string, named: boolean, tx: number, amount: number, mm: number, card: number, cash: number) => ({
      attendant, named, tx_count: tx, volume_l: Math.round((amount / 31.85) * 1000) / 1000, amount,
      tagged_cash: cash, tagged_mobile_money: mm, tagged_card: card, untagged: Math.round((amount - mm - card - cash) * 100) / 100,
      first_sale_at: new Date(dayStart(0) + 6 * 3600_000).toISOString(), last_sale_at: new Date(dayStart(0) + 17 * 3600_000).toISOString(),
    });
    return HttpResponse.json([
      row('Mary Phiri', true, 41, 15820, 4500, 1500, 0),
      row('PTS-2 user 3', false, 33, 12455.25, 2100, 0, 300),
      row('Unidentified', false, 9, 3210, 0, 0, 0),
    ]);
  })),
  http.get(`${A}/stations/:id/reconciliation`, guard(null, ({ user, params, url }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    return HttpResponse.json({ items: reconFor(s.id, url.searchParams.get('from') ?? isoDate(dayStart(-13)), url.searchParams.get('to') ?? isoDate(dayStart(0))), next_cursor: null });
  })),
  http.put(`${A}/stations/:id/prices`, guard(['owner', 'platform_admin'], async ({ request, params, user }) => {
    const s = stationOr404(user, String(params.id));
    if (!s) return err(404, 'not_found', 'Station not found');
    const body = (await request.json()) as { prices: { pts_grade_id: number; price: number }[] };
    const grades = GRADES(STATIONS.indexOf(s));
    for (const p of body.prices ?? []) {
      const g = grades.find((x) => x.pts_grade_id === p.pts_grade_id);
      if (!g) return err(400, 'unknown_grade', `Unknown fuel grade ${p.pts_grade_id}`);
      const cap = CAPS.filter((c) => c.product_code === g.product_code && (c.province_id === s.province_id || c.province_id == null)).sort((a, b) => (b.province_id ?? 0) - (a.province_id ?? 0))[0];
      if (cap && p.price > cap.price) return err(422, 'price_above_cap', `${g.name}: K ${p.price.toFixed(2)} exceeds the ERB cap of K ${cap.price.toFixed(2)} for ${s.province_name}`);
    }
    const effective_at = (body as { effective_at?: string }).effective_at ?? new Date().toISOString();
    return HttpResponse.json({ station_id: s.id, effective_at, command_id: `cmd-${Date.now()}`, command_status: 'queued', prices: body.prices });
  })),

  http.get(`${A}/alerts`, guard(null, ({ user, url }) => {
    const ids = new Set(visibleStations(user).map((s) => s.id));
    const sid = url.searchParams.get('station_id');
    const status = url.searchParams.get('status') ?? 'open';
    const sev = url.searchParams.get('severity');
    const items = ALERTS.filter((a) => ids.has(a.station_id) && (!sid || a.station_id === sid) && (status === 'all' || (status === 'acknowledged' ? !!a.acknowledged_at : status === 'resolved' ? !a.acknowledged_at && !!a.resolved_at : !a.acknowledged_at && !a.resolved_at)) && (!sev || a.severity === sev));
    return HttpResponse.json({ items, next_cursor: null });
  })),
  http.post(`${A}/alerts/:id/ack`, guard(OWN, ({ params, user }) => {
    const a = ALERTS.find((x) => String(x.id) === String(params.id));
    if (!a) return err(404, 'not_found', 'Alert not found');
    a.acknowledged_at = new Date().toISOString();
    return HttpResponse.json({ ...a, acknowledged_by: user.id });
  })),
  http.get(`${A}/fiscal/receipts`, guard(['zra_auditor', 'platform_admin', 'owner', 'manager', 'operator'], ({ url, user }) => {
    const sid = url.searchParams.get('station_id');
    const status = url.searchParams.get('status');
    const st = (user.role === 'zra_auditor' ? STATIONS : visibleStations(user)).filter((s) => !sid || s.id === sid);
    const items = st.flatMap((s) => receiptsFor(s.id))
      .filter((r) => inRange(r.tx_ended_at, url.searchParams.get('from'), url.searchParams.get('to')) && (!status || r.status === status))
      .sort((a, b) => b.tx_ended_at.localeCompare(a.tx_ended_at))
      .slice(0, 500);
    return HttpResponse.json({ items, next_cursor: null });
  })),
  http.get(`${A}/fiscal/receipts/summary`, guard(['zra_auditor', 'platform_admin', 'owner', 'manager', 'operator'], ({ url, user }) => {
    const sid = url.searchParams.get('station_id');
    const status = url.searchParams.get('status');
    const st = (user.role === 'zra_auditor' ? STATIONS : visibleStations(user)).filter((s) => !sid || s.id === sid);
    const all = st.flatMap((s) => receiptsFor(s.id))
      .filter((r) => inRange(r.tx_ended_at, url.searchParams.get('from'), url.searchParams.get('to')) && (!status || r.status === status));
    const n = (x: string) => all.filter((r) => r.status === x).length;
    return HttpResponse.json({ total: all.length, pending: n('pending'), signed: n('signed'), printed: n('printed'), failed: n('failed') });
  })),
  http.post(`${A}/fiscal/receipts/:id/reprint`, guard(['platform_admin', 'owner', 'manager', 'operator'], () =>
    HttpResponse.json({ command_id: `cmd-${Date.now()}`, status: 'queued', requested_at: new Date().toISOString() }))),

  // ---- regulator ----
  http.get(`${A}/performance/stations`, guard(['owner', 'manager', 'platform_admin', 'erb_national', 'erb_provincial', 'zra_auditor'], ({ user, url }) => performanceFor(user, url))),
  http.get(`${A}/regulator/overview`, guard(REG, ({ user, url }) => {
    const p = scopedProvince(user, url);
    const st = STATIONS.filter((s) => !p || s.province_id === p);
    const ids = new Set(st.map((s) => s.id));
    return HttpResponse.json({
      by_product: productAgg(st),
      stations: { total: st.length, online: st.filter((s) => s.connectivity === 'online').length, offline: st.filter((s) => s.connectivity === 'offline').length },
      alerts_open: ALERTS.filter((a) => ids.has(a.station_id) && !a.acknowledged_at).length,
    });
  })),
  http.get(`${A}/regulator/provinces`, guard(REG, ({ user }) => {
    return HttpResponse.json(
      PROVINCES.filter((p) => user.role !== 'erb_provincial' || p.id === user.province_id).map((p) => {
        const st = STATIONS.filter((s) => s.province_id === p.id);
        return { province_id: p.id, province_name: p.name, stations: st.length, online: st.filter((s) => s.connectivity === 'online').length, by_product: productAgg(st) };
      }),
    );
  })),
  http.get(`${A}/regulator/provinces/:id/stations`, guard(REG, ({ user, params }) => {
    const pid = Number(params.id);
    if (user.role === 'erb_provincial' && user.province_id !== pid) return err(403, 'forbidden', 'Outside your province');
    return HttpResponse.json(
      STATIONS.filter((s) => s.province_id === pid).map((s) => {
        const tanks = tanksFor(s.id);
        const prods = [...new Set(tanks.map((t) => t.product_code))];
        return {
          station_id: s.id, code: s.code, name: s.name, company_name: s.company_name, connectivity: s.connectivity,
          stock: prods.map((pc) => ({ product_code: pc, stock_l: round(tanks.filter((t) => t.product_code === pc).reduce((a, t) => a + (t.product_volume_l ?? 0), 0), 0), capacity_l: tanks.filter((t) => t.product_code === pc).reduce((a, t) => a + t.capacity_l, 0) })),
          last_price: GRADES(STATIONS.indexOf(s)).map((g) => ({ product_code: g.product_code, price: g.price })),
        };
      }),
    );
  })),
  http.get(`${A}/regulator/sales/daily`, guard(REG, ({ user, url }) => {
    const from = url.searchParams.get('from') ?? isoDate(dayStart(-29));
    const to = url.searchParams.get('to') ?? isoDate(dayStart(0));
    return HttpResponse.json({ items: dailyRows(scopedProvince(user, url), url.searchParams.get('product_code'), from, to), next_cursor: null });
  })),
  http.get(`${A}/regulator/compliance`, guard(REG, ({ user, url }) => {
    const p = scopedProvince(user, url);
    const st = STATIONS.filter((s) => !p || s.province_id === p);
    const pv = st.flatMap((s) => GRADES(STATIONS.indexOf(s)).flatMap((g) => {
      const cap = CAPS.filter((c) => c.product_code === g.product_code && (c.province_id == null || c.province_id === s.province_id)).sort((a, b) => (b.province_id ?? 0) - (a.province_id ?? 0))[0];
      return cap && g.price > cap.price ? [{ station_id: s.id, station_code: s.code, station_name: s.name, product_code: g.product_code, price: g.price, cap_price: cap.price, excess_zmw: round(g.price - cap.price), observed_at: new Date().toISOString() }] : [];
    }));
    const off = st.filter((s) => s.connectivity === 'offline').map((s) => ({ station_id: s.id, station_code: s.code, station_name: s.name, province_id: s.province_id, last_seen_at: s.controller_last_seen_at, hours_offline: round((Date.now() - new Date(s.controller_last_seen_at!).getTime()) / 3600_000, 1) }));
    const va = st.flatMap((s) => reconFor(s.id, isoDate(dayStart(-13)), isoDate(dayStart(0))).filter((r) => r.variance_l != null && r.sales_volume_l > 0 && Math.abs(r.variance_l / r.sales_volume_l) > 0.01).map((r) => ({ station_id: s.id, station_code: s.code, station_name: s.name, business_date: r.business_date, product_code: r.product_code, variance_l: r.variance_l, variance_pct: round((r.variance_l! / r.sales_volume_l) * 100, 2) })));
    const ff = st.map((s) => {
      const rc = receiptsFor(s.id).filter((r) => new Date(r.tx_ended_at).getTime() > Date.now() - DAY);
      return { station_id: s.id, station_code: s.code, station_name: s.name, failed: rc.filter((r) => r.status === 'failed').length, pending_over_1h: rc.filter((r) => r.status === 'pending' && new Date(r.tx_ended_at).getTime() < Date.now() - 3600_000).length, last_error: rc.find((r) => r.last_error)?.last_error ?? null };
    }).filter((x) => x.failed > 0);
    const limit = Number(url.searchParams.get('limit') ?? 200);
    const counts = { price_violations: pv.length, offline_stations: off.length, variance_anomalies: va.length, fiscal_failures: ff.length };
    return HttpResponse.json({ price_violations: pv.slice(0, limit), offline_stations: off.slice(0, limit), variance_anomalies: va.slice(0, limit), fiscal_failures: ff.slice(0, limit), counts });
  })),
  http.get(`${A}/regulator/stock`, guard(REG, ({ user, url }) => {
    const p = scopedProvince(user, url);
    return HttpResponse.json({ next_cursor: null, items: PROVINCES.filter((x) => !p || x.id === p).flatMap((pr) => productAgg(STATIONS.filter((s) => s.province_id === pr.id)).map((a) => ({ province_id: pr.id, province_name: pr.name, product_code: a.product_code, capacity_l: a.capacity_l, product_volume_l: a.stock_l }))) });
  })),
  http.get(`${A}/regulator/prices`, guard(null, () => HttpResponse.json({ items: CAPS, next_cursor: null }))),
  http.post(`${A}/regulator/prices`, guard(['erb_national'], async ({ request }) => {
    const b = (await request.json()) as { product_code: string; province_id: number | null; price: number; effective_at: string };
    if (!(b.price > 0)) return err(400, 'invalid_price', 'Price must be positive');
    const existing = CAPS.findIndex((c) => c.product_code === b.product_code && c.province_id === b.province_id);
    const row = { id: Date.now(), ...b, effective_at: b.effective_at ?? new Date().toISOString() };
    if (existing >= 0) CAPS.splice(existing, 1, row);
    else CAPS.push(row);
    return HttpResponse.json(row, { status: 201 });
  })),
  http.get(`${A}/regulator/export`, guard(REG, ({ user, url }) => {
    const p = scopedProvince(user, url);
    const date = url.searchParams.get('date') ?? isoDate(dayStart(-1));
    const rows = STATIONS.filter((s) => !p || s.province_id === p).flatMap((s) => reconFor(s.id, date, date).map((r) => ({ business_date: date, station_code: s.code, station_name: s.name, province: s.province_name, company: s.company_name, product_code: r.product_code, opening_stock_l: r.opening_stock_l, deliveries_l: r.deliveries_l, sales_volume_l: r.sales_volume_l, sales_amount: r.sales_amount, closing_stock_l: r.closing_stock_l, variance_l: r.variance_l, avg_price: r.avg_price })));
    if (url.searchParams.get('format') === 'json') return HttpResponse.json({ date, province_id: p, rows });
    const cols = Object.keys(rows[0] ?? { business_date: '' });
    const csv = [cols.join(','), ...rows.map((r) => cols.map((c) => JSON.stringify((r as Record<string, unknown>)[c] ?? '')).join(','))].join('\r\n');
    return new HttpResponse(csv, { headers: { 'Content-Type': 'text/csv', 'Content-Disposition': `attachment; filename="erb_${date}.csv"` } });
  })),

  // ---- analytics ----
  http.get(`${N}/forecast/demand`, guard(REG, ({ user, url }) => {
    const p = scopedProvince(user, url);
    const pc = url.searchParams.get('product_code') ?? 'PETROL';
    const h = Number(url.searchParams.get('horizon_days') ?? 14);
    const hist = new Map<string, number>();
    for (const r of dailyRows(p, pc, isoDate(dayStart(-60)), isoDate(dayStart(-1)))) hist.set(r.business_date, (hist.get(r.business_date) ?? 0) + r.sales_volume_l);
    const history = [...hist.entries()].sort().map(([date, value]) => ({ date, value }));
    const last7 = history.slice(-7).map((x) => x.value);
    const forecast = Array.from({ length: h }, (_, i) => {
      const v = last7[i % 7] ?? 0;
      const w = v * (0.06 + i * 0.008);
      return { date: isoDate(dayStart(i)), value: round(v, 0), lower: round(v - 1.64 * w, 0), upper: round(v + 1.64 * w, 0) };
    });
    return HttpResponse.json({ history, forecast, model: 'holt_winters_weekly', mape: 0.062 });
  })),
  http.get(`${N}/forecast/stockout`, guard(['erb_national', 'erb_provincial', 'platform_admin', 'owner', 'manager'], ({ user, url }) => {
    const p = scopedProvince(user, url);
    const pc = url.searchParams.get('product_code');
    const sid = url.searchParams.get('station_id');
    const st = (REG.includes(user.role) ? STATIONS : visibleStations(user)).filter((s) => (!p || s.province_id === p) && (!sid || s.id === sid));
    return HttpResponse.json(st.flatMap((s) => tanksFor(s.id).filter((t) => !pc || t.product_code === pc).map((t) => {
      const doc = t.days_of_cover ?? 0;
      return { station_id: s.id, station_name: s.name, product_code: t.product_code, stock_l: t.product_volume_l, avg_daily_sales_l: t.avg_daily_sales_l, days_of_cover: doc, predicted_stockout_date: isoDate(Date.now() + doc * DAY), risk: doc < 2 ? 'high' : doc < 5 ? 'medium' : 'low' };
    })));
  })),
  http.get(`${N}/reserve/national`, guard(REG, ({ user }) => {
    const st = user.role === 'erb_provincial' ? STATIONS.filter((s) => s.province_id === user.province_id) : STATIONS;
    const risk = (d: number | null) => (d == null ? 'low' : d < 7 ? 'high' : d < 15 ? 'medium' : 'low');
    // Include depot stock (data feed) so national cover is realistic.
    const depot: Record<string, number> = { PETROL: 9_800_000, DIESEL: 15_400_000, KEROSENE: 1_100_000 };
    const nationalDemand: Record<string, number> = { PETROL: 1_150_000, DIESEL: 1_620_000, KEROSENE: 95_000 };
    return HttpResponse.json({
      as_of: new Date().toISOString(),
      by_product: productAgg(st).map((a) => {
        const stock = a.stock_l + (user.role === 'erb_provincial' ? 0 : depot[a.product_code] ?? 0);
        const dem = user.role === 'erb_provincial' ? a.sales_24h_l : nationalDemand[a.product_code] ?? a.sales_24h_l;
        const doc = dem ? round(stock / dem, 1) : null;
        return {
          product_code: a.product_code, stock_l: round(stock, 0), capacity_l: a.capacity_l + (depot[a.product_code] ?? 0) * 1.6, avg_daily_demand_l: dem, days_of_cover: doc, risk: risk(doc),
          by_province: PROVINCES.map((pr) => {
            const pa = productAgg(STATIONS.filter((s) => s.province_id === pr.id)).find((x) => x.product_code === a.product_code);
            return pa ? { province_id: pr.id, province_name: pr.name, stock_l: pa.stock_l, avg_daily_demand_l: pa.sales_24h_l, days_of_cover: pa.days_of_cover, risk: risk(pa.days_of_cover) } : null;
          }).filter(Boolean),
        };
      }),
    });
  })),
  http.get(`${N}/anomalies`, guard(REG, ({ user, url }) => {
    const p = scopedProvince(user, url);
    const from = url.searchParams.get('from') ?? isoDate(dayStart(-29));
    const to = url.searchParams.get('to') ?? isoDate(dayStart(0));
    const out = STATIONS.filter((s) => !p || s.province_id === p).flatMap((s) => reconFor(s.id, from, to).filter((r) => r.variance_l != null && r.sales_volume_l > 0 && Math.abs(r.variance_l / r.sales_volume_l) > 0.009).map((r) => {
      const pct = (r.variance_l! / r.sales_volume_l) * 100;
      return { station_id: s.id, station_name: s.name, business_date: r.business_date, product_code: r.product_code, variance_l: r.variance_l, variance_pct: round(pct, 2), zscore: round(pct / 0.25, 2), kind: 'stock_loss' };
    }));
    out.push({ station_id: STATIONS[0].id, station_name: STATIONS[0].name, business_date: isoDate(dayStart(-1)), product_code: 'PETROL', variance_l: 14.2, variance_pct: null as unknown as number, zscore: null as unknown as number, kind: 'totalizer' });
    if (!p || p === 3) out.push({ station_id: STATIONS[6].id, station_name: STATIONS[6].name, business_date: isoDate(dayStart(0)), product_code: 'PETROL', variance_l: null as unknown as number, variance_pct: 0.78, zscore: 3.4, kind: 'price' });
    return HttpResponse.json(out);
  })),
  http.post(`${N}/pricing/simulate`, guard(REG, async ({ request }) => {
    const b = (await request.json()) as Record<string, number | string | undefined>;
    const density = b.product_code === 'DIESEL' ? 0.845 : b.product_code === 'KEROSENE' ? 0.8 : 0.745;
    const fx = Number(b.fx_rate ?? 27.1);
    const fob = (Number(b.fob_usd_per_mt ?? 780) * fx * density) / 1000;
    const freight = (Number(b.freight ?? 95) * fx * density) / 1000;
    const taxes = b.taxes != null ? Number(b.taxes) : 6.92;
    const margins = b.margins != null ? Number(b.margins) : 3.1;
    const breakdown = [
      { component: 'FOB product cost', zmw_per_l: round(fob) },
      { component: 'Freight & insurance', zmw_per_l: round(freight) },
      { component: 'Storage & handling', zmw_per_l: 0.62 },
      { component: 'Strategic reserve levy', zmw_per_l: 0.35 },
      { component: 'Taxes & duties', zmw_per_l: round(taxes) },
      { component: 'OMC & dealer margins', zmw_per_l: round(margins) },
    ];
    const total = round(breakdown.reduce((a, x) => a + x.zmw_per_l, 0));
    return HttpResponse.json({ indicative_price: total, breakdown, model: 'erb_cost_build_up_v1' });
  })),
  http.get(`${N}/models`, guard(REG, () => HttpResponse.json({ next_cursor: null, items: [
    { name: 'reserve_policy_v2', kind: 'python', version: '2.1.0', description: 'Ministry of Energy strategic reserve days-of-cover target model', example_inputs: { product_code: 'DIESEL', current_stock_l: 16200000, daily_demand_l: 1620000, lead_time_days: 21 } },
    { name: 'erb_price_forecast', kind: 'http', version: '0.4.2', description: 'MLflow-served monthly cap price forecast', example_inputs: { product_code: 'PETROL', brent_usd: 78.4, fx_rate: 27.1, months_ahead: 3 } },
  ] }))),
  http.post(`${N}/models/:name/predict`, guard(REG, async ({ request, params }) => {
    const b = (await request.json()) as { inputs?: Record<string, number> };
    const i = b.inputs ?? {};
    if (params.name === 'reserve_policy_v2') {
      const doc = Number(i.current_stock_l ?? 0) / Math.max(1, Number(i.daily_demand_l ?? 1));
      return HttpResponse.json({ outputs: { days_of_cover: round(doc, 1), target_days: 30, shortfall_l: round(Math.max(0, (30 - doc) * Number(i.daily_demand_l ?? 0)), 0), recommendation: doc < 30 ? 'Order additional imports' : 'Adequate' }, model: params.name, version: '2.1.0' });
    }
    return HttpResponse.json({ outputs: { forecast: [32.2, 32.6, 33.1].map((x) => round(x * (Number(i.fx_rate ?? 27.1) / 27.1))), unit: 'ZMW/L' }, model: params.name, version: '0.4.2' });
  })),

  // ---- admin ----
  http.get(`${A}/admin/:entity`, guard(['platform_admin'], ({ params }) => {
    const list = admin[String(params.entity)];
    if (!list) return err(404, 'not_found', 'Unknown resource');
    return HttpResponse.json({ items: list, next_cursor: null });
  })),
  http.post(`${A}/admin/:entity`, guard(['platform_admin'], async ({ params, request }) => {
    const e = String(params.entity);
    const list = admin[e];
    if (!list) return err(404, 'not_found', 'Unknown resource');
    const body = (await request.json()) as Record<string, unknown>;
    const row: Record<string, unknown> = { id: `${e}-${Date.now()}`, ...body, created_at: new Date().toISOString() };
    delete row.password;
    let secret: Record<string, string> = {};
    if (e === 'gateways') secret = { api_key: randKey(String(body.gateway_code ?? 'gw').replace(/\W/g, '').slice(0, 8)) };
    if (e === 'api-clients') {
      const k = randKey(Math.random().toString(36).slice(2, 10));
      row.key_prefix = k.split('.')[0];
      secret = { api_key: k };
    }
    if (e === 'webhooks') secret = { secret: randKey('whsec') };
    list.push(row);
    return HttpResponse.json({ ...row, ...secret }, { status: 201 });
  })),
  http.post(`${A}/admin/:entity/:id/rotate`, guard(['platform_admin'], ({ params }) => {
    const e = String(params.entity);
    const row = admin[e]?.find((r) => String(r.id) === String(params.id));
    if (!row || !['gateways', 'api-clients', 'webhooks'].includes(e)) return err(404, 'not_found', 'Not found');
    if (e === 'webhooks') return HttpResponse.json({ ...row, secret: randKey('whsec') });
    const k = randKey(e === 'gateways' ? String(row.gateway_code).replace(/\W/g, '').slice(0, 8) : Math.random().toString(36).slice(2, 10));
    if (e === 'api-clients') row.key_prefix = k.split('.')[0];
    return HttpResponse.json({ ...row, api_key: k });
  })),
  http.patch(`${A}/admin/:entity/:id`, guard(['platform_admin'], async ({ params, request }) => {
    const list = admin[String(params.entity)];
    const row = list?.find((r) => String(r.id) === String(params.id));
    if (!row) return err(404, 'not_found', 'Not found');
    Object.assign(row, (await request.json()) as Record<string, unknown>);
    return HttpResponse.json(row);
  })),
  http.delete(`${A}/admin/:entity/:id`, guard(['platform_admin'], ({ params }) => {
    const list = admin[String(params.entity)];
    const i = list?.findIndex((r) => String(r.id) === String(params.id)) ?? -1;
    if (i < 0) return err(404, 'not_found', 'Not found');
    list.splice(i, 1);
    return new HttpResponse(null, { status: 204 });
  })),
];

const deliveryEdits = new Map<string, Record<string, unknown>>();
const mfaUsers = new Set<string>();
// Station ZRA devices set in this session.
const vsdcDevices = new Map<string, { base_url: string; device_serial: string; cmc_key: string | null; updated_at: string }>();
function fiscalDevice(s: (typeof STATIONS)[number]) {
  const v = vsdcDevices.get(s.id);
  const company = COMPANIES.find((c) => c.id === s.company_id);
  return {
    station_id: s.id,
    station_code: s.code,
    tpin: company?.zra_tpin ?? null,
    branch_id: s.zra_branch_id,
    connection_mode: s.connection_mode,
    configured: !!v,
    source: v ? 'station' : 'worker_environment',
    base_url: v?.base_url ?? null,
    device_serial: v?.device_serial ?? null,
    has_cmc_key: !!v?.cmc_key,
    updated_at: v?.updated_at ?? null,
  };
}
const avatars = new Map<string, { type: string; bytes: Uint8Array; version: number }>();

/** Test helper: invalidate all access tokens (forces refresh flow). */
export function expireAllAccessTokens() {
  for (const v of sessions.values()) v.exp = 0;
}
