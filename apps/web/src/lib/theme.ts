import { useCallback, useEffect, useState } from 'react';

type Theme = 'light' | 'dark';
const KEY = 'fms.theme';

function initial(): Theme {
  try {
    const s = localStorage.getItem(KEY);
    if (s === 'light' || s === 'dark') return s;
  } catch {
    /* ignore */
  }
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(initial);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const toggle = useCallback(() => {
    setTheme((t) => {
      const n = t === 'dark' ? 'light' : 'dark';
      try {
        localStorage.setItem(KEY, n);
      } catch {
        /* ignore */
      }
      return n;
    });
  }, []);
  return { theme, toggle };
}

export function applyInitialTheme() {
  document.documentElement.dataset.theme = initial();
}

/**
 * Product colours, matching the markings on pumps, fill points and tank lids at the station:
 *  - Petrol = red (FMS convention, as decided for Zambian stations; API RP 1637 uses red for
 *    premium unleaded and white for regular).
 *  - API RP 1637 (4th ed., 2020) colour-symbol system: diesel = yellow, kerosene = brown.
 *  - Aviation fuels are outside API RP 1637; EI/IP 1542 marks Jet A-1 in black.
 *  - LPG is in neither standard; it keeps a distinct non-standard colour.
 * Black (and yellow on white) can disappear on some surfaces, so every place that draws a product
 * colour also draws an outline (PRODUCT_OUTLINE, `.prod i` border, chart casing lines).
 */
export const PRODUCT_COLORS: Record<string, string> = {
  PETROL: '#dc2626',
  DIESEL: '#ffd100',
  KEROSENE: '#8b5a2b',
  JETA1: '#111111',
  LPG: '#db2777',
};
export const productColor = (c: string | null | undefined) => PRODUCT_COLORS[c ?? ''] ?? '#64748b';
/** Mid-grey edge drawn around product colours; visible against white and black, in light and dark themes. */
export const PRODUCT_OUTLINE = '#64748b';
export const SERIES = ['#2563eb', '#16a34a', '#d97706', '#9333ea', '#db2777', '#0891b2', '#dc2626', '#65a30d', '#7c3aed', '#ea580c'];
