import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { levelFraction, nominalDiameterMm, volumeFraction } from '../components/UndergroundTank';
import { TankGauge } from '../pages/station/TanksTab';
import type { Tank } from '../types';

describe('horizontal cylinder geometry', () => {
  it('maps volume to liquid level like a horizontal tank, not a bucket', () => {
    expect(levelFraction(0)).toBeCloseTo(0, 6);
    expect(levelFraction(0.5)).toBeCloseTo(0.5, 6);
    expect(levelFraction(1)).toBeCloseTo(1, 6);
    // 20 % of the volume fills about a quarter of the diameter; 80 % about three quarters.
    expect(levelFraction(0.2)).toBeCloseTo(0.2541, 3);
    expect(levelFraction(0.8)).toBeCloseTo(0.7459, 3);
  });

  it('level and volume are inverses', () => {
    for (const v of [0.05, 0.33, 0.61, 0.97]) expect(volumeFraction(levelFraction(v))).toBeCloseTo(v, 6);
  });

  it('estimates a plausible diameter from capacity', () => {
    expect(nominalDiameterMm(30000)).toBeGreaterThan(2000);
    expect(nominalDiameterMm(30000)).toBeLessThan(2300);
    expect(nominalDiameterMm(40000)).toBeGreaterThan(nominalDiameterMm(30000));
  });
});

const tank: Tank = {
  tank_no: 1, product_code: 'PETROL', capacity_l: 30000, product_volume_l: 4500, ullage_l: 25500,
  water_height_mm: 40, temperature_c: 24.1, fill_pct: 15, measured_at: new Date().toISOString(),
  probe_status: 'OK', alarms: ['LowProduct'], avg_daily_sales_l: 2000, days_of_cover: 2.3,
};

describe('TankGauge', () => {
  it('draws the underground tank with its fill, water and reorder line, plus the figures', () => {
    const { container } = render(<TankGauge t={tank} />);
    const meter = screen.getByRole('meter', { name: 'Tank 1 Petrol: 15% full, 40 mm water' });
    expect(meter.getAttribute('aria-valuenow')).toBe('15');
    expect(container.querySelector('.ugt-water')).not.toBeNull();
    expect(container.querySelector('.ugt-reorder')).not.toBeNull();
    expect(container.querySelector('.ugt-pct-low')?.textContent).toBe('15%'); // below the 20 % reorder level
    expect(screen.getByText('Low product')).toBeInTheDocument();
    expect(screen.getByText('Days of cover')).toBeInTheDocument();
  });
});
