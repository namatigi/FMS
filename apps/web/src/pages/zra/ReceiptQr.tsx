import { useEffect, useState, type CSSProperties, type ReactNode } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import QRCode from 'qrcode';
import { api } from '../../api/endpoints';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { formatTime } from '../../lib/format';
import { productLabel, type FiscalReceipt, type FiscalSaleLine, type ReprintStatus, type UserRole } from '../../types';
import { Modal } from '../../components/ui';

/** Station staff and their owner can reprint for a customer; regulators only read. */
const REPRINTERS: UserRole[] = ['platform_admin', 'owner', 'manager', 'operator'];
const REPRINT_PENDING: ReprintStatus['status'][] = ['queued', 'delivered', 'received'];

/**
 * The newer of two reprint states. Right after a reprint is sent the receipts list (read from a
 * replica) may not show it yet, so the response of the request itself is kept until the list catches up.
 */
export function newestReprint(a?: ReprintStatus | null, b?: ReprintStatus | null): ReprintStatus | null {
  if (!a) return b ?? null;
  if (!b) return a;
  if (a.command_id === b.command_id) return a; // same request: the list has the outcome
  return new Date(a.requested_at).getTime() >= new Date(b.requested_at).getTime() ? a : b;
}

export function reprintPending(rp: ReprintStatus | null | undefined): boolean {
  return !!rp && REPRINT_PENDING.includes(rp.status);
}

/** What happened to the latest reprint, in words. */
export function reprintLabel(rp: ReprintStatus): string {
  const at = formatTime(rp.requested_at);
  switch (rp.status) {
    case 'queued':
      return `Reprint requested at ${at}: waiting for the station to collect it`;
    case 'delivered':
    case 'received':
      return `Reprint requested at ${at}: the station is printing it`;
    case 'applied':
      return `Reprinted at the station (requested ${at})`;
    case 'expired':
      return `Reprint requested at ${at} was not collected by the station in time`;
    default:
      return `Reprint requested at ${at} failed${rp.error ? `: ${rp.error}` : ''}`;
  }
}

function ReprintControl({ receipt: r, sent, onSent }: { receipt: FiscalReceipt; sent?: ReprintStatus | null; onSent?: (s: ReprintStatus) => void }) {
  const { user } = useAuth();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.reprintReceipt(r.id),
    onSuccess: (s) => {
      onSent?.(s);
      qc.invalidateQueries({ queryKey: ['fiscal'] });
    },
  });
  if (!user || !REPRINTERS.includes(user.role) || !r.zra_signature) return null;
  if (r.connection_mode && r.connection_mode !== 'edge') {
    return <span className="muted small">No receipt printer: this station reports directly to the cloud.</span>;
  }
  const latest = newestReprint(r.last_reprint, sent ?? m.data);
  const pending = reprintPending(latest);
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
      <button type="button" className="btn btn-primary" onClick={() => m.mutate()} disabled={m.isPending || pending} data-testid="reprint-button">
        {m.isPending ? 'Sending…' : 'Reprint at station'}
      </button>
      {m.isError ? (
        <span className="text-bad small" role="alert">{m.error instanceof ApiError ? m.error.message : 'Could not send the reprint'}</span>
      ) : latest ? (
        <span className="small" role="status" data-testid="reprint-status">{reprintLabel(latest)}</span>
      ) : null}
    </span>
  );
}

/** The receipt's ZRA verification link as a scannable QR code (PNG data URL). */
export function QrImage({ url, size = 160 }: { url: string; size?: number }) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    setSrc(null);
    setFailed(false);
    QRCode.toDataURL(url, { errorCorrectionLevel: 'M', margin: 1, width: size * 2 })
      .then((d) => live && setSrc(d))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [url, size]);
  if (failed) return <p style={{ margin: 0 }}>Could not draw the QR code.</p>;
  return src ? (
    <img src={src} width={size} height={size} alt="ZRA receipt QR code" data-testid="receipt-qr" />
  ) : (
    <div style={{ width: size, height: size }} aria-busy="true" />
  );
}

const PAYMENT_LABELS: Record<string, string> = { cash: 'CASH', card: 'CARD', mobile_money: 'MOBILE MONEY', credit: 'CREDIT' };

const round2 = (n: number) => Math.round(n * 100) / 100;
const money = (n: number) => n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const qty = (n: number) => n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 3 });
const pad = (n: number) => String(n).padStart(2, '0');

/** Station (Lusaka, UTC+2, no DST) date and time, "07-11-2026" and "01:26:52". */
function stationDateTime(iso: string | null | undefined): { date: string; time: string } {
  if (!iso) return { date: '—', time: '—' };
  const d = new Date(new Date(iso).getTime() + 2 * 3600_000);
  if (Number.isNaN(d.getTime())) return { date: '—', time: '—' };
  return {
    date: `${pad(d.getUTCDate())}-${pad(d.getUTCMonth() + 1)}-${d.getUTCFullYear()}`,
    time: `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`,
  };
}

/** The sale lines: as sent to ZRA when known, else rebuilt from the pump transaction (fuel is VAT category A). */
export function receiptLines(r: FiscalReceipt): FiscalSaleLine[] {
  if (r.sale_lines?.length) return r.sale_lines;
  if (r.amount == null) return [];
  const q = Number(r.volume_l ?? 0);
  return [{
    item_name: r.product_code ? productLabel(r.product_code) : 'Fuel',
    qty: q,
    unit_price: Number(r.unit_price ?? (q ? Number(r.amount) / q : 0)),
    total: Number(r.amount),
    vat_category: 'A',
  }];
}

/**
 * Receipt totals. No tax is charged at the station: the pump price is set tax-inclusive, so the
 * receipt shows tax 0 and the total excluding tax equals the total including tax.
 */
export function receiptTotals(lines: FiscalSaleLine[]): { excl: number; tax: number; incl: number } {
  const incl = round2(lines.reduce((s, l) => s + Number(l.total), 0));
  return { excl: incl, tax: 0, incl };
}

const paper: CSSProperties = {
  background: '#fff',
  color: '#111',
  fontFamily: '"Courier New", ui-monospace, SFMono-Regular, Menlo, monospace',
  fontSize: 13,
  lineHeight: 1.45,
  textTransform: 'uppercase',
  width: '100%',
  maxWidth: 380,
  margin: '0 auto',
  padding: '16px 18px',
  borderRadius: 4,
  boxShadow: '0 1px 6px rgba(0,0,0,.25)',
};
const center: CSSProperties = { textAlign: 'center' };
const rule = <div aria-hidden="true" style={{ borderTop: '1px dashed #555', margin: '8px 0' }} />;

function Pair({ k, v, big }: { k: ReactNode; v: ReactNode; big?: boolean }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10, fontSize: big ? 17 : undefined, fontWeight: big ? 700 : undefined }}>
      <span>{k}</span>
      <span style={{ textAlign: 'right', wordBreak: 'break-all' }}>{v}</span>
    </div>
  );
}

/** A fiscal receipt laid out like the printed legal receipt: issuer, receipt data, sale, totals, then the QR code. */
export function ReceiptQrModal({
  receipt: r,
  onClose,
  sent,
  onSent,
}: {
  receipt: FiscalReceipt;
  onClose: () => void;
  /** A reprint just requested from this page (until the list shows it). */
  sent?: ReprintStatus | null;
  onSent?: (s: ReprintStatus) => void;
}) {
  const lines = receiptLines(r);
  const totals = receiptTotals(lines);
  const { date, time } = stationDateTime(r.tx_ended_at);
  const place = [r.station_town, r.station_district && r.station_district !== r.station_town ? r.station_district : null].filter(Boolean).join(' - ');
  const rcptNo = r.zra_rcpt_no ?? '—';
  return (
    <Modal
      title={`Fiscal receipt ${r.zra_rcpt_no ?? ''}`.trim()}
      onClose={onClose}
      footer={
        <>
          <ReprintControl receipt={r} sent={sent} onSent={onSent} />
          {r.zra_qr_url ? (
            <a className="btn" href={r.zra_qr_url} target="_blank" rel="noreferrer noopener">
              Open verification page
            </a>
          ) : null}
        </>
      }
    >
      <div style={paper} data-testid="legal-receipt">
        <div style={{ ...center, fontWeight: 700 }}>*** START OF LEGAL RECEIPT ***</div>

        <div style={{ ...center, marginTop: 8 }} data-testid="receipt-issuer">
          {r.company_name ? <div style={{ fontWeight: 700 }}>{r.company_name}</div> : null}
          <div>{r.station_name ?? r.station_id.slice(0, 8)}</div>
          {r.station_address ? <div>{r.station_address}</div> : null}
          {place ? <div>{place}</div> : null}
          {r.company_tpin ? <div style={{ fontWeight: 700 }}>TPIN: {r.company_tpin}</div> : null}
          {r.zra_sdc_id ? <div>SDC ID: {r.zra_sdc_id}</div> : null}
          {r.zra_mrc_no ? <div>MRC NO: {r.zra_mrc_no}</div> : null}
        </div>
        {rule}

        <div data-testid="receipt-details">
          <Pair k="Receipt number:" v={rcptNo} />
          <Pair k="Invoice no:" v={<span style={{ fontSize: 11 }}>{r.invoice_no}</span>} />
          <Pair k={`Receipt date: ${date}`} v={`Time: ${time}`} />
          {rule}
          <div>
            PUMP: {pad(r.pump_no)}
            {r.nozzle_no != null ? <>&nbsp;&nbsp;&nbsp;NOZZLE: {r.nozzle_no}</> : null}
          </div>
          {lines.map((l, i) => (
            <Pair
              key={i}
              k={`${l.item_name} ${qty(Number(l.qty))} x ${money(Number(l.unit_price))}`}
              v={money(Number(l.total))}
            />
          ))}
          {rule}
          <Pair k="Total excl. tax:" v={money(totals.excl)} />
          {rule}
          <Pair k="Total tax:" v={money(totals.tax)} />
          {rule}
          <Pair k="Total incl. tax" v={`K ${money(totals.incl)}`} big />
          {r.payment_type ? <Pair k="Payment:" v={PAYMENT_LABELS[r.payment_type] ?? r.payment_type} /> : null}
          {rule}
        </div>

        <div style={{ ...center, display: 'grid', justifyItems: 'center', gap: 4 }}>
          {r.zra_qr_url ? (
            <>
              <div>Receipt verification code</div>
              <div style={{ fontWeight: 700, fontSize: 15, letterSpacing: 1, wordBreak: 'break-all' }}>{r.zra_signature ?? `${r.zra_sdc_id ?? ''}${rcptNo}`}</div>
              <QrImage url={r.zra_qr_url} />
            </>
          ) : (
            <div>Not signed by ZRA yet: no verification code</div>
          )}
        </div>
        {rule}
        <div style={{ ...center, fontWeight: 700 }}>*** END OF LEGAL RECEIPT ***</div>
      </div>
    </Modal>
  );
}
