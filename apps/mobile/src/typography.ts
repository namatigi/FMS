import type { TextStyle } from 'react-native';
import { AtkinsonHyperlegible_400Regular } from '@expo-google-fonts/atkinson-hyperlegible/400Regular';
import { AtkinsonHyperlegible_700Bold } from '@expo-google-fonts/atkinson-hyperlegible/700Bold';
import { Inter_400Regular } from '@expo-google-fonts/inter/400Regular';
import { Inter_600SemiBold } from '@expo-google-fonts/inter/600SemiBold';
import { Inter_700Bold } from '@expo-google-fonts/inter/700Bold';
import { Inter_800ExtraBold } from '@expo-google-fonts/inter/800ExtraBold';
import { NotoSans_400Regular } from '@expo-google-fonts/noto-sans/400Regular';
import { NotoSans_600SemiBold } from '@expo-google-fonts/noto-sans/600SemiBold';
import { NotoSans_700Bold } from '@expo-google-fonts/noto-sans/700Bold';
import { NotoSans_800ExtraBold } from '@expo-google-fonts/noto-sans/800ExtraBold';

/**
 * Typeface the user picks in Settings > Appearance. 'system' = the platform UI font (San Francisco
 * on iOS, Roboto on Android): no download, and it follows the phone's own font settings.
 * Only the weights the app uses are bundled (imported per weight, not the whole family).
 */
export type FontChoice = 'system' | 'inter' | 'atkinson' | 'noto';

type Weight = 400 | 600 | 700 | 800;

export interface FontOption {
  id: FontChoice;
  label: string;
  /** One line on why you would pick it (shown in Settings). */
  description: string;
  /** Loaded font name per weight; null for the system font. */
  faces: Record<Weight, string> | null;
}

export const FONT_OPTIONS: FontOption[] = [
  {
    id: 'system',
    label: 'System',
    description: "Your phone's own font. Follows its font settings.",
    faces: null,
  },
  {
    id: 'inter',
    label: 'Inter',
    description: 'Clean and compact, made for screens. Clear figures.',
    faces: { 400: 'Inter_400Regular', 600: 'Inter_600SemiBold', 700: 'Inter_700Bold', 800: 'Inter_800ExtraBold' },
  },
  {
    id: 'atkinson',
    label: 'Atkinson Hyperlegible',
    description: 'Made for low vision: letters and numbers hard to confuse. Good in sunlight.',
    // Two weights only: semibold and extra bold use the bold face.
    faces: { 400: 'AtkinsonHyperlegible_400Regular', 600: 'AtkinsonHyperlegible_700Bold', 700: 'AtkinsonHyperlegible_700Bold', 800: 'AtkinsonHyperlegible_700Bold' },
  },
  {
    id: 'noto',
    label: 'Noto Sans',
    description: 'Neutral and friendly, with wide language support.',
    faces: { 400: 'NotoSans_400Regular', 600: 'NotoSans_600SemiBold', 700: 'NotoSans_700Bold', 800: 'NotoSans_800ExtraBold' },
  },
];

/** Every bundled face, for expo-font's useFonts (loaded once at start-up). */
export const FONT_ASSETS = {
  Inter_400Regular,
  Inter_600SemiBold,
  Inter_700Bold,
  Inter_800ExtraBold,
  AtkinsonHyperlegible_400Regular,
  AtkinsonHyperlegible_700Bold,
  NotoSans_400Regular,
  NotoSans_600SemiBold,
  NotoSans_700Bold,
  NotoSans_800ExtraBold,
};

export function fontOption(id: FontChoice | undefined): FontOption {
  return FONT_OPTIONS.find((o) => o.id === id) ?? FONT_OPTIONS[0];
}

function toWeight(w: TextStyle['fontWeight']): Weight {
  const n = typeof w === 'number' ? w : w === 'bold' ? 700 : Number(w ?? 400) || 400;
  if (n >= 800) return 800;
  if (n >= 700) return 700;
  if (n >= 500) return 600;
  return 400;
}

/**
 * The style for text of a given weight in the chosen font. Custom fonts are one file per weight, so
 * the weight is carried by the font name and fontWeight is reset (Android would otherwise fall back
 * to the system font). With the system font, the weight is kept as it is.
 */
export function fontFace(option: FontOption, weight: TextStyle['fontWeight'], loaded = true): TextStyle {
  if (!option.faces || !loaded) return weight ? { fontWeight: weight } : {};
  return { fontFamily: option.faces[toWeight(weight)], fontWeight: 'normal' };
}

/**
 * Type scale (size / line height, in dp). Line heights ~1.3-1.4x for body text, tighter for large
 * figures. Sizes stay at or above 13 dp, and the phone's own text-size setting still scales them.
 */
export const type = {
  display: { fontSize: 30, lineHeight: 36, weight: 800 },
  title: { fontSize: 22, lineHeight: 28, weight: 800 },
  /** Screen sections ("Pumps", "Shift history"): a step above card titles. */
  section: { fontSize: 20, lineHeight: 26, weight: 800 },
  h2: { fontSize: 18, lineHeight: 24, weight: 700 },
  body: { fontSize: 16, lineHeight: 22, weight: 400 },
  label: { fontSize: 13, lineHeight: 18, weight: 700 },
  muted: { fontSize: 14, lineHeight: 20, weight: 400 },
  small: { fontSize: 13, lineHeight: 18, weight: 400 },
} as const;

/** Figures that line up in columns (totals, litres, money). */
export const TABULAR: TextStyle = { fontVariant: ['tabular-nums'] };
