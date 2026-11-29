import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import { usePumps } from '../src/api/queries';
import type { Pump, User } from '../src/api/types';
import { NextPaymentPicker } from '../src/components/NextPayment';
import { SettingsProvider } from '../src/settings/SettingsProvider';

const operator: User = { id: 'u9', email: 'op@x', full_name: 'Mary Phiri', role: 'operator', company_id: 'c1', province_id: 2 };
const erb: User = { ...operator, id: 'u1', role: 'erb_national', company_id: null };

const pump = (pump_no: number): Pump => ({
  pump_no, configured: true, status: 'filling', last_sale_at: null, today_volume_l: 0, today_amount: 0, today_tx: 0, nozzles: [], next_payment: null,
});

type Call = { url: string; method: string; body: unknown };

function server() {
  const calls: Call[] = [];
  const fetchImpl = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input).replace('http://api.test/api/v1', '');
    const method = init?.method ?? 'GET';
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    const json = (v: unknown, status = 200) => new Response(JSON.stringify(v), { status });
    if (method === 'GET' && url === '/stations/s1/pumps') return json([pump(1), pump(3)]);
    const m = url.match(/^\/stations\/s1\/pumps\/(\d+)\/next-payment$/);
    if (method === 'PUT' && m) {
      const pt = (body as { payment_type: string | null }).payment_type;
      return json({
        pump_no: Number(m[1]),
        next_payment: pt ? { id: 7, pump_no: Number(m[1]), payment_type: pt, set_at: '2026-11-29T16:30:00Z', expires_at: '2026-11-29T16:45:00Z' } : null,
      });
    }
    return json({ error: { code: 'not_found', message: `unexpected ${method} ${url}` } }, 404);
  }) as unknown as typeof fetch;
  return { calls, fetchImpl };
}

/** Like the forecourt: pickers rendered from the pumps query. */
function Pickers() {
  const q = usePumps('s1');
  return <>{(q.data ?? []).map((p) => <NextPaymentPicker key={p.pump_no} stationId="s1" pump={p} />)}</>;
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
          <Pickers />
        </ApiProvider>
      </QueryClientProvider>
    </SettingsProvider>,
  );
}

describe('next sale paid by', () => {
  it('sets the payment type for the next sale on a pump, and clears it with a second tap', async () => {
    const { calls, fetchImpl } = server();
    await setup(fetchImpl);
    expect(await screen.findByTestId('pump-3-next-hint')).toHaveTextContent(/Not set: the sale goes to ZRA as cash/);

    await fireEvent.press(screen.getByTestId('pump-3-next-card'));
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true));
    expect(calls.find((c) => c.method === 'PUT')).toMatchObject({ url: '/stations/s1/pumps/3/next-payment', body: { payment_type: 'card' } });
    await waitFor(() => expect(screen.getByTestId('pump-3-next-card').props.accessibilityState).toEqual({ selected: true }));
    expect(screen.getByTestId('pump-3-next-hint')).toHaveTextContent(/next sale ending on pump 3 goes to ZRA as card \(set 18:30, for 15 min\)/);
    // the other pump is untouched
    expect(screen.getByTestId('pump-1-next-card').props.accessibilityState).toEqual({ selected: false });

    await fireEvent.press(screen.getByTestId('pump-3-next-card'));
    await waitFor(() => expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(2));
    expect(calls.filter((c) => c.method === 'PUT')[1].body).toEqual({ payment_type: null });
    await waitFor(() => expect(screen.getByTestId('pump-3-next-card').props.accessibilityState).toEqual({ selected: false }));
  });

  it('is not offered to regulators', async () => {
    const { calls, fetchImpl } = server();
    await setup(fetchImpl, erb);
    await waitFor(() => expect(calls.some((c) => c.url === '/stations/s1/pumps')).toBe(true));
    expect(screen.queryByTestId('pump-3-next')).toBeNull();
  });
});
