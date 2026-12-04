/**
 * History for a new controller: run it on simulated time over a past period, so a fresh demo
 * environment starts with days of sales, tank readings, deliveries and alerts instead of nothing.
 * The packets carry their simulated times and stay queued for upload, as after a long WAN outage.
 */
import type { PtsControllerSim } from './generator.js';

/**
 * Tick `sim` from `fromMs` to `toMs` every `stepMs` (no UploadStatus packets: those describe the
 * present). Returns the number of packets queued. Continue live with sim.tick() afterwards.
 */
// 10 s steps: a pump makes at most one sale per step (sales in a step share its time), so longer
// steps clip the busiest hours.
export function backfill(sim: PtsControllerSim, fromMs: number, toMs: number, stepMs = 10_000): number {
  if (!(stepMs > 0) || !(fromMs < toMs)) throw new Error('backfill needs fromMs < toMs and stepMs > 0');
  const before = sim.pending;
  for (let t = fromMs; t < toMs; t += stepMs) sim.tick(t, { status: false });
  return sim.pending - before;
}
