#!/usr/bin/env node
/**
 * PTS-2 controller simulator CLI.
 *
 *   node dist/cli.js --url http://localhost:18100/jsonPTS --pts-id 003B00265030500420303531 \
 *        --secret devsecret-lus-0001 --pumps 4 --tanks 2 --rate 2
 *
 *   node dist/cli.js --url http://localhost:8081/ingest/pts --controllers 50 --pts-id 003B00265030500420303531
 *   node dist/cli.js --station-map stations.json
 */
import { readFileSync } from 'node:fs';
import { parseArgs } from 'node:util';
import { DAY_PROFILE, WEEK_PROFILE, PtsControllerSim, incrementPtsId, type SimFuelGrade, type SimTankConfig } from './generator.js';
import { backfill } from './backfill.js';
import { runSimulators, type UploaderOptions } from './client.js';
import { loadState, restoreAll, saveState } from './state.js';

const HELP = `pts-simulator: simulate PTS-2 forecourt controllers uploading jsonPTS

Options:
  --url <url>            upload URL (default http://localhost:8100/jsonPTS)
  --pts-id <hex24>       controller id (default 003B00265030500420303531)
  --secret <key>         controller secret key; signs X-Pts-Signature (HMAC-SHA256 of body).
                         Default: the PTS_SIM_SECRET environment variable
  --pumps <n>            pumps per controller (default 4)
  --tanks <n>            tanks per controller (default 2)
  --rate <tx/s>          average pump transactions per second per controller (default 0.5)
  --controllers <n>      number of controllers; ids increment from --pts-id (default 1)
  --station-map <file>   JSON array [{pts_id, secret?, url?, pumps?, tanks?, rate?, grades?, tanks_config?}],
                         or an object with such an array as "stations" (the demo data file).
                         Entries without url / secret use --url / --secret
  --status-interval <s>  seconds between UploadStatus packets (default 5)
  --upload-interval <ms> ms between upload requests when idle (default 1000)
  --duration <s>         stop after s seconds (default: run until Ctrl+C)
  --fault-inject         occasionally inject manual-mode totaliser jumps (theft simulation)
  --fault-rate <p>       probability per sale of a jump when --fault-inject is set (default 0.02)
  --alert-probability <p> chance per second that a pump goes offline for 1-10 min (default 0.002)
  --day-profile          vary the sales rate over the day (quiet nights, morning and evening peaks)
  --week-profile         vary it over the week too (busier Friday and Saturday, quiet Sunday)
  --backfill-days <n>    controllers with no saved state first simulate the last n days, so a new
                         environment starts with history (uploaded like a backlog after an outage)
  --seed <n>             PRNG seed
  --state-file <path>    keep totalisers, transaction numbers, tank contents and prices across
                         restarts: loaded at start, saved every 2 s and on exit,
                         unsent packets included
  --basic-auth user:pass send HTTP basic auth
  --quiet                only print the summary
  --help`;

interface StationMapEntry {
  pts_id: string;
  secret?: string | null;
  url?: string;
  pumps?: number;
  tanks?: number;
  rate?: number;
  grades?: SimFuelGrade[];
  tanks_config?: SimTankConfig[];
}

function main(): void {
  const { values } = parseArgs({
    options: {
      url: { type: 'string', default: 'http://localhost:8100/jsonPTS' },
      'pts-id': { type: 'string', default: '003B00265030500420303531' },
      secret: { type: 'string' },
      pumps: { type: 'string', default: '4' },
      tanks: { type: 'string', default: '2' },
      rate: { type: 'string', default: '0.5' },
      controllers: { type: 'string', default: '1' },
      'station-map': { type: 'string' },
      'status-interval': { type: 'string', default: '5' },
      'upload-interval': { type: 'string', default: '1000' },
      duration: { type: 'string' },
      'fault-inject': { type: 'boolean', default: false },
      'fault-rate': { type: 'string', default: '0.02' },
      'day-profile': { type: 'boolean', default: false },
      'week-profile': { type: 'boolean', default: false },
      'alert-probability': { type: 'string', default: '0.002' },
      'backfill-days': { type: 'string', default: '0' },
      seed: { type: 'string' },
      'state-file': { type: 'string' },
      'basic-auth': { type: 'string' },
      quiet: { type: 'boolean', default: false },
      help: { type: 'boolean', default: false },
    },
    allowPositionals: false,
    strict: true,
  });
  if (values.help) {
    console.log(HELP);
    return;
  }
  const fault = values['fault-inject'] ? Number(values['fault-rate']) : 0;

  const secret = values.secret ?? process.env.PTS_SIM_SECRET ?? null;
  const entries: StationMapEntry[] = values['station-map']
    ? readStationMap(values['station-map'])
    : Array.from({ length: Number(values.controllers) }, (_, i) => ({ pts_id: incrementPtsId(values['pts-id']!, i) }));

  const headers: Record<string, string> = {};
  if (values['basic-auth']) headers.authorization = `Basic ${Buffer.from(values['basic-auth']).toString('base64')}`;
  const baseSeed = values.seed !== undefined ? Number(values.seed) : undefined;

  const quiet = values.quiet;
  const sims = entries.map((e, i) => {
    const sim = new PtsControllerSim({
      ptsId: e.pts_id,
      pumps: e.pumps ?? Number(values.pumps),
      tanks: e.tanks ?? Number(values.tanks),
      rate: e.rate ?? Number(values.rate),
      grades: e.grades,
      tankConfigs: e.tanks_config,
      statusIntervalS: Number(values['status-interval']),
      faultInject: fault,
      dayProfile: values['day-profile'] ? DAY_PROFILE : undefined,
      weekProfile: values['week-profile'] ? WEEK_PROFILE : undefined,
      alertProbability: Number(values['alert-probability']),
      seed: baseSeed !== undefined ? baseSeed + i : undefined,
    });
    const upload: UploaderOptions = {
      url: e.url ?? values.url!,
      secret: e.secret ?? secret,
      headers,
      onResult: quiet ? undefined : (r) => {
        if (r.error) console.log(`[${r.ptsId}] sent=${r.sent} confirmed=${r.confirmed} pending=${r.pending} ERROR ${r.error}`);
        else if (r.sent) console.log(`[${r.ptsId}] sent=${r.sent} confirmed=${r.confirmed} pending=${r.pending}`);
      },
    };
    return { sim, upload };
  });

  const stateFile = values['state-file'];
  const save = () => {
    if (!stateFile) return;
    try {
      saveState(stateFile, sims.map((s) => s.sim));
    } catch (e) {
      console.warn(`could not save state to ${stateFile}: ${(e as Error).message}`);
    }
  };
  const saved = stateFile ? loadState(stateFile) : {};
  if (stateFile) {
    const restored = restoreAll(sims.map((s) => s.sim), saved);
    console.log(`state ${stateFile}: restored ${restored} of ${sims.length} controller(s)`);
  }
  const days = Number(values['backfill-days']);
  if (days > 0) {
    // Only controllers starting fresh: a restored one already has its history on the server.
    const now = Date.now();
    const fresh = sims.filter((s) => !saved[s.sim.ptsId]);
    let packets = 0;
    for (const { sim } of fresh) packets += backfill(sim, now - days * 86_400_000, now);
    if (fresh.length) console.log(`backfill: ${days} day(s) for ${fresh.length} new controller(s), ${packets} packets to upload`);
  }
  if (stateFile) {
    save(); // the backfilled state, before uploading: a restart must not backfill again
    setInterval(save, 2_000).unref(); // a crash loses at most ~2 s of sales
  }

  const durationMs = values.duration ? Number(values.duration) * 1000 : undefined;
  const run = runSimulators(sims, { uploadMs: Number(values['upload-interval']), durationMs });
  console.log(`simulating ${sims.length} controller(s) -> ${sims[0]?.upload.url}${fault ? ` (fault-inject p=${fault})` : ''}`);

  const summary = () => {
    for (const { sim } of sims) {
      const s = sim.stats;
      console.log(`[${sim.ptsId}] tx=${s.transactions} vol=${s.volumeL}L amount=${s.amount} tankMsr=${s.tankMeasurements} deliveries=${s.deliveries} alerts=${s.alerts} status=${s.statuses} faults=${s.faultsInjected} confirmed=${s.packetsConfirmed} resent=${s.packetsResent} pending=${sim.pending}`);
    }
  };
  const onSignal = () => {
    void run.stop();
  };
  process.once('SIGINT', onSignal);
  process.once('SIGTERM', onSignal);
  void run.done.then(() => {
    save();
    summary();
    process.exit(0);
  });
}

function readStationMap(file: string): StationMapEntry[] {
  const doc = JSON.parse(readFileSync(file, 'utf8')) as StationMapEntry[] | { stations?: StationMapEntry[] };
  const list = Array.isArray(doc) ? doc : doc.stations;
  if (!Array.isArray(list) || !list.length) throw new Error(`${file}: no stations`);
  return list;
}

main();
