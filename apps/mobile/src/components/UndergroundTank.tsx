import React from 'react';
import { View } from 'react-native';
import Svg, { ClipPath, Defs, G, Line, Rect, Text as SvgText } from 'react-native-svg';
import { formatPct } from '../lib/format';
import { levelFraction, nominalDiameterMm } from '../lib/tankGeometry';
import { FUEL_OUTLINE, useTheme } from '../theme';

// Drawing coordinates (viewBox 320 × 180): forecourt slab, soil, tank shell. Same layout as the web portal.
const W = 320;
const H = 180;
const SLAB_TOP = 34;
const GROUND = 46;
const X0 = 24;
const X1 = 296;
const TOP = 82;
const D = 80;
const BOTTOM = TOP + D;
const R = D / 2;

const GROUND_COLORS = {
  light: { soil: '#D6C3A8', slab: '#A3A8B0', pipe: '#8B95A5', cap: '#4B5563', shell: '#C3CCD7', outline: '#334155' },
  dark: { soil: '#3B3027', slab: '#4B5563', pipe: '#64748B', cap: '#94A3B8', shell: '#1B263B', outline: '#94A3B8' },
};

let clipSeq = 0;

/**
 * Underground horizontal fuel tank: product filled to its true level in the cylinder, water at
 * its measured height, the 20 % reorder line, and the fill pipe, manhole with ATG probe and vent.
 */
export default function UndergroundTank({
  fillPct,
  color,
  capacityL,
  waterMm,
  reorderPct = 20,
  label,
  testID,
}: {
  fillPct: number;
  color: string;
  capacityL: number;
  waterMm?: number | null;
  reorderPct?: number;
  label: string;
  testID?: string;
}) {
  const t = useTheme();
  const c = GROUND_COLORS[t.scheme];
  const clip = React.useMemo(() => `ugt-${++clipSeq}`, []);
  const pct = Math.min(100, Math.max(0, fillPct));
  const productY = BOTTOM - levelFraction(pct / 100) * D;
  const water = Math.max(0, Number(waterMm) || 0);
  const waterH = water > 0 ? Math.max(2, Math.min(D, (water / nominalDiameterMm(capacityL)) * D)) : 0;
  const reorderY = BOTTOM - levelFraction(reorderPct / 100) * D;
  const low = pct < reorderPct;
  const pctText = formatPct(pct);

  return (
    <View
      testID={testID}
      accessible
      accessibilityRole="progressbar"
      accessibilityLabel={`${label}: ${pctText} full${water > 0 ? `, ${Math.round(water)} millimetres water` : ''}`}
      accessibilityValue={{ min: 0, max: 100, now: Math.round(pct) }}
      style={{ width: '100%', aspectRatio: W / H, borderRadius: 8, overflow: 'hidden' }}
    >
      <Svg width="100%" height="100%" viewBox={`0 0 ${W} ${H}`}>
        <Defs>
          <ClipPath id={clip}>
            <Rect x={X0} y={TOP} width={X1 - X0} height={D} rx={R} />
          </ClipPath>
        </Defs>

        {/* ground: forecourt slab over soil */}
        <Rect x={0} y={GROUND} width={W} height={H - GROUND} fill={c.soil} />
        <Rect x={0} y={SLAB_TOP} width={W} height={GROUND - SLAB_TOP} fill={c.slab} />

        {/* risers: fill pipe, manhole turret, vent */}
        <Rect x={62} y={GROUND} width={10} height={TOP - GROUND} fill={c.pipe} />
        <Rect x={146} y={GROUND} width={28} height={TOP - GROUND} fill={c.pipe} />
        <Rect x={254} y={8} width={6} height={TOP - 8} fill={c.pipe} />
        <Rect x={250} y={4} width={14} height={6} rx={2} fill={c.cap} />
        <Rect x={140} y={SLAB_TOP - 4} width={40} height={6} rx={2} fill={c.cap} />
        <Rect x={58} y={SLAB_TOP - 3} width={18} height={5} rx={2} fill={c.cap} />

        {/* shell and contents */}
        <Rect x={X0} y={TOP} width={X1 - X0} height={D} rx={R} fill={c.shell} />
        <G clipPath={`url(#${clip})`}>
          <Rect x={X0} y={productY} width={X1 - X0} height={BOTTOM - productY} fill={color} opacity={0.92} />
          {pct > 0 ? <Line x1={X0} x2={X1} y1={productY} y2={productY} stroke={FUEL_OUTLINE} strokeWidth={1.5} /> : null}
          {waterH > 0 ? <Rect x={X0} y={BOTTOM - waterH} width={X1 - X0} height={waterH} fill={t.water} opacity={0.9} /> : null}
          <Line x1={X0} x2={X1} y1={reorderY} y2={reorderY} stroke="#0F172A" strokeWidth={3.5} opacity={0.85} />
          <Line x1={X0} x2={X1} y1={reorderY} y2={reorderY} stroke="#FFFFFF" strokeWidth={1.5} strokeDasharray="6 4" />
        </G>
        <Rect x={X0} y={TOP} width={X1 - X0} height={D} rx={R} fill="none" stroke={c.outline} strokeWidth={2} />

        {/* ATG probe down the manhole */}
        <Line x1={160} x2={160} y1={SLAB_TOP - 2} y2={BOTTOM - 3} stroke={c.cap} strokeWidth={2} strokeDasharray="2 3" />

        {/* percentage: dark text over a light halo so it reads on any product colour */}
        <SvgText x={110} y={TOP + R + 8} fontSize={22} fontWeight="700" textAnchor="middle" stroke="#FFFFFF" strokeWidth={4} fill="#FFFFFF">
          {pctText}
        </SvgText>
        <SvgText x={110} y={TOP + R + 8} fontSize={22} fontWeight="700" textAnchor="middle" fill={low ? '#B91C1C' : '#0F172A'}>
          {pctText}
        </SvgText>
        <SvgText x={X1 - 8} y={reorderY - 3} fontSize={10} fontWeight="600" textAnchor="end" stroke="#FFFFFF" strokeWidth={3} fill="#FFFFFF">
          {`reorder ${reorderPct}%`}
        </SvgText>
        <SvgText x={X1 - 8} y={reorderY - 3} fontSize={10} fontWeight="600" textAnchor="end" fill="#0F172A">
          {`reorder ${reorderPct}%`}
        </SvgText>
      </Svg>
    </View>
  );
}
