import { test } from 'node:test';
import assert from 'node:assert/strict';
import { getEventListeners } from 'node:events';
import { abortableSleep } from './client.js';

test('abortableSleep removes its abort listener when the timer fires', async () => {
  const abort = new AbortController();
  for (let i = 0; i < 25; i++) await abortableSleep(1, abort.signal);
  assert.equal(getEventListeners(abort.signal, 'abort').length, 0, 'no listeners left behind');
});

test('abortableSleep ends early when the signal aborts', async () => {
  const abort = new AbortController();
  const started = Date.now();
  const waiting = abortableSleep(60_000, abort.signal);
  abort.abort();
  await waiting;
  assert.ok(Date.now() - started < 1000, 'returned promptly after abort');
  assert.equal(getEventListeners(abort.signal, 'abort').length, 0);
  await abortableSleep(60_000, abort.signal); // already aborted: returns at once
});
