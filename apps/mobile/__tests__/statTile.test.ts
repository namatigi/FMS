import { statFontSize } from '../src/components/ui';

describe('statFontSize', () => {
  it('keeps short values at full size', () => {
    expect(statFontSize('88 L', 130)).toBe(26);
    expect(statFontSize('0.0 L', 130)).toBe(26);
  });

  it('shrinks long values so they fit the tile width', () => {
    const size = statFontSize('K 2,620.62', 130);
    expect(size).toBeLessThan(26);
    expect('K 2,620.62'.length * size * 0.64).toBeLessThanOrEqual(130);
  });

  it('never goes below the minimum size', () => {
    expect(statFontSize('K 1,234,567,890.00', 80)).toBe(14);
  });

  it('uses full size before the tile has been measured', () => {
    expect(statFontSize('K 2,620.62', 0)).toBe(26);
  });
});
