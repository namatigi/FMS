/** Pure helpers for shift readings and delivery paperwork (no React). */
import type { Pump, ShiftReadingInput } from '../api/types';
import { toNum } from './format';

/**
 * Parse a typed decimal ("12,345.6", " 50 ") into a number. Returns null for empty input and
 * NaN for anything that is not a non-negative number.
 */
export function parseDecimal(raw: string): number | null {
  const s = raw.trim().replace(/[\s,]/g, '');
  if (!s) return null;
  if (!/^\d+(\.\d+)?$/.test(s) && !/^\.\d+$/.test(s)) return NaN;
  return Number(s);
}

export const readingKey = (pumpNo: number, nozzleNo: number) => `${pumpNo}-${nozzleNo}`;

export interface NozzleRef {
  key: string;
  pump_no: number;
  nozzle_no: number;
  label: string;
  /** Current totaliser as text (what the pump display shows), '' when unknown. */
  initial: string;
  /** When the nozzle last reported its totaliser (its latest sale), ISO time or null. */
  asOf: string | null;
}

/** Every pump/nozzle in display order, with its current totaliser (from its latest sale) as the prefilled value. */
export function nozzleRefs(pumps: Pump[], labelOf: (code: string | null) => string): NozzleRef[] {
  return [...pumps]
    .sort((a, b) => a.pump_no - b.pump_no)
    .flatMap((p) =>
      [...p.nozzles]
        .sort((a, b) => a.nozzle_no - b.nozzle_no)
        .map((n) => {
          const tot = toNum(n.total_volume_l);
          return {
            key: readingKey(p.pump_no, n.nozzle_no),
            pump_no: p.pump_no,
            nozzle_no: n.nozzle_no,
            label: `Pump ${p.pump_no} · Nozzle ${n.nozzle_no} · ${n.grade_name ?? labelOf(n.product_code)}`,
            initial: tot === null ? '' : String(Math.round(tot * 100) / 100),
            asOf: n.last_sale_at ?? null,
          };
        }),
    );
}

/**
 * Manual readings for the nozzles whose value the operator changed from the prefill. Nozzles left
 * as prefilled are omitted so the server records their latest-sale totaliser (`source: 'auto'`).
 */
export function manualReadings(
  refs: NozzleRef[],
  values: Record<string, string>,
): { readings: ShiftReadingInput[]; errors: Record<string, string> } {
  const readings: ShiftReadingInput[] = [];
  const errors: Record<string, string> = {};
  for (const r of refs) {
    const v = values[r.key];
    if (v === undefined || v.trim() === r.initial.trim()) continue;
    const n = parseDecimal(v);
    if (n === null) continue; // cleared: fall back to the automatic reading
    if (Number.isNaN(n)) {
      errors[r.key] = 'Enter the litres shown on the pump, e.g. 123456.78';
      continue;
    }
    readings.push({ pump_no: r.pump_no, nozzle_no: r.nozzle_no, total_volume_l: n });
  }
  return { readings, errors };
}

/** Received litres of a delivery: received_volume_l, else end - start volume. */
export function receivedLitres(d: {
  received_volume_l: number | null;
  end_volume_l?: number | null;
  start_volume_l?: number | null;
}): number {
  return toNum(d.received_volume_l) ?? (toNum(d.end_volume_l) ?? 0) - (toNum(d.start_volume_l) ?? 0);
}

/** Received vs invoiced differences larger than this are flagged (same as station detail). */
export const DELIVERY_DIFF_FLAG_L = 50;
