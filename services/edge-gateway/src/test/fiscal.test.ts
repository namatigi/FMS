import { after, before, beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { FiscalError } from '@fms/shared';
import type { Gateway } from '../app.js';
import { FakeFiscalClient, MemoryReceiptPrinter } from '../fiscal/factory.js';
import { invoiceNo, lusakaStamp } from '../fiscal/invoice.js';
import { backoffMs, FiscalPipeline } from '../fiscal/pipeline.js';
import { count, ensureTestDb, newGateway, ptsBody, pumpTx, signedHeaders, truncateAll, waitFor } from './helpers.js';

let gw: Gateway;
let fiscal: FakeFiscalClient;
let printer: MemoryReceiptPrinter;

before(async () => {
  await ensureTestDb();
  ({ gw, fiscal, printer } = await newGateway({ FISCAL_CONCURRENCY: '8' }));
});
after(async () => {
  await gw.stop();
});
beforeEach(async () => {
  await truncateAll(gw.pool);
  fiscal.failWith = null;
  fiscal.calls = 0;
  printer.failWith = null;
  printer.printed.length = 0;
});

async function upload(packets: ReturnType<typeof pumpTx>[]) {
  const body = ptsBody(packets);
  const r = await gw.ptsServer.inject({ method: 'POST', url: '/jsonPTS', payload: body, headers: signedHeaders(body) });
  assert.equal(r.statusCode, 200);
}

async function drainPipeline(p: FiscalPipeline = gw.pipeline, rounds = 50) {
  for (let i = 0; i < rounds; i++) {
    const n = await p.runOnce();
    const due = await count(gw, `SELECT count(*) n FROM edge.fiscal_receipts WHERE status IN ('pending','signed')`);
    if (n === 0 && due === 0) return;
    if (n === 0) await new Promise((r) => setTimeout(r, 40));
  }
}

async function fiscalOutboxStatuses(): Promise<string[]> {
  const r = await gw.pool.query(`SELECT data->>'status' s FROM edge.outbox WHERE kind = 'fiscal_receipt' ORDER BY seq`);
  return r.rows.map((x) => x.s);
}

test('invoice number is deterministic, Lusaka local time', () => {
  assert.equal(lusakaStamp('2026-11-27T08:01:30.000Z'), '20261127100130');
  assert.equal(invoiceNo('LUS-0001', 3, 1234, '2026-11-27T08:01:30.000Z'), 'LUS-0001-P3-1234-20261127100130');
  assert.equal(lusakaStamp('2026-12-31T23:30:00Z'), '20270101013000');
});

test('backoff is exponential and capped at 5 minutes', () => {
  assert.equal(backoffMs(1, 2000, 300_000), 2000);
  assert.equal(backoffMs(2, 2000, 300_000), 4000);
  assert.equal(backoffMs(5, 2000, 300_000), 32000);
  assert.equal(backoffMs(20, 2000, 300_000), 300_000);
});

test('success: signed by fake VSDC, printed, every state change in outbox', async () => {
  const p = pumpTx();
  await upload([p]);
  await drainPipeline();
  const r = await gw.pool.query(`SELECT f.*, t.fiscal_status FROM edge.fiscal_receipts f JOIN edge.transactions t ON t.id = f.transaction_id`);
  assert.equal(r.rows[0].status, 'printed');
  assert.equal(r.rows[0].fiscal_status, 'printed');
  assert.ok(r.rows[0].zra_signature);
  assert.ok(r.rows[0].printed_at);
  assert.equal(fiscal.calls, 1);
  assert.equal(printer.printed.length, 1);
  const doc = printer.printed[0];
  assert.equal(doc.invoice_no, r.rows[0].invoice_no);
  assert.equal(doc.lines[0].item_code, 'ZM1NTLTR0000001');
  assert.equal(doc.lines[0].qty, 20.5);
  assert.equal(doc.total, 652.93);
  // no tax at the station: tax-inclusive price, fuel sent as VAT category D (exempt, 0%)
  assert.equal(doc.lines[0].vat_category, 'D');
  assert.equal(doc.vat_total, 0);
  assert.deepEqual(await fiscalOutboxStatuses(), ['pending', 'signed', 'printed']);
});

test('retryable errors back off and then succeed', async () => {
  fiscal.failWith = (_req, call) => (call <= 2 ? new FiscalError('VSDC timeout', true, 'TIMEOUT') : null);
  await upload([pumpTx()]);
  await gw.pipeline.runOnce();
  let row = (await gw.pool.query(`SELECT status, attempts, last_error, next_attempt_at > now() AS deferred FROM edge.fiscal_receipts`)).rows[0];
  assert.equal(row.status, 'pending');
  assert.equal(row.attempts, 1);
  assert.equal(row.last_error, 'VSDC timeout');
  assert.equal(row.deferred, true);
  // not due yet -> nothing claimed. The retry is pushed an hour out first: with the tests' 50 ms
  // backoff a slow (loaded) machine could otherwise reach it before runOnce runs.
  await gw.pool.query(`UPDATE edge.fiscal_receipts SET next_attempt_at = now() + interval '1 hour'`);
  assert.equal(await gw.pipeline.runOnce(), 0);
  await gw.pool.query(`UPDATE edge.fiscal_receipts SET next_attempt_at = now()`);
  await drainPipeline();
  row = (await gw.pool.query(`SELECT status, attempts, last_error FROM edge.fiscal_receipts`)).rows[0];
  assert.equal(row.status, 'printed');
  assert.equal(row.attempts, 3);
  assert.equal(row.last_error, null);
  assert.equal(fiscal.calls, 3);
  assert.deepEqual(await fiscalOutboxStatuses(), ['pending', 'signed', 'printed']);
});

test('unknown (non-FiscalError) errors are treated as retryable', async () => {
  fiscal.failWith = (_req, call) => (call === 1 ? new Error('ECONNREFUSED') : null);
  await upload([pumpTx()]);
  await drainPipeline();
  assert.equal((await gw.pool.query(`SELECT status FROM edge.fiscal_receipts`)).rows[0].status, 'printed');
});

test('non-retryable error marks failed, raises alert, refiscalise requeues', async () => {
  fiscal.failWith = () => new FiscalError('invalid item code', false, 'E_ITEM');
  await upload([pumpTx()]);
  await drainPipeline();
  const row = (await gw.pool.query(`SELECT f.id, f.status, f.last_error_code, t.fiscal_status FROM edge.fiscal_receipts f JOIN edge.transactions t ON t.id=f.transaction_id`)).rows[0];
  assert.equal(row.status, 'failed');
  assert.equal(row.fiscal_status, 'failed');
  assert.equal(row.last_error_code, 'E_ITEM');
  assert.equal(fiscal.calls, 1);
  assert.equal(await count(gw, `SELECT count(*) n FROM edge.alerts WHERE code='FiscalisationFailed' AND severity='critical'`), 1);
  assert.equal(await count(gw, `SELECT count(*) n FROM edge.outbox WHERE kind='alert' AND data->>'code'='FiscalisationFailed'`), 1);
  assert.deepEqual(await fiscalOutboxStatuses(), ['pending', 'failed']);
  // failed receipts are not retried automatically
  assert.equal(await gw.pipeline.runOnce(), 0);

  // cloud refiscalise command resets it; then it succeeds
  fiscal.failWith = null;
  const tx = (await gw.pool.query(`SELECT pump_no, pts_transaction_no, ended_at FROM edge.transactions`)).rows[0];
  await gw.commands.receive([{ id: 'cmd-refisc-1', type: 'refiscalise', pump_no: tx.pump_no, pts_transaction_no: tx.pts_transaction_no, tx_ended_at: new Date(tx.ended_at).toISOString() }]);
  await drainPipeline();
  assert.equal((await gw.pool.query(`SELECT status FROM edge.fiscal_receipts`)).rows[0].status, 'printed');
  const cmd = (await gw.pool.query(`SELECT status FROM edge.commands_applied WHERE id='cmd-refisc-1'`)).rows[0];
  assert.equal(cmd.status, 'applied');
});

test('print failure keeps receipt signed and retries printing only', async () => {
  let failNext = true;
  printer.failWith = () => {
    if (!failNext) return null;
    failNext = false;
    return new Error('paper out');
  };
  await upload([pumpTx()]);
  await gw.pipeline.runOnce();
  let row = (await gw.pool.query(`SELECT status, print_attempts, last_error_code FROM edge.fiscal_receipts`)).rows[0];
  assert.equal(row.status, 'signed');
  assert.equal(row.last_error_code, 'PRINT');
  await drainPipeline();
  row = (await gw.pool.query(`SELECT status, print_attempts FROM edge.fiscal_receipts`)).rows[0];
  assert.equal(row.status, 'printed');
  assert.equal(fiscal.calls, 1, 'not re-signed');
  assert.equal(printer.printed.length, 1);
});

test('missing ZRA item mapping is retryable with a config alert', async () => {
  await upload([pumpTx({ FuelGradeId: 9, FuelGradeName: 'Kerosene' })]);
  await gw.pipeline.runOnce();
  const row = (await gw.pool.query(`SELECT status, last_error_code FROM edge.fiscal_receipts`)).rows[0];
  assert.equal(row.status, 'pending');
  assert.equal(row.last_error_code, 'CONFIG');
  assert.equal(fiscal.calls, 0);
  assert.equal(await count(gw, `SELECT count(*) n FROM edge.alerts WHERE code='FiscalConfigMissing'`), 1);
});

test('concurrent workers (SKIP LOCKED) sign every receipt exactly once', async () => {
  const packets = Array.from({ length: 40 }, (_, i) => pumpTx({ Pump: (i % 4) + 1 }));
  await upload(packets);
  const second = new FiscalPipeline(gw.pool, gw.cfg, gw.config, fiscal, printer, gw.log, gw.metrics);
  const third = new FiscalPipeline(gw.pool, gw.cfg, gw.config, fiscal, printer, gw.log, gw.metrics);
  await Promise.all([drainPipeline(gw.pipeline), drainPipeline(second), drainPipeline(third)]);
  assert.equal(await count(gw, `SELECT count(*) n FROM edge.fiscal_receipts WHERE status='printed'`), 40);
  assert.equal(fiscal.calls, 40);
  assert.equal(printer.printed.length, 40);
  assert.equal(new Set(printer.printed.map((d) => d.invoice_no)).size, 40);
});

test('pipeline survives restart: expired lease is reclaimed', async () => {
  await upload([pumpTx()]);
  // simulate a crash after claiming: lease set, process died
  await gw.pool.query(`UPDATE edge.fiscal_receipts SET lease_until = now() + interval '1 hour'`);
  assert.equal(await gw.pipeline.runOnce(), 0);
  await gw.pool.query(`UPDATE edge.fiscal_receipts SET lease_until = now() - interval '1 second'`);
  await drainPipeline();
  assert.equal((await gw.pool.query(`SELECT status FROM edge.fiscal_receipts`)).rows[0].status, 'printed');
});

test('reprint endpoint on the local UI', async () => {
  await upload([pumpTx()]);
  await drainPipeline();
  const id = (await gw.pool.query(`SELECT id FROM edge.fiscal_receipts`)).rows[0].id;
  const r = await gw.uiServer.inject({ method: 'POST', url: `/api/fiscal/${id}/reprint` });
  assert.equal(r.statusCode, 200);
  assert.equal(printer.printed.length, 2);
  assert.equal(printer.printed[0].signature.signature, printer.printed[1].signature.signature);
  assert.equal(printer.printed[0].reprint, undefined, 'the original is not a copy');
  assert.equal(printer.printed[1].reprint?.copy_no, 1);
  assert.equal(r.json().copy_no, 1);
  assert.equal((await gw.pool.query(`SELECT reprint_count FROM edge.fiscal_receipts`)).rows[0].reprint_count, 1);
  await gw.uiServer.inject({ method: 'POST', url: `/api/fiscal/${id}/reprint` });
  assert.equal(printer.printed[2].reprint?.copy_no, 2, 'copies are numbered');
  const missing = await gw.uiServer.inject({ method: 'POST', url: `/api/fiscal/999999/reprint` });
  assert.equal(missing.statusCode, 404);
});

test('cloud reprint command prints the signed receipt again and acks the outcome', async () => {
  await upload([pumpTx()]);
  await drainPipeline();
  const row = (await gw.pool.query(
    `SELECT f.invoice_no, t.pump_no, t.pts_transaction_no, t.ended_at FROM edge.fiscal_receipts f JOIN edge.transactions t ON t.id = f.transaction_id`,
  )).rows[0];
  await gw.commands.receive([{
    id: 'cmd-reprint-1', type: 'reprint', invoice_no: row.invoice_no,
    pump_no: row.pump_no, pts_transaction_no: row.pts_transaction_no, tx_ended_at: new Date(row.ended_at).toISOString(),
  }]);
  assert.equal(printer.printed.length, 2);
  assert.equal(printer.printed[1].invoice_no, row.invoice_no);
  const acks = (await gw.pool.query(`SELECT data->>'status' s FROM edge.outbox WHERE kind = 'command_ack' AND data->>'command_id' = 'cmd-reprint-1' ORDER BY seq`)).rows.map((r) => r.s);
  assert.deepEqual(acks, ['received', 'applied']);

  // a receipt this gateway never signed: failed, nothing printed
  await gw.commands.receive([{ id: 'cmd-reprint-2', type: 'reprint', invoice_no: 'NOPE', pump_no: 9, pts_transaction_no: 1, tx_ended_at: new Date().toISOString() }]);
  assert.equal(printer.printed.length, 2);
  const failed = (await gw.pool.query(`SELECT status, result FROM edge.commands_applied WHERE id = 'cmd-reprint-2'`)).rows[0];
  assert.equal(failed.status, 'failed');
  assert.match(failed.result.error, /not found/);
});

test('the next sale on a pump is signed with the payment type set on it, once', async () => {
  // set from the app while the customer fuels (window: the whole test day)
  await gw.commands.receive([{
    id: 'cmd-np-1', type: 'next_payment', pump_no: 3, payment_type: 'card', intent_id: 41,
    set_at: '2026-11-27T00:00:00Z', expires_at: '2026-11-28T00:00:00Z',
  }]);
  // a newer choice replaces it
  await gw.commands.receive([{
    id: 'cmd-np-2', type: 'next_payment', pump_no: 3, payment_type: 'mobile_money', intent_id: 42,
    set_at: '2026-11-27T00:00:01Z', expires_at: '2026-11-28T00:00:00Z',
  }]);
  await upload([pumpTx({ Pump: 3 }), pumpTx({ Pump: 4 }), pumpTx({ Pump: 3 })]);
  await drainPipeline();
  // printed in no particular order; which sale took it is checked on the stored sales below
  const printed = printer.printed.map((d) => `${d.pump_no}:${d.payment_type}`).sort();
  assert.deepEqual(printed, ['3:cash', '3:mobile_money', '4:cash']);
  // the first sale to end on pump 3 took it; the later one and pump 4 did not
  const kept = (await gw.pool.query(`SELECT pump_no, payment_type FROM edge.transactions ORDER BY ended_at, id`)).rows;
  assert.deepEqual(kept.map((r) => `${r.pump_no}:${r.payment_type}`), ['3:mobile_money', '4:null', '3:null']);
  // the signed receipt sent to the cloud carries the sale as signed, so the portal shows the payment line
  const sent = (await gw.pool.query(
    `SELECT data FROM edge.outbox WHERE kind = 'fiscal_receipt' AND data->>'status' = 'signed' ORDER BY seq`,
  )).rows.map((r) => r.data);
  assert.equal(sent.length, 3);
  assert.deepEqual(sent.map((d) => d.request?.payment_type).sort(), ['cash', 'cash', 'mobile_money']);
  const pending = (await gw.pool.query(`SELECT data FROM edge.outbox WHERE kind = 'fiscal_receipt' AND data->>'status' = 'pending' LIMIT 1`)).rows[0].data;
  assert.equal(pending.request, null); // nothing signed yet
  const intents = (await gw.pool.query(`SELECT id, cancelled_at IS NOT NULL AS cancelled, consumed_at IS NOT NULL AS used FROM edge.pump_payment_intents ORDER BY id`)).rows;
  assert.deepEqual(intents, [{ id: 41, cancelled: true, used: false }, { id: 42, cancelled: false, used: true }]);

  // null cancels: the next sale goes back to the default
  await gw.commands.receive([{ id: 'cmd-np-3', type: 'next_payment', pump_no: 3, payment_type: null, intent_id: null, set_at: '2026-11-27T00:00:02Z', expires_at: null }]);
});

test('attendant tags set the payment type as a second choice, after the app', async () => {
  const tags = (enabled: boolean) => gw.commands.receive([{
    id: `cmd-tags-${enabled}`, type: 'set_attendant_tags', enabled,
    tags: [{ tag: 'A1B2C3', payment_type: 'card' }, { tag: 'FF00EE', payment_type: 'mobile_money' }],
  }]);
  await tags(true);
  // pump 3 also has an app choice: the app wins
  await gw.commands.receive([{
    id: 'cmd-np-tag', type: 'next_payment', pump_no: 3, payment_type: 'mobile_money', intent_id: 51,
    set_at: '2026-11-27T00:00:00Z', expires_at: '2026-11-28T00:00:00Z',
  }]);
  await upload([
    pumpTx({ Pump: 3, Tag: 'A1B2C3' }), // app choice: mobile money
    pumpTx({ Pump: 4, Tag: 'a1b2c3' }), // tag (case-insensitive): card
    pumpTx({ Pump: 4, Tag: 'UNKNOWN' }), // unmapped tag: default
    pumpTx({ Pump: 4, Tag: '' }), // no tag: default
  ]);
  let rows = (await gw.pool.query(`SELECT payment_type FROM edge.transactions ORDER BY ended_at, id`)).rows;
  assert.deepEqual(rows.map((r) => r.payment_type), ['mobile_money', 'card', null, null]);
  await drainPipeline();
  assert.deepEqual(printer.printed.map((d) => d.payment_type).sort(), ['card', 'cash', 'cash', 'mobile_money']);

  // switched off at the station: tags are ignored again
  await tags(false);
  await upload([pumpTx({ Pump: 4, Tag: 'FF00EE' })]);
  rows = (await gw.pool.query(`SELECT payment_type FROM edge.transactions ORDER BY id DESC LIMIT 1`)).rows;
  assert.equal(rows[0].payment_type, null);
});

test('worker loop picks up new sales automatically (kick)', async () => {
  gw.pipeline.start();
  try {
    await upload([pumpTx(), pumpTx()]);
    await waitFor(async () => (await count(gw, `SELECT count(*) n FROM edge.fiscal_receipts WHERE status='printed'`)) === 2, 5000);
  } finally {
    await gw.pipeline.stop();
  }
});
