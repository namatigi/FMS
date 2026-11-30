import { useRouter } from 'expo-router';
import React from 'react';
import { View } from 'react-native';
import { useCurrentShift, useMyStation, usePumps, useTanks, useTodayTransactions } from '../api/queries';
import type { Station } from '../api/types';
import { PumpCard, TankCard } from '../components/charts';
import { StationHeader, WithMyStation } from '../components/MyStation';
import { NextPaymentPicker } from '../components/NextPayment';
import { ProfileHeader } from '../components/ProfileHeader';
import { Badge, Card, Empty, Loading, OfflineBanner, Row, Screen, Section, T } from '../components/ui';
import { formatDateTime } from '../lib/format';
import { RecentTransactions } from './StationDetailScreen';
import { space, useTheme } from '../theme';

function Forecourt({ station }: { station: Station }) {
  const t = useTheme();
  const router = useRouter();
  const stations = useMyStation();
  const pumps = usePumps(station.id);
  const tanks = useTanks(station.id);
  const shift = useCurrentShift(station.id);
  const txs = useTodayTransactions(station.id);

  const all = [stations, pumps, tanks, shift, txs];
  const refreshing = all.some((q) => q.isRefetching);
  const failedWithData = all.some((q) => q.isError && q.data !== undefined);
  const updatedAt = Math.max(...all.map((q) => q.dataUpdatedAt || 0)) || undefined;
  const open = shift.data;

  return (
    <Screen refreshing={refreshing} onRefresh={() => all.forEach((q) => q.refetch())} updatedAt={updatedAt}>
      <ProfileHeader />
      <OfflineBanner updatedAt={updatedAt} failed={failedWithData} />
      <StationHeader station={station} />

      {shift.isSuccess ? (
        <Card
          testID="forecourt-shift"
          onPress={() => router.push('/shift')}
          accessibilityLabel={open ? 'Shift open, view shift' : 'No open shift, open a shift'}
        >
          <Row style={{ justifyContent: 'space-between' }}>
            <T variant="h2">Shift</T>
            <Badge label={open ? 'OPEN' : 'NO OPEN SHIFT'} color={open ? t.success : t.warning} />
          </Row>
          <T variant="muted">
            {open
              ? `Opened ${formatDateTime(open.opened_at)}${open.opened_by ? ` by ${open.opened_by.name}` : ''}`
              : 'Tap to open a shift'}
          </T>
        </Card>
      ) : null}

      {/* Sales of the day: tap one for its ZRA receipt, to tag how it was paid or reprint it. */}
      <RecentTransactions
        stationId={station.id}
        transactions={txs.data}
        error={txs.isError && !txs.data ? txs.error : null}
        onRetry={() => txs.refetch()}
      />

      <Section title="Pumps">
        {pumps.isPending ? <Loading /> : null}
        {pumps.isError && !pumps.data ? <Empty text="Pump data unavailable." /> : null}
        {pumps.data && pumps.data.length === 0 ? <Empty text="No pump has reported a sale yet." /> : null}
        {[...(pumps.data ?? [])]
          .sort((a, b) => a.pump_no - b.pump_no)
          .map((p) => (
            <PumpCard key={p.pump_no} pump={p} testID={`pump-${p.pump_no}`} action={<NextPaymentPicker stationId={station.id} pump={p} />} />
          ))}
      </Section>

      <Section title="Tanks">
        {tanks.isPending ? <Loading /> : null}
        {tanks.isError && !tanks.data ? <Empty text="Tank data unavailable." /> : null}
        {tanks.data && tanks.data.length === 0 ? <Empty text="No tank data." /> : null}
        {[...(tanks.data ?? [])]
          .sort((a, b) => a.tank_no - b.tank_no)
          .map((tk) => (
            <TankCard key={tk.tank_no} tank={tk} testID={`tank-${tk.tank_no}`} />
          ))}
      </Section>
      <View style={{ height: space.lg }} />
    </Screen>
  );
}

export default function ForecourtScreen() {
  return <WithMyStation>{(s) => <Forecourt station={s} />}</WithMyStation>;
}
