import { useColorScheme } from 'react-native';
import { useSettings } from './settings/SettingsProvider';

/**
 * High-contrast palettes (WCAG AA+ on surfaces, muted text 7:1+) tuned for outdoor/sunlight use, in
 * the Zambian flag's colours like the web portal: a deep flag green brand (pure flag green #198A00 is
 * just under AA with white text), green-tinted neutrals with the flag's black in the dark theme, and
 * status colours drawn from the flag's red and orange.
 */
export interface Palette {
  scheme: 'light' | 'dark';
  bg: string;
  surface: string;
  surfaceAlt: string;
  border: string;
  text: string;
  textMuted: string;
  primary: string;
  primaryText: string;
  success: string;
  warning: string;
  danger: string;
  info: string;
  water: string;
  fuel: Record<string, string>;
  bannerBg: string;
  bannerText: string;
}

const light: Palette = {
  scheme: 'light',
  bg: '#F6F7F4',
  surface: '#FFFFFF',
  surfaceAlt: '#EDF1EC',
  border: '#B6C2B5',
  text: '#101912',
  textMuted: '#3D4A40',
  primary: '#136B1F',
  primaryText: '#FFFFFF',
  success: '#0E6B1E',
  warning: '#9A5300',
  danger: '#C01A0C',
  info: '#1E5FA8',
  water: '#1E6FD9',
  fuel: { PETROL: '#DC2626', DIESEL: '#FFD100', KEROSENE: '#8B5A2B', JETA1: '#111111', LPG: '#DB2777' },
  bannerBg: '#3D2A00',
  bannerText: '#FFE08A',
};

const dark: Palette = {
  scheme: 'dark',
  bg: '#050A06',
  surface: '#111B14',
  surfaceAlt: '#1A271E',
  border: '#3A4A3E',
  text: '#F4F8F4',
  textMuted: '#B3C2B6',
  primary: '#5CC46A',
  primaryText: '#04140A',
  success: '#4ADE80',
  warning: '#FBBF24',
  danger: '#FF6B5B',
  info: '#7DB4F0',
  water: '#60A5FA',
  fuel: { PETROL: '#DC2626', DIESEL: '#FFD100', KEROSENE: '#8B5A2B', JETA1: '#111111', LPG: '#DB2777' },
  bannerBg: '#FFE08A',
  bannerText: '#2B1D00',
};

export const palettes = { light, dark };

/** The scheme in use: the one chosen in Settings, or the phone's when that is 'system'. */
export function useColorMode(): 'light' | 'dark' {
  const system = useColorScheme();
  const { settings } = useSettings();
  return settings.theme === 'system' ? (system === 'dark' ? 'dark' : 'light') : settings.theme;
}

export function useTheme(): Palette {
  return useColorMode() === 'dark' ? dark : light;
}

/**
 * Product colours, matching the markings at the station (same values as the web portal):
 * petrol red (FMS convention); API RP 1637 (4th ed., 2020) diesel yellow, kerosene brown;
 * EI/IP 1542 Jet A-1 black. LPG is in neither standard and keeps a distinct colour. They are the
 * same in light and dark themes, so every product swatch, bar and fill also gets a FUEL_OUTLINE
 * edge to stay visible.
 */
export const FUEL_OUTLINE = '#64748B';

export function fuelColor(p: Palette, code: string | null | undefined): string {
  return (code && p.fuel[code]) || p.primary;
}

export function severityColor(p: Palette, severity: string): string {
  if (severity === 'critical') return p.danger;
  if (severity === 'warning') return p.warning;
  return p.info;
}

export function connectivityColor(p: Palette, c: string | null | undefined): string {
  if (c === 'online') return p.success;
  if (c === 'degraded') return p.warning;
  return p.danger;
}

export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24 };
export const radius = { sm: 6, md: 10, lg: 16 };
export const font = { sm: 14, md: 16, lg: 18, xl: 22, xxl: 30 };
/** Minimum tap target (dp). */
export const TAP = 52;
