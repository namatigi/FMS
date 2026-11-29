import { Stack } from 'expo-router';
import React, { useState } from 'react';
import { View } from 'react-native';
import {
  useDeliveries,
  usePumps,
  useStation,
  useStockout,
  useTanks,
  useTodaySales,
  useTodayTransactions,
} from '../api/queries';
import type { Delivery, FiscalStatus, SalesSummaryRow, Transaction } from '../api/types';
import { AttendantSales } from '../components/AttendantSales';
import { HBarChart, PumpCard, TankCard } from '../components/charts';
import { PAYMENT_LABEL, ReceiptSheet } from '../components/Receipt';
import { Badge, Card, CollapsibleSection, Dot, Empty, ErrorBox, KV, Loading, OfflineBanner, Row, Screen, Section, T } from '../components/ui';
import {
  formatDateTime,
  formatDaysOfCover,
  formatLitres,
  formatNumber,
  formatRelative,
  formatTimeHHMM,
  formatZmw,
  productLabel,
  toNum,
} from '../lib/format';
import { connectivityColor, fuelColor, space, useTheme, type Palette } from '../theme';

export function fiscalColor(t: Palette, s: FiscalStatus | string): string {
  if (s === 'signed' || s === 'printed') return t.success;
  if (s === 'pending') return t.warning;
  if (s === 'failed') return t.danger;
  return t.textMuted;
}

function riskColor(t: Palette, r: string) {
  return r === 'high' ? t.danger : r === 'medium' ? t.warning : t.success;
}

/** Merge rows that share a key (e.g. several product rows for one pump). */
function aggregate(rows: SalesSummaryRow[], keyOf: (r: SalesSummaryRow) => string) {
  const m = new Map<string, { key: string; volume: number; amount: number; tx: number; product: string | null }>();
  for (const r of rows) {
    const k = keyOf(r);
    const cur = m.get(k) ?? { key: k, volume: 0, amount: 0, tx: 0, product: r.product_code };
    cur.volume += toNum(r.volume_l) ?? 0;
    cur.amount += toNum(r.amount) ?? 0;
    cur.tx += toNum(r.tx_count) ?? 0;
    m.set(k, cur);
  }
  return [...m.values()];
}

/**
 * Today's transactions, collapsed by default to keep the station screen short: the header shows
 * how many there are and their total, and expands to the full list.
 */
export function RecentTransactions({
  transactions,
  error,
  onRetry,
  limit = 25,
  stationId,
}: {
  transactions: Transaction[] | undefined;
  error?: unknown;
  onRetry?: () => void;
  /** Page size of the query: a full page means there may be more today than shown. */
  limit?: number;
  /** When set, tapping a sale opens its ZRA receipt (QR, payment tag, reprint). */
  stationId?: string;
}) {
  const t = useTheme();
  const [openId, setOpenId] = useState<Transaction['id'] | null>(null);
  const openTx = openId == null ? null : (transactions ?? []).find((x) => String(x.id) === String(openId)) ?? null;
  const list = transactions ?? [];
  const total = list.reduce((sum, tx) => sum + (toNum(tx.amount) ?? 0), 0);
  const pending = list.filter((tx) => tx.fiscal_status !== 'signed' && tx.fiscal_status !== 'printed').length;
  const summary = transactions
    ? list.length
      ? `${list.length >= limit ? `Latest ${formatNumber(list.length)}` : `${formatNumber(list.length)} today`} · ${formatZmw(total)}${pending ? ` · ${formatNumber(pending)} awaiting ZRA` : ''}`
      : 'None today'
    : 'Loading…';
  return (
    <CollapsibleSection
      testID="recent-tx"
      title="Recent transactions"
      summary={summary}
      canExpand={list.length > 0}
      before={error ? <ErrorBox error={error} onRetry={onRetry} /> : null}
    >
      {list.map((tx) => (
        <Card
          key={String(tx.id)}
          testID={`tx-${tx.id}`}
          onPress={stationId ? () => setOpenId(tx.id) : undefined}
          accessibilityLabel={stationId ? `Sale ${formatZmw(tx.amount)} at ${formatTimeHHMM(tx.ended_at)}, open receipt` : undefined}
        >
          <Row style={{ justifyContent: 'space-between' }}>
            <T variant="h2">{formatZmw(tx.amount)}</T>
            <Row>
              {tx.payment_type ? <Badge label={PAYMENT_LABEL[tx.payment_type].toUpperCase()} color={t.info} testID={`tx-${tx.id}-payment`} /> : null}
              <Badge label={tx.fiscal_status.toUpperCase()} color={fiscalColor(t, tx.fiscal_status)} />
            </Row>
          </Row>
          <T variant="muted">
            {formatTimeHHMM(tx.ended_at)} · Pump {tx.pump_no}/{tx.nozzle_no} · {productLabel(tx.product_code)} ·{' '}
            {formatLitres(tx.volume_l, 2)} @ {formatZmw(tx.price)}
          </T>
          <T variant="small">
            ZRA receipt: {tx.zra_rcpt_no ?? (tx.fiscal_status === 'failed' ? 'failed — will retry' : 'pending')}
            {stationId ? ' · tap for receipt' : ''}
          </T>
        </Card>
      ))}
      {stationId ? <ReceiptSheet stationId={stationId} tx={openTx} onDismiss={() => setOpenId(null)} /> : null}
    </CollapsibleSection>
  );
}

/** Litres received per delivery: the measured value, else the tank rise. */
export function deliveryReceived(dv: Delivery): number {
  return toNum(dv.received_volume_l) ?? (toNum(dv.end_volume_l) ?? 0) - (toNum(dv.start_volume_l) ?? 0);
}

/** Received minus invoiced litres, or null when no invoice volume is recorded. */
export function deliveryDifference(dv: Delivery): number | null {
  const invoiced = toNum(dv.invoiced_volume_l);
  return invoiced === null ? null : deliveryReceived(dv) - invoiced;
}

/** Above this many litres between received and invoiced, a delivery is flagged. */
const DELIVERY_DIFF_L = 50;

/** Deliveries of the last 14 days, collapsed by default with a summary of count, litres and invoice differences. */
export function RecentDeliveries({ deliveries, failed }: { deliveries: Delivery[] | undefined; failed?: boolean }) {
  const t = useTheme();
  const list = deliveries ?? [];
  const litres = list.reduce((sum, dv) => sum + deliveryReceived(dv), 0);
  const flagged = list.filter((dv) => Math.abs(deliveryDifference(dv) ?? 0) > DELIVERY_DIFF_L).length;
  const summary = failed
    ? 'Deliveries unavailable'
    : deliveries
      ? list.length
        ? `${formatNumber(list.length)} ${list.length === 1 ? 'delivery' : 'deliveries'} · ${formatLitres(litres)} received${
            flagged ? ` · ${formatNumber(flagged)} differ from invoice` : ''
          }`
        : 'None recorded'
      : 'Loading…';
  return (
    <CollapsibleSection testID="deliveries" title="Deliveries (14 days)" summary={summary} canExpand={list.length > 0}>
      {list.map((dv) => {
        const received = deliveryReceived(dv);
        const invoiced = toNum(dv.invoiced_volume_l);
        const diff = deliveryDifference(dv);
        return (
          <Card key={String(dv.id)} testID={`delivery-${dv.id}`}>
            <Row style={{ justifyContent: 'space-between' }}>
              <T variant="h2">
                Tank {dv.tank_no} · {productLabel(dv.product_code)}
              </T>
              <T style={{ fontWeight: '700' }}>{formatLitres(received)}</T>
            </Row>
            <T variant="muted">
              {formatDateTime(dv.ended_at)}
              {dv.supplier ? ` · ${dv.supplier}` : ''}
              {dv.delivery_note_no ? ` · note ${dv.delivery_note_no}` : ''}
            </T>
            {diff !== null ? (
              <T color={Math.abs(diff) > DELIVERY_DIFF_L ? t.danger : t.textMuted} style={{ fontWeight: '700' }}>
                Invoiced {formatLitres(invoiced)} · difference {formatLitres(diff)}
              </T>
            ) : null}
          </Card>
        );
      })}
    </CollapsibleSection>
  );
}

export default function StationDetailScreen({ id }: { id: string }) {
  const t = useTheme();
  const station = useStation(id);
  const pumps = usePumps(id);
  const tanks = useTanks(id);
  const byProduct = useTodaySales(id, 'product');
  const byPump = useTodaySales(id, 'pump');
  const txs = useTodayTransactions(id);
  const deliveries = useDeliveries(id);
  const stockout = useStockout(id);

  const s = station.data;
  const all = [station, pumps, tanks, byProduct, byPump, txs, deliveries];
  const refreshing = all.some((q) => q.isRefetching);
  const anyFailedWithData = all.some((q) => q.isError && q.data);
  const updatedAt = Math.max(...all.map((q) => q.dataUpdatedAt || 0)) || undefined;
  const tankList = tanks.data ?? s?.tanks ?? [];
  const connectivity = s?.connectivity ?? s?.health?.connectivity;

  return (
    <Screen refreshing={refreshing} onRefresh={() => all.forEach((q) => q.refetch())} updatedAt={updatedAt}>
      <Stack.Screen options={{ title: s?.name ?? 'Station' }} />
      <OfflineBanner updatedAt={updatedAt} failed={anyFailedWithData} />
      {station.isPending ? <Loading /> : null}
      {station.isError && !s ? <ErrorBox error={station.error} onRetry={() => station.refetch()} /> : null}

      {s ? (
        <Card>
          <Row style={{ justifyContent: 'space-between' }}>
            <T variant="title" style={{ flex: 1 }}>{s.name}</T>
            <T variant="muted">{s.code}</T>
          </Row>
          <Row>
            <Dot color={connectivityColor(t, connectivity)} size={14} />
            <T style={{ fontWeight: '700' }}>{connectivity ?? 'unknown'}</T>
            <T variant="muted">· last seen {formatRelative(s.health?.controller_last_seen_at ?? s.controller_last_seen_at)}</T>
          </Row>
          <T variant="muted">{[s.town, s.district, s.province_name].filter(Boolean).join(', ')}</T>
          {s.health?.gateway_backlog ? (
            <T color={t.warning} style={{ fontWeight: '700' }}>
              Gateway backlog: {formatNumber(s.health.gateway_backlog)} records waiting to upload
            </T>
          ) : null}
        </Card>
      ) : null}

      <Section title="Pumps">
        {pumps.isPending ? <Loading /> : null}
        {pumps.isError && !pumps.data ? <Empty text="Pump data unavailable." /> : null}
        {pumps.data && pumps.data.length === 0 ? <Empty text="No pump has reported a sale yet." /> : null}
        {[...(pumps.data ?? [])]
          .sort((a, b) => a.pump_no - b.pump_no)
          .map((p) => (
            <PumpCard key={p.pump_no} pump={p} testID={`pump-${p.pump_no}`} />
          ))}
        <T variant="small">Totalizers as reported with each nozzle&apos;s latest sale.</T>
      </Section>

      <Section title="Tanks">
        {tanks.isPending && !s ? <Loading /> : null}
        {tankList.length === 0 && !tanks.isPending ? <Empty text="No tank data." /> : null}
        {tankList.map((tk) => (
          <TankCard key={tk.tank_no} tank={tk} testID={`tank-${tk.tank_no}`} />
        ))}
      </Section>

      <Section title="Stock-out risk">
        {stockout.isError ? (
          <Empty text="Forecast unavailable right now." />
        ) : stockout.data && stockout.data.length ? (
          stockout.data.map((r) => (
            <Card key={`${r.station_id}-${r.product_code}`}>
              <Row style={{ justifyContent: 'space-between' }}>
                <T variant="h2">{productLabel(r.product_code)}</T>
                <Badge label={`${r.risk.toUpperCase()} RISK`} color={riskColor(t, r.risk)} />
              </Row>
              <KV k="Days of cover" v={formatDaysOfCover(r.days_of_cover)} />
              <KV k="Avg daily sales" v={formatLitres(r.avg_daily_sales_l)} />
              <KV k="Predicted stock-out" v={r.predicted_stockout_date ?? 'not expected'} />
            </Card>
          ))
        ) : stockout.isPending ? (
          <Loading />
        ) : (
          <Empty text="No forecast for this station yet." />
        )}
      </Section>

      <Section title="Today by product">
        <Card>
          {byProduct.data?.length ? (
            <HBarChart
              data={aggregate(byProduct.data, (r) => r.product_code ?? r.bucket).map((r) => ({
                key: r.key,
                label: `${productLabel(r.key)} · ${formatLitres(r.volume)} · ${r.tx} tx`,
                value: r.amount,
                display: formatZmw(r.amount),
                color: fuelColor(t, r.key),
              }))}
            />
          ) : (
            <T variant="muted">{byProduct.isPending ? 'Loading…' : 'No sales yet today.'}</T>
          )}
        </Card>
      </Section>

      <Section title="Today by pump">
        <Card>
          {byPump.data?.length ? (
            <HBarChart
              data={aggregate(byPump.data, (r) => String(r.bucket ?? r.pump_no))
                .sort((a, b) => Number(a.key) - Number(b.key))
                .map((r) => ({
                  key: r.key,
                  label: `Pump ${r.key} · ${formatLitres(r.volume)}`,
                  value: r.amount,
                  display: formatZmw(r.amount),
                }))}
            />
          ) : (
            <T variant="muted">{byPump.isPending ? 'Loading…' : 'No sales yet today.'}</T>
          )}
        </Card>
      </Section>

      <RecentTransactions
        stationId={id}
        transactions={txs.data}
        error={txs.isError && !txs.data ? txs.error : null}
        onRetry={() => txs.refetch()}
      />

      <AttendantSales stationId={id} />

      <RecentDeliveries deliveries={deliveries.data} failed={deliveries.isError && !deliveries.data} />
      <View style={{ height: space.lg }} />
    </Screen>
  );
}
