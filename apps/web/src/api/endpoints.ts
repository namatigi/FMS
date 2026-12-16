import { asItems, request, type Query } from './client';
import type {
  AiModel, Alert, AuthResponse, CapPrice, Compliance, DashboardOverview, Delivery, DemandForecast, FiscalReceipt, ReprintStatus,
  NationalReserve, Page, PricingResult, ProvinceDailyRow, ReconRow, RegOverview, RegProvince, RegProvinceStation,
  AttendantRow, Pump, SalesBucket, ShiftRow, Station, StationDetail, StockoutRow, Tank, Transaction, User, Anomaly,
  FiscalDevice, FiscalDeviceInput, ReceiptSummary, StationPerformance,
} from '../types';

const a = (path: string, query?: Query) => request(path, { service: 'analytics', query });

export const api = {
  // ---- auth ----
  login: (email: string, password: string, totp_code?: string) =>
    request<AuthResponse>('/auth/login', { method: 'POST', body: totp_code ? { email, password, totp_code } : { email, password }, anonymous: true }),
  mfaEnroll: () => request<{ secret: string; otpauth_url: string }>('/auth/mfa/enroll', { method: 'POST', body: {} }),
  mfaVerify: (code: string) => request<{ mfa_enabled: boolean }>('/auth/mfa/verify', { method: 'POST', body: { code } }),
  mfaDisable: (code: string) => request<{ mfa_enabled: boolean }>('/auth/mfa/disable', { method: 'POST', body: { code } }),
  meDetails: () => request<User & { mfa_enabled?: boolean }>('/me'),
  /** Profile picture: base64 data URL of a JPEG / PNG / WebP of at most 700 KB. */
  setAvatar: (data: string) => request<{ avatar_version: number }>('/me/avatar', { method: 'PUT', body: { data } }),
  removeAvatar: () => request<{ success: boolean }>('/me/avatar', { method: 'DELETE' }),
  /** The picture as an object URL (an <img> cannot send the Authorization header). */
  avatarUrl: async (version: number) => {
    const res = await request<Response>('/me/avatar', { query: { v: version }, raw: true });
    return URL.createObjectURL(await res.blob());
  },
  logout: (refresh_token: string | null) =>
    request<void>('/auth/logout', { method: 'POST', body: refresh_token ? { refresh_token } : {} }),
  me: async () => {
    const r = await request<User | { user: User }>('/me');
    return (r && 'user' in r ? r.user : r) as User;
  },

  // ---- owner / manager ----
  dashboard: (query?: Query) => request<DashboardOverview>('/dashboard/overview', { query }),
  stations: async (query?: Query) => asItems<Station>(await request('/stations', { query })),
  station: (id: string) => request<StationDetail>(`/stations/${id}`),
  fiscalDevice: (id: string) => request<FiscalDevice>(`/stations/${id}/fiscal-device`),
  setFiscalDevice: (id: string, body: FiscalDeviceInput) => request<FiscalDevice>(`/stations/${id}/fiscal-device`, { method: 'PUT', body }),
  removeFiscalDevice: (id: string) => request<FiscalDevice>(`/stations/${id}/fiscal-device`, { method: 'DELETE' }),
  tanks: async (id: string) => asItems<Tank>(await request(`/stations/${id}/tanks`), 'tanks'),
  pumps: async (id: string) => asItems<Pump>(await request(`/stations/${id}/pumps`)),
  transactions: (id: string, query?: Query) => request<Page<Transaction>>(`/stations/${id}/transactions`, { query }),
  salesSummary: async (id: string, query: Query) =>
    asItems<SalesBucket>(await request(`/stations/${id}/sales/summary`, { query })),
  deliveries: async (id: string, query?: Query) => asItems<Delivery>(await request(`/stations/${id}/deliveries`, { query })),
  updateDelivery: (id: string | number, body: { delivery_note_no: string | null; supplier: string | null; invoiced_volume_l: number | null }) =>
    request<Delivery>(`/deliveries/${id}`, { method: 'PATCH', body }),
  shifts: async (id: string, query?: Query) => asItems<ShiftRow>(await request(`/stations/${id}/shifts`, { query })),
  attendants: (id: string, query?: Query) => request<AttendantRow[]>(`/stations/${id}/attendants`, { query }),
  reconciliation: async (id: string, query?: Query) =>
    asItems<ReconRow>(await request(`/stations/${id}/reconciliation`, { query })),
  setPrices: (id: string, body: { prices: { pts_grade_id: number; price: number }[]; effective_at?: string }) =>
    request<unknown>(`/stations/${id}/prices`, { method: 'PUT', body }),

  alerts: async (query?: Query) => asItems<Alert>(await request('/alerts', { query })),
  ackAlert: (id: string | number) => request<unknown>(`/alerts/${id}/ack`, { method: 'POST', body: {} }),

  receipts: (query?: Query) => request<Page<FiscalReceipt> | FiscalReceipt[]>('/fiscal/receipts', { query }),
  receiptsSummary: (query?: Query) => request<ReceiptSummary>('/fiscal/receipts/summary', { query }),
  reprintReceipt: (id: string | number) => request<ReprintStatus>(`/fiscal/receipts/${id}/reprint`, { method: 'POST', body: {} }),

  // ---- station performance ranking (owners, managers, ERB, ZRA) ----
  stationPerformance: (query?: Query) => request<StationPerformance>('/performance/stations', { query }),

  // ---- regulator ----
  regOverview: (query?: Query) => request<RegOverview>('/regulator/overview', { query }),
  regProvinces: async () => asItems<RegProvince>(await request('/regulator/provinces')),
  regProvinceStations: async (id: number) => asItems<RegProvinceStation>(await request(`/regulator/provinces/${id}/stations`)),
  regSalesDaily: async (query: Query) => asItems<ProvinceDailyRow>(await request('/regulator/sales/daily', { query })),
  regCompliance: (query?: Query) => request<Compliance>('/regulator/compliance', { query }),
  regPrices: async () => asItems<CapPrice>(await request('/regulator/prices')),
  regSetPrice: (body: { product_code: string; province_id: number | null; price: number; effective_at: string }) =>
    request<CapPrice>('/regulator/prices', { method: 'POST', body }),
  regExport: (query: Query) => request<Response>('/regulator/export', { query, raw: true }),

  // ---- analytics ----
  forecastDemand: (query: Query) => a('/forecast/demand', query) as Promise<DemandForecast>,
  stockout: async (query?: Query) => asItems<StockoutRow>(await a('/forecast/stockout', query)),
  reserve: () => a('/reserve/national') as Promise<NationalReserve>,
  anomalies: async (query?: Query) => asItems<Anomaly>(await a('/anomalies', query)),
  simulatePrice: (body: Record<string, unknown>) =>
    request<PricingResult>('/pricing/simulate', { service: 'analytics', method: 'POST', body }),
  models: async () => asItems<AiModel>(await a('/models')),
  predict: (name: string, inputs: unknown) =>
    request<{ outputs: Record<string, unknown>; model: string; version: string }>(
      `/models/${encodeURIComponent(name)}/predict`,
      { service: 'analytics', method: 'POST', body: { inputs } },
    ),

  // ---- admin (generic CRUD) ----
  /** Every row of an admin entity. The API pages (200 by default, 1000 at most); the console and
   *  its form drop-downs need them all, so this follows next_cursor to the end. */
  adminList: async (entity: string, query?: Query) => {
    const out: Record<string, unknown>[] = [];
    let cursor: string | undefined;
    for (let page = 0; page < 100; page++) {
      const res = await request<Page<Record<string, unknown>> | Record<string, unknown>[]>(`/admin/${entity}`, {
        query: { limit: 1000, ...query, ...(cursor ? { cursor } : {}) },
      });
      out.push(...asItems<Record<string, unknown>>(res));
      cursor = Array.isArray(res) ? undefined : (res.next_cursor ?? undefined);
      if (!cursor) break;
    }
    return out;
  },
  adminCreate: (entity: string, body: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/admin/${entity}`, { method: 'POST', body }),
  adminUpdate: (entity: string, id: string | number, body: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/admin/${entity}/${id}`, { method: 'PATCH', body }),
  adminDelete: (entity: string, id: string | number) => request<void>(`/admin/${entity}/${id}`, { method: 'DELETE' }),
  adminRotate: (entity: string, id: string | number) =>
    request<Record<string, unknown>>(`/admin/${entity}/${id}/rotate`, { method: 'POST', body: {} }),
  auditLog: (query?: Query) => request<Page<Record<string, unknown>>>('/admin/audit-log', { query }),
};
