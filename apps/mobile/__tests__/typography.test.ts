import { badgeText } from '../src/lib/format';
import { FONT_OPTIONS, fontFace, fontOption, type } from '../src/typography';

describe('font choices', () => {
  it('offers the system font first and falls back to it for an unknown choice', () => {
    expect(FONT_OPTIONS.map((o) => o.id)).toEqual(['system', 'inter', 'atkinson', 'noto']);
    expect(fontOption(undefined).id).toBe('system');
    expect(fontOption('nope' as never).id).toBe('system');
  });

  it('uses one font file per weight, and keeps the weight for the system font', () => {
    const inter = fontOption('inter');
    expect(fontFace(inter, '400')).toEqual({ fontFamily: 'Inter_400Regular', fontWeight: 'normal' });
    expect(fontFace(inter, '700')).toEqual({ fontFamily: 'Inter_700Bold', fontWeight: 'normal' });
    expect(fontFace(inter, 'bold').fontFamily).toBe('Inter_700Bold');
    expect(fontFace(inter, '500').fontFamily).toBe('Inter_600SemiBold'); // nearest bundled weight
    expect(fontFace(inter, '900').fontFamily).toBe('Inter_800ExtraBold');
    expect(fontFace(fontOption('system'), '700')).toEqual({ fontWeight: '700' });
  });

  it('maps every weight to one of the two Atkinson Hyperlegible files', () => {
    const atk = fontOption('atkinson');
    expect(fontFace(atk, '400').fontFamily).toBe('AtkinsonHyperlegible_400Regular');
    for (const w of ['600', '700', '800'] as const) expect(fontFace(atk, w).fontFamily).toBe('AtkinsonHyperlegible_700Bold');
  });

  it('uses the system font until the bundled fonts have loaded', () => {
    expect(fontFace(fontOption('noto'), '800', false)).toEqual({ fontWeight: '800' });
  });

  it('keeps line heights in proportion and sizes readable', () => {
    for (const s of Object.values(type)) {
      expect(s.fontSize).toBeGreaterThanOrEqual(13);
      expect(s.lineHeight / s.fontSize).toBeGreaterThanOrEqual(1.15);
    }
  });
});

describe('tab badge', () => {
  it('caps the count so it fits', () => {
    expect(badgeText(0)).toBeUndefined();
    expect(badgeText(7)).toBe('7');
    expect(badgeText(99)).toBe('99');
    expect(badgeText(1234)).toBe('99+');
  });
});
