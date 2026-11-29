import { useState } from 'react';
import { useAuth } from '../../auth/AuthContext';
import { PRODUCT_CODES, PROVINCES, productLabel, provinceName, type RegProduct } from '../../types';
import { Empty, Field, FillBar, RiskBadge, riskTone } from '../../components/ui';
import { formatDays, formatLitres, formatLitresCompact, formatPct, num } from '../../lib/format';
import { productColor } from '../../lib/theme';

/**
 * Province scope for regulator pages. erb_provincial users are locked to their province
 * (the selector is hidden); national users and admins can choose "All provinces" or one.
 */
export function useProvinceScope(initial = '') {
  const { user } = useAuth();
  const locked = user?.role === 'erb_provincial';
  const [sel, setSel] = useState(initial);
  const provinceId = locked ? String(user?.province_id ?? '') : sel;
  return { provinceId, setProvinceId: setSel, locked, label: provinceId ? provinceName(Number(provinceId)) : 'All provinces' };
}

export function ProvinceSelect({ scope, allowAll = true }: { scope: ReturnType<typeof useProvinceScope>; allowAll?: boolean }) {
  if (scope.locked) return <span className="badge badge-info scope-chip">Province: {scope.label}</span>;
  return (
    <Field label="Province">
      {(id) => (
        <select id={id} value={scope.provinceId} onChange={(e) => scope.setProvinceId(e.target.value)}>
          {allowAll && <option value="">All provinces</option>}
          {PROVINCES.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

export function ProductSelect({ value, onChange, allowAll = true, label = 'Product' }: { value: string; onChange: (v: string) => void; allowAll?: boolean; label?: string }) {
  return (
    <Field label={label}>
      {(id) => (
        <select id={id} value={value} onChange={(e) => onChange(e.target.value)}>
          {allowAll && <option value="">All products</option>}
          {PRODUCT_CODES.map((p) => (
            <option key={p} value={p}>
              {productLabel(p)}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

/** Risk band from days of cover (ERB reserve policy placeholder: <7 high, <15 medium). */
export function docRisk(days: number | null | undefined): 'high' | 'medium' | 'low' | 'n/a' {
  if (days == null || !Number.isFinite(days)) return 'n/a';
  if (days < 7) return 'high';
  if (days < 15) return 'medium';
  return 'low';
}

/** Stock, capacity, fill, 24 h sales and days of cover per product (national, province or any scope). */
export function ProductPositionCards({ products }: { products: RegProduct[] | undefined }) {
  if (!products?.length) return <Empty title="No stock data" />;
  return (
    <div className="product-cards">
      {products.map((p) => {
        const fill = num(p.capacity_l) ? (num(p.stock_l) / num(p.capacity_l)) * 100 : 0;
        const risk = docRisk(p.days_of_cover);
        return (
          <div key={p.product_code} className={`pcard pcard-${riskTone(risk)}`}>
            <div className="pcard-head">
              <span className="prod"><i style={{ background: productColor(p.product_code) }} />{productLabel(p.product_code)}</span>
              <RiskBadge value={risk} />
            </div>
            <div className="pcard-big">{formatDays(p.days_of_cover)}</div>
            <div className="muted">days of cover</div>
            <FillBar pct={fill} />
            <dl className="mini-dl">
              <dt>Stock</dt><dd>{formatLitresCompact(p.stock_l)}</dd>
              <dt>Capacity</dt><dd>{formatLitresCompact(p.capacity_l)}</dd>
              <dt>Fill</dt><dd>{formatPct(fill, 0)}</dd>
              <dt>Sales 24 h</dt><dd title={formatLitres(p.sales_24h_l)}>{formatLitresCompact(p.sales_24h_l)}</dd>
            </dl>
          </div>
        );
      })}
    </div>
  );
}
