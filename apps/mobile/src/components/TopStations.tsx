import React from 'react';
import { View } from 'react-native';
import type { StationPerformanceRow } from '../api/types';
import { formatLitres } from '../lib/format';
import { space, useTheme, type Palette } from '../theme';
import { Badge, Row, T } from './ui';

/** Colour of a 0-100 score: green from 75, orange from 50, red below. */
export function scoreColor(t: Palette, score: number | null | undefined): string {
  if (score == null) return t.textMuted;
  return score >= 75 ? t.success : score >= 50 ? t.warning : t.danger;
}

export function stationTitle(r: StationPerformanceRow): string {
  return r.masked ? 'Another company station' : (r.name ?? r.code ?? 'Station');
}

/** One ranked station: rank, name, score; compact on the Home card, with litres and growth in the list. */
export function RankRow({ row, detail, badge }: { row: StationPerformanceRow; detail?: boolean; badge?: 'top' | 'bottom' | null }) {
  const t = useTheme();
  const growth = row.metrics.growth_pct;
  return (
    <View style={{ gap: 2 }} testID={`rank-${row.rank}-${row.code ?? 'masked'}`}>
      <Row style={{ justifyContent: 'space-between' }}>
        <Row style={{ flex: 1 }}>
          <T variant="h2" style={{ minWidth: 34 }} tabular>
            {`#${row.rank}`}
          </T>
          <T variant="h2" numberOfLines={1} style={{ flex: 1 }} color={row.masked ? t.textMuted : undefined}>
            {stationTitle(row)}
          </T>
        </Row>
        <T variant="h2" color={scoreColor(t, row.score)} tabular>
          {row.score == null ? '—' : row.score.toFixed(0)}
        </T>
      </Row>
      {detail && !row.masked ? (
        <Row style={{ paddingLeft: 42, flexWrap: 'wrap' }} gap={space.md}>
          <T variant="muted">{formatLitres(row.metrics.sales_volume_l)}</T>
          {growth != null ? <T variant="muted">{`${growth > 0 ? '+' : ''}${growth.toFixed(1)} % vs before`}</T> : null}
          {badge === 'top' ? <Badge label="Top 3" color={t.success} /> : null}
          {badge === 'bottom' ? <Badge label="Bottom 3" color={t.danger} /> : null}
        </Row>
      ) : null}
    </View>
  );
}
