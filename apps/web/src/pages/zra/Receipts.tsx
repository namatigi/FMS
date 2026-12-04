import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../../api/endpoints';
import { asItems } from '../../api/client';
import { formatDateTime, formatLitres, formatNumber, formatZMW, lusakaDate, lusakaDayEndISO, lusakaDayStartISO } from '../../lib/format';
import { downloadBlob, toCsv } from '../../lib/csv';
import { productLabel, type FiscalReceipt, type Page, type ReprintStatus } from '../../types';

const PAGE_SIZE = 100;
import { Badge, Card, DateRange, Field, FiscalBadge, Kpi, PageHeader, QueryView } from '../../components/ui';
import { DataTable } from '../../components/DataTable';
import TransactionsTab from '../station/TransactionsTab';
import { newestReprint, ReceiptQrModal, reprintPending } from './ReceiptQr';

function StationPicker({ value, onChange, allowAll = true }: { value: string; onChange: (v: string) => void; allowAll?: boolean }) {
  const q = useQuery({ queryKey: ['stations', 'all'], queryFn: () => api.stations(), staleTime: 300_000 });
  return (
    <Field label="Station">
      {(id) => (
        <select id={id} value={value} onChange={(e) => onChange(e.target.value)} disabled={q.isPending}>
          {allowAll ? <option value="">All stations</option> : <option value="">Select a station…</option>}
          {(q.data ?? []).map((s) => (
            <option key={s.id} value={s.id}>
              {s.code} · {s.name}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

export default function Receipts() {
  const [station, setStationRaw] = useState('');
  const [status, setStatusRaw] = useState('');
  const [range, setRangeRaw] = useState({ from: lusakaDate(-1), to: lusakaDate(0) });
  const [openId, setOpenId] = useState<FiscalReceipt['id'] | null>(null);
  const [sent, setSent] = useState<{ id: FiscalReceipt['id']; status: ReprintStatus } | null>(null);
  // Pages of PAGE_SIZE, newest first: a cursor stack [undefined, c1, c2, …]; the current page is the last.
  const [cursors, setCursors] = useState<(string | undefined)[]>([undefined]);
  const cursor = cursors[cursors.length - 1];
  // A new filter starts again at page 1, in the same update: an effect would run after the render and
  // fetch once with the old filters' page cursor.
  const refilter =
    <V,>(set: (v: V) => void) =>
    (v: V) => {
      setCursors([undefined]);
      set(v);
    };
  const setStation = refilter(setStationRaw);
  const setStatus = refilter(setStatusRaw);
  const setRange = refilter(setRangeRaw);
  const q = useQuery({
    queryKey: ['fiscal', station, status, range, cursor],
    queryFn: async (): Promise<Page<FiscalReceipt>> => {
      const res = await api.receipts({ station_id: station || undefined, status: status || undefined, from: lusakaDayStartISO(range.from), to: lusakaDayEndISO(range.to), limit: PAGE_SIZE, cursor });
      return Array.isArray(res) ? { items: res, next_cursor: null } : { items: asItems<FiscalReceipt>(res), next_cursor: res.next_cursor ?? null };
    },
    placeholderData: (p) => p,
    // while a reprint is on its way to the station, follow its status
    refetchInterval: (query) => {
      if (openId == null) return false;
      const r = (query.state.data?.items ?? []).find((x) => x.id === openId);
      const mine = sent && sent.id === openId ? sent.status : null;
      return reprintPending(newestReprint(r?.last_reprint, mine)) ? 5000 : false;
    },
  });
  const rows = q.data?.items;
  const first = (cursors.length - 1) * PAGE_SIZE + 1;
  const open = openId == null ? null : (rows ?? []).find((r) => r.id === openId) ?? null;
  // The list is paged (newest first), so the tiles count every matching receipt on the server.
  const summary = useQuery({
    queryKey: ['fiscal', 'summary', station, status, range],
    queryFn: () =>
      api.receiptsSummary({ station_id: station || undefined, status: status || undefined, from: lusakaDayStartISO(range.from), to: lusakaDayEndISO(range.to) }),
    placeholderData: (p) => p,
  });
  const totals = summary.data;
  return (
    <>
      <PageHeader title="Fiscal receipts" subtitle="ZRA Smart Invoice (VSDC) signing status for every sale" />
      <Card>
        <div className="toolbar">
          <StationPicker value={station} onChange={setStation} />
          <Field label="Status">
            {(id) => (
              <select id={id} value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">Any</option>
                <option value="signed">Signed</option>
                <option value="printed">Printed</option>
                <option value="pending">Pending</option>
                <option value="failed">Failed</option>
              </select>
            )}
          </Field>
          <DateRange from={range.from} to={range.to} onChange={(from, to) => setRange({ from, to })} />
          <div className="spacer" />
          <button type="button" className="btn" disabled={!rows?.length} onClick={() => rows && downloadBlob(toCsv(rows as unknown as Record<string, unknown>[]), `fiscal_receipts_${range.from}_${range.to}_p${cursors.length}.csv`)}>
            Export CSV (this page)
          </button>
        </div>
        {totals && (
          <div className="kpi-grid kpi-grid-4">
            <Kpi label="Receipts" value={formatNumber(totals.total)} />
            <Kpi label="Signed / printed" value={formatNumber(totals.signed + totals.printed)} tone="good" />
            <Kpi label="Pending" value={formatNumber(totals.pending)} tone={totals.pending ? 'warn' : 'good'} />
            <Kpi label="Failed" value={formatNumber(totals.failed)} tone={totals.failed ? 'bad' : 'good'} />
          </div>
        )}
        {totals && rows && rows.length > 0 && totals.total > rows.length && (
          <p className="muted" data-testid="receipts-shown">
            Receipts {formatNumber(first)}–{formatNumber(first + rows.length - 1)} of {formatNumber(totals.total)}, newest first.
          </p>
        )}
        <QueryView q={q} isEmpty={() => false}>
          {(page) => (
            <>
            <DataTable
              dense
              caption="Fiscal receipts"
              rows={page.items}
              rowKey={(r) => String(r.id)}
              emptyTitle="No receipts match"
              rowClassName={(r) => (r.status === 'failed' ? 'row-bad' : undefined)}
              columns={[
                { key: 'tx_ended_at', header: 'Sale time', render: (r) => formatDateTime(r.tx_ended_at) },
                { key: 'station_name', header: 'Station', render: (r) => r.station_name ?? r.station_id.slice(0, 8) },
                { key: 'invoice_no', header: 'Invoice no', render: (r) => <span className="mono small">{r.invoice_no}</span> },
                { key: 'product_code', header: 'Product', render: (r) => (r.product_code ? productLabel(r.product_code) : '—') },
                { key: 'volume_l', header: 'Volume', align: 'right', render: (r) => formatLitres(r.volume_l, 2) },
                { key: 'amount', header: 'Amount', align: 'right', render: (r) => formatZMW(r.amount) },
                { key: 'status', header: 'Status', render: (r) => <FiscalBadge value={r.status} /> },
                { key: 'fiscalised_by', header: 'By', render: (r) => <Badge>{r.fiscalised_by}</Badge> },
                { key: 'zra_rcpt_no', header: 'ZRA receipt', render: (r) => <span className="mono">{r.zra_rcpt_no ?? '—'}</span> },
                { key: 'zra_sdc_id', header: 'SDC ID', render: (r) => <span className="mono small">{r.zra_sdc_id ?? '—'}</span> },
                { key: 'zra_signed_at', header: 'Signed', render: (r) => formatDateTime(r.zra_signed_at) },
                { key: 'attempts', header: 'Attempts', align: 'right' },
                {
                  key: 'last_error', header: 'Last error / QR', sortable: false,
                  render: (r) =>
                    r.last_error ? (
                      <span className="text-bad small">{r.last_error}</span>
                    ) : r.zra_qr_url ? (
                      <button type="button" className="btn btn-sm" onClick={() => setOpenId(r.id)} aria-label={`Show QR code for receipt ${r.zra_rcpt_no ?? r.invoice_no}`}>
                        QR
                      </button>
                    ) : (
                      '—'
                    ),
                },
              ]}
            />
            {(cursors.length > 1 || page.next_cursor) && (
              <div className="toolbar" aria-label="Pages">
                <span className="muted">Page {cursors.length}{q.isFetching ? ' · loading…' : ''}</span>
                <button type="button" className="btn btn-sm" disabled={cursors.length <= 1} onClick={() => setCursors((c) => c.slice(0, -1))}>
                  ← Previous
                </button>
                <button type="button" className="btn btn-sm" disabled={!page.next_cursor} onClick={() => setCursors((c) => [...c, page.next_cursor ?? undefined])}>
                  Next →
                </button>
              </div>
            )}
            </>
          )}
        </QueryView>
      </Card>
      {open && (
        <ReceiptQrModal
          receipt={open}
          onClose={() => setOpenId(null)}
          sent={sent && sent.id === open.id ? sent.status : null}
          onSent={(s) => setSent({ id: open.id, status: s })}
        />
      )}
    </>
  );
}

export function ZraTransactions() {
  const [station, setStation] = useState('');
  return (
    <>
      <PageHeader title="Transactions" subtitle="Pump sales with fiscal status, per station" />
      <Card>
        <div className="toolbar">
          <StationPicker value={station} onChange={setStation} allowAll={false} />
        </div>
      </Card>
      {station ? <TransactionsTab key={station} stationId={station} /> : null}
    </>
  );
}
