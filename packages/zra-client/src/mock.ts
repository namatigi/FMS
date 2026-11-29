/**
 * In-process mock ZRA VSDC for development, docker-compose and tests.
 *
 * Endpoints (see spec.ts): selectInitInfo, saveItem, saveStockItems, saveStockMaster, saveSales.
 * Behaviour:
 *   - deterministic receipt numbers (sequential per tpin+bhfId) and signatures (HMAC of the invoice);
 *   - idempotent on cisInvcNo: a repeat returns resultCd '994' (duplicate) WITH the original receipt data;
 *   - basic payload validation → resultCd '910';
 *   - failure injection via GET/POST /__mock/fail?mode=timeout|5xx|reject|duplicate_nodata|vsdc_error&count=N
 *     (or env MOCK_VSDC_FAIL_MODE / MOCK_VSDC_FAIL_COUNT for the CLI);
 *   - GET /__mock/state (counters, receipts), POST /__mock/reset, GET /healthz;
 *   - GET /qr?sdcId&rcptNo&sign: the HTML page a receipt's QR code opens (qrCodeUrl), confirming the
 *     receipt and its signature (200), or saying it is unknown / its signature differs (404).
 */
import { createHmac } from 'node:crypto';
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http';
import type { AddressInfo, Socket } from 'node:net';
import { VSDC_SPEC } from './spec.js';
import { formatVsdcDateTime } from './time.js';
import type { VsdcSaleReceipt, VsdcSaleRequest } from './types.js';

export type MockFailMode = 'timeout' | '5xx' | 'reject' | 'duplicate_nodata' | 'vsdc_error';
const FAIL_MODES: MockFailMode[] = ['timeout', '5xx', 'reject', 'duplicate_nodata', 'vsdc_error'];

export interface MockVsdcOptions {
  port: number;
  host?: string;
  /** Key used to derive deterministic signatures. */
  signingKey?: string;
  /** Initial failure injection. */
  failMode?: MockFailMode | null;
  failCount?: number;
  /** Fixed clock for deterministic resultDt (tests). */
  now?: () => Date;
  /** Optional request logger. */
  log?: (msg: string, extra?: Record<string, unknown>) => void;
}

export interface MockVsdcHandle {
  url: string;
  port: number;
  close(): Promise<void>;
  /** Programmatic failure injection (same as /__mock/fail). */
  fail(mode: MockFailMode | null, count?: number): void;
  reset(): void;
  state(): MockVsdcState;
}

export interface MockVsdcState {
  requests: Record<string, number>;
  receipts: Record<string, VsdcSaleReceipt>;
  items: string[];
  fail: { mode: MockFailMode | null; remaining: number };
}

interface IssuedReceipt {
  receipt: VsdcSaleReceipt;
  cisInvcNo: string;
  totAmt: number;
  salesDt: string;
  items: { name: string; qty: number; amount: number }[];
}

type QrStatus = 'valid' | 'mismatch' | 'unknown';

const esc = (s: unknown) =>
  String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]!);

/**
 * The page a receipt's QR code opens: the mock's stand-in for ZRA's public invoice verification.
 * It can only vouch for receipts this mock signed since it last started (state is in memory).
 */
function renderQrPage(p: { sdcId: string; rcptNo: string; sign: string; status: QrStatus; found?: IssuedReceipt }): string {
  const head = {
    valid: ['#166534', '#DCFCE7', 'Valid fiscal receipt', 'This receipt was signed by the VSDC and the signature matches.'],
    mismatch: ['#991B1B', '#FEE2E2', 'Signature does not match', 'A receipt with this number exists, but the signature on it is different. The receipt may have been altered.'],
    unknown: ['#92400E', '#FEF3C7', 'Receipt not found', 'This mock VSDC has no record of the receipt. It keeps receipts in memory only, so receipts signed before it last restarted (and seeded demo data) cannot be checked.'],
  }[p.status];
  const money = (n: number) => `K ${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  const row = (k: string, v: string) => `<tr><th>${esc(k)}</th><td>${v}</td></tr>`;
  const f = p.found;
  const d = f?.salesDt ?? '';
  const rows = [
    row('SDC ID', `<code>${esc(p.sdcId || '—')}</code>`),
    row('Receipt no', `<code>${esc(p.rcptNo || '—')}</code>`),
    row('Signature', `<code>${esc(p.sign || '—')}</code>`),
    ...(f && p.status === 'valid'
      ? [
          row('Invoice no', `<code>${esc(f.cisInvcNo)}</code>`),
          row('Sale date', esc(/^\d{8}$/.test(d) ? `${d.slice(6, 8)}/${d.slice(4, 6)}/${d.slice(0, 4)}` : d)),
          row('Signed at', esc(f.receipt.vsdcRcptPbctDate.replace(/^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})$/, '$3/$2/$1 $4:$5:$6'))),
          row('MRC no', `<code>${esc(f.receipt.mrcNo)}</code>`),
          ...f.items.map((i) => row(i.name, `${esc(i.qty)} L · ${esc(money(i.amount))}`)),
          row('Total', `<strong>${esc(money(f.totAmt))}</strong>`),
        ]
      : []),
  ].join('');
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Verify fiscal receipt · Mock ZRA VSDC</title>
<style>body{font-family:system-ui,sans-serif;background:#F3F4F6;color:#111827;margin:0;padding:16px}
main{max-width:520px;margin:24px auto;background:#fff;border-radius:12px;border:1px solid #E5E7EB;overflow:hidden}
.st{padding:16px 20px;background:${head[1]};color:${head[0]}}.st h1{margin:0 0 4px;font-size:20px}.st p{margin:0}
table{width:100%;border-collapse:collapse}th,td{padding:10px 20px;border-top:1px solid #E5E7EB;text-align:left;vertical-align:top}
th{width:38%;color:#6B7280;font-weight:600}code{font-size:13px;word-break:break-all}footer{padding:12px 20px;color:#6B7280;font-size:13px;border-top:1px solid #E5E7EB}</style>
</head><body><main><div class="st" data-status="${p.status}"><h1>${esc(head[2])}</h1><p>${esc(head[3])}</p></div>
<table>${rows}</table><footer>Mock ZRA Smart Invoice VSDC (development). In production this link opens ZRA's own verification portal.</footer></main></body></html>`;
}

export async function startMockVsdc(opts: MockVsdcOptions): Promise<MockVsdcHandle> {
  const signingKey = opts.signingKey ?? 'mock-vsdc-signing-key';
  const now = opts.now ?? (() => new Date());
  const log = opts.log ?? (() => {});
  const sockets = new Set<Socket>();
  const pending = new Set<ServerResponse>();

  let state: MockVsdcState;
  const counters = new Map<string, number>(); // tpin:bhfId → last rcptNo
  const issued = new Map<string, IssuedReceipt>(); // sdcId:rcptNo → receipt (for the QR verification page)
  const reset = () => {
    state = { requests: {}, receipts: {}, items: [], fail: { mode: opts.failMode ?? null, remaining: opts.failCount ?? 0 } };
    if (state.fail.mode && state.fail.remaining <= 0) state.fail.remaining = Number.POSITIVE_INFINITY;
    counters.clear();
    issued.clear();
  };
  reset();
  let baseUrl = '';

  const send = (res: ServerResponse, status: number, body: unknown) => {
    const text = JSON.stringify(body);
    res.writeHead(status, { 'content-type': 'application/json', 'content-length': Buffer.byteLength(text) });
    res.end(text);
  };
  const vsdc = (res: ServerResponse, resultCd: string, resultMsg: string, data: unknown = null) =>
    send(res, 200, { resultCd, resultMsg, resultDt: formatVsdcDateTime(now()), data });

  const sign = (s: string, len = 16) => createHmac('sha256', signingKey).update(s).digest('hex').slice(0, len).toUpperCase();
  const group = (s: string) => s.match(/.{1,4}/g)!.join('-');

  const takeFailure = (): MockFailMode | null => {
    if (!state.fail.mode || state.fail.remaining <= 0) return null;
    state.fail.remaining -= 1;
    const m = state.fail.mode;
    if (state.fail.remaining <= 0) state.fail.mode = null;
    return m;
  };

  const handleSale = (res: ServerResponse, body: Partial<VsdcSaleRequest>, failure: MockFailMode | null) => {
    const errors: string[] = [];
    if (!body.tpin) errors.push('tpin');
    if (!body.bhfId) errors.push('bhfId');
    if (!body.cisInvcNo) errors.push('cisInvcNo');
    if (!/^\d{14}$/.test(body.cfmDt ?? '')) errors.push('cfmDt');
    if (!/^\d{8}$/.test(body.salesDt ?? '')) errors.push('salesDt');
    if (!Array.isArray(body.itemList) || body.itemList.length === 0) errors.push('itemList');
    else {
      if (body.totItemCnt !== body.itemList.length) errors.push('totItemCnt');
      const sum = Math.round(body.itemList.reduce((s, i) => s + Number(i.totAmt), 0) * 100) / 100;
      if (Math.abs(sum - Number(body.totAmt)) > 0.01) errors.push('totAmt');
    }
    if (errors.length) return vsdc(res, '910', `Request parameter error: ${errors.join(', ')}`);

    const key = `${body.tpin}:${body.bhfId}:${body.cisInvcNo}`;
    const existing = state.receipts[key];
    if (existing) {
      if (failure === 'duplicate_nodata') return vsdc(res, '994', 'Overlapped data');
      return vsdc(res, '994', 'Overlapped data', existing);
    }
    const ck = `${body.tpin}:${body.bhfId}`;
    const rcptNo = (counters.get(ck) ?? 0) + 1;
    counters.set(ck, rcptNo);
    const sdcId = `SDC0${body.bhfId}${String(body.tpin).slice(-4)}`;
    const rcptSign = group(sign(`sign:${key}:${rcptNo}`));
    const receipt: VsdcSaleReceipt = {
      rcptNo,
      intrlData: group(sign(`intrl:${key}:${rcptNo}`, 26)),
      rcptSign,
      totRcptNo: rcptNo,
      vsdcRcptPbctDate: formatVsdcDateTime(now()),
      sdcId,
      mrcNo: `MRC${String(body.tpin).slice(-4)}${body.bhfId}01`,
      qrCodeUrl: `${baseUrl}/qr?sdcId=${encodeURIComponent(sdcId)}&rcptNo=${rcptNo}&sign=${encodeURIComponent(rcptSign)}`,
    };
    state.receipts[key] = receipt;
    issued.set(`${sdcId}:${rcptNo}`, {
      receipt,
      cisInvcNo: String(body.cisInvcNo),
      totAmt: Number(body.totAmt),
      salesDt: String(body.salesDt),
      items: (body.itemList ?? []).map((i) => ({ name: String(i.itemNm), qty: Number(i.qty), amount: Number(i.totAmt) })),
    });
    // 'timeout' after commit simulates the worst case: ZRA signed it but the client never saw the answer.
    if (failure === 'timeout') return hold(res);
    return vsdc(res, '000', 'It is succeeded', receipt);
  };

  const hold = (res: ServerResponse) => {
    pending.add(res);
    res.on('close', () => pending.delete(res));
  };

  const readBody = (req: IncomingMessage) =>
    new Promise<string>((resolve, reject) => {
      const chunks: Buffer[] = [];
      req.on('data', (c: Buffer) => chunks.push(c));
      req.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
      req.on('error', reject);
    });

  const server = createServer(async (req, res) => {
    try {
      const u = new URL(req.url ?? '/', 'http://mock');
      const path = u.pathname;
      if (path === '/healthz') return send(res, 200, { ok: true });
      if (path === '/__mock/state') return send(res, 200, state);
      if (path === '/__mock/reset') {
        reset();
        return send(res, 200, { ok: true });
      }
      if (path === '/qr' && (req.method === 'GET' || req.method === 'HEAD')) {
        const sdcId = u.searchParams.get('sdcId') ?? '';
        const rcptNo = u.searchParams.get('rcptNo') ?? '';
        const signParam = u.searchParams.get('sign') ?? '';
        const found = issued.get(`${sdcId}:${rcptNo}`);
        const status: QrStatus = !found ? 'unknown' : found.receipt.rcptSign === signParam ? 'valid' : 'mismatch';
        const html = renderQrPage({ sdcId, rcptNo, sign: signParam, status, found });
        res.writeHead(status === 'valid' ? 200 : 404, {
          'content-type': 'text/html; charset=utf-8',
          'content-length': Buffer.byteLength(html),
          'cache-control': 'no-store',
        });
        return res.end(req.method === 'HEAD' ? undefined : html);
      }
      if (path === '/__mock/fail') {
        const mode = u.searchParams.get('mode');
        if (mode === 'none' || mode === null) {
          state.fail = { mode: null, remaining: 0 };
        } else if ((FAIL_MODES as string[]).includes(mode)) {
          const count = Number(u.searchParams.get('count') ?? '1');
          state.fail = { mode: mode as MockFailMode, remaining: count > 0 ? count : Number.POSITIVE_INFINITY };
        } else return send(res, 400, { error: `unknown mode ${mode}`, modes: FAIL_MODES });
        return send(res, 200, { ok: true, fail: state.fail });
      }
      if (req.method !== 'POST') return send(res, 405, { error: 'method not allowed' });

      const raw = await readBody(req);
      let body: Record<string, unknown>;
      try {
        body = raw ? JSON.parse(raw) : {};
      } catch {
        return vsdc(res, '911', 'There is no request full text');
      }
      state.requests[path] = (state.requests[path] ?? 0) + 1;
      log('mock-vsdc request', { path, cisInvcNo: body.cisInvcNo });

      const p = VSDC_SPEC.paths;
      const knownPaths = Object.values(p) as string[];
      if (!knownPaths.includes(path)) return send(res, 404, { error: 'not found' });

      const failure = takeFailure();
      if (failure === '5xx') return send(res, 503, { error: 'injected 5xx' });
      if (failure === 'reject') return vsdc(res, '910', 'Request parameter error (injected)');
      if (failure === 'vsdc_error') return vsdc(res, '894', 'Unable to connect to the server (injected)');
      if (failure === 'timeout' && path !== p.saveSales) return hold(res);

      switch (path) {
        case p.selectInitInfo: {
          if (!body.tpin || !body.bhfId || !body.dvcSrlNo) return vsdc(res, '910', 'Request parameter error');
          return vsdc(res, '000', 'It is succeeded', {
            info: {
              tpin: body.tpin,
              taxprNm: 'MOCK TAXPAYER',
              bhfId: body.bhfId,
              bhfNm: `Branch ${String(body.bhfId)}`,
              sdcId: `SDC0${String(body.bhfId)}${String(body.tpin).slice(-4)}`,
              mrcNo: `MRC${String(body.tpin).slice(-4)}${String(body.bhfId)}01`,
              dvcSrlNo: body.dvcSrlNo,
              lastSaleInvcNo: counters.get(`${body.tpin}:${body.bhfId}`) ?? 0,
            },
          });
        }
        case p.saveItem: {
          if (!body.itemCd || !body.itemNm) return vsdc(res, '910', 'Request parameter error');
          if (!state.items.includes(String(body.itemCd))) state.items.push(String(body.itemCd));
          return vsdc(res, '000', 'It is succeeded');
        }
        case p.saveStockItems:
        case p.saveStockMaster:
          return vsdc(res, '000', 'It is succeeded');
        case p.saveSales:
          return handleSale(res, body as Partial<VsdcSaleRequest>, failure);
      }
      return send(res, 404, { error: 'not found' });
    } catch (err) {
      send(res, 500, { error: (err as Error).message });
    }
  });
  server.on('connection', (s) => {
    sockets.add(s);
    s.on('close', () => sockets.delete(s));
  });

  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(opts.port, opts.host ?? '127.0.0.1', () => resolve());
  });
  const addr = server.address() as AddressInfo;
  const host = opts.host && opts.host !== '0.0.0.0' && opts.host !== '::' ? opts.host : '127.0.0.1';
  baseUrl = `http://${host}:${addr.port}`;

  return {
    url: baseUrl,
    port: addr.port,
    fail(mode, count = 1) {
      state.fail = mode ? { mode, remaining: count > 0 ? count : Number.POSITIVE_INFINITY } : { mode: null, remaining: 0 };
    },
    reset,
    state: () => state,
    close: () =>
      new Promise<void>((resolve) => {
        for (const r of pending) r.destroy();
        for (const s of sockets) s.destroy();
        server.close(() => resolve());
      }),
  };
}
