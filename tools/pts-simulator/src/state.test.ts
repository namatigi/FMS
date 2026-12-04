import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { PtsControllerSim } from './generator.js';
import { loadState, restoreAll, saveState } from './state.js';

const PTS = '003B00265030500420303531';
const T0 = Date.UTC(2026, 10, 27, 8, 0, 0);

function run(sim: PtsControllerSim, seconds: number, start: number) {
  const tx: Array<Record<string, number>> = [];
  for (let i = 0; i < seconds; i++) {
    sim.tick(start + i * 1000);
    const req = sim.takeRequest(10_000);
    if (req) {
      for (const p of req.Packets) if (p.Type === 'UploadPumpTransaction') tx.push(p.Data as Record<string, number>);
      sim.confirm({ Packets: req.Packets.map((p) => ({ Id: p.Id, Error: false })) });
    }
  }
  return tx;
}

test('a restarted simulator continues totalisers, transaction numbers, tank contents and prices', () => {
  const first = new PtsControllerSim({ ptsId: PTS, pumps: 2, tanks: 2, rate: 2, seed: 1, refillBelow: 0 });
  first.setPrice(1, 32.5);
  const before = run(first, 60, T0);
  assert.ok(before.length > 20);
  const snap = first.snapshot(T0 + 60_000);

  // a different seed would pick other random totalisers and tank levels: restore must win
  const second = new PtsControllerSim({ ptsId: PTS, pumps: 2, tanks: 2, rate: 2, seed: 999, refillBelow: 0 });
  second.restore(snap);
  assert.deepEqual(second.tankVolumes(), first.tankVolumes());
  assert.deepEqual(second.snapshot(T0 + 60_000), snap);

  const after = run(second, 60, T0 + 60_000);
  const last = new Map<string, Record<string, number>>();
  for (const t of before) last.set(`${t.Pump}:${t.Nozzle}`, t);
  const lastNo = new Map<number, number>();
  for (const t of before) lastNo.set(t.Pump, Math.max(lastNo.get(t.Pump) ?? 0, t.Transaction));
  const seen = new Set<string>();
  for (const t of after) {
    const key = `${t.Pump}:${t.Nozzle}`;
    if (!seen.has(key) && last.has(key)) {
      const prev = last.get(key)!;
      assert.ok(t.TotalVolume > prev.TotalVolume, `${key}: totaliser continues upwards (${prev.TotalVolume} -> ${t.TotalVolume})`);
      seen.add(key);
    }
  }
  assert.ok(seen.size > 0, 'some nozzle sold before and after the restart');
  for (const [pump, no] of lastNo) {
    const firstAfter = after.find((t) => t.Pump === pump);
    if (firstAfter) assert.equal(firstAfter.Transaction, no + 1, `pump ${pump}: transaction numbers continue`);
  }
  assert.ok(after.some((t) => t.Price === 32.5), 'the price set before the restart is kept');
});

test('restore ignores pumps, nozzles and tanks the station no longer has', () => {
  const big = new PtsControllerSim({ ptsId: PTS, pumps: 4, tanks: 2, seed: 1 });
  const small = new PtsControllerSim({ ptsId: PTS, pumps: 2, tanks: 1, seed: 2 });
  assert.doesNotThrow(() => small.restore(big.snapshot()));
  assert.equal(small.snapshot().pumps.length, 2);
});

test('the state file saves, loads back, and starts fresh when missing or corrupt', () => {
  const dir = mkdtempSync(join(tmpdir(), 'pts-sim-state-'));
  try {
    const file = join(dir, 'nested', 'state.json');
    assert.deepEqual(loadState(file), {}, 'missing file: start fresh');
    const sims = [new PtsControllerSim({ ptsId: PTS, seed: 1 }), new PtsControllerSim({ ptsId: '003B00265030500420303532', seed: 2 })];
    run(sims[0], 30, T0);
    saveState(file, sims, T0);
    const saved = loadState(file);
    assert.deepEqual(Object.keys(saved).sort(), sims.map((s) => s.ptsId).sort());
    assert.equal(JSON.parse(readFileSync(file, 'utf8')).version, 1);

    const fresh = [new PtsControllerSim({ ptsId: PTS, seed: 7 }), new PtsControllerSim({ ptsId: 'FFFF', seed: 8 })];
    assert.equal(restoreAll(fresh, saved), 1, 'only controllers with a snapshot are restored');
    assert.deepEqual(fresh[0].tankVolumes(), sims[0].tankVolumes());

    writeFileSync(file, '{ not json');
    assert.deepEqual(loadState(file), {}, 'corrupt file: start fresh');
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('unsent packets survive a restart and are resent with their Ids', () => {
  const first = new PtsControllerSim({ ptsId: PTS, pumps: 2, tanks: 2, rate: 2, seed: 9, refillBelow: 0 });
  for (let i = 0; i < 30; i++) first.tick(T0 + i * 1000); // a backlog nobody has confirmed yet
  const pending = first.takeRequest(10_000)!.Packets;
  assert.ok(pending.length > 20);
  const second = new PtsControllerSim({ ptsId: PTS, pumps: 2, tanks: 2, rate: 2, seed: 10, refillBelow: 0 });
  restoreAll([second], { [PTS]: JSON.parse(JSON.stringify(first.snapshot(T0 + 30_000))) });
  const resent = second.takeRequest(10_000)!.Packets;
  assert.deepEqual(resent.slice(0, pending.length), pending, 'same packets, same Ids, same data, oldest first');
  second.tick(T0 + 31_000);
  second.tick(T0 + 32_000);
  const next = second.takeRequest(10_000)!.Packets.slice(pending.length);
  assert.ok(next.every((p) => p.Id > Math.max(...pending.map((x) => x.Id))), 'new packets get new Ids');
});
