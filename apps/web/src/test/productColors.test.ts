import { describe, expect, it } from 'vitest';
import { PRODUCT_COLORS, productColor } from '../lib/theme';

describe('product colours', () => {
  it('petrol red; API RP 1637 diesel and kerosene; EI/IP 1542 Jet A-1', () => {
    expect(PRODUCT_COLORS.PETROL).toBe('#dc2626'); // petrol: red (FMS convention)
    expect(PRODUCT_COLORS.DIESEL).toBe('#ffd100'); // diesel: yellow
    expect(PRODUCT_COLORS.KEROSENE).toBe('#8b5a2b'); // kerosene: brown
    expect(PRODUCT_COLORS.JETA1).toBe('#111111'); // Jet A-1: black
  });

  it('falls back to grey for unknown products', () => {
    expect(productColor('BITUMEN')).toBe('#64748b');
    expect(productColor(null)).toBe('#64748b');
  });
});
