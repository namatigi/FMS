import { render, screen } from '@testing-library/react-native';
import React from 'react';
import type { Tank } from '../src/api/types';
import { TankCard } from '../src/components/charts';
import { levelFraction, nominalDiameterMm, volumeFraction } from '../src/lib/tankGeometry';
import { SettingsProvider } from '../src/settings/SettingsProvider';

describe('tank geometry (same as the web portal)', () => {
  it('maps volume to liquid level in a horizontal cylinder', () => {
    expect(levelFraction(0.5)).toBeCloseTo(0.5, 6);
    expect(levelFraction(0.2)).toBeCloseTo(0.2541, 3);
    expect(levelFraction(0.8)).toBeCloseTo(0.7459, 3);
    for (const v of [0.05, 0.33, 0.97]) expect(volumeFraction(levelFraction(v))).toBeCloseTo(v, 6);
  });

  it('estimates a plausible diameter from capacity', () => {
    expect(nominalDiameterMm(30000)).toBeGreaterThan(2000);
    expect(nominalDiameterMm(30000)).toBeLessThan(2300);
  });
});

const tank: Partial<Tank> = {
  tank_no: 1, product_code: 'PETROL', capacity_l: 30000, product_volume_l: 4500, ullage_l: 25500,
  water_height_mm: 40, temperature_c: 24.1, fill_pct: 15, measured_at: new Date().toISOString(),
  probe_status: 'OK', alarms: ['LowProduct'], avg_daily_sales_l: 2000, days_of_cover: 2.3,
};

describe('TankCard', () => {
  it('draws the underground tank and shows the readings', async () => {
    await render(
      <SettingsProvider initial={{}}>
        <TankCard tank={tank} testID="tank-1" />
      </SettingsProvider>,
    );
    const drawing = screen.getByTestId('tank-1-drawing');
    expect(drawing.props.accessibilityLabel).toBe('Tank 1 Petrol: 15% full, 40 millimetres water');
    expect(drawing.props.accessibilityValue).toEqual({ min: 0, max: 100, now: 15 });
    expect(screen.getByText('LOW')).toBeTruthy();
    expect(screen.getByText('Days of cover')).toBeTruthy();
    expect(screen.getByText('LowProduct')).toBeTruthy();
  });
});
