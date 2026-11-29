import React from 'react';
import { View } from 'react-native';
import { useTodayAttendants } from '../api/queries';
import type { AttendantRow } from '../api/types';
import { formatLitres, formatNumber, formatZmw, toNum } from '../lib/format';
import { space, useTheme } from '../theme';
import { Card, CollapsibleSection, ErrorBox, Row, T } from './ui';

/** "MoMo K 300.00 · Card K 200.00 · not tagged K 50.00" for one attendant. */
export function paidText(r: AttendantRow): string {
  const parts = [
    toNum(r.tagged_mobile_money) ? `MoMo ${formatZmw(r.tagged_mobile_money)}` : null,
    toNum(r.tagged_card) ? `Card ${formatZmw(r.tagged_card)}` : null,
    toNum(r.tagged_cash) ? `Cash ${formatZmw(r.tagged_cash)}` : null,
    toNum(r.untagged) ? `not tagged ${formatZmw(r.untagged)}` : null,
  ].filter(Boolean);
  return parts.join(' · ');
}

/**
 * Today's takings per attendant: who served the sales (their tag or PTS-2 user, named in the admin
 * console) and how the sales were paid. Collapsed by default, like the other station lists.
 */
export function AttendantSales({ stationId }: { stationId: string }) {
  const t = useTheme();
  const q = useTodayAttendants(stationId);
  const rows = q.data ?? [];
  const total = rows.reduce((a, r) => a + (toNum(r.amount) ?? 0), 0);
  const unnamed = rows.filter((r) => !r.named).reduce((a, r) => a + (toNum(r.amount) ?? 0), 0);
  const summary = q.data
    ? rows.length
      ? `${formatNumber(rows.length)} ${rows.length === 1 ? 'attendant' : 'attendants'} · ${formatZmw(total)}${unnamed ? ` · ${formatZmw(unnamed)} not named` : ''}`
      : 'No sales today'
    : 'Loading…';
  return (
    <CollapsibleSection
      testID="attendants"
      title="Sales by attendant"
      summary={summary}
      canExpand={rows.length > 0}
      before={q.isError && !q.data ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : null}
    >
      {rows.map((r) => (
        <Card key={r.attendant} testID={`attendant-${r.attendant}`}>
          <Row style={{ justifyContent: 'space-between' }}>
            <T variant="h2" color={r.named ? t.text : t.textMuted} style={{ flex: 1 }}>
              {r.attendant}
            </T>
            <T style={{ fontWeight: '800' }}>{formatZmw(r.amount)}</T>
          </Row>
          <T variant="muted">
            {formatNumber(r.tx_count)} {r.tx_count === 1 ? 'sale' : 'sales'} · {formatLitres(r.volume_l)}
            {total ? ` · ${Math.round(((toNum(r.amount) ?? 0) / total) * 100)}% of today` : ''}
          </T>
          {paidText(r) ? <T variant="small">{paidText(r)}</T> : null}
          {!r.named ? (
            <View style={{ marginTop: space.xs }}>
              <T variant="small" color={t.warning}>
                Not linked to a named attendant: name them in the admin console.
              </T>
            </View>
          ) : null}
        </Card>
      ))}
    </CollapsibleSection>
  );
}
