import { useQuery } from '@tanstack/react-query';
import { Link, Navigate, useParams } from 'react-router-dom';
import { api } from '../../api/endpoints';
import { useAuth } from '../../auth/AuthContext';
import { formatDate, formatDays, formatLitres, formatLitresCompact, formatNumber, formatPct, formatZMW, num } from '../../lib/format';
import { complianceCount, PRODUCT_CODES, productLabel, provinceName, type ComplianceList, type RegProvince, type RegProvinceStation } from '../../types';
import { Card, ConnectivityBadge, Empty, FillBar, Freshness, Kpi, PageHeader, QueryView, RiskBadge, riskTone } from '../../components/ui';
import { DataTable } from '../../components/DataTable';
import ProvinceMap, { provinceRisk } from '../../components/ProvinceMap';
import { ProductPositionCards, docRisk } from './common';

/** ERB provinces: real map of Zambia with province boundaries, plus the province summary table. */
export default function Provinces() {
  const { user } = useAuth();
  const q = useQuery({ queryKey: ['regulator', 'provinces'], queryFn: api.regProvinces, refetchInterval: 60_000 });
  if (user?.role === 'erb_provincial' && user.province_id) return <Navigate to={`/erb/provinces/${user.province_id}`} replace />;
  return (
    <>
      <PageHeader title="Provinces" subtitle="Colour shows the worst days-of-cover risk across products. Click a province for its details." />
      <QueryView q={q} empty={<Empty title="No province data" />}>
        {(rows) => (
          <>
            <Card title="Province map">
              <ProvinceMap provinces={rows} />
            </Card>
            <Card title="Province summary">
              <DataTable
                dense
                caption="Province summary"
                rows={rows}
                rowKey={(r) => r.province_id}
                columns={[
                  { key: 'province_name', header: 'Province', render: (r) => <Link to={`/erb/provinces/${r.province_id}`}>{r.province_name}</Link> },
                  { key: 'risk', header: 'Risk', sortValue: (r: RegProvince) => provinceRisk(r), render: (r: RegProvince) => <RiskBadge value={provinceRisk(r)} /> },
                  { key: 'stations', header: 'Stations', align: 'right' },
                  { key: 'online', header: 'Online', align: 'right' },
                  ...PRODUCT_CODES.filter((pc) => rows.some((r) => r.by_product?.some((b) => b.product_code === pc && num(b.capacity_l) > 0))).map((pc) => ({
                    key: pc,
                    header: `${productLabel(pc)} DoC`,
                    align: 'right' as const,
                    sortValue: (r: RegProvince) => r.by_product?.find((b) => b.product_code === pc)?.days_of_cover ?? null,
                    render: (r: RegProvince) => {
                      const b = r.by_product?.find((x) => x.product_code === pc);
                      return b ? <span className={`text-${riskTone(docRisk(b.days_of_cover))}`}>{formatDays(b.days_of_cover)}</span> : '—';
                    },
                  })),
                ]}
              />
            </Card>
          </>
        )}
      </QueryView>
    </>
  );
}

function daysAgo(n: number): string {
  const d = new Date(Date.now() + 2 * 3600_000 - n * 86_400_000); // Lusaka business day
  return d.toISOString().slice(0, 10);
}

/** Everything ERB needs about one province: KPIs, stock, map with stations, recent sales, compliance, stations. */
export function ProvinceDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const pid = Number(id);
  const scope = { province_id: pid };
  const provinces = useQuery({ queryKey: ['regulator', 'provinces'], queryFn: api.regProvinces, refetchInterval: 60_000 });
  const overview = useQuery({ queryKey: ['regulator', 'overview', String(pid)], queryFn: () => api.regOverview(scope), refetchInterval: 60_000 });
  const stations = useQuery({ queryKey: ['regulator', 'province', pid], queryFn: () => api.regProvinceStations(pid), refetchInterval: 60_000 });
  const comp = useQuery({ queryKey: ['regulator', 'compliance', String(pid)], queryFn: () => api.regCompliance({ ...scope, limit: 0 }), refetchInterval: 120_000 });
  const so = useQuery({ queryKey: ['analytics', 'stockout', String(pid), ''], queryFn: () => api.stockout(scope), retry: 1 });
  const sales = useQuery({ queryKey: ['regulator', 'sales', pid, 7], queryFn: () => api.regSalesDaily({ province_id: pid, from: daysAgo(7) }) });
  if (user?.role === 'erb_provincial' && user.province_id !== pid) return <Navigate to={`/erb/provinces/${user.province_id}`} replace />;

  const o = overview.data;
  const c = comp.data;
  const highRisk = (so.data ?? []).filter((r) => r.risk === 'high').length;
  const n = (list: ComplianceList) => (c ? complianceCount(c, list) : 0);
  const issues = c ? n('price_violations') + n('offline_stations') + n('variance_anomalies') + n('fiscal_failures') : null;
  const products = PRODUCT_CODES.filter((pc) => (stations.data ?? []).some((s) => s.stock?.some((x) => x.product_code === pc)));

  // Daily sales: one row per business day, a column per product.
  const days = new Map<string, { date: string; amount: number; tx: Record<string, number> }>();
  for (const r of sales.data ?? []) {
    const d = days.get(r.business_date) ?? { date: r.business_date, amount: 0, tx: {} };
    d.amount += num(r.sales_amount);
    d.tx[r.product_code] = (d.tx[r.product_code] ?? 0) + num(r.sales_volume_l);
    days.set(r.business_date, d);
  }
  const dayRows = [...days.values()].sort((a, b) => b.date.localeCompare(a.date));
  const saleProducts = PRODUCT_CODES.filter((pc) => dayRows.some((d) => d.tx[pc]));

  return (
    <>
      <PageHeader
        title={`${provinceName(pid)} province`}
        subtitle={user?.role !== 'erb_provincial' ? <Link to="/erb/provinces">← All provinces</Link> : undefined}
        actions={<Freshness at={overview.dataUpdatedAt ? new Date(overview.dataUpdatedAt).toISOString() : null} label="Updated" />}
      />

      <div className="kpi-grid">
        <Kpi
          label="Stations reporting"
          value={o ? `${formatNumber(o.stations?.online)} / ${formatNumber(o.stations?.total)}` : '…'}
          sub={o ? `${formatNumber(o.stations?.offline)} offline` : undefined}
          tone={o && num(o.stations?.offline) > 0 ? 'warn' : 'good'}
        />
        <Kpi label="Open alerts" value={o ? formatNumber(o.alerts_open) : '…'} tone={o && num(o.alerts_open) > 0 ? 'warn' : 'good'} />
        <Kpi
          label="Stations at high stock-out risk"
          value={so.isPending ? '…' : so.isError ? '—' : formatNumber(highRisk)}
          tone={highRisk > 0 ? 'bad' : 'good'}
          sub={<Link to="/erb/forecasts">Forecasts →</Link>}
        />
        <Kpi
          label="Compliance issues"
          value={issues == null ? '…' : formatNumber(issues)}
          sub={c ? <Link to="/erb/compliance">{formatNumber(n('price_violations'))} price · {formatNumber(n('offline_stations'))} offline · {formatNumber(n('variance_anomalies'))} variance · {formatNumber(n('fiscal_failures'))} fiscal</Link> : undefined}
          tone={c && n('price_violations') + n('variance_anomalies') > 0 ? 'bad' : 'good'}
        />
      </div>

      <div className="grid-2 grid-wide-left">
        <Card title="Map">
          <ProvinceMap provinces={provinces.data ?? []} focusId={pid} stations={stations.data ?? []} height={420} />
        </Card>
        <Card title="Stock and days of cover">
          <QueryView q={overview} isEmpty={() => false}>{(d) => <ProductPositionCards products={d.by_product} />}</QueryView>
        </Card>
      </div>

      <Card title="Sales, last 7 days">
        <QueryView q={sales} empty={<Empty title="No sales recorded in the last 7 days" />} isEmpty={() => dayRows.length === 0}>
          {() => (
            <DataTable
              dense
              caption={`Daily sales in ${provinceName(pid)}`}
              rows={dayRows}
              rowKey={(r) => r.date}
              columns={[
                { key: 'date', header: 'Business day', render: (r) => formatDate(r.date) },
                ...saleProducts.map((pc) => ({
                  key: pc,
                  header: productLabel(pc),
                  align: 'right' as const,
                  sortValue: (r: (typeof dayRows)[number]) => r.tx[pc] ?? 0,
                  render: (r: (typeof dayRows)[number]) => formatLitres(r.tx[pc] ?? 0),
                })),
                { key: 'amount', header: 'Amount', align: 'right', render: (r) => formatZMW(r.amount) },
              ]}
            />
          )}
        </QueryView>
      </Card>

      <Card title="Stations">
        <QueryView q={stations} empty={<Empty title="No stations in this province" />}>
          {(rows) => (
            <DataTable
              dense
              caption={`Stations in ${provinceName(pid)}`}
              rows={rows}
              rowKey={(r) => r.station_id}
              columns={[
                { key: 'code', header: 'Code', render: (r) => <Link to={`/stations/${r.station_id}`}>{r.code}</Link> },
                { key: 'name', header: 'Station', render: (r) => <Link to={`/stations/${r.station_id}`}>{r.name}</Link> },
                { key: 'town', header: 'Town', render: (r) => r.town ?? '—' },
                { key: 'company_name', header: 'Company' },
                { key: 'connectivity', header: 'Connectivity', render: (r) => <ConnectivityBadge value={r.connectivity} /> },
                ...products.map((pc) => ({
                  key: `stock_${pc}`,
                  header: `${productLabel(pc)} stock`,
                  sortValue: (r: RegProvinceStation) => r.stock?.find((x) => x.product_code === pc)?.stock_l ?? null,
                  render: (r: RegProvinceStation) => {
                    const s = r.stock?.find((x) => x.product_code === pc);
                    if (!s) return '—';
                    const pct = num(s.capacity_l) ? (num(s.stock_l) / num(s.capacity_l)) * 100 : 0;
                    return (
                      <div className="fill-cell" title={`${formatLitres(s.stock_l)} of ${formatLitres(s.capacity_l)}`}>
                        <FillBar pct={pct} />
                        <span>{formatLitresCompact(s.stock_l)} · {formatPct(pct, 0)}</span>
                      </div>
                    );
                  },
                })),
                ...products.map((pc) => ({
                  key: `price_${pc}`,
                  header: `${productLabel(pc)} price`,
                  align: 'right' as const,
                  sortValue: (r: RegProvinceStation) => r.last_price?.find((x) => x.product_code === pc)?.price ?? null,
                  render: (r: RegProvinceStation) => formatZMW(r.last_price?.find((x) => x.product_code === pc)?.price),
                })),
              ]}
            />
          )}
        </QueryView>
      </Card>
    </>
  );
}

