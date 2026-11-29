/**
 * Horizontal cylinder geometry (same maths as the web portal's UndergroundTank).
 *
 * A horizontal tank is not a bucket: 50 % by volume is half the diameter, but 20 % sits at
 * about 25 % and 80 % at about 75 %. Liquid of height h in a cylinder of diameter D fills the
 * circular segment with angle θ = 2·acos(1 − 2h/D), whose share of the circle is
 * (θ − sin θ) / 2π. levelFraction() inverts that by bisection.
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
  return Math.cbrt(m3 / Math.PI) * 1000;
}
