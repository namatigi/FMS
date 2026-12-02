import React, { useState } from 'react';
import { Pressable, View } from 'react-native';
import type { ShiftDetail, ShiftGap, ShiftNozzle, ShiftReading } from '../api/types';
import { formatDateTime, formatLitres, formatNumber, formatTimeHHMM, formatZmw, productLabel, toNum } from '../lib/format';
import { FUEL_OUTLINE, fuelColor, space, useTheme, type Palette } from '../theme';
import { Badge, Card, KV, Row, StatTile, T } from './ui';

/** Litres treated as "no unrecorded fuel" (rounding of totalisers). */
const UNRECORDED_EPS = 0.005;

export function hasUnrecorded(v: number | null | undefined): boolean {
  const n = toNum(v);
  return n !== null && n > UNRECORDED_EPS;
}

/** A nozzle that dispensed fuel, recorded a sale or shows unrecorded litres during the shift. */
export function nozzleMoved(n: ShiftNozzle): boolean {
  if (n.meter_reset) return true;
  const meter = toNum(n.meter_volume_l);
  const unrec = toNum(n.unrecorded_l);
  return n.tx_count > 0 || (meter !== null && Math.abs(meter) > UNRECORDED_EPS) || (unrec !== null && Math.abs(unrec) > UNRECORDED_EPS);
}

/** True when fuel left the pumps between the previous shift and this one (not handed over). */
export function gapHasFuel(g: ShiftGap | null | undefined): boolean {
  if (!g || g.handed_over) return false;
  return g.tx_count > 0 || Math.abs(toNum(g.meter_volume_l) ?? 0) > UNRECORDED_EPS;
}

/** Wording for how a close was approved. */
export function approvalLabel(a: ShiftDetail['close_approval']): string | null {
  if (a === 'password') return 'Approved with password';
  if (a === 'biometric') return 'Approved with fingerprint or face';
  return null;
}

/** Fuel sold before this shift while no shift was open, or a note that it was handed over. */
function GapNotice({ gap }: { gap: ShiftGap | null | undefined }) {
  const t = useTheme();
  if (!gap) return null;
  if (gap.handed_over) {
    return (
      <T variant="small" testID="shift-handed-over">
        Handed over from the previous shift: opening readings are its closing readings.
      </T>
    );
  }
  if (!gapHasFuel(gap)) return null;
  const litres = Math.max(toNum(gap.meter_volume_l) ?? 0, toNum(gap.volume_l) ?? 0);
  return (
    <View
      testID="shift-gap-before"
      accessibilityRole="alert"
      style={{ gap: 2, padding: space.md, borderRadius: 8, borderWidth: 2, borderColor: t.warning }}
    >
      <T style={{ fontWeight: '800' }} color={t.warning}>
        ▲ Fuel sold with no shift open
      </T>
      <T variant="muted">
        {formatLitres(litres, 2)} in {formatNumber(gap.tx_count)} {gap.tx_count === 1 ? 'sale' : 'sales'} ({formatZmw(gap.amount)}) between
        the last shift closing at {formatTimeHHMM(gap.since)} and this one opening. It is not counted in either shift.
      </T>
    </View>
  );
}

/**
 * Short (negative) = danger, over = warning, balanced = success. `icon` repeats the meaning
 * without colour (▼ short, ▲ over, ✓ balanced) for colour-blind users and sunlight glare.
 */
export function cashDiffStyle(t: Palette, diff: number | null | undefined): { label: string; color: string; icon: string } {
  const n = toNum(diff);
  if (n === null) return { label: '—', color: t.textMuted, icon: '' };
  if (Math.abs(n) < 0.005) return { label: 'Balanced', color: t.success, icon: '✓' };
  if (n < 0) return { label: `Short ${formatZmw(Math.abs(n))}`, color: t.danger, icon: '▼' };
  return { label: `Over ${formatZmw(n)}`, color: t.warning, icon: '▲' };
}

/** Where a stored totaliser reading came from. */
export function readingSource(r: ShiftReading | undefined): string {
  if (!r) return '';
  return r.source === 'manual' ? 'entered from pump display' : 'from last sale';
}

/** One opening/closing totaliser line: value plus where it came from. */
function ReadingLine({ testID, label, r, missing }: { testID: string; label: string; r: ShiftReading | undefined; missing: string }) {
  return (
    <View testID={testID}>
      <KV k={label} v={r ? formatLitres(r.total_volume_l, 2) : missing} />
      {r ? (
        <T variant="small" style={{ textAlign: 'right' }}>
          {readingSource(r)}
        </T>
      ) : null}
    </View>
  );
}

function NozzleRow({
  n,
  opening,
  closing,
  closed,
}: {
  n: ShiftNozzle;
  opening: ShiftReading | undefined;
  closing: ShiftReading | undefined;
  closed: boolean;
}) {
  const t = useTheme();
  const unrec = hasUnrecorded(n.unrecorded_l);
  const id = `shift-nozzle-${n.pump_no}-${n.nozzle_no}`;
  return (
    <View
      testID={id}
      accessibilityLabel={`Pump ${n.pump_no} nozzle ${n.nozzle_no}: meter ${formatLitres(n.meter_volume_l, 2)}, recorded ${formatLitres(n.recorded_volume_l, 2)}${unrec ? `, unrecorded ${formatLitres(n.unrecorded_l, 2)}` : ''}`}
      style={{
        gap: 2,
        paddingVertical: space.sm,
        borderTopWidth: 1,
        borderTopColor: t.border,
      }}
    >
      <Row>
        <View
          style={{ width: 10, height: 10, borderRadius: 5, borderWidth: 1, borderColor: FUEL_OUTLINE, backgroundColor: fuelColor(t, n.product_code) }}
        />
        <T style={{ fontWeight: '700', flex: 1 }}>
          Pump {n.pump_no} · Nozzle {n.nozzle_no} · {productLabel(n.product_code)}
        </T>
      </Row>
      <ReadingLine testID={`${id}-open`} label="Opening totaliser" r={opening} missing="—" />
      <ReadingLine testID={`${id}-close`} label="Closing totaliser" r={closing} missing={closed ? '—' : 'shift still open'} />
      {n.meter_reset ? (
        <T variant="small" color={t.danger} testID={`${id}-meter-reset`}>
          Meter went backwards: reset or replaced, or a reading is wrong. Litres unknown; check the pump and record its
          reading.
        </T>
      ) : null}
      <KV k="By meter" v={formatLitres(n.meter_volume_l, 2)} />
      <KV k={`Recorded (${formatNumber(n.tx_count)} sales)`} v={formatLitres(n.recorded_volume_l, 2)} />
      <KV
        k="Unrecorded"
        v={formatLitres(n.unrecorded_l, 2)}
        vColor={unrec ? t.danger : undefined}
      />
      <KV k="Amount" v={formatZmw(n.recorded_amount)} />
    </View>
  );
}

/**
 * Shift reconciliation: litres by meter vs recorded sales, unrecorded litres, sales amount and,
 * once closed, cash declared vs sales.
 */
export function ShiftSummary({ shift, testID = 'shift-summary' }: { shift: ShiftDetail; testID?: string }) {
  const t = useTheme();
  const { totals, nozzles, cash_difference } = shift.summary;
  const closed = shift.status === 'closed';
  const unrec = hasUnrecorded(totals.unrecorded_l);
  const resets = totals.meter_resets ?? 0;
  const cash = cashDiffStyle(t, cash_difference);
  const sorted = [...nozzles].sort((a, b) => a.pump_no - b.pump_no || a.nozzle_no - b.nozzle_no);
  const byNozzle = (rs: ShiftReading[] | undefined) => new Map((rs ?? []).map((r) => [`${r.pump_no}-${r.nozzle_no}`, r]));
  const opening = byNozzle(shift.readings?.open);
  const closing = byNozzle(shift.readings?.close);
  // Nozzles with no activity are folded into one row so the shift fits on a phone screen.
  const moved = sorted.filter(nozzleMoved);
  const idle = sorted.filter((n) => !nozzleMoved(n));
  const [showIdle, setShowIdle] = useState(false);
  const row = (n: ShiftNozzle) => {
    const key = `${n.pump_no}-${n.nozzle_no}`;
    return <NozzleRow key={key} n={n} opening={opening.get(key)} closing={closing.get(key)} closed={closed} />;
  };

  return (
    <View testID={testID} style={{ gap: space.md }}>
      <Card>
        <Row style={{ justifyContent: 'space-between' }}>
          <T variant="h2">{closed ? 'Closed shift' : 'Open shift'}</T>
          <Badge label={closed ? 'CLOSED' : 'OPEN'} color={closed ? t.textMuted : t.success} />
        </Row>
        <KV k="Opened" v={`${formatDateTime(shift.opened_at)}${shift.opened_by ? ` · ${shift.opened_by.name}` : ''}`} />
        {closed ? (
          <KV k="Closed" v={`${formatDateTime(shift.closed_at)}${shift.closed_by ? ` · ${shift.closed_by.name}` : ''}`} />
        ) : null}
        {shift.notes ? <T variant="muted">Notes: {shift.notes}</T> : null}
        {closed && approvalLabel(shift.close_approval) ? (
          <T variant="small" testID="shift-approval">
            {approvalLabel(shift.close_approval)}
          </T>
        ) : null}
        <GapNotice gap={shift.gap_before} />
      </Card>

      <Row style={{ flexWrap: 'wrap' }} gap={space.md}>
        <StatTile testID="shift-meter-l" label="By meter" value={formatLitres(totals.meter_volume_l)} sub="closing − opening" />
        <StatTile
          testID="shift-recorded-l"
          label="Recorded"
          value={formatLitres(totals.recorded_volume_l)}
          sub={`${formatNumber(totals.tx_count)} sales`}
        />
      </Row>
      <Row style={{ flexWrap: 'wrap' }} gap={space.md}>
        <StatTile
          testID="shift-unrecorded-l"
          label="Unrecorded"
          value={formatLitres(totals.unrecorded_l, 1)}
          color={unrec || resets ? t.danger : t.success}
          sub={
            resets
              ? `${unrec ? 'dispensed without a sale' : 'none found'}; ${resets} ${resets === 1 ? 'meter' : 'meters'} went backwards, not counted`
              : unrec
                ? 'dispensed without a sale'
                : 'all fuel recorded'
          }
        />
        <StatTile testID="shift-amount" label="Sales" value={formatZmw(totals.recorded_amount)} sub={`${formatNumber(totals.tx_count)} sales, all payment types`} />
      </Row>

      {closed ? (
        <Card testID="shift-cash" style={{ borderWidth: 2, borderColor: cash.color }}>
          <T variant="label">Cash</T>
          <KV k="Cash counted" v={formatZmw(shift.cash_declared)} />
          <KV k="Mobile money" v={formatZmw(shift.summary.payments?.mobile_money ?? shift.mobile_money_declared ?? 0)} />
          <KV k="Card" v={formatZmw(shift.summary.payments?.card ?? shift.card_declared ?? 0)} />
          <KV k="Total declared" v={formatZmw(shift.summary.payments?.total_declared ?? shift.cash_declared)} />
          <KV k="Sales recorded" v={formatZmw(totals.recorded_amount)} />
          <Row style={{ justifyContent: 'space-between' }}>
            <T variant="muted">Difference</T>
            <T testID="shift-cash-diff" variant="h2" color={cash.color}>
              {cash.label}
            </T>
          </Row>
        </Card>
      ) : null}

      <Card>
        <T variant="label">By nozzle</T>
        {sorted.length === 0 ? <T variant="muted">No nozzles.</T> : null}
        {sorted.length > 0 && moved.length === 0 ? (
          <T variant="muted" testID="shift-no-activity">
            No fuel dispensed {closed ? 'during this shift' : 'yet'}.
          </T>
        ) : null}
        {moved.map(row)}
        {idle.length > 0 ? (
          <Pressable
            testID="shift-idle-toggle"
            accessibilityRole="button"
            accessibilityState={{ expanded: showIdle }}
            accessibilityLabel={`${idle.length} ${idle.length === 1 ? 'nozzle' : 'nozzles'} with no sales. ${showIdle ? 'Hide' : 'Show'}`}
            onPress={() => setShowIdle((v) => !v)}
            style={{ minHeight: 44, flexDirection: 'row', alignItems: 'center', borderTopWidth: 1, borderTopColor: t.border }}
          >
            <T variant="muted" style={{ flex: 1 }}>
              {idle.length} {idle.length === 1 ? 'nozzle' : 'nozzles'} with no sales
            </T>
            <T color={t.primary} style={{ fontWeight: '700' }}>
              {showIdle ? 'Hide ▴' : 'Show ▾'}
            </T>
          </Pressable>
        ) : null}
        {showIdle ? idle.map(row) : null}
      </Card>
    </View>
  );
}
