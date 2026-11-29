import { describe, expect, it } from 'vitest';
import { PROVINCE_SHAPES, provinceRisk } from '../components/ProvinceMap';
import { PROVINCES } from '../types';

describe('province boundaries', () => {
  it('has one shape per FMS province, matched by id and name', () => {
    const shapes = PROVINCE_SHAPES.features.map((f) => f.properties);
    expect(shapes).toHaveLength(10);
    for (const p of PROVINCES) expect(shapes.find((s) => s.id === p.id)?.name).toBe(p.name);
  });

  it('shapes lie within Zambia', () => {
    for (const f of PROVINCE_SHAPES.features) {
      const polys = f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.type === 'MultiPolygon' ? f.geometry.coordinates : [];
      for (const [lon, lat] of polys.flat(2) as unknown as [number, number][]) {
        expect(lon).toBeGreaterThan(21.9);
        expect(lon).toBeLessThan(33.8);
        expect(lat).toBeGreaterThan(-18.2);
        expect(lat).toBeLessThan(-8.1);
      }
    }
  });

  it('colours a province by its worst product risk', () => {
    const p = (doc: (number | null)[]) => ({
      province_id: 1, province_name: 'Central', stations: 1, online: 1,
      by_product: doc.map((d, i) => ({ product_code: i ? 'DIESEL' : 'PETROL', stock_l: 1, capacity_l: 10, sales_24h_l: 1, days_of_cover: d })),
    });
    expect(provinceRisk(p([20, 5]))).toBe('high');
    expect(provinceRisk(p([20, 10]))).toBe('medium');
    expect(provinceRisk(p([20, 30]))).toBe('low');
    expect(provinceRisk(p([null]))).toBe('n/a');
    expect(provinceRisk(undefined)).toBe('n/a');
  });
});
