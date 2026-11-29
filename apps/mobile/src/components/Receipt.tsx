import QRCode from 'qrcode';
import React, { useMemo, useState } from 'react';
import { Modal, Platform, Pressable, ScrollView, useWindowDimensions, View } from 'react-native';
import Svg, { Path, Rect } from 'react-native-svg';
import { useCurrentUser } from '../api/ApiContext';
import { ApiError } from '../api/client';
import { newestReprint, reprintPending, useReceipt, useReprintReceipt, useTagPayment } from '../api/queries';
import type { FiscalReceipt, FiscalSaleLine, PaymentType, ReprintStatus, Transaction } from '../api/types';
import { formatTimeHHMM, productLabel, STATION_UTC_OFFSET_MIN } from '../lib/format';
import { font, radius, space, TAP, useTheme } from '../theme';
import { Button, ErrorBox, Loading, Row, T } from './ui';

export const PAYMENT_LABEL: Record<PaymentType, string> = { cash: 'Cash', card: 'Card', mobile_money: 'Mobile money' };
const RECEIPT_PAYMENT: Record<string, string> = { cash: 'CASH', card: 'CARD', mobile_money: 'MOBILE MONEY', credit: 'CREDIT', other: 'OTHER' };
/** Station staff and their owner tag payments and reprint; regulators only read. */
const STAFF = ['platform_admin', 'owner', 'manager', 'operator'];

const round2 = (n: number) => Math.round(n * 100) / 100;
const money = (n: number) => n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const qty = (n: number) => n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 3 });
const pad = (n: number) => String(n).padStart(2, '0');

/** Station-time date and time, "07-11-2026" and "01:26:52". */
export function receiptDateTime(iso: string | null | undefined): { date: string; time: string } {
  const ms = iso ? new Date(iso).getTime() : NaN;
  if (Number.isNaN(ms)) return { date: '—', time: '—' };
  const d = new Date(ms + STATION_UTC_OFFSET_MIN * 60_000);
  return {
    date: `${pad(d.getUTCDate())}-${pad(d.getUTCMonth() + 1)}-${d.getUTCFullYear()}`,
    time: `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`,
  };
}

/** The sale lines as sent to ZRA, else rebuilt from the sale. */
export function receiptLines(r: FiscalReceipt): FiscalSaleLine[] {
  if (r.sale_lines?.length) return r.sale_lines;
  if (r.amount == null) return [];
  const q = Number(r.volume_l ?? 0);
  return [{
    item_name: r.product_code ? productLabel(r.product_code) : 'Fuel',
    qty: q,
    unit_price: Number(r.unit_price ?? (q ? Number(r.amount) / q : 0)),
    total: Number(r.amount),
    vat_category: 'D',
  }];
}

/** No tax at the station: prices are tax-inclusive, so tax is 0 and excl. = incl. */
export function receiptTotals(lines: FiscalSaleLine[]): { excl: number; tax: number; incl: number } {
  const incl = round2(lines.reduce((s, l) => s + Number(l.total), 0));
  return { excl: incl, tax: 0, incl };
}

export function reprintLabel(rp: ReprintStatus): string {
  const at = formatTimeHHMM(rp.requested_at);
  switch (rp.status) {
    case 'queued':
      return `Reprint requested at ${at}: waiting for the station`;
    case 'delivered':
    case 'received':
      return `Reprint requested at ${at}: printing at the station`;
    case 'applied':
      return `Reprinted at the station (requested ${at})`;
    case 'expired':
      return `Reprint requested at ${at} was not collected in time`;
    default:
      return `Reprint requested at ${at} failed${rp.error ? `: ${rp.error}` : ''}`;
  }
}

/** The receipt's verification link as a QR code, drawn with react-native-svg. */
export function ReceiptQr({ url, size = 168 }: { url: string; size?: number }) {
  const shape = useMemo(() => {
    try {
      const qr = QRCode.create(url, { errorCorrectionLevel: 'M' });
      const n = qr.modules.size;
      let d = '';
      for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (qr.modules.get(y, x)) d += `M${x + 2} ${y + 2}h1v1h-1z`;
      return { n: n + 4, d };
    } catch {
      return null;
    }
  }, [url]);
  if (!shape) return <T style={{ color: '#111' }}>Could not draw the QR code.</T>;
  return (
    <Svg width={size} height={size} viewBox={`0 0 ${shape.n} ${shape.n}`} testID="receipt-qr" accessibilityLabel="ZRA receipt QR code">
      <Rect x={0} y={0} width={shape.n} height={shape.n} fill="#fff" />
      <Path d={shape.d} fill="#000" />
    </Svg>
  );
}

const MONO = Platform.select({ ios: 'Courier', android: 'monospace', default: 'monospace' });

function P({ children, bold, big, center, testID }: { children: React.ReactNode; bold?: boolean; big?: boolean; center?: boolean; testID?: string }) {
  return (
    <T testID={testID} style={{ fontFamily: MONO, color: '#111', fontSize: big ? 17 : 13, lineHeight: big ? 22 : 18, fontWeight: bold ? '700' : '400', textAlign: center ? 'center' : 'left' }}>
      {children}
    </T>
  );
}

function Pair({ k, v, big }: { k: string; v: string; big?: boolean }) {
  return (
    <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: space.sm }}>
      <View style={{ flexShrink: 1 }}><P big={big} bold={big}>{k}</P></View>
      <P big={big} bold={big}>{v}</P>
    </View>
  );
}

const Rule = () => <View style={{ borderTopWidth: 1, borderStyle: 'dashed', borderColor: '#555', marginVertical: space.sm }} />;

/** The fiscal receipt laid out like the printed legal receipt, QR code at the bottom. */
export function LegalReceipt({ receipt: r }: { receipt: FiscalReceipt }) {
  const lines = receiptLines(r);
  const totals = receiptTotals(lines);
  const { date, time } = receiptDateTime(r.tx_ended_at);
  const place = [r.station_town, r.station_district && r.station_district !== r.station_town ? r.station_district : null].filter(Boolean).join(' - ');
  const up = (s: string) => s.toUpperCase();
  return (
    <View testID="legal-receipt" style={{ backgroundColor: '#fff', padding: space.md, borderRadius: 4 }}>
      <P bold center>*** START OF LEGAL RECEIPT ***</P>
      <View style={{ marginTop: space.sm }} testID="receipt-issuer">
        {r.company_name ? <P bold center>{up(r.company_name)}</P> : null}
        <P center>{up(r.station_name ?? '')}</P>
        {r.station_address ? <P center>{up(r.station_address)}</P> : null}
        {place ? <P center>{up(place)}</P> : null}
        {r.company_tpin ? <P bold center>TPIN: {r.company_tpin}</P> : null}
        {r.zra_sdc_id ? <P center>SDC ID: {r.zra_sdc_id}</P> : null}
        {r.zra_mrc_no ? <P center>MRC NO: {r.zra_mrc_no}</P> : null}
      </View>
      <Rule />
      <Pair k="RECEIPT NUMBER:" v={String(r.zra_rcpt_no ?? '—')} />
      <P>INVOICE NO: {r.invoice_no}</P>
      <Pair k={`DATE: ${date}`} v={`TIME: ${time}`} />
      <Rule />
      <P>PUMP: {pad(r.pump_no)}{r.nozzle_no != null ? `   NOZZLE: ${r.nozzle_no}` : ''}</P>
      {lines.map((l, i) => (
        <Pair key={i} k={up(`${l.item_name} ${qty(Number(l.qty))} x ${money(Number(l.unit_price))}`)} v={money(Number(l.total))} />
      ))}
      <Rule />
      <Pair k="TOTAL EXCL. TAX:" v={money(totals.excl)} />
      <Pair k="TOTAL TAX:" v={money(totals.tax)} />
      <Rule />
      <Pair k="TOTAL INCL. TAX" v={`K ${money(totals.incl)}`} big />
      {r.payment_type ? <Pair k="PAYMENT:" v={RECEIPT_PAYMENT[r.payment_type] ?? up(r.payment_type)} /> : null}
      <Rule />
      <View style={{ alignItems: 'center', gap: space.xs }}>
        {r.zra_qr_url ? (
          <>
            <P center>RECEIPT VERIFICATION CODE</P>
            <P bold center>{r.zra_signature ?? `${r.zra_sdc_id ?? ''}${r.zra_rcpt_no ?? ''}`}</P>
            <ReceiptQr url={r.zra_qr_url} />
          </>
        ) : (
          <P center>NOT SIGNED BY ZRA YET</P>
        )}
      </View>
      <Rule />
      <P bold center>*** END OF LEGAL RECEIPT ***</P>
    </View>
  );
}

/** Cash / Card / Mobile money: how the sale was paid. */
export function PaymentTagger({ stationId, tx, signedWith }: { stationId: string; tx: Transaction; signedWith?: string | null }) {
  const t = useTheme();
  const tag = useTagPayment(stationId);
  // What the server last confirmed (the sale passed in may be an older copy).
  const [saved, setSaved] = useState<PaymentType | null>(tx.payment_type ?? null);
  const current = tag.isPending ? tag.variables?.payment_type : saved;
  const differs = !!signedWith && !!current && signedWith !== current;
  return (
    <View style={{ gap: space.xs }} testID="payment-tagger">
      <T style={{ fontWeight: '700' }}>How was it paid?</T>
      <Row gap={0} style={{ borderRadius: radius.md, overflow: 'hidden', borderWidth: 2, borderColor: t.border }}>
        {(Object.keys(PAYMENT_LABEL) as PaymentType[]).map((p) => {
          const on = current === p;
          return (
            <Pressable
              key={p}
              testID={`pay-${p}`}
              accessibilityRole="button"
              accessibilityState={{ selected: on }}
              onPress={() => tag.mutate({ txId: tx.id, payment_type: on ? null : p }, { onSuccess: (r) => setSaved(r.payment_type) })}
              style={{ flex: 1, minHeight: TAP, alignItems: 'center', justifyContent: 'center', backgroundColor: on ? t.primary : t.surface }}
            >
              <T style={{ fontWeight: '800', fontSize: font.sm }} color={on ? t.primaryText : t.text}>{PAYMENT_LABEL[p]}</T>
            </Pressable>
          );
        })}
      </Row>
      {tag.isError ? <T color={t.danger} testID="payment-tag-error">{tag.error instanceof ApiError ? tag.error.message : 'Could not save the payment type'}</T> : null}
      <T variant="small" testID="payment-tag-hint">
        {differs
          ? `The ZRA receipt was already signed as ${RECEIPT_PAYMENT[signedWith!] ?? signedWith}; the tag counts toward the shift's ${PAYMENT_LABEL[current as PaymentType].toLowerCase()} total.`
          : current
            ? `Counts toward the shift's ${PAYMENT_LABEL[current as PaymentType].toLowerCase()} total.`
            : 'Not tagged: counted as cash. Tap again to clear a tag.'}
      </T>
    </View>
  );
}

function ReprintButton({ stationId, receipt: r, onSent }: { stationId: string; receipt: FiscalReceipt; onSent: (s: ReprintStatus) => void }) {
  const t = useTheme();
  const reprint = useReprintReceipt(stationId);
  if (!r.zra_signature) return null;
  if (r.connection_mode && r.connection_mode !== 'edge') {
    return <T variant="small" testID="reprint-unavailable">No receipt printer: this station reports directly to the cloud.</T>;
  }
  const latest = newestReprint(r.last_reprint, reprint.data);
  const pending = reprintPending(latest);
  return (
    <View style={{ gap: space.xs }}>
      <Button testID="reprint-button" title={pending ? 'Reprint on its way' : 'Reprint at station'} onPress={() => reprint.mutate(r.id, { onSuccess: onSent })} loading={reprint.isPending} disabled={pending} variant="secondary" />
      {reprint.isError ? (
        <T color={t.danger}>{reprint.error instanceof ApiError ? reprint.error.message : 'Could not send the reprint'}</T>
      ) : latest ? (
        <T variant="small" testID="reprint-status">{reprintLabel(latest)}</T>
      ) : null}
    </View>
  );
}

/** Bottom sheet for one sale: its legal receipt with QR, payment tag and reprint. */
export function ReceiptSheet({ stationId, tx, onDismiss }: { stationId: string; tx: Transaction | null; onDismiss: () => void }) {
  const t = useTheme();
  const user = useCurrentUser();
  const { height } = useWindowDimensions();
  // the reprint just sent from this sheet, until the receipt read back shows it
  const [sent, setSent] = useState<ReprintStatus | null>(null);
  const q = useReceipt(stationId, tx, sent);
  const staff = !!user && STAFF.includes(user.role);
  return (
    <Modal visible={!!tx} transparent animationType="slide" onRequestClose={onDismiss}>
      <View style={{ flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(0,0,0,0.55)' }}>
        <Pressable style={{ flex: 1 }} onPress={onDismiss} accessibilityLabel="Close the receipt" testID="receipt-backdrop" />
        <View testID="receipt-sheet" style={{ maxHeight: height * 0.92, backgroundColor: t.surface, borderTopLeftRadius: radius.lg, borderTopRightRadius: radius.lg, borderTopWidth: 1, borderColor: t.border }}>
          <View style={{ alignSelf: 'center', width: 40, height: 4, borderRadius: 2, backgroundColor: t.border, marginTop: space.sm }} />
          <ScrollView contentContainerStyle={{ padding: space.lg, paddingBottom: space.xl, gap: space.md }}>
            {tx && staff ? <PaymentTagger stationId={stationId} tx={tx} signedWith={q.data?.zra_signature ? q.data.payment_type : null} /> : null}
            {q.isPending && q.fetchStatus !== 'idle' ? <Loading label="Loading receipt…" /> : null}
            {q.isError && !q.data ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : null}
            {q.isSuccess && !q.data ? (
              <T variant="muted" testID="receipt-none">
                {tx?.fiscal_status === 'failed' ? 'ZRA signing failed; it will be retried.' : 'No ZRA receipt yet: the sale is waiting to be signed.'}
              </T>
            ) : null}
            {q.data ? (
              <>
                <LegalReceipt receipt={q.data} />
                {staff ? <ReprintButton stationId={stationId} receipt={q.data} onSent={setSent} /> : null}
              </>
            ) : null}
            <Button testID="receipt-close" title="Close" variant="secondary" onPress={onDismiss} />
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}
