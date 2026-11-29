import { useFonts } from 'expo-font';
import type { TextStyle } from 'react-native';
import React, { createContext, useCallback, useContext, useMemo } from 'react';
import { useSettings } from './settings/SettingsProvider';
import { FONT_ASSETS, fontFace, fontOption, type FontOption } from './typography';

const FontsLoaded = createContext(false);

/** Loads the bundled fonts once. Until they are ready (or if loading fails) text uses the system font. */
export function FontProvider({ children }: { children: React.ReactNode }) {
  const [loaded] = useFonts(FONT_ASSETS);
  return <FontsLoaded.Provider value={loaded}>{children}</FontsLoaded.Provider>;
}

/** True once the bundled fonts are ready (false: text falls back to the system font). */
export function useFontsLoaded(): boolean {
  return useContext(FontsLoaded);
}

/** The chosen typeface, and the text style for a weight in it. */
export function useFont(): { option: FontOption; face: (weight?: TextStyle['fontWeight']) => TextStyle } {
  const { settings } = useSettings();
  const loaded = useContext(FontsLoaded);
  const option = fontOption(settings.font);
  const face = useCallback((weight?: TextStyle['fontWeight']) => fontFace(option, weight ?? '400', loaded), [option, loaded]);
  return useMemo(() => ({ option, face }), [option, face]);
}
