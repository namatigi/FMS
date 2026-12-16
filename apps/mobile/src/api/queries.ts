import { useInfiniteQuery, useMutation, useQuery, useQueryClient, type InfiniteData } from '@tanstack/react-query';
import { AUTO_REFRESH_MS } from '../config';
import { lusakaDayRange } from '../lib/format';
import { useApi } from './ApiContext';
import { ApiError } from './client';
import type {
  AttendantRow,
  Alert,
  DashboardOverview,
  Delivery,
  DeliveryPatch,
  ErbCapPrice,
  FiscalReceipt,
  ListResponse,
  NextPayment,
  PaymentType,
  ReprintStatus,
  PriceUpdateRequest,
  PriceUpdateResponse,
  Pump,
  SalesSummaryRow,
  ShiftDetail,
  ShiftListItem,
  CurrentShiftResponse,
  ShiftApproval,
  ShiftReadingInput,
  Station,
  StationDetail,
  StationPerformance,
  PerformancePeriod,
  StockoutRow,
  Tank,
  Transaction,
  User,
} from './types';

export const qk = {
  overview: ['overview'] as const,
  performance: (period: string) => ['performance', period] as const,
  me: ['me'] as const,
  stations: (q: string) => ['stations', q] as const,
  station: (id: string) => ['station', id] as const,
  tanks: (id: string) => ['station', id, 'tanks'] as const,
  pumps: (id: string) => ['station', id, 'pumps'] as const,
  transactions: (id: string, day: string) => ['station', id, 'transactions', day] as const,
  sales: (id: string, group: string, day: string) => ['station', id, 'sales', group, day] as const,
  deliveries: (id: string) => ['station', id, 'deliveries'] as const,
  stockout: (id: string) => ['station', id, 'stockout'] as const,
  // 'paged': the list became an infinite query (pages). A new key, so an alerts list persisted by an
  // older version (a plain array under the old key) is never read as pages, which crashed the screen.
  alerts: (status: 'open' | 'all', stationId?: string) => ['alerts', 'paged', status, stationId ?? 'any'] as const,
  alert: (id: string) => ['alert', id] as const,
  erbCaps: ['erb-caps'] as const,
  /** Prefix of every shift query of a station (current + history). */
  stationShifts: (id: string) => ['station', id, 'shifts'] as const,
  currentShift: (id: string) => ['station', id, 'shifts', 'current'] as const,
  shiftHistory: (id: string, limit: number) => ['station', id, 'shifts', 'list', limit] as const,
  shift: (shiftId: string) => ['shift', shiftId] as const,
  attendants: (id: string, day: string) => ['station', id, 'attendants', day] as const,
  receipt: (stationId: string, pumpNo: number, txNo: number | undefined, endedAt: string) =>
    ['station', stationId, 'receipt', pumpNo, txNo ?? 'none', endedAt] as const,
};

/** Accept either a bare array or a {items} envelope. */
export function unwrapList<T>(r: T[] | ListResponse<T> | null | undefined): T[] {
  if (!r) return [];
  return Array.isArray(r) ? r : (r.items ?? []);
}

export function useOverview() {
  const api = useApi();
  return useQuery({
    queryKey: qk.overview,
    queryFn: () => api.get<DashboardOverview>('/dashboard/overview'),
    refetchInterval: AUTO_REFRESH_MS,
  });
}

/** Stations ranked by performance score (owners and managers; the full ranking, top 3 / bottom 3). */
export function useStationPerformance(period: PerformancePeriod = '7d', enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: qk.performance(period),
    queryFn: () => api.get<StationPerformance>('/performance/stations', { period, n: 3 }),
    enabled,
    staleTime: 5 * 60_000,
  });
}

export function useMe(enabled = true) {
  const api = useApi();
  return useQuery({ queryKey: qk.me, queryFn: () => api.get<User>('/me'), enabled });
}

export function useStations(q = '') {
  const api = useApi();
  return useQuery({
    queryKey: qk.stations(q),
    queryFn: async () => unwrapList(await api.get<ListResponse<Station> | Station[]>('/stations', { q })),
    refetchInterval: AUTO_REFRESH_MS,
  });
}

export function useStation(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: qk.station(id),
    queryFn: () => api.get<StationDetail>(`/stations/${id}`),
    enabled: !!id,
  });
}

export function useTanks(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: qk.tanks(id),
    queryFn: async () => unwrapList(await api.get<Tank[] | ListResponse<Tank>>(`/stations/${id}/tanks`)),
    enabled: !!id,
    refetchInterval: AUTO_REFRESH_MS,
  });
}

export function usePumps(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: qk.pumps(id),
    queryFn: async () => unwrapList(await api.get<Pump[] | ListResponse<Pump>>(`/stations/${id}/pumps`)),
    enabled: !!id,
    refetchInterval: AUTO_REFRESH_MS,
  });
}

export function useTodayTransactions(id: string, limit = 25) {
  const api = useApi();
  const { from, to, date } = lusakaDayRange();
  return useQuery({
    queryKey: qk.transactions(id, date),
    queryFn: async () =>
      unwrapList(await api.get<ListResponse<Transaction>>(`/stations/${id}/transactions`, { from, to, limit })),
    enabled: !!id,
    refetchInterval: AUTO_REFRESH_MS,
  });
}

const REPRINT_PENDING: ReprintStatus['status'][] = ['queued', 'delivered', 'received'];

/**
 * The newer of two reprint states. Right after a reprint is sent the receipt (read from a replica)
 * may not show it yet, so the response of the request itself is kept until the receipt catches up.
 */
export function newestReprint(a?: ReprintStatus | null, b?: ReprintStatus | null): ReprintStatus | null {
  if (!a) return b ?? null;
  if (!b) return a;
  if (a.command_id === b.command_id) return a;
  return new Date(a.requested_at).getTime() >= new Date(b.requested_at).getTime() ? a : b;
}

export function reprintPending(rp: ReprintStatus | null | undefined): boolean {
  return !!rp && REPRINT_PENDING.includes(rp.status);
}

/** The ZRA receipt of a sale (null until the sale has one). Polls while a reprint is on its way. */
export function useReceipt(stationId: string, tx: Transaction | null, sent?: ReprintStatus | null) {
  const api = useApi();
  return useQuery({
    queryKey: qk.receipt(stationId, tx?.pump_no ?? 0, tx?.pts_transaction_no, tx?.ended_at ?? ''),
    queryFn: async () => {
      const at = new Date(tx!.ended_at).getTime();
      const items = unwrapList(
        await api.get<ListResponse<FiscalReceipt>>('/fiscal/receipts', {
          station_id: stationId,
          pump_no: tx!.pump_no,
          pts_transaction_no: tx!.pts_transaction_no,
          from: new Date(at - 1000).toISOString(),
          to: new Date(at + 1000).toISOString(),
          limit: 5,
        }),
      );
      return items.find((r) => r.tx_ended_at && Math.abs(new Date(r.tx_ended_at).getTime() - at) < 1000) ?? null;
    },
    enabled: !!stationId && !!tx && tx.pts_transaction_no != null,
    refetchInterval: (q) => (reprintPending(newestReprint(q.state.data?.last_reprint, sent)) ? 5000 : false),
  });
}

/** Ask the station's printer to reprint a signed receipt (edge stations only). */
export function useReprintReceipt(stationId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (receiptId: FiscalReceipt['id']) =>
      api.request<ReprintStatus>(`/fiscal/receipts/${receiptId}/reprint`, { method: 'POST', body: {} }),
    onSettled: () => qc.invalidateQueries({ queryKey: ['station', stationId, 'receipt'] }),
  });
}

export interface PaymentTagResult {
  id: Transaction['id'];
  payment_type: PaymentType | null;
  fiscal_status: string;
  zra_rcpt_no: string | null;
  receipt_payment_type: string | null;
}

/** Tag a sale as paid by cash, card or mobile money (null clears it). */
export function useTagPayment(stationId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ txId, payment_type }: { txId: Transaction['id']; payment_type: PaymentType | null }) =>
      api.request<PaymentTagResult>(`/stations/${stationId}/transactions/${txId}/payment`, { method: 'PUT', body: { payment_type } }),
    onSuccess: (r) => {
      // update the sale in every cached transactions list of the station
      qc.setQueriesData<Transaction[]>({ queryKey: ['station', stationId, 'transactions'] }, (list) =>
        list?.map((t) => (String(t.id) === String(r.id) ? { ...t, payment_type: r.payment_type } : t)),
      );
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ['station', stationId, 'receipt'] });
      qc.invalidateQueries({ queryKey: qk.stationShifts(stationId) });
    },
  });
}

/** Today's takings per attendant (station time). */
export function useTodayAttendants(stationId: string) {
  const api = useApi();
  const { date } = lusakaDayRange();
  return useQuery({
    queryKey: qk.attendants(stationId, date),
    queryFn: () => api.get<AttendantRow[]>(`/stations/${stationId}/attendants`, { from: date, to: date }),
    enabled: !!stationId,
    refetchInterval: AUTO_REFRESH_MS,
  });
}

/** Set (or clear with null) how the next sale on a pump is paid, so ZRA signs it with that type. */
export function useSetNextPayment(stationId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ pumpNo, payment_type }: { pumpNo: number; payment_type: PaymentType | null }) =>
      api.request<{ pump_no: number; next_payment: NextPayment | null }>(`/stations/${stationId}/pumps/${pumpNo}/next-payment`, {
        method: 'PUT',
        body: { payment_type },
      }),
    // Write the answer into the cached pumps rather than refetching: the pumps list is read from a
    // replica that may not have it yet. The 30 s refresh then shows when a sale has taken it.
    onSuccess: (r) =>
      qc.setQueryData<Pump[]>(qk.pumps(stationId), (list) =>
        list?.map((p) => (p.pump_no === r.pump_no ? { ...p, next_payment: r.next_payment } : p)),
      ),
  });
}

export function useTodaySales(id: string, group: 'product' | 'pump') {
  const api = useApi();
  const { from, to, date } = lusakaDayRange();
  return useQuery({
    queryKey: qk.sales(id, group, date),
    queryFn: async () =>
      unwrapList(
        await api.get<SalesSummaryRow[] | ListResponse<SalesSummaryRow>>(`/stations/${id}/sales/summary`, {
          from,
          to,
          group,
        }),
      ),
    enabled: !!id,
    refetchInterval: AUTO_REFRESH_MS,
  });
}

export function useDeliveries(id: string, days = 14) {
  const api = useApi();
  return useQuery({
    queryKey: qk.deliveries(id),
    queryFn: async () => {
      const from = new Date(Date.now() - days * 86400_000).toISOString();
      return unwrapList(await api.get<Delivery[] | ListResponse<Delivery>>(`/stations/${id}/deliveries`, { from }));
    },
    enabled: !!id,
  });
}

export function useStockout(id: string) {
  const api = useApi();
  return useQuery({
    queryKey: qk.stockout(id),
    queryFn: async () =>
      unwrapList(
        await api.get<StockoutRow[] | ListResponse<StockoutRow>>('/forecast/stockout', { station_id: id }, {
          service: 'analytics',
        }),
      ),
    enabled: !!id,
    staleTime: 5 * 60_000,
  });
}

/** Alerts load newest first, ALERTS_PAGE at a time; the list asks for more as it scrolls. */
export const ALERTS_PAGE = 100;
type AlertPages = InfiniteData<ListResponse<Alert>, unknown>;

/** Every alert in a cached alerts list (paged since the list loads more on scroll; older caches: an array). */
export function alertsIn(data: AlertPages | Alert[] | undefined): Alert[] {
  if (!data) return [];
  return Array.isArray(data) ? data : data.pages.flatMap((p) => p.items ?? []);
}

/** The same cached list with `fn` applied to each page's alerts. */
function mapAlerts<D extends AlertPages | Alert[]>(data: D, fn: (list: Alert[]) => Alert[]): D {
  if (Array.isArray(data)) return fn(data) as D;
  return { ...data, pages: data.pages.map((p) => ({ ...p, items: fn(p.items ?? []) })) } as D;
}

export function useAlerts(status: 'open' | 'all' = 'open', stationId?: string) {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: qk.alerts(status, stationId),
    queryFn: async ({ pageParam }): Promise<ListResponse<Alert>> => {
      const r = await api.get<ListResponse<Alert> | Alert[]>('/alerts', { status, station_id: stationId, limit: ALERTS_PAGE, cursor: pageParam });
      return Array.isArray(r) ? { items: r, next_cursor: null } : { items: r.items ?? [], next_cursor: r.next_cursor ?? null };
    },
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    refetchInterval: AUTO_REFRESH_MS,
  });
}

/**
 * One alert (GET /alerts/:id), e.g. opened from a push. Shows the copy already in a cached alerts
 * list at once; a 404 (gone, or not one of the user's stations) is final, not retried.
 */
export function useAlert(id: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useQuery({
    queryKey: qk.alert(id),
    queryFn: () => api.get<Alert>(`/alerts/${encodeURIComponent(id)}`),
    placeholderData: () =>
      qc
        .getQueriesData<AlertPages | Alert[]>({ queryKey: ['alerts'] })
        .flatMap(([, d]) => alertsIn(d))
        .find((a) => String(a.id) === id),
    retry: (n, e) => !(e instanceof ApiError && e.status === 404) && n < 2,
    enabled: !!id,
  });
}

export function useAckAlert() {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: Alert['id']) => api.request<unknown>(`/alerts/${id}/ack`, { method: 'POST' }),
    onMutate: async (id) => {
      await qc.cancelQueries({ queryKey: ['alerts'] });
      const now = new Date().toISOString();
      const snapshots = qc.getQueriesData<AlertPages | Alert[]>({ queryKey: ['alerts'] });
      for (const [key, data] of snapshots) {
        if (!data) continue;
        const isOpenList = key[1] === 'open';
        qc.setQueryData(
          key,
          mapAlerts(data, (list) =>
            isOpenList
              ? list.filter((a) => String(a.id) !== String(id))
              : list.map((a) => (String(a.id) === String(id) ? { ...a, acknowledged_at: now } : a)),
          ),
        );
      }
      return { snapshots };
    },
    onError: (_e, _id, ctx) => {
      ctx?.snapshots.forEach(([key, data]) => qc.setQueryData(key, data));
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ['alerts'] });
      qc.invalidateQueries({ queryKey: ['alert'] });
      qc.invalidateQueries({ queryKey: qk.overview });
    },
  });
}

/**
 * ERB caps from /regulator/prices (regulator/admin roles; [] on 403/404). Station detail already
 * carries each grade's cap in force (`fuel_grades[].erb_cap`), so this is only needed (`enabled`)
 * against an older API without that field. The server checks the cap on save either way.
 */
export function useErbCaps(enabled = true) {
  const api = useApi();
  return useQuery({
    enabled,
    queryKey: qk.erbCaps,
    queryFn: async () => {
      try {
        return unwrapList(await api.get<ErbCapPrice[] | ListResponse<ErbCapPrice>>('/regulator/prices'));
      } catch (e) {
        if (e instanceof ApiError && (e.status === 403 || e.status === 404)) return [] as ErbCapPrice[];
        throw e;
      }
    },
    staleTime: 60 * 60_000,
    retry: false,
  });
}

/** Most specific cap: province-level beats national (province_id null). */
export function capFor(caps: ErbCapPrice[], product: string, provinceId: number | null | undefined): number | null {
  const matching = caps.filter((c) => c.product_code === product);
  const prov = matching.find((c) => provinceId != null && c.province_id === provinceId);
  const nat = matching.find((c) => c.province_id == null);
  const pick = prov ?? nat;
  return pick ? Number(pick.price) : null;
}

export function useUpdatePrices(stationId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PriceUpdateRequest) =>
      api.request<PriceUpdateResponse>(`/stations/${stationId}/prices`, { method: 'PUT', body }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.station(stationId) });
    },
  });
}

/**
 * The operator's station: an operator is bound to one station and GET /stations returns only it.
 * (For other roles this is simply the first station they can see.)
 */
export function useMyStation() {
  const q = useStations('');
  return { ...q, station: q.data?.[0] ?? null };
}

export function useUpdateDelivery(stationId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: Delivery['id']; body: DeliveryPatch }) =>
      api.request<Partial<Delivery>>(`/deliveries/${id}`, { method: 'PATCH', body }),
    onSuccess: (updated, { id, body }) => {
      // The PATCH response omits start/end volumes, so merge rather than replace.
      qc.setQueryData<Delivery[]>(qk.deliveries(stationId), (list) =>
        list?.map((d) => (String(d.id) === String(id) ? { ...d, ...body, ...(updated ?? {}) } : d)),
      );
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: qk.deliveries(stationId) });
    },
  });
}

/** The open shift with its running summary, or null. */
/** The cache holds the whole /shifts/current response; the hooks below pick their part. */
function useCurrentShiftResponse<T>(stationId: string, select: (r: CurrentShiftResponse) => T) {
  const api = useApi();
  return useQuery({
    queryKey: qk.currentShift(stationId),
    queryFn: () => api.get<CurrentShiftResponse>(`/stations/${stationId}/shifts/current`),
    enabled: !!stationId,
    refetchInterval: AUTO_REFRESH_MS,
    select,
  });
}

export function useCurrentShift(stationId: string) {
  return useCurrentShiftResponse(stationId, (r) => r.shift ?? null);
}

/** Sales since the last shift closed, while no shift is open (they are in no shift). */
export function useSinceLastShift(stationId: string) {
  return useCurrentShiftResponse(stationId, (r) => (r.shift ? null : (r.since_last_shift ?? null)));
}

export function useShiftHistory(stationId: string, limit = 20) {
  const api = useApi();
  return useQuery({
    queryKey: qk.shiftHistory(stationId, limit),
    queryFn: async () =>
      unwrapList(await api.get<ShiftListItem[] | ListResponse<ShiftListItem>>(`/stations/${stationId}/shifts`, { limit })),
    enabled: !!stationId,
  });
}

export function useShift(shiftId: string) {
  const api = useApi();
  return useQuery({
    queryKey: qk.shift(shiftId),
    queryFn: () => api.get<ShiftDetail>(`/shifts/${shiftId}`),
    enabled: !!shiftId,
  });
}

export interface OpenShiftBody {
  readings?: ShiftReadingInput[];
  notes?: string;
}

export interface CloseShiftBody {
  approval: ShiftApproval;
  readings?: ShiftReadingInput[];
  cash_declared?: number;
  mobile_money_declared?: number;
  card_declared?: number;
  notes?: string;
  /** Open the next shift straight away from this shift's closing readings. */
  handover?: boolean;
}

/** Opens a shift. 409 `shift_already_open` when another device opened one first. */
export function useOpenShift(stationId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: OpenShiftBody) =>
      api.request<ShiftDetail>(`/stations/${stationId}/shifts`, { method: 'POST', body }),
    onSuccess: (shift) => {
      qc.setQueryData<CurrentShiftResponse>(qk.currentShift(stationId), { shift });
      qc.setQueryData(qk.shift(String(shift.id)), shift);
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: qk.stationShifts(stationId) });
    },
  });
}

/** Closes a shift. 409 `shift_not_open` when it was already closed (e.g. on another device). */
export function useCloseShift(stationId: string) {
  const api = useApi();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ shiftId, body }: { shiftId: ShiftDetail['id']; body: CloseShiftBody }) =>
      api.request<ShiftDetail>(`/shifts/${shiftId}/close`, { method: 'POST', body }),
    onSuccess: (shift) => {
      // Handed over: the next shift is the current one now.
      qc.setQueryData<CurrentShiftResponse>(qk.currentShift(stationId), { shift: shift.next_shift ?? null });
      qc.setQueryData(qk.shift(String(shift.id)), shift);
      if (shift.next_shift) qc.setQueryData(qk.shift(String(shift.next_shift.id)), shift.next_shift);
    },
    onSettled: (_d, _e, { shiftId }) => {
      qc.invalidateQueries({ queryKey: qk.stationShifts(stationId) });
      qc.invalidateQueries({ queryKey: qk.shift(String(shiftId)) });
      qc.invalidateQueries({ queryKey: qk.currentShift(stationId) });
    },
  });
}

/** Proposed contract addition: POST /api/v1/me/devices. Best effort. */
export async function registerDevice(api: ReturnType<typeof useApi>, platform: string, token: string) {
  return api.request('/me/devices', { method: 'POST', body: { platform, token } });
}
