import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react-native';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import type { FiscalReceipt, Transaction, User } from '../src/api/types';
import { newestReprint, reprintPending } from '../src/api/queries';
import { receiptDateTime, receiptTotals } from '../src/components/Receipt';
import { RecentTransactions } from '../src/screens/StationDetailScreen';
import { SettingsProvider } from '../src/settings/SettingsProvider';

jest.mock('expo-router', () => ({ useRouter: () => ({ push: jest.fn() }), Stack: { Screen: () => null } }));

const operator: User = { id: 'u9', email: 'op@x', full_name: 'Mary Phiri', role: 'operator', company_id: 'c1', province_id: 2 };
const erb: User = { ...operator, id: 'u1', role: 'erb_national', company_id: null };

const tx: Transaction = {
  id: 501, ended_at: '2026-11-29T14:35:19.000Z', pump_no: 1, nozzle_no: 2, product_code: 'DIESEL', volume_l: 22.03, price: 29.95,
  amount: 659.8, tag: null, fiscal_status: 'signed', zra_rcpt_no: '4', pts_transaction_no: 47, payment_type: null,
};

function receipt(over: Partial<FiscalReceipt> = {}): FiscalReceipt {
  return {
    id: 9001, station_id: 's1', station_name: 'Kitwe Station 68', pump_no: 1, nozzle_no: 2, pts_transaction_no: 47,
    tx_ended_at: '2026-11-29T14:35:19+00:00', invoice_no: 'COP-1068-P1-47-20261129163519', status: 'printed',
    zra_rcpt_no: '4', zra_sdc_id: 'SDC01680004', zra_mrc_no: 'MRC000416801', zra_signature: '9ED8-977F-26AB-62AE',
    zra_qr_url: 'http://127.0.0.1:8200/qr?sdcId=SDC01680004&rcptNo=4&sign=9ED8-977F-26AB-62AE', zra_signed_at: '2026-11-29T14:35:21+00:00',
    last_error: null, volume_l: 22.03, amount: 659.8, unit_price: 29.95, product_code: 'DIESEL',
    company_name: 'Luangwa Energy Ltd', company_tpin: '1000000004', station_address: null, station_town: 'Kitwe', station_district: 'Kitwe',
    sale_lines: [{ item_name: 'Diesel LSD', qty: 22.03, unit_price: 29.95, total: 659.8, vat_category: 'D' }],
    payment_type: 'cash', connection_mode: 'edge', last_reprint: null, transaction_id: 501, tagged_payment_type: null,
    ...over,
  };
}

type Call = { url: string; method: string; body: unknown };

function server(rcpt: () => FiscalReceipt | null) {
  const calls: Call[] = [];
  const fetchImpl = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input).replace('http://api.test/api/v1', '');
    const method = init?.method ?? 'GET';
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    const json = (v: unknown, status = 200) => new Response(JSON.stringify(v), { status });
    if (method === 'GET' && url.startsWith('/fiscal/receipts?')) return json({ items: rcpt() ? [rcpt()] : [], next_cursor: null });
    if (method === 'PUT' && url === '/stations/s1/transactions/501/payment') {
      const b = body as { payment_type: string | null };
      return json({ id: 501, payment_type: b.payment_type, fiscal_status: 'signed', zra_rcpt_no: '4', receipt_payment_type: 'cash' });
    }
    if (method === 'POST' && url === '/fiscal/receipts/9001/reprint') {
      return json({ command_id: 'c-1', status: 'queued', requested_at: '2026-11-29T14:40:00Z' });
    }
    return json({ error: { code: 'not_found', message: `unexpected ${method} ${url}` } }, 404);
  }) as unknown as typeof fetch;
  return { calls, fetchImpl };
}

async function setup(fetchImpl: typeof fetch, user: User = operator) {
  const api = new ApiClient({
    getBaseUrl: () => 'http://api.test',
    refreshStore: { get: async () => 'r', set: async () => {}, clear: async () => {} },
    fetchImpl,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false }, mutations: { retry: false } } });
  await render(
    <SettingsProvider initial={{}}>
      <QueryClientProvider client={qc}>
        <ApiProvider client={api} user={user}>
          <RecentTransactions stationId="s1" transactions={[tx]} />
        </ApiProvider>
      </QueryClientProvider>
    </SettingsProvider>,
  );
  // the section remembers whether it was expanded
  if (!screen.queryByTestId('tx-501')) await fireEvent.press(screen.getByTestId('recent-tx-toggle'));
  await fireEvent.press(screen.getByTestId('tx-501'));
}

describe('receipt sheet', () => {
  it('shows the sale as the legal receipt with no tax and the QR code at the bottom', async () => {
    const { calls, fetchImpl } = server(() => receipt());
    await setup(fetchImpl);
    const paper = await screen.findByTestId('legal-receipt');
    expect(paper).toHaveTextContent(/^\*\*\* START OF LEGAL RECEIPT \*\*\*/);
    expect(paper).toHaveTextContent(/\*\*\* END OF LEGAL RECEIPT \*\*\*$/);
    expect(within(paper).getByTestId('receipt-issuer')).toHaveTextContent(/LUANGWA ENERGY LTD.*TPIN: 1000000004/);
    expect(paper).toHaveTextContent(/PUMP: 01 NOZZLE: 2/); // text matching collapses spaces
    expect(paper).toHaveTextContent(/DIESEL LSD 22\.03 X 29\.95659\.80/);
    expect(paper).toHaveTextContent(/TOTAL TAX:0\.00/);
    expect(paper).toHaveTextContent(/TOTAL INCL\. TAXK 659\.80/);
    expect(paper).toHaveTextContent(/DATE: 29-11-2026TIME: 16:35:19/); // station time
    expect(within(paper).getByTestId('receipt-qr')).toBeTruthy();
    // the receipt was looked up by pump and transaction number
    const get = calls.find((c) => c.url.startsWith('/fiscal/receipts?'))!;
    expect(get.url).toMatch(/station_id=s1/);
    expect(get.url).toMatch(/pump_no=1/);
    expect(get.url).toMatch(/pts_transaction_no=47/);
  });

  it('tags how the sale was paid and says a signed receipt keeps its payment type', async () => {
    const { calls, fetchImpl } = server(() => receipt());
    await setup(fetchImpl);
    await screen.findByTestId('legal-receipt');
    await fireEvent.press(screen.getByTestId('pay-mobile_money'));
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    expect(calls.find((c) => c.method === 'PUT')!.body).toEqual({ payment_type: 'mobile_money' });
    await waitFor(() => expect(screen.getByTestId('pay-mobile_money').props.accessibilityState).toEqual({ selected: true }));
    expect(screen.getByTestId('payment-tag-hint')).toHaveTextContent(/already signed as CASH/);
  });

  it('reprints at an edge station and reports the request', async () => {
    const { calls, fetchImpl } = server(() => receipt());
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('reprint-button'));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST' && c.url === '/fiscal/receipts/9001/reprint')).toBe(true));
    expect(await screen.findByTestId('reprint-status')).toHaveTextContent(/Reprint requested at \d\d:\d\d: waiting for the station/);
  });

  it('has no printer at a direct station', async () => {
    const direct = server(() => receipt({ connection_mode: 'direct' }));
    await setup(direct.fetchImpl);
    expect(await screen.findByTestId('reprint-unavailable')).toBeTruthy();
    expect(screen.queryByTestId('reprint-button')).toBeNull();
  });

  it('lets regulators read the receipt but not tag or reprint', async () => {
    const reg = server(() => receipt());
    await setup(reg.fetchImpl, erb);
    await screen.findByTestId('legal-receipt');
    expect(screen.queryByTestId('reprint-button')).toBeNull();
    expect(screen.queryByTestId('payment-tagger')).toBeNull();
  });

  it('says when the sale has no ZRA receipt yet', async () => {
    const { fetchImpl } = server(() => null);
    await setup(fetchImpl);
    expect(await screen.findByTestId('receipt-none')).toHaveTextContent(/waiting to be signed/);
  });
});

describe('receipt helpers', () => {
  it('keeps the reprint just sent until the receipt read back shows it, then follows the station', () => {
    const sent = { command_id: 'c2', status: 'queued' as const, requested_at: '2026-11-29T15:58:00Z' };
    const older = { command_id: 'c1', status: 'applied' as const, requested_at: '2026-11-29T15:00:00Z' };
    expect(newestReprint(null, sent)).toBe(sent); // replica has not caught up yet
    expect(newestReprint(older, sent)).toBe(sent); // an earlier reprint is not this one
    const done = { ...sent, status: 'applied' as const };
    expect(newestReprint(done, sent)).toBe(done); // same request: the station's outcome wins
    expect(reprintPending(sent)).toBe(true);
    expect(reprintPending(done)).toBe(false);
  });


  it('totals with no tax at the station and dates in station time', () => {
    expect(receiptTotals([{ item_name: 'x', qty: 1, unit_price: 50000, total: 50000, vat_category: 'D' }])).toEqual({ excl: 50000, tax: 0, incl: 50000 });
    expect(receiptDateTime('2026-11-28T23:30:05Z')).toEqual({ date: '29-11-2026', time: '01:30:05' });
    expect(receiptDateTime(null)).toEqual({ date: '—', time: '—' });
  });
});
