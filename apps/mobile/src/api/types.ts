/**
 * API shapes from docs/api/CONTRACTS.md (core-api /api/v1, analytics /analytics/v1).
 * Copied (not imported) from @fms/shared so the app stays standalone.
 * Fields marked "optional" are not pinned down by the contract; the UI tolerates their absence.
 */

export const PRODUCT_CODES = ['PETROL', 'DIESEL', 'KEROSENE', 'JETA1', 'LPG'] as const;
export type ProductCode = (typeof PRODUCT_CODES)[number];

export type UserRole =
  | 'platform_admin'
  | 'owner'
  | 'manager'
  /** Station operator / shift supervisor, bound to exactly one station. */
  | 'operator'
  | 'erb_national'
  | 'erb_provincial'
  | 'zra_auditor';
export type AlertSeverity = 'info' | 'warning' | 'critical';
export type Connectivity = 'online' | 'degraded' | 'offline';
export type FiscalStatus = 'pending' | 'signed' | 'failed' | 'exempt' | 'printed';

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  company_id: string | null;
  province_id: number | null;
  /** Set when the user has a profile picture (GET /me/avatar?v=<this>); from GET /me. */
  avatar_version?: number | null;
}

export interface AuthResponse {
  access_token: string;
  refresh_token: string;
  expires_in: number;
  user: User;
}

export interface ListResponse<T> {
  items: T[];
  next_cursor: string | null;
}

export interface ApiErrorBody {
  error: { code: string; message: string; details?: unknown };
}

export interface DashboardOverview {
  stations_total: number;
  stations_online: number;
  stations_offline: number;
  sales_today: { volume_l: number; amount: number; tx_count: number };
  by_product: {
    product_code: string;
    sales_today_l: number;
    sales_today_amount: number;
    stock_l: number;
    capacity_l: number;
  }[];
  low_stock_tanks: {
    station_id: string;
    station_name: string;
    tank_no: number;
    product_code: string;
    product_volume_l: number;
    capacity_l: number;
    fill_pct: number;
  }[];
  open_alerts: { critical: number; warning: number };
}

export interface Station {
  id: string;
  code: string;
  name: string;
  company_id: string;
  company_name: string;
  province_id: number;
  province_name: string;
  district: string | null;
  town: string | null;
  latitude: number | null;
  longitude: number | null;
  status: string;
  connectivity: Connectivity;
  controller_last_seen_at: string | null;
}

export interface FuelGrade {
  id?: string;
  pts_grade_id: number;
  name: string;
  product_code: string;
  price: number;
  /** ERB cap in force for this product in the station's province (national when it has none); null when none is set. */
  erb_cap?: number | null;
}

export interface Nozzle {
  pump_no: number;
  nozzle_no: number;
  pts_grade_id?: number;
  product_code?: string;
  tank_no?: number;
}

export interface StationHealth {
  connectivity?: Connectivity;
  controller_last_seen_at?: string | null;
  gateway_last_seen_at?: string | null;
  gateway_backlog?: number | null;
}

export interface Tank {
  tank_no: number;
  product_code: string;
  capacity_l: number;
  product_volume_l: number | null;
  ullage_l: number | null;
  water_height_mm: number | null;
  temperature_c: number | null;
  fill_pct: number | null;
  measured_at: string | null;
  probe_status: string | null;
  alarms: string[] | null;
  avg_daily_sales_l: number | null;
  days_of_cover: number | null;
}

/** One nozzle of a pump (GET /stations/:id/pumps). */
export interface PumpNozzle {
  nozzle_no: number;
  /** false when the nozzle sold fuel but is missing from the station's nozzle configuration */
  configured: boolean;
  pts_grade_id: number | null;
  grade_name: string | null;
  product_code: string | null;
  tank_no: number | null;
  price: number | null;
  /** Non-resettable electronic totalisers reported with the nozzle's latest sale. */
  total_volume_l: number | null;
  total_amount: number | null;
  last_sale_at: string | null;
  today_volume_l: number;
  today_amount: number;
  today_tx: number;
}

export interface Pump {
  pump_no: number;
  configured: boolean;
  /** PTS-2 pump state from the controller's latest status ('idle', 'filling', 'offline', ...), or 'unknown' when the controller has not reported recently. */
  status?: string;
  status_at?: string | null;
  last_sale_at: string | null;
  today_volume_l: number;
  today_amount: number;
  today_tx: number;
  nozzles: PumpNozzle[];
  /** "Next sale paid by" set by station staff; the next sale ending on the pump takes it. */
  next_payment?: NextPayment | null;
}

export interface NextPayment {
  id: number;
  pump_no: number;
  payment_type: PaymentType;
  set_at: string;
  expires_at: string;
}

export interface StationDetail extends Station {
  tanks: Partial<Tank>[];
  fuel_grades: FuelGrade[];
  nozzles: Nozzle[];
  health: StationHealth;
}

export interface Transaction {
  id: string | number;
  ended_at: string;
  pump_no: number;
  nozzle_no: number;
  product_code: string;
  volume_l: number;
  price: number;
  amount: number;
  tag: string | null;
  fiscal_status: FiscalStatus;
  zra_rcpt_no: string | number | null;
  pts_transaction_no?: number;
  /** How the sale was paid, as tagged by station staff; null = not tagged. */
  payment_type?: PaymentType | null;
  /** Payment type on the signed ZRA receipt (fixed once signed). */
  receipt_payment_type?: string | null;
}

export type PaymentType = 'cash' | 'card' | 'mobile_money';

/** Takings of one attendant over a period (GET /stations/{id}/attendants). */
export interface AttendantRow {
  /** Tag holder, else the named PTS-2 user, else "PTS-2 user N", else "Unidentified". */
  attendant: string;
  named: boolean;
  tx_count: number;
  volume_l: number;
  amount: number;
  tagged_cash: number;
  tagged_mobile_money: number;
  tagged_card: number;
  untagged: number;
  first_sale_at: string | null;
  last_sale_at: string | null;
}

/** A line of the sale as sent to the ZRA VSDC (tax-inclusive). */
export interface FiscalSaleLine {
  item_name: string;
  qty: number;
  unit_price: number;
  total: number;
  vat_category: string;
}

/** A reprint request sent to the station's edge gateway (expires after 15 minutes). */
export interface ReprintStatus {
  command_id: string;
  status: 'queued' | 'delivered' | 'received' | 'applied' | 'partial' | 'failed' | 'expired' | 'cancelled';
  requested_at: string;
  completed_at?: string | null;
  error?: string | null;
}

/** GET /fiscal/receipts item: a ZRA Smart Invoice receipt with what the legal receipt shows. */
export interface FiscalReceipt {
  id: number;
  station_id: string;
  station_name?: string | null;
  pump_no: number;
  nozzle_no?: number | null;
  pts_transaction_no: number;
  tx_ended_at: string;
  invoice_no: string;
  status: string;
  zra_rcpt_no: string | null;
  zra_sdc_id: string | null;
  zra_mrc_no: string | null;
  zra_signature: string | null;
  zra_qr_url: string | null;
  zra_signed_at: string | null;
  last_error: string | null;
  volume_l?: number | null;
  amount?: number | null;
  unit_price?: number | null;
  product_code?: string | null;
  company_name?: string | null;
  company_tpin?: string | null;
  station_address?: string | null;
  station_town?: string | null;
  station_district?: string | null;
  sale_lines?: FiscalSaleLine[] | null;
  payment_type?: string | null;
  connection_mode?: string | null;
  last_reprint?: ReprintStatus | null;
  transaction_id?: number | string | null;
  tagged_payment_type?: PaymentType | null;
}

/** bucket: hour = UTC ISO of Lusaka hour start; day = YYYY-MM-DD; product = product code; pump = pump number as string. */
export interface SalesSummaryRow {
  bucket: string;
  product_code: string | null;
  pump_no?: number | null;
  volume_l: number;
  amount: number;
  tx_count: number;
}

/** Shape from fms.tank_deliveries (contract does not list fields). */
export interface Delivery {
  id: string | number;
  tank_no: number;
  product_code: string | null;
  started_at: string;
  ended_at: string;
  start_volume_l: number | null;
  end_volume_l: number | null;
  received_volume_l: number | null;
  delivery_note_no: string | null;
  supplier: string | null;
  invoiced_volume_l: number | null;
}

/** Shape from fms.alerts (contract does not list fields). */
export interface Alert {
  id: string | number;
  station_id: string;
  station_name?: string;
  station_code?: string;
  occurred_at: string;
  device_type: string;
  device_no: number | null;
  code: string;
  severity: AlertSeverity;
  message: string | null;
  data?: Record<string, unknown> | null;
  acknowledged_at: string | null;
  /** When the device reported the condition gone (a pump back online, an alarm cleared). */
  resolved_at?: string | null;
  acknowledged_by?: string | null;
}

export interface StockoutRow {
  station_id: string;
  station_name: string;
  product_code: string;
  stock_l: number;
  avg_daily_sales_l: number;
  days_of_cover: number | null;
  predicted_stockout_date: string | null;
  risk: 'high' | 'medium' | 'low';
}

export interface PriceUpdateRequest {
  prices: { pts_grade_id: number; price: number }[];
  effective_at?: string;
}

/** PUT /stations/:id/prices response. Over cap -> 422 error.code 'price_above_cap'. */
export interface PriceUpdateResponse {
  station_id: string;
  effective_at: string;
  command_id: string;
  /** Delivery status of the price command to the station gateway; 'queued' right after the update. */
  command_status: 'queued' | 'delivered' | 'received' | 'applied' | 'partial' | 'failed' | 'expired' | 'cancelled';
  prices: { pts_grade_id: number; price: number }[];
}

/** GET /api/v1/regulator/prices (regulator/admin only today). */
export interface ErbCapPrice {
  product_code: string;
  province_id: number | null;
  price: number;
  effective_at: string;
}

/** PATCH /deliveries/:id body (paperwork for a delivery). */
export interface DeliveryPatch {
  delivery_note_no?: string | null;
  supplier?: string | null;
  invoiced_volume_l?: number | null;
}

/** A nozzle totaliser reading sent when opening/closing a shift. */
export interface ShiftReadingInput {
  pump_no: number;
  nozzle_no: number;
  total_volume_l: number;
  total_amount?: number | null;
}

/** Approval for closing a shift: the user's password (checked by the server) or biometrics on the device. */
export type ShiftApproval = { method: 'password'; password: string } | { method: 'biometric' };

export interface ShiftUserRef {
  id: string;
  name: string;
}

export interface ShiftReading {
  pump_no: number;
  nozzle_no: number;
  product_code: string | null;
  total_volume_l: number;
  total_amount: number | null;
  source: 'auto' | 'manual';
}

/** Per-nozzle shift reconciliation: meter = closing - opening totaliser (live while open). */
export interface ShiftNozzle {
  pump_no: number;
  nozzle_no: number;
  product_code: string | null;
  meter_volume_l: number | null;
  recorded_volume_l: number;
  recorded_amount: number;
  tx_count: number;
  /** Positive = fuel dispensed without a recorded sale. */
  unrecorded_l: number | null;
  /** The totaliser went backwards (meter reset or replaced, or a wrong reading): litres unknown. */
  meter_reset?: boolean;
}

export interface ShiftDetail {
  id: string | number;
  station_id: string;
  status: 'open' | 'closed';
  opened_at: string;
  opened_by: ShiftUserRef | null;
  closed_at: string | null;
  closed_by: ShiftUserRef | null;
  cash_declared: number | null;
  /** Non-cash takings declared at close (MoMo statement / card terminal report). */
  mobile_money_declared?: number | null;
  card_declared?: number | null;
  notes: string | null;
  /** The shift this one was handed over from (its opening readings are that shift's closing ones). */
  previous_shift_id?: string | number | null;
  /** How closing was approved; null for shifts closed before approval existed. */
  close_approval?: 'password' | 'biometric' | null;
  readings: { open: ShiftReading[]; close: ShiftReading[] };
  summary: {
    nozzles: ShiftNozzle[];
    totals: {
      meter_volume_l: number | null;
      recorded_volume_l: number;
      recorded_amount: number;
      tx_count: number;
      unrecorded_l: number | null;
      /** Nozzles whose meter went backwards; left out of the litre totals. */
      meter_resets?: number;
    };
    /** cash_declared - recorded_amount (negative = short); null while open. */
    cash_difference: number | null;
    /** Declared takings vs recorded sales (difference null while open). */
    payments?: ShiftPayments;
    /** A cash difference above this (ZMW) needs a note when closing. */
    cash_note_threshold?: number;
  };
  /** Fuel sold between the previous shift's close and this shift's open; null for the first shift. */
  gap_before?: ShiftGap | null;
  /** Present on the close response when the shift was handed over: the newly opened shift. */
  next_shift?: ShiftDetail;
}

/** Declared takings at close vs recorded sales. */
export interface ShiftPayments {
  cash: number | null;
  mobile_money: number;
  card: number;
  total_declared: number | null;
  /** Sales minus mobile money and card: what the drawer should hold. */
  expected_cash: number;
  recorded_amount: number;
  /** total_declared - recorded_amount (negative = short). */
  difference: number | null;
  /** Sales tagged by payment type during the shift (a guide for the declaration). */
  tagged?: { cash: number; mobile_money: number; card: number; tx_count: number };
}

/** Sales made while no shift was open. */
export interface ShiftGap {
  previous_shift_id: string | number;
  since: string;
  handed_over: boolean;
  tx_count: number;
  volume_l: number;
  amount: number;
  /** Litres by totaliser (this opening - previous closing); also counts unrecorded dispensing. */
  meter_volume_l: number;
}

/** GET /stations/:id/shifts/current. since_last_shift is set when no shift is open. */
export interface CurrentShiftResponse {
  shift: ShiftDetail | null;
  since_last_shift?: { last_shift_id: string | number; since: string; tx_count: number; volume_l: number; amount: number } | null;
}

/** GET /stations/:id/shifts rows (newest first). */
export interface ShiftListItem {
  id: string | number;
  status: 'open' | 'closed';
  opened_at: string;
  opened_by_name: string | null;
  closed_at: string | null;
  closed_by_name: string | null;
  cash_declared: number | null;
  mobile_money_declared?: number | null;
  card_declared?: number | null;
  close_approval?: 'password' | 'biometric' | null;
  has_notes?: boolean;
  /** Recorded sales in the shift (so far, while open). */
  recorded_amount?: number;
  /** Declared takings - sales; null while open. */
  cash_difference?: number | null;
}

/** GET /performance/stations: stations ranked by a composite 0-100 score (owners / managers: sales,
 * growth, stock accuracy and shift cash). Managers see other company stations masked. */
export type PerformancePeriod = 'today' | '7d' | '30d';
export interface StationPerformanceRow {
  rank: number;
  station_id: string | null;
  code: string | null;
  name: string | null;
  province_name: string | null;
  company_name: string;
  masked: boolean;
  score: number | null;
  metrics: {
    sales_volume_l?: number;
    sales_amount?: number;
    growth_pct?: number | null;
    abs_variance_pct?: number | null;
    cash_diff_pct?: number | null;
  };
  scores: Record<string, number | null>;
}
export interface StationPerformance {
  lens: 'erb' | 'zra' | 'operator';
  period: { key: string; from: string; to: string; days: number };
  weights: { metric: string; weight: number }[];
  metrics: { key: string; label: string; unit: string; scoring: string }[];
  total: number;
  items: StationPerformanceRow[];
  top: StationPerformanceRow[];
  bottom: StationPerformanceRow[];
}
