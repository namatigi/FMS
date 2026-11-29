import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../api/endpoints';
import { formatDateTime, formatLitres, formatNumber, formatZMW, lusakaDate, num, numOrNull } from '../../lib/format';
import { downloadBlob, toCsv } from '../../lib/csv';
import type { ShiftRow } from '../../types';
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

/** A shift an owner should look at: difference above the note threshold, sales with no shift open before it,
 * or closed without an approval on record. */
export function needsAttention(r: ShiftRow): boolean {
  const d = numOrNull(r.cash_difference);
  const limit = numOrNull(r.cash_note_threshold) ?? DEFAULT_THRESHOLD;
  return (d !== null && Math.abs(d) > limit) || hasGap(r) || (r.status === 'closed' && !r.close_approval);
}

function approvalText(a: ShiftRow['close_approval']): string {
  return a === 'password' ? 'Password' : a === 'biometric' ? 'Fingerprint / face' : '—';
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
          difference: r.cash_difference,
          sales_with_no_shift_before: r.previous_shift_id ? 0 : r.gap_amount,
          approval: r.close_approval,
          notes: r.notes,
        })),
      ),
      `shifts_${range.from}_${range.to}.csv`,
    );

  return (
    <Card
      title="Shifts"
      subtitle="Takings declared at close (cash, mobile money and card) against recorded sales. Highlighted: a difference above the note threshold, sales made with no shift open, or no approval on record."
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
  );
}
