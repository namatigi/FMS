import React, { useState } from 'react';
import { View } from 'react-native';
import { errorMessage } from '../api/client';
import { useDeliveries, useUpdateDelivery } from '../api/queries';
import type { Delivery, DeliveryPatch, Station } from '../api/types';
import { StationHeader, WithMyStation } from '../components/MyStation';
import { Badge, Button, Card, Empty, ErrorBox, Field, KV, Loading, OfflineBanner, Row, Screen, Section, T, useIsOnline } from '../components/ui';
import { formatDateTime, formatLitres, productLabel, toNum } from '../lib/format';
import { DELIVERY_DIFF_FLAG_L, parseDecimal, receivedLitres } from '../lib/shift';
import { FUEL_OUTLINE, fuelColor, space, useTheme } from '../theme';

const DAYS = 14;

/** Only the fields that changed; cleared text fields are sent as null. */
export function deliveryPatch(
  d: Pick<Delivery, 'delivery_note_no' | 'supplier' | 'invoiced_volume_l'>,
  form: { note: string; supplier: string; invoiced: string },
): { body: DeliveryPatch; error: string | null } {
  const body: DeliveryPatch = {};
  const note = form.note.trim() || null;
  const supplier = form.supplier.trim() || null;
  if (note !== (d.delivery_note_no ?? null)) body.delivery_note_no = note;
  if (supplier !== (d.supplier ?? null)) body.supplier = supplier;
  const inv = parseDecimal(form.invoiced);
  if (Number.isNaN(inv)) return { body, error: 'Enter the invoiced litres as a number, e.g. 15000' };
  if (inv !== toNum(d.invoiced_volume_l)) body.invoiced_volume_l = inv;
  return { body, error: null };
}

function DiffLine({ received, invoiced, testID }: { received: number; invoiced: number | null; testID?: string }) {
  const t = useTheme();
  if (invoiced === null) return <T variant="muted">No invoice recorded yet.</T>;
  const diff = received - invoiced;
  const flagged = Math.abs(diff) > DELIVERY_DIFF_FLAG_L;
  return (
    <T testID={testID} color={flagged ? t.danger : t.textMuted} style={{ fontWeight: '700' }}>
      Invoiced {formatLitres(invoiced)} · difference {diff > 0 ? '+' : ''}
      {formatLitres(diff)}
      {flagged ? ' — check with the supplier' : ''}
    </T>
  );
}

function DeliveryCard({ d, stationId }: { d: Delivery; stationId: string }) {
  const t = useTheme();
  const online = useIsOnline();
  const update = useUpdateDelivery(stationId);
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState('');
  const [supplier, setSupplier] = useState('');
  const [invoiced, setInvoiced] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const received = receivedLitres(d);
  const recorded = !!(d.delivery_note_no || d.supplier || d.invoiced_volume_l != null);
  const id = String(d.id);

  const startEdit = () => {
    setNote(d.delivery_note_no ?? '');
    setSupplier(d.supplier ?? '');
    setInvoiced(d.invoiced_volume_l != null ? String(toNum(d.invoiced_volume_l)) : '');
    setError(null);
    setSaved(false);
    setEditing(true);
  };

  const save = () => {
    const { body, error: err } = deliveryPatch(d, { note, supplier, invoiced });
    if (err) return setError(err);
    if (!Object.keys(body).length) {
      setEditing(false);
      return;
    }
    setError(null);
    update.mutate(
      { id: d.id, body },
      {
        onSuccess: () => {
          setEditing(false);
          setSaved(true);
        },
        onError: (e) => setError(errorMessage(e)),
      },
    );
  };

  const typedInv = parseDecimal(invoiced);
  return (
    <Card testID={`delivery-${id}`}>
      <Row style={{ justifyContent: 'space-between' }}>
        <Row style={{ flex: 1 }}>
          <View style={{ width: 12, height: 12, borderRadius: 6, borderWidth: 1, borderColor: FUEL_OUTLINE, backgroundColor: fuelColor(t, d.product_code) }} />
          <T variant="h2" style={{ flex: 1 }}>
            Tank {d.tank_no} · {productLabel(d.product_code)}
          </T>
        </Row>
        <T style={{ fontWeight: '800' }} testID={`delivery-${id}-received`}>{formatLitres(received)}</T>
      </Row>
      <T variant="muted">
        Received {formatDateTime(d.ended_at)}
        {d.supplier ? ` · ${d.supplier}` : ''}
        {d.delivery_note_no ? ` · note ${d.delivery_note_no}` : ''}
      </T>
      <DiffLine received={received} invoiced={toNum(d.invoiced_volume_l)} testID={`delivery-${id}-diff`} />
      {saved && !editing ? <Badge label="PAPERWORK SAVED" color={t.success} /> : null}

      {editing ? (
        <View style={{ gap: space.md }} testID={`delivery-${id}-form`}>
          <Field testID={`delivery-${id}-note`} label="Delivery note no." value={note} onChangeText={setNote} autoCapitalize="characters" />
          <Field testID={`delivery-${id}-supplier`} label="Supplier" value={supplier} onChangeText={setSupplier} />
          <Field
            testID={`delivery-${id}-invoiced`}
            label="Invoiced litres"
            keyboardType="decimal-pad"
            inputMode="decimal"
            value={invoiced}
            onChangeText={setInvoiced}
            placeholder="e.g. 15000"
          />
          <KV k="Received (tank gauge)" v={formatLitres(received)} />
          {typedInv !== null && !Number.isNaN(typedInv) ? <DiffLine received={received} invoiced={typedInv} /> : null}
          {error ? <T color={t.danger} style={{ fontWeight: '700' }} testID={`delivery-${id}-error`}>{error}</T> : null}
          <Button testID={`delivery-${id}-save`} title="Save paperwork" onPress={save} loading={update.isPending} disabled={!online} />
          <Button title="Cancel" variant="secondary" onPress={() => setEditing(false)} />
          {!online ? <T variant="muted">You are offline. Connect to save.</T> : null}
        </View>
      ) : (
        <Button
          testID={`delivery-${id}-edit`}
          title={recorded ? 'Edit paperwork' : 'Record paperwork'}
          variant={recorded ? 'secondary' : 'primary'}
          onPress={startEdit}
        />
      )}
    </Card>
  );
}

function Deliveries({ station }: { station: Station }) {
  const q = useDeliveries(station.id, DAYS);
  const list = [...(q.data ?? [])].sort((a, b) => new Date(b.ended_at).getTime() - new Date(a.ended_at).getTime());
  return (
    <Screen refreshing={q.isRefetching} onRefresh={() => q.refetch()} updatedAt={q.dataUpdatedAt || undefined}>
      <OfflineBanner updatedAt={q.dataUpdatedAt || undefined} failed={q.isError && !!q.data} />
      <StationHeader station={station} />
      <Section title={`Deliveries (${DAYS} days)`}>
        {q.isPending ? <Loading /> : null}
        {q.isError && !q.data ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : null}
        {q.isSuccess && list.length === 0 ? <Empty text="No deliveries recorded in the last 14 days." /> : null}
        {list.map((d) => (
          <DeliveryCard key={String(d.id)} d={d} stationId={station.id} />
        ))}
      </Section>
    </Screen>
  );
}

export default function DeliveriesScreen() {
  return <WithMyStation>{(s) => <Deliveries station={s} />}</WithMyStation>;
}
