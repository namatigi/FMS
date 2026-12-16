import { useRouter } from 'expo-router';
import React, { useState } from 'react';
import { Pressable, View } from 'react-native';
import { useStationPerformance } from '../api/queries';
import type { PerformancePeriod } from '../api/types';
import { RankRow } from '../components/TopStations';
import { Card, Empty, ErrorBox, Loading, OfflineBanner, Screen, T } from '../components/ui';
import { radius, space, TAP, useTheme } from '../theme';

const PERIODS: { value: PerformancePeriod; label: string }[] = [
  { value: 'today', label: 'Today' },
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
];

/** Full station ranking for owners and managers (score 0-100: sales, growth, stock accuracy, shift cash). */
export default function PerformanceScreen() {
  const t = useTheme();
  const router = useRouter();
  const [period, setPeriod] = useState<PerformancePeriod>('7d');
  const q = useStationPerformance(period);
  const d = q.data;
  const topN = d?.top.length ?? 0;
  const bottomFrom = d ? d.total - (d.bottom?.length ?? 0) : Infinity;

  return (
    <Screen refreshing={q.isRefetching} onRefresh={() => q.refetch()} updatedAt={q.dataUpdatedAt || undefined}>
      <View accessibilityRole="radiogroup" accessibilityLabel="Period" style={{ flexDirection: 'row', gap: space.sm }}>
        {PERIODS.map((p) => {
          const on = p.value === period;
          return (
            <Pressable
              key={p.value}
              testID={`period-${p.value}`}
              accessibilityRole="radio"
              accessibilityState={{ checked: on }}
              accessibilityLabel={p.label}
              onPress={() => setPeriod(p.value)}
              style={{
                flex: 1,
                minHeight: TAP,
                borderRadius: radius.md,
                borderWidth: 2,
                borderColor: on ? t.primary : t.border,
                backgroundColor: on ? t.primary : t.surface,
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              <T style={{ fontWeight: '800' }} color={on ? t.primaryText : t.text}>
                {p.label}
              </T>
            </Pressable>
          );
        })}
      </View>
      <OfflineBanner updatedAt={q.dataUpdatedAt || undefined} failed={q.isError && !!d} />
      {q.isPending ? <Loading /> : null}
      {q.isError && !d ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : null}
      {d ? (
        d.items.length === 0 ? (
          <Empty text="No stations to rank." />
        ) : (
          <>
            <T variant="muted" testID="performance-weights">
              {`Score out of 100: ${d.weights
                .map((w) => `${d.metrics.find((m) => m.key === w.metric)?.label ?? w.metric} ${Math.round(w.weight * 100)}%`)
                .join(', ')}.`}
            </T>
            {d.items.map((r) => (
              <Card
                key={`${r.rank}-${r.station_id ?? r.code ?? 'masked'}-${r.score}`}
                onPress={r.station_id ? () => router.push(`/station/${r.station_id}`) : undefined}
                accessibilityLabel={r.masked ? `Rank ${r.rank}, another company station` : `Rank ${r.rank}, ${r.name}, score ${r.score ?? 'none'}`}
              >
                <RankRow row={r} detail badge={r.rank <= topN ? 'top' : r.rank > bottomFrom ? 'bottom' : null} />
              </Card>
            ))}
          </>
        )
      ) : null}
    </Screen>
  );
}
