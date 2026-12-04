import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DAY_PROFILE, WEEK_PROFILE, PtsControllerSim, type JsonPtsPacket } from './generator.js';
import { backfill } from './backfill.js';

const PTS = '0D3E00000000000000000001';
const DAY = 86_400_000;
const T0 = Date.UTC(2026, 10, 20, 22, 0, 0); // 00:00 in Lusaka (UTC+2)

function drainAll(sim: PtsControllerSim): JsonPtsPacket[] {
  const out: JsonPtsPacket[] = [];
  for (let req = sim.takeRequest(100_000); req; req = sim.takeRequest(100_000)) {
    out.push(...req.Packets);
    sim.confirm({ Packets: req.Packets.map((p) => ({ Id: p.Id, Error: false })) });
  }
  return out;
}

test('backfill fills past days with sales, tank readings and deliveries at their own times, and no status', () => {
  const sim = new PtsControllerSim({ ptsId: PTS, pumps: 4, tanks: 2, rate: 0.004, seed: 7, statusIntervalS: 30 });
  const queued = backfill(sim, T0, T0 + 3 * DAY);
  const packets = drainAll(sim);
  assert.equal(packets.length, queued);
  const types = new Set(packets.map((p) => p.Type));
  assert.ok(types.has('UploadPumpTransaction') && types.has('UploadTankMeasurement') && types.has('UploadInTankDelivery'), [...types].join());
  assert.ok(!types.has('UploadStatus'), 'status describes the present: none in history');

  const sales = packets.filter((p) => p.Type === 'UploadPumpTransaction').map((p) => p.Data);
  // ~0.004/s x 3 days = ~1 037 sales
  assert.ok(sales.length > 850 && sales.length < 1250, String(sales.length));
  const times = sales.map((d) => String(d.DateTime));
  assert.ok(times[0] >= '2026-11-21T00:00:00' && times.at(-1)! < '2026-11-24T00:00:00', `${times[0]} .. ${times.at(-1)}`);
  assert.deepEqual([...times].sort(), times, 'in time order');

  // totalisers keep climbing across the whole history, per nozzle
  const last = new Map<string, number>();
  for (const d of sales) {
    const k = `${d.Pump}/${d.Nozzle}`;
    assert.ok((d.TotalVolume as number) > (last.get(k) ?? 0));
    last.set(k, d.TotalVolume as number);
  }
});

test('live ticks continue straight after a backfill', () => {
  const sim = new PtsControllerSim({ ptsId: PTS, pumps: 2, tanks: 2, rate: 0.5, seed: 3 });
  backfill(sim, T0, T0 + 3_600_000);
  drainAll(sim);
  for (let s = 0; s < 60; s++) sim.tick(T0 + 3_600_000 + s * 1000);
  const live = drainAll(sim).filter((p) => p.Type === 'UploadPumpTransaction');
  assert.ok(live.length > 10);
  assert.ok(live.every((p) => String(p.Data.DateTime) >= '2026-11-21T01:00:00'));
});

test('the day profile moves sales from the night to the rush hours, keeping the daily total', () => {
  const count = (dayProfile?: number[]) => {
    const sim = new PtsControllerSim({ ptsId: PTS, pumps: 6, tanks: 2, rate: 0.01, seed: 11, dayProfile, refillBelow: 0 });
    backfill(sim, T0, T0 + 7 * DAY);
    const byHour = new Array<number>(24).fill(0);
    for (const p of drainAll(sim)) if (p.Type === 'UploadPumpTransaction') byHour[Number(String(p.Data.DateTime).slice(11, 13))]++;
    return byHour;
  };
  const flat = count();
  const shaped = count(DAY_PROFILE);
  const total = (h: number[]) => h.reduce((a, b) => a + b, 0);
  assert.ok(Math.abs(total(shaped) - total(flat)) / total(flat) < 0.05, `${total(shaped)} vs ${total(flat)}`);
  const night = (h: number[]) => h[1] + h[2] + h[3];
  const rush = (h: number[]) => h[17] + h[18];
  assert.ok(night(shaped) * 5 < night(flat), `night ${night(shaped)} vs ${night(flat)}`);
  assert.ok(rush(shaped) > rush(flat) * 1.5, `rush ${rush(shaped)} vs ${rush(flat)}`);
});

test('a bad day or week profile is refused', () => {
  assert.throws(() => new PtsControllerSim({ ptsId: PTS, dayProfile: [1, 2, 3] }), /24 non-negative/);
  assert.throws(() => new PtsControllerSim({ ptsId: PTS, dayProfile: new Array(24).fill(0) }), /not all zero/);
  assert.throws(() => new PtsControllerSim({ ptsId: PTS, weekProfile: [1, 1] }), /weekProfile needs 7/);
});

test('the week profile makes Fridays busier than Sundays, keeping the weekly total', () => {
  const byDay = (weekProfile?: number[]) => {
    // four weeks from a Monday 00:00 Lusaka (2026-11-02 is a Monday)
    const sim = new PtsControllerSim({ ptsId: PTS, pumps: 8, tanks: 2, rate: 0.02, seed: 5, weekProfile, refillBelow: 0 });
    backfill(sim, Date.UTC(2026, 10, 1, 22, 0, 0), Date.UTC(2026, 10, 29, 22, 0, 0));
    const days = new Array<number>(7).fill(0);
    for (const p of drainAll(sim)) {
      if (p.Type !== 'UploadPumpTransaction') continue;
      const d = new Date(`${String(p.Data.DateTime)}Z`).getUTCDay(); // the local wall-clock date
      days[(d + 6) % 7]++;
    }
    return days;
  };
  const flat = byDay();
  const shaped = byDay(WEEK_PROFILE);
  const total = (d: number[]) => d.reduce((a, b) => a + b, 0);
  assert.ok(Math.abs(total(shaped) - total(flat)) / total(flat) < 0.03, `${total(shaped)} vs ${total(flat)}`);
  assert.ok(shaped[4] > shaped[6] * 1.15, `Friday ${shaped[4]} vs Sunday ${shaped[6]}`);
  assert.ok(Math.abs(flat[4] - flat[6]) / flat[6] < 0.08, `flat: Friday ${flat[4]} vs Sunday ${flat[6]}`);
});
