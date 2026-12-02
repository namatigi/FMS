import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/endpoints';
import { formatNumber, num } from '../../lib/format';
import { Card, Kpi, PageHeader, QueryView, Freshness } from '../../components/ui';
import { ProductPositionCards, useProvinceScope } from './common';
import { complianceCount, type ComplianceList } from '../../types';

export default function ErbOverview() {
  const scope = useProvinceScope();
  const q = useQuery({ queryKey: ['regulator', 'overview', scope.provinceId], queryFn: () => api.regOverview({ province_id: scope.provinceId || undefined }), refetchInterval: 60_000 });
  const comp = useQuery({ queryKey: ['regulator', 'compliance', scope.provinceId], queryFn: () => api.regCompliance({ province_id: scope.provinceId || undefined, limit: 0 }), refetchInterval: 120_000 });
  const so = useQuery({ queryKey: ['analytics', 'stockout', scope.provinceId, ''], queryFn: () => api.stockout({ province_id: scope.provinceId || undefined }), retry: 1 });

  const highRisk = (so.data ?? []).filter((r) => r.risk === 'high').length;
  const c = comp.data;
  const n = (list: ComplianceList) => (c ? complianceCount(c, list) : 0);
  return (
    <>
      <PageHeader
        title={scope.locked ? `${scope.label} overview` : 'National fuel position'}
        subtitle="Stock, days of cover and station connectivity"
        actions={<Freshness at={q.dataUpdatedAt ? new Date(q.dataUpdatedAt).toISOString() : null} label="Updated" />}
      />
      <QueryView q={q} isEmpty={() => false} loadingRows={4}>
        {(d) => (
          <>
            <div className="kpi-grid">
              <Kpi label="Stations reporting" value={`${formatNumber(d.stations?.online)} / ${formatNumber(d.stations?.total)}`} sub={`${formatNumber(d.stations?.offline)} offline`} tone={num(d.stations?.offline) > 0 ? 'warn' : 'good'} />
              <Kpi label="Open alerts" value={formatNumber(d.alerts_open)} tone={num(d.alerts_open) > 0 ? 'warn' : 'good'} />
              <Kpi label="Stations at high stock-out risk" value={so.isPending ? '…' : so.isError ? '—' : formatNumber(highRisk)} tone={highRisk > 0 ? 'bad' : 'good'} sub={<Link to="/erb/forecasts">Forecasts →</Link>} />
              <Kpi
                label="Compliance issues"
                value={c ? formatNumber(n('price_violations') + n('offline_stations') + n('variance_anomalies') + n('fiscal_failures')) : '…'}
                sub={c ? <Link to="/erb/compliance">{formatNumber(n('price_violations'))} price · {formatNumber(n('variance_anomalies'))} variance · {formatNumber(n('fiscal_failures'))} fiscal</Link> : undefined}
                tone={c && n('price_violations') + n('variance_anomalies') > 0 ? 'bad' : 'good'}
              />
            </div>
            <Card title="Stock and days of cover by product">
              <ProductPositionCards products={d.by_product} />
            </Card>
          </>
        )}
      </QueryView>
    </>
  );
}
