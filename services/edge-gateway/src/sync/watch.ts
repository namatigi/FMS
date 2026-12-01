/**
 * Command watcher: keeps one long poll open to GET ${CLOUD_INGEST_URL}/ingest/v1/edge/commands?wait=N,
 * so a command queued in the cloud (a price change, a reprint) reaches the station within a second or
 * two. Without it, commands only arrive in the reply to the next upload, which on a quiet station is
 * the 30 s heartbeat. Batch replies still carry commands too; the cloud hands each command out once,
 * and CommandProcessor.receive is idempotent by command id, so either path may deliver it.
 *
 * Only the active gateway watches (HA). Errors back off like the sync loop. A cloud without the
 * endpoint (404) is asked again every 5 minutes; a cloud with no waiting slot free answers at once
 * with retry_after_s, and the watcher waits that long. COMMAND_WAIT_S=0 turns the watcher off.
 */
import type { EdgeCommand } from '@fms/shared';
import type { Logger } from 'pino';
import type { GatewayConfig } from '../config.js';
import type { Metrics } from '../metrics.js';
import type { CommandProcessor } from './commands.js';

const NOT_DEPLOYED_PAUSE_MS = 5 * 60_000;
const PASSIVE_PAUSE_MS = 2000;

export interface WatchState {
  watching: boolean;
  lastDeliveryAt: string | null;
  lastError: string | null;
  consecutiveFailures: number;
}

export class CommandWatcher {
  readonly state: WatchState = { watching: false, lastDeliveryAt: null, lastError: null, consecutiveFailures: 0 };
  private stopped = true;
  private running: Promise<void> | null = null;
  private inFlight: AbortController | null = null;
  private wake: (() => void) | null = null;
  private readonly endpoint: string | null;

  constructor(
    private readonly cfg: GatewayConfig,
    private readonly log: Logger,
    private readonly metrics: Metrics,
    private readonly commands: CommandProcessor,
    private readonly isActive: () => boolean,
    /** Called after commands were stored, so their acks go up at once (SyncLoop.kick). */
    private readonly onReceived: () => void,
    private readonly fetchImpl: typeof fetch = fetch,
  ) {
    const base = cfg.cloud.ingestUrl?.replace(/\/+$/, '');
    this.endpoint = base && cfg.cloud.commandWaitS > 0 ? `${base}/ingest/v1/edge/commands?wait=${cfg.cloud.commandWaitS}` : null;
  }

  start(): void {
    if (!this.endpoint || !this.stopped) return;
    this.stopped = false;
    this.running = this.run();
  }

  async stop(): Promise<void> {
    this.stopped = true;
    this.inFlight?.abort();
    this.wake?.();
    await this.running;
    this.running = null;
  }

  private async run(): Promise<void> {
    while (!this.stopped) {
      let pause: number;
      try {
        pause = this.isActive() ? await this.pollOnce() : PASSIVE_PAUSE_MS;
      } catch (e) {
        if (this.stopped) break;
        this.state.consecutiveFailures++;
        this.state.lastError = (e as Error).message;
        this.state.watching = false;
        pause = this.backoff();
        if (this.state.consecutiveFailures === 1 || this.state.consecutiveFailures % 20 === 0) {
          this.log.warn({ err: this.state.lastError, failures: this.state.consecutiveFailures }, 'command watch failed; commands still come with uploads');
        }
      }
      if (pause > 0) await this.sleep(pause);
    }
    this.state.watching = false;
  }

  /** One long poll. Returns how long to pause before the next one (ms). */
  async pollOnce(): Promise<number> {
    if (!this.endpoint) return NOT_DEPLOYED_PAUSE_MS;
    const ctrl = new AbortController();
    this.inFlight = ctrl;
    // The cloud answers within wait seconds; allow for a slow network on top.
    const timer = setTimeout(() => ctrl.abort(new Error('command watch timed out')), (this.cfg.cloud.commandWaitS + 15) * 1000);
    timer.unref?.();
    try {
      const res = await this.fetchImpl(this.endpoint, {
        method: 'GET',
        headers: { authorization: `Bearer ${this.cfg.cloud.gatewayKey}`, 'x-gateway-code': this.cfg.cloud.gatewayCode },
        signal: ctrl.signal,
      });
      if (res.status === 404) {
        await res.body?.cancel().catch(() => undefined);
        this.state.watching = false;
        this.log.info('cloud has no command watch endpoint yet; commands come with uploads');
        return NOT_DEPLOYED_PAUSE_MS;
      }
      if (res.status === 429) {
        await res.body?.cancel().catch(() => undefined);
        return Math.max(1, Number(res.headers.get('retry-after')) || 5) * 1000;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const body = (await res.json()) as { commands?: EdgeCommand[]; retry_after_s?: number };
      this.state.watching = true;
      this.state.consecutiveFailures = 0;
      this.state.lastError = null;
      const cmds = Array.isArray(body.commands) ? body.commands : [];
      if (cmds.length) {
        this.state.lastDeliveryAt = new Date().toISOString();
        this.metrics.commandWatchDeliveries.inc(cmds.length);
        this.log.info({ count: cmds.length }, 'commands received by watch');
        await this.commands.receive(cmds);
        this.onReceived();
      }
      return typeof body.retry_after_s === 'number' && body.retry_after_s > 0 ? body.retry_after_s * 1000 : 0;
    } finally {
      clearTimeout(timer);
      if (this.inFlight === ctrl) this.inFlight = null;
    }
  }

  private backoff(): number {
    const n = this.state.consecutiveFailures;
    const exp = Math.min(this.cfg.cloud.backoffMaxMs, this.cfg.cloud.backoffBaseMs * 2 ** Math.min(20, Math.max(0, n - 1)));
    return Math.round(exp / 2 + Math.random() * (exp / 2));
  }

  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => {
      const t = setTimeout(done, ms);
      t.unref?.();
      const self = this;
      function done() {
        clearTimeout(t);
        self.wake = null;
        resolve();
      }
      this.wake = done;
    });
  }
}
