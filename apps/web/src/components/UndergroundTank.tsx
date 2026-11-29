import { useId } from 'react';
import { formatNumber, formatPct } from '../lib/format';

/**
 * Horizontal cylinder geometry.
 *
 * A horizontal tank is not a bucket: half full by volume is half height, but 20 % by volume
 * sits at about 25 % of the diameter and 80 % at about 75 %. Liquid of height h in a cylinder
 * of diameter D fills the circular segment with angle θ = 2·acos(1 − 2h/D), whose share of
 * the circle is (θ − sin θ) / 2π. levelFraction() inverts that by bisection.
 */
export function volumeFraction(levelFrac: number): number {
  const h = Math.min(1, Math.max(0, levelFrac));
  const theta = 2 * Math.acos(1 - 2 * h);
  return (theta - Math.sin(theta)) / (2 * Math.PI);
}

export function levelFraction(volumeFrac: number): number {
  const v = Math.min(1, Math.max(0, volumeFrac));
  let lo = 0;
  let hi = 1;
  for (let i = 0; i < 40; i++) {
    const mid = (lo + hi) / 2;
    if (volumeFraction(mid) < v) lo = mid;
    else hi = mid;
  }
  return (lo + hi) / 2;
}

/** Diameter (mm) of a typical horizontal fuel tank of this capacity, assuming length ≈ 4 × diameter. */
export function nominalDiameterMm(capacityL: number): number {
  const m3 = Math.max(1, capacityL) / 1000;
  return Math.cbrt(m3 / Math.PI) * 1000; // V = π D² L / 4 with L = 4 D  →  D = ∛(V / π)
}

// Drawing coordinates (viewBox 320 × 180): slab on top, soil, tank shell below.
const SLAB_TOP = 34;
const GROUND = 46;
const X0 = 24;
const X1 = 296;
const TOP = 82;
const D = 80;
const BOTTOM = TOP + D;
const R = D / 2;

/**
 * Underground horizontal fuel tank: forecourt slab, soil, the cylindrical shell with product
 * (and any water) filled to its true level, the reorder line, and the manhole, fill pipe,
 * ATG probe and vent.
 */
export default function UndergroundTank({
  fillPct,
  color,
  capacityL,
  waterMm,
  reorderPct = 20,
  label,
}: {
  fillPct: number;
  color: string;
  capacityL: number;
  waterMm?: number | null;
  reorderPct?: number;
  label: string;
}) {
  const clip = `ugt-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const pct = Math.min(100, Math.max(0, fillPct));
  const productY = BOTTOM - levelFraction(pct / 100) * D;
  const diameterMm = nominalDiameterMm(capacityL);
  const water = Math.max(0, Number(waterMm) || 0);
  // Water sits under the product; show at least 2 px when present so a few mm stay visible.
  const waterH = water > 0 ? Math.max(2, Math.min(D, (water / diameterMm) * D)) : 0;
  const reorderY = BOTTOM - levelFraction(reorderPct / 100) * D;
  const low = pct < reorderPct;

  return (
    <svg
      className="ugt"
      viewBox="0 0 320 180"
      role="meter"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(pct)}
      aria-label={`${label}: ${formatPct(pct, 0)} full${water > 0 ? `, ${formatNumber(water, 0)} mm water` : ''}`}
    >
      <defs>
        <clipPath id={clip}>
          <rect x={X0} y={TOP} width={X1 - X0} height={D} rx={R} />
        </clipPath>
      </defs>

      {/* ground: forecourt slab over soil */}
      <rect className="ugt-soil" x="0" y={GROUND} width="320" height={180 - GROUND} />
      <rect className="ugt-slab" x="0" y={SLAB_TOP} width="320" height={GROUND - SLAB_TOP} />

      {/* risers from the tank top to the slab: fill pipe, manhole turret, vent */}
      <rect className="ugt-pipe" x="62" y={GROUND} width="10" height={TOP - GROUND} />
      <rect className="ugt-pipe" x="146" y={GROUND} width="28" height={TOP - GROUND} />
      <rect className="ugt-pipe" x="254" y="8" width="6" height={TOP - 8} />
      <rect className="ugt-cap" x="250" y="4" width="14" height="6" rx="2" />
      <rect className="ugt-cap" x="140" y={SLAB_TOP - 4} width="40" height="6" rx="2" />
      <rect className="ugt-cap" x="58" y={SLAB_TOP - 3} width="18" height="5" rx="2" />

      {/* tank shell and contents */}
      <rect className="ugt-shell" x={X0} y={TOP} width={X1 - X0} height={D} rx={R} />
      <g clipPath={`url(#${clip})`}>
        <rect x={X0} y={productY} width={X1 - X0} height={BOTTOM - productY} fill={color} opacity="0.92" />
        {/* liquid surface line */}
        {pct > 0 && <line className="ugt-level" x1={X0} x2={X1} y1={productY} y2={productY} />}
        {waterH > 0 && <rect className="ugt-water" x={X0} y={BOTTOM - waterH} width={X1 - X0} height={waterH} />}
        <line className="ugt-reorder-casing" x1={X0} x2={X1} y1={reorderY} y2={reorderY} />
        <line className="ugt-reorder" x1={X0} x2={X1} y1={reorderY} y2={reorderY} />
      </g>
      <rect className="ugt-outline" x={X0} y={TOP} width={X1 - X0} height={D} rx={R} />

      {/* ATG probe in the manhole, down to the tank floor */}
      <line className="ugt-probe" x1="160" x2="160" y1={SLAB_TOP - 2} y2={BOTTOM - 3} />

      <text className={`ugt-pct ${low ? 'ugt-pct-low' : ''}`} x="110" y={TOP + R + 6} textAnchor="middle">
        {formatPct(pct, 0)}
      </text>
      <text className="ugt-note" x={X1 - 8} y={reorderY - 3} textAnchor="end">
        reorder {reorderPct}%
      </text>
    </svg>
  );
}
