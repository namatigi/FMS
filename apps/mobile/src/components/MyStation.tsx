import React from 'react';
import { useMyStation } from '../api/queries';
import type { Station } from '../api/types';
import { formatRelative } from '../lib/format';
import { ProfileHeader } from './ProfileHeader';
import { connectivityColor, useTheme } from '../theme';
import { Card, Dot, Empty, ErrorBox, Loading, OfflineBanner, Row, Screen, T } from './ui';

/**
 * Resolves the operator's station (first item of GET /stations) and renders `children` with it,
 * or a loading / error / "no station" screen.
 */
export function WithMyStation({ children }: { children: (station: Station) => React.ReactNode }) {
  const q = useMyStation();
  if (q.station) return <>{children(q.station)}</>;
  return (
    <Screen refreshing={q.isRefetching} onRefresh={() => q.refetch()} updatedAt={q.dataUpdatedAt || undefined}>
      <ProfileHeader />
      <OfflineBanner updatedAt={q.dataUpdatedAt || undefined} failed={q.isError} />
      {q.isPending ? <Loading label="Loading your station…" /> : null}
      {q.isError ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : null}
      {q.isSuccess ? <Empty text="No station is assigned to your account. Ask the station owner to assign one." /> : null}
    </Screen>
  );
}

/** Station name, code and connectivity. */
export function StationHeader({ station, testID = 'station-header' }: { station: Station; testID?: string }) {
  const t = useTheme();
  return (
    <Card testID={testID}>
      <Row style={{ justifyContent: 'space-between' }}>
        <T variant="title" style={{ flex: 1 }}>{station.name}</T>
        <T variant="muted">{station.code}</T>
      </Row>
      <Row>
        <Dot color={connectivityColor(t, station.connectivity)} size={14} label={`Connectivity ${station.connectivity ?? 'unknown'}`} />
        <T style={{ fontWeight: '700' }} testID={`${testID}-connectivity`}>{station.connectivity ?? 'unknown'}</T>
        <T variant="muted">· last seen {formatRelative(station.controller_last_seen_at)}</T>
      </Row>
    </Card>
  );
}
