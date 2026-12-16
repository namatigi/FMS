import { useRouter } from 'expo-router';
import React from 'react';
import { useStationPerformance } from '../api/queries';
import { Card, Row, T } from './ui';
import { RankRow } from './TopStations';
import { useTheme } from '../theme';

/** Home screen: the three best stations of the last 7 days, opening the full ranking. */
export function TopStationsCard() {
  const t = useTheme();
  const router = useRouter();
  const q = useStationPerformance('7d');
  const d = q.data;
  // Hidden until there is something to rank (and on errors: the rest of Home stays useful).
  if (!d || !Array.isArray(d.top) || d.top.length === 0) return null;
  return (
    <Card testID="top-stations" onPress={() => router.push('/performance')} accessibilityLabel="Open the station ranking">
      <Row style={{ justifyContent: 'space-between' }}>
        <T variant="label">Top stations · 7 days</T>
        <T variant="small" color={t.primary}>{`All ${d.total} ›`}</T>
      </Row>
      {d.top.map((r) => (
        <RankRow key={`${r.rank}-${r.code ?? 'm'}`} row={r} />
      ))}
    </Card>
  );
}
