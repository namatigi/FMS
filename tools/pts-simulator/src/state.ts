/**
 * Simulator state on disk (--state-file): one ControllerSnapshot per controller, keyed by PTS id.
 * Written atomically (temporary file, then rename) so a crash mid-write cannot leave half a file.
 */
import { mkdirSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
import type { ControllerSnapshot, PtsControllerSim } from './generator.js';

export interface SimStateFile {
  version: 1;
  controllers: Record<string, ControllerSnapshot>;
}

/** Saved snapshots by PTS id; {} when the file does not exist yet or cannot be read. */
export function loadState(file: string): Record<string, ControllerSnapshot> {
  let raw: string;
  try {
    raw = readFileSync(file, 'utf8');
  } catch {
    return {};
  }
  try {
    const parsed = JSON.parse(raw) as Partial<SimStateFile>;
    return parsed && typeof parsed.controllers === 'object' && parsed.controllers ? parsed.controllers : {};
  } catch {
    console.warn(`state file ${file} is not valid JSON: starting fresh`);
    return {};
  }
}

/** Restore each simulator that has a saved snapshot. Returns how many were restored. */
export function restoreAll(sims: PtsControllerSim[], saved: Record<string, ControllerSnapshot>): number {
  let n = 0;
  for (const sim of sims) {
    const s = saved[sim.ptsId];
    if (s) {
      sim.restore(s);
      n++;
    }
  }
  return n;
}

export function saveState(file: string, sims: PtsControllerSim[], now = Date.now()): void {
  const body: SimStateFile = { version: 1, controllers: {} };
  for (const sim of sims) body.controllers[sim.ptsId] = sim.snapshot(now);
  mkdirSync(dirname(file), { recursive: true });
  const tmp = `${file}.${process.pid}.tmp`;
  writeFileSync(tmp, JSON.stringify(body));
  renameSync(tmp, file);
}
