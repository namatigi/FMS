import { useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { api } from '../../api/endpoints';
import { useAuth } from '../../auth/AuthContext';
import { Badge, Card, DateRange, Empty, Field, Kpi, PageHeader, QueryView, Segmented, type Tone } from '../../components/ui';
import { DataTable, type Column } from '../../components/DataTable';
import { downloadBlob, toCsv } from '../../lib/csv';
import { DASH, formatDate, formatLitres, formatNumber, formatZMW, lusakaDate } from '../../lib/format';
import { CHART, STATUS } from '../../lib/theme';
import {
  PROVINCES, provinceName,
  type PerformanceLens, type PerformanceMetricKey, type PerformanceMetrics, type PerformancePeriod, type StationPerformance, type StationPerformanceRow,
} from '../../types';

const LENS_TEXT: Record<PerformanceLens, string> = {
  erb: 'Ranked for the Energy Regulation Board: sales volume, stock accuracy, uptime and price compliance.',
  zra: 'Ranked for the Zambia Revenue Authority: fiscal compliance and revenue.',
  operator: 'Ranked for owners and managers: sales, growth, stock accuracy and shift cash accuracy.',
};

const PERIODS: { value: PerformancePeriod; label: string }[] = [
  { value: 'today', label: 'Today' },
  { value: '7d', label: '7 days' },
  { value: '30d', label: '30 days' },
  { value: 'custom', label: 'Custom' },
];

const pct = (v: number | null | undefined, dp = 1) => (v == null ? DASH : `${v.toFixed(dp)} %`);
const signedPct = (v: number | null | undefined) => (v == null ? DASH : `${v > 0 ? '+' : ''}${v.toFixed(1)} %`);

/** Raw value of each metric as shown in its column (the 0-100 metric score is shown under it). */
export const METRIC_VALUE: Record<PerformanceMetricKey, (m: Partial<PerformanceMetrics>) => string> = {
  sales_volume: (m) => formatLitres(m.sales_volume_l),
  revenue: (m) => formatZMW(m.sales_amount),
  growth: (m) => signedPct(m.growth_pct),
  stock_accuracy: (m) => (m.abs_variance_pct == null ? DASH : `${pct(m.abs_variance_pct, 2)} var.`),
  fiscal_compliance: (m) => (m.fiscal_signed_pct == null ? DASH : `${pct(m.fiscal_signed_pct)} signed${m.fiscal_failed ? ` · ${m.fiscal_failed} failed` : ''}`),
  uptime: (m) => pct(m.uptime_pct),
  price_compliance: (m) =>
    m.price_violations_now ? `${m.price_violations_now} price${m.price_violations_now > 1 ? 's' : ''} above cap` : `${pct(m.over_cap_volume_pct, 2)} above cap`,
  alert_load: (m) => (m.critical_alerts ? `${formatNumber(m.critical_alerts_per_kl, 2)} / kL (${m.critical_alerts})` : 'none'),
  delivery_accuracy: (m) => (m.delivery_variance_pct == null ? DASH : `${pct(m.delivery_variance_pct, 2)} off`),
  cash_accuracy: (m) => (m.cash_diff_pct == null ? DASH : `${pct(m.cash_diff_pct, 2)} off`),
};

export function scoreTone(s: number | null | undefined): Tone {
  if (s == null) return 'neutral';
  return s >= 75 ? 'good' : s >= 50 ? 'warn' : 'bad';
}

/** Top 3 / bottom 3 badge for a rank (the bottom badge never overlaps the top one). */
export function standing(rank: number, total: number, n = 3): 'top' | 'bottom' | null {
  if (rank <= n) return 'top';
  if (total > n && rank > total - Math.min(n, total - n)) return 'bottom';
  return null;
}

function ScoreBar({ value }: { value: number | null }) {
  const tone = scoreTone(value);
  return (
    <span className="score-cell">
      <strong>{value == null ? DASH : value.toFixed(1)}</strong>
      <span className="score-bar" aria-hidden="true">
        <span className={`score-bar-in fill-${tone}`} style={{ width: `${Math.max(0, Math.min(100, value ?? 0))}%` }} />
      </span>
    </span>
  );
}

function stationLabel(r: StationPerformanceRow) {
  return r.masked ? 'Another company station' : `${r.name} (${r.code})`;
}

export default function StationPerformance() {
  const { user } = useAuth();
  const [period, setPeriod] = useState<PerformancePeriod>('7d');
  const [range, setRange] = useState({ from: lusakaDate(-13), to: lusakaDate(0) });
  const [province, setProvince] = useState('');
  const [company, setCompany] = useState('');
  const [allMetrics, setAllMetrics] = useState(false);
  // Company names seen in unfiltered results: the company filter's options.
  const companies = useRef(new Map<string, string>());

  const query = {
    period,
    ...(period === 'custom' ? { from: range.from, to: range.to } : {}),
    province_id: province || undefined,
    company_id: company || undefined,
  };
  const q = useQuery({
    queryKey: ['performance', 'stations', query],
    queryFn: () => api.stationPerformance(query),
    placeholderData: (p) => p,
  });
  const d = q.data;
  if (d && !company) for (const r of d.items) companies.current.set(r.company_id, r.company_name);

  const lockedProvince = d && !d.scope.can_filter_province ? d.scope.province_id : user?.role === 'erb_provincial' ? user.province_id : null;
  const showCompany = user?.role !== 'owner' && user?.role !== 'manager';

  return (
    <>
      <PageHeader
        title="Station performance"
        subtitle={d ? LENS_TEXT[d.lens] : 'Stations ranked by a composite performance score'}
        actions={
          <button
            type="button"
            className="btn btn-sm"
            disabled={!d?.items.length}
            onClick={() => d && downloadBlob(performanceCsv(d), `station-performance_${d.period.from}_${d.period.to}.csv`)}
          >
            Export CSV
          </button>
        }
      />
      <Card>
        <div className="toolbar">
          <Segmented label="Period" value={period} onChange={setPeriod} options={PERIODS} />
          {period === 'custom' && <DateRange from={range.from} to={range.to} onChange={(from, to) => setRange({ from, to })} />}
          {lockedProvince != null ? (
            <span className="badge badge-info scope-chip">Province: {provinceName(lockedProvince)}</span>
          ) : (
            <Field label="Province">
              {(id) => (
                <select id={id} value={province} onChange={(e) => setProvince(e.target.value)}>
                  <option value="">All provinces</option>
                  {PROVINCES.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          {d?.scope.can_filter_company && (
            <Field label="Company">
              {(id) => (
                <select id={id} value={company} onChange={(e) => setCompany(e.target.value)}>
                  <option value="">All companies</option>
                  {[...companies.current].sort((a, b) => a[1].localeCompare(b[1])).map(([cid, name]) => (
                    <option key={cid} value={cid}>
                      {name}
                    </option>
                  ))}
                </select>
              )}
            </Field>
          )}
          <label className="check-inline">
            <input type="checkbox" checked={allMetrics} onChange={(e) => setAllMetrics(e.target.checked)} /> All metrics
          </label>
        </div>
        <QueryView q={q} isEmpty={(x) => !x.items.length} empty={<Empty title="No stations to rank for this selection" />} loadingRows={6}>
          {(x) => <Leaderboard data={x} allMetrics={allMetrics} showCompany={showCompany} />}
        </QueryView>
      </Card>
    </>
  );
}

function Leaderboard({ data, allMetrics, showCompany }: { data: StationPerformance; allMetrics: boolean; showCompany: boolean }) {
  const weightOf = useMemo(() => new Map(data.weights.map((w) => [w.metric, w.weight])), [data.weights]);
  const metrics = useMemo(() => {
    // Weighted metrics first (heaviest first), then the others when "All metrics" is ticked.
    const ranked = [...data.metrics].sort((a, b) => (weightOf.get(b.key) ?? 0) - (weightOf.get(a.key) ?? 0));
    return allMetrics ? ranked : ranked.filter((m) => weightOf.has(m.key));
  }, [data.metrics, weightOf, allMetrics]);
  const scored = data.items.filter((r) => r.score != null);
  const avg = scored.length ? scored.reduce((a, r) => a + (r.score ?? 0), 0) / scored.length : null;
  const best = data.items[0];
  const worst = data.items[data.items.length - 1];
  const chart = useMemo(() => {
    const top = data.items.slice(0, 10);
    const rest = data.items.length > 10 ? data.items.slice(-Math.min(5, data.items.length - 10)) : [];
    return [...top, ...rest].map((r) => ({
      label: r.masked ? `#${r.rank} (other)` : `#${r.rank} ${r.code}`,
      score: r.score ?? 0,
      bottom: standing(r.rank, data.total) === 'bottom' || rest.includes(r),
    }));
  }, [data.items, data.total]);

  const columns: Column<StationPerformanceRow>[] = [
    {
      key: 'rank',
      header: 'Rank',
      align: 'right',
      render: (r) => {
        const s = standing(r.rank, data.total);
        return (
          <span className="rank-cell">
            {s === 'top' && <Badge tone="good" title={`Top 3 of ${data.total}`}>Top {r.rank}</Badge>}
            {s === 'bottom' && <Badge tone="bad" title={`Bottom 3 of ${data.total}`}>Bottom</Badge>}
            <strong>{r.rank}</strong>
          </span>
        );
      },
    },
    {
      key: 'name',
      header: 'Station',
      sortValue: (r) => (r.masked ? '~' : r.name),
      render: (r) =>
        r.masked || !r.station_id ? (
          <span className="muted" title="A station of your company that you do not manage">Another company station</span>
        ) : (
          <Link to={`/stations/${r.station_id}`}>
            {r.name} <span className="muted">{r.code}</span>
          </Link>
        ),
    },
    { key: 'province_name', header: 'Province', render: (r) => r.province_name ?? DASH },
    ...(showCompany ? [{ key: 'company_name', header: 'Company' } as Column<StationPerformanceRow>] : []),
    { key: 'score', header: 'Score', align: 'right', render: (r) => <ScoreBar value={r.score} /> },
    ...metrics.map(
      (m): Column<StationPerformanceRow> => ({
        key: `m_${m.key}`,
        header: (
          <span title={`${m.label}: ${m.scoring}`}>
            {m.label}
            {weightOf.has(m.key) && <span className="muted"> · {Math.round((weightOf.get(m.key) ?? 0) * 100)}%</span>}
          </span>
        ),
        align: 'right',
        sortValue: (r) => r.scores[m.key] ?? null,
        render: (r) =>
          r.masked ? (
            DASH
          ) : (
            <span className="metric-cell" title={`Metric score ${r.scores[m.key] ?? DASH} / 100`}>
              {METRIC_VALUE[m.key](r.metrics)}
              <small className={`metric-score tone-${scoreTone(r.scores[m.key])}`}>{r.scores[m.key] == null ? 'no data' : r.scores[m.key]!.toFixed(0)}</small>
            </span>
          ),
      }),
    ),
  ];

  return (
    <>
      <div className="kpi-grid">
        <Kpi label="Stations ranked" value={formatNumber(data.total)} sub={`${formatDate(data.period.from)} – ${formatDate(data.period.to)}`} />
        <Kpi label="Average score" value={avg == null ? DASH : avg.toFixed(1)} tone={scoreTone(avg) === 'neutral' ? undefined : (scoreTone(avg) as 'good' | 'warn' | 'bad')} />
        {best && <Kpi label="Best" value={best.score?.toFixed(1) ?? DASH} sub={stationLabel(best)} tone="good" />}
        {worst && data.total > 1 && <Kpi label="Lowest" value={worst.score?.toFixed(1) ?? DASH} sub={stationLabel(worst)} tone="bad" />}
      </div>

      <div className="chart" style={{ height: Math.max(160, chart.length * 26 + 40) }} role="img" aria-label="Scores of the top and bottom stations">
        <ResponsiveContainer>
          <BarChart data={chart} layout="vertical" margin={{ left: 8, right: 24 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" horizontal={false} />
            <XAxis type="number" domain={[0, 100]} tick={{ fill: 'var(--muted)', fontSize: 12 }} />
            <YAxis type="category" dataKey="label" width={150} tick={{ fill: 'var(--muted)', fontSize: 12 }} />
            <Tooltip formatter={(v: number) => [v.toFixed(1), 'Score']} contentStyle={{ background: 'var(--surface)', border: '1px solid var(--border)' }} />
            <Bar dataKey="score" isAnimationActive={false} radius={[0, 4, 4, 0]}>
              {chart.map((c, i) => (
                <Cell key={`${i}-${c.label}`} fill={c.bottom ? STATUS.bad : CHART.primary} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>

      <DataTable
        dense
        caption="Station ranking"
        rows={data.items}
        rowKey={(r, i) => r.station_id ?? `masked-${i}`}
        rowClassName={(r) => (r.masked ? 'row-muted' : undefined)}
        columns={columns}
      />

      <details className="details">
        <summary>How the score is calculated</summary>
        <p className="muted">
          Each metric is scored 0–100 (100 is best). The station score is the weighted mean of the weighted metrics below; a metric with no
          data for a station (no invoiced deliveries, no closed shifts…) is left out and the other weights are scaled up. Growth compares
          with {formatDate(data.period.previous_from)} – {formatDate(data.period.previous_to)}.
        </p>
        <ul className="weights-list">
          {data.metrics.map((m) => (
            <li key={m.key}>
              <strong>{m.label}</strong>
              {weightOf.has(m.key) ? <Badge tone="info">{Math.round((weightOf.get(m.key) ?? 0) * 100)}%</Badge> : <Badge>not weighted</Badge>} — {m.scoring}
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}

/** Every row with its raw metrics and metric scores (masked rows keep only rank and score). */
export function performanceCsv(d: StationPerformance): string {
  const keys = d.metrics.map((m) => m.key);
  const rawKeys = Array.from(new Set(d.items.flatMap((r) => Object.keys(r.metrics))));
  const rows = d.items.map((r) => ({
    rank: r.rank,
    station_code: r.code ?? '',
    station_name: r.masked ? 'Another company station' : r.name,
    province: r.province_name ?? '',
    company: r.company_name,
    score: r.score,
    ...Object.fromEntries(rawKeys.map((k) => [k, (r.metrics as Record<string, unknown>)[k] ?? null])),
    ...Object.fromEntries(keys.map((k) => [`score_${k}`, r.scores[k] ?? null])),
  }));
  return toCsv(rows);
}
