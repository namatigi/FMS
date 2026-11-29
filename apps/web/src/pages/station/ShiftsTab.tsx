import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../api/endpoints';
import { formatDateTime, formatLitres, formatNumber, formatZMW, lusakaDate, num, numOrNull } from '../../lib/format';
import { downloadBlob, toCsv } from '../../lib/csv';
import type { AttendantRow, ShiftRow } from '../../types';
import { Badge, Card, DateRange, Empty, Kpi, QueryView } from '../../components/ui';
import { DataTable } from '../../components/DataTable';

const DEFAULT_THRESHOLD = 50;

/** Declared takings (cash + mobile money + card) vs recorded sales, for a closed shift. */
export function shiftResult(r: ShiftRow): { label: string; tone: 'good' | 'warn' | 'bad' | 'neutral' } {
  const d = numOrNull(r.cash_difference);
  if (r.status === 'open' || d === null) return { label: 'Open', tone: 'neutral' };
  const limit = numOrNull(r.cash_note_threshold) ?? DEFAULT_THRESHOLD;
  if (Math.abs(d) < 0.005) return { label: 'Balanced', tone: 'good' };
  const text = `${d < 0 ? '▼ Short' : '▲ Over'} ${formatZMW(Math.abs(d))}`;
  return { label: text, tone: Math.abs(d) > limit ? 'bad' : 'warn' };
}

/** Sales made with no shift open just before this shift (not handed over). */
export function hasGap(r: ShiftRow): boolean {
  return !r.previous_shift_id && num(r.gap_tx_count) > 0;
}

/**
 * Non-cash sales tagged by staff but missing from the declaration: a closed shift whose declared mobile
 * money or card is below what was tagged (by more than K 0.50). Null when nothing is missing.
 */
export function undeclaredTagged(r: ShiftRow): { mobile_money: number; card: number } | null {
  if (r.status !== 'closed') return null;
  const mm = num(r.tagged_mobile_money) - num(r.mobile_money_declared);
  const cd = num(r.tagged_card) - num(r.card_declared);
  const out = { mobile_money: mm > 0.5 ? mm : 0, card: cd > 0.5 ? cd : 0 };
  return out.mobile_money || out.card ? out : null;
}

/** A shift an owner should look at: difference above the note threshold, sales with no shift open before it,
 * closed without an approval on record, or tagged mobile money / card that was not declared. */
export function needsAttention(r: ShiftRow): boolean {
  const d = numOrNull(r.cash_difference);
  const limit = numOrNull(r.cash_note_threshold) ?? DEFAULT_THRESHOLD;
  return (d !== null && Math.abs(d) > limit) || hasGap(r) || (r.status === 'closed' && !r.close_approval) || !!undeclaredTagged(r);
}

/** "MoMo K 500.00 · Card K 200.00 · Cash K 100.00" for the sales staff tagged, or null. */
export function taggedText(r: ShiftRow): string | null {
  const parts = [
    num(r.tagged_mobile_money) ? `MoMo ${formatZMW(r.tagged_mobile_money)}` : null,
    num(r.tagged_card) ? `Card ${formatZMW(r.tagged_card)}` : null,
    num(r.tagged_cash) ? `Cash ${formatZMW(r.tagged_cash)}` : null,
  ].filter(Boolean);
  return parts.length ? parts.join(' · ') : null;
}

function approvalText(a: ShiftRow['close_approval']): string {
  return a === 'password' ? 'Password' : a === 'biometric' ? 'Fingerprint / face' : '—';
}

/** Takings per attendant for the period: who served the sales, and how they were paid. */
function AttendantsCard({ stationId, range }: { stationId: string; range: { from: string; to: string } }) {
  const q = useQuery({
    queryKey: ['attendants', stationId, range],
    queryFn: () => api.attendants(stationId, { from: range.from, to: range.to }),
  });
  return (
    <Card
      title="Sales by attendant"
      subtitle="Who served the sales in this period, from the attendant's tag or their PTS-2 user, and how the sales were paid. Name attendants in Admin (Attendant tags, PTS-2 attendants)."
    >
      <QueryView q={q} empty={<Empty title="No sales in this period" />}>
        {(rows) => {
          const total = rows.reduce((a, r) => a + num(r.amount), 0);
          const unnamed = rows.filter((r) => !r.named);
          return (
            <>
              {unnamed.length ? (
                <p className="muted small" data-testid="attendants-unnamed">
                  {formatZMW(unnamed.reduce((a, r) => a + num(r.amount), 0))} of {formatZMW(total)} is not linked to a named attendant.
                </p>
              ) : null}
              <DataTable
                dense
                caption="Sales by attendant"
                rows={rows}
                rowKey={(r: AttendantRow) => r.attendant}
                columns={[
                  {
                    key: 'attendant',
                    header: 'Attendant',
                    render: (r) => (r.named ? r.attendant : <span className="muted">{r.attendant}</span>),
                  },
                  { key: 'tx_count', header: 'Sales', align: 'right', render: (r) => formatNumber(r.tx_count) },
                  { key: 'volume_l', header: 'Litres', align: 'right', render: (r) => formatLitres(r.volume_l) },
                  { key: 'amount', header: 'Amount', align: 'right', render: (r) => formatZMW(r.amount) },
                  {
                    key: 'share',
                    header: 'Share',
                    align: 'right',
                    sortValue: (r: AttendantRow) => num(r.amount),
                    render: (r) => (total ? `${Math.round((num(r.amount) / total) * 100)}%` : '—'),
                  },
                  { key: 'tagged_mobile_money', header: 'Mobile money', align: 'right', render: (r) => formatZMW(r.tagged_mobile_money) },
                  { key: 'tagged_card', header: 'Card', align: 'right', render: (r) => formatZMW(r.tagged_card) },
                  { key: 'tagged_cash', header: 'Cash (tagged)', align: 'right', render: (r) => formatZMW(r.tagged_cash) },
                  { key: 'untagged', header: 'Not tagged', align: 'right', render: (r) => formatZMW(r.untagged) },
                  {
                    key: 'last_sale_at',
                    header: 'Sales between',
                    render: (r) => (r.first_sale_at ? `${formatDateTime(r.first_sale_at)} – ${formatDateTime(r.last_sale_at)}` : '—'),
                  },
                ]}
              />
            </>
          );
        }}
      </QueryView>
    </Card>
  );
}

export default function ShiftsTab({ stationId }: { stationId: string }) {
  const [range, setRange] = useState({ from: lusakaDate(-6), to: lusakaDate(0) });
  const q = useQuery({
    queryKey: ['shifts', stationId, range],
    queryFn: () => api.shifts(stationId, { from: range.from, to: range.to, limit: 500 }),
  });
  const exportCsv = (rows: ShiftRow[]) =>
    downloadBlob(
      toCsv(
        rows.map((r) => ({
          opened_at: r.opened_at,
          closed_at: r.closed_at,
          opened_by: r.opened_by_name,
          closed_by: r.closed_by_name,
          sales: r.recorded_amount,
          cash: r.cash_declared,
          mobile_money: r.mobile_money_declared,
          card: r.card_declared,
          tagged_mobile_money: r.tagged_mobile_money ?? 0,
          tagged_card: r.tagged_card ?? 0,
          tagged_cash: r.tagged_cash ?? 0,
          tagged_sales: r.tagged_tx_count ?? 0,
          difference: r.cash_difference,
          sales_with_no_shift_before: r.previous_shift_id ? 0 : r.gap_amount,
          approval: r.close_approval,
          reprints: r.reprint_count ?? 0,
          reprints_failed: r.reprint_failed ?? 0,
          notes: r.notes,
        })),
      ),
      `shifts_${range.from}_${range.to}.csv`,
    );

  return (
    <>
    <Card
      title="Shifts"
      subtitle="Takings declared at close (cash, mobile money and card) against recorded sales. Also how staff tagged the sales. Highlighted: a difference above the note threshold, sales made with no shift open, no approval on record, or tagged mobile money or card that was not declared."
      actions={
        <button type="button" className="btn btn-sm" disabled={!q.data?.length} onClick={() => q.data && exportCsv(q.data)}>
          Export CSV
        </button>
      }
    >
      <div className="toolbar">
        <DateRange from={range.from} to={range.to} onChange={(from, to) => setRange({ from, to })} />
      </div>
      <QueryView q={q} empty={<Empty title="No shifts in this period">Shifts appear here once station operators open them in the mobile app.</Empty>}>
        {(rows) => {
          const closed = rows.filter((r) => r.status === 'closed');
          const net = closed.reduce((a, r) => a + num(r.cash_difference), 0);
          const short = closed.filter((r) => num(r.cash_difference) < -0.005).reduce((a, r) => a + num(r.cash_difference), 0);
          const gaps = rows.filter(hasGap);
          const attention = rows.filter(needsAttention);
          const taggedNonCash = rows.reduce((a, r) => a + num(r.tagged_mobile_money) + num(r.tagged_card), 0);
          const taggedSales = rows.reduce((a, r) => a + num(r.tagged_tx_count), 0);
          const undeclared = rows.map(undeclaredTagged).filter((u): u is { mobile_money: number; card: number } => !!u);
          const reprints = rows.reduce((a, r) => a + num(r.reprint_count), 0);
          const reprintsFailed = rows.reduce((a, r) => a + num(r.reprint_failed), 0);
          return (
            <>
              <div className="kpi-grid" aria-label="Shift totals">
                <Kpi label="Shifts" value={formatNumber(rows.length)} sub={`${closed.length} closed, ${rows.length - closed.length} open`} />
                <Kpi label="Sales in shifts" value={formatZMW(rows.reduce((a, r) => a + num(r.recorded_amount), 0))} />
                <Kpi
                  label="Net difference"
                  value={Math.abs(net) < 0.005 ? 'Balanced' : `${net < 0 ? 'Short' : 'Over'} ${formatZMW(Math.abs(net))}`}
                  sub={short ? `Shortages ${formatZMW(Math.abs(short))}` : 'No shortages'}
                  tone={Math.abs(net) < 0.005 ? 'good' : net < 0 ? 'bad' : 'warn'}
                />
                <Kpi
                  label="Sales with no shift open"
                  value={formatZMW(gaps.reduce((a, r) => a + num(r.gap_amount), 0))}
                  sub={`${formatLitres(gaps.reduce((a, r) => a + num(r.gap_volume_l), 0))} before ${gaps.length} ${gaps.length === 1 ? 'shift' : 'shifts'}`}
                  tone={gaps.length ? 'warn' : 'good'}
                />
                <Kpi
                  label="Tagged mobile money and card"
                  value={formatZMW(taggedNonCash)}
                  sub={
                    undeclared.length
                      ? `${formatZMW(undeclared.reduce((a, u) => a + u.mobile_money + u.card, 0))} not declared in ${undeclared.length} ${undeclared.length === 1 ? 'shift' : 'shifts'}`
                      : `${formatNumber(taggedSales)} ${taggedSales === 1 ? 'sale' : 'sales'} tagged`
                  }
                  tone={undeclared.length ? 'bad' : 'info'}
                />
                <Kpi
                  label="Receipts reprinted"
                  value={formatNumber(reprints)}
                  sub={reprintsFailed ? `${formatNumber(reprintsFailed)} failed or expired` : 'At the station printer'}
                  tone={reprintsFailed ? 'warn' : undefined}
                />
                <Kpi label="Need attention" value={formatNumber(attention.length)} tone={attention.length ? 'bad' : 'good'} />
              </div>
              <DataTable
                dense
                caption="Shifts"
                rows={rows}
                rowKey={(r) => String(r.id)}
                rowClassName={(r) => {
                  const res = shiftResult(r);
                  return res.tone === 'bad' ? 'row-bad' : needsAttention(r) ? 'row-warn' : undefined;
                }}
                columns={[
                  { key: 'opened_at', header: 'Opened', render: (r) => formatDateTime(r.opened_at) },
                  { key: 'closed_at', header: 'Closed', render: (r) => (r.closed_at ? formatDateTime(r.closed_at) : <Badge tone="info">Open</Badge>) },
                  {
                    key: 'opened_by_name',
                    header: 'Staff',
                    render: (r) =>
                      r.closed_by_name && r.closed_by_name !== r.opened_by_name ? `${r.opened_by_name ?? '—'} → ${r.closed_by_name}` : (r.opened_by_name ?? '—'),
                  },
                  { key: 'recorded_amount', header: 'Sales', align: 'right', render: (r) => formatZMW(r.recorded_amount) },
                  { key: 'cash_declared', header: 'Cash', align: 'right', render: (r) => formatZMW(r.cash_declared) },
                  { key: 'mobile_money_declared', header: 'Mobile money', align: 'right', render: (r) => formatZMW(r.mobile_money_declared ?? (r.status === 'closed' ? 0 : null)) },
                  { key: 'card_declared', header: 'Card', align: 'right', render: (r) => formatZMW(r.card_declared ?? (r.status === 'closed' ? 0 : null)) },
                  {
                    key: 'tagged_mobile_money',
                    header: 'Tagged by staff',
                    sortValue: (r: ShiftRow) => num(r.tagged_mobile_money) + num(r.tagged_card),
                    render: (r) => {
                      const text = taggedText(r);
                      const missing = undeclaredTagged(r);
                      if (!text) return '—';
                      return (
                        <span title={`${formatNumber(r.tagged_tx_count)} of ${formatNumber(r.tx_count)} sales tagged`}>
                          {text}
                          {missing ? (
                            <span className="text-bad small" style={{ display: 'block' }}>
                              Not declared:{missing.mobile_money ? ` MoMo ${formatZMW(missing.mobile_money)}` : ''}
                              {missing.card ? ` Card ${formatZMW(missing.card)}` : ''}
                            </span>
                          ) : null}
                        </span>
                      );
                    },
                  },
                  {
                    key: 'cash_difference',
                    header: 'Result',
                    align: 'right',
                    sortValue: (r: ShiftRow) => numOrNull(r.cash_difference),
                    render: (r) => {
                      const res = shiftResult(r);
                      return <Badge tone={res.tone}>{res.label}</Badge>;
                    },
                  },
                  {
                    key: 'gap_amount',
                    header: 'Sales before (no shift)',
                    align: 'right',
                    sortValue: (r: ShiftRow) => (r.previous_shift_id ? 0 : num(r.gap_amount)),
                    render: (r) =>
                      r.previous_shift_id ? (
                        <span className="muted">Handed over</span>
                      ) : hasGap(r) ? (
                        <span className="text-warn" title={formatLitres(r.gap_volume_l, 2)}>
                          {formatZMW(r.gap_amount)} · {formatNumber(r.gap_tx_count)} {num(r.gap_tx_count) === 1 ? 'sale' : 'sales'}
                        </span>
                      ) : (
                        '—'
                      ),
                  },
                  {
                    key: 'reprint_count',
                    header: 'Reprints',
                    align: 'right',
                    render: (r) =>
                      num(r.reprint_count) ? (
                        <span className={num(r.reprint_failed) ? 'text-warn' : undefined}>
                          {formatNumber(r.reprint_count)}
                          {num(r.reprint_failed) ? ` (${formatNumber(r.reprint_failed)} failed)` : ''}
                        </span>
                      ) : (
                        '—'
                      ),
                  },
                  {
                    key: 'close_approval',
                    header: 'Approval',
                    render: (r) => (r.status === 'closed' && !r.close_approval ? <span className="text-warn">None</span> : approvalText(r.close_approval)),
                  },
                  { key: 'notes', header: 'Notes', sortable: false, render: (r) => r.notes || '—' },
                ]}
              />
            </>
          );
        }}
      </QueryView>
    </Card>
    {/* same period as the shifts above */}
    <AttendantsCard stationId={stationId} range={range} />
    </>
  );
}
