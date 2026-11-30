import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react-native';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import type { AttendantRow, User } from '../src/api/types';
import { AttendantSales, paidText } from '../src/components/AttendantSales';
import { SettingsProvider } from '../src/settings/SettingsProvider';

const owner: User = { id: 'u1', email: 'o@x', full_name: 'Owner', role: 'owner', company_id: 'c1', province_id: 2 };

const row = (attendant: string, named: boolean, tx: number, amount: number, mm = 0, card = 0, cash = 0): AttendantRow => ({
  attendant, named, tx_count: tx, volume_l: amount / 31.85, amount,
  tagged_cash: cash, tagged_mobile_money: mm, tagged_card: card, untagged: amount - mm - card - cash,
  first_sale_at: null, last_sale_at: null,
});

async function setup(rows: AttendantRow[]) {
  const calls: string[] = [];
  const fetchImpl = jest.fn(async (input: RequestInfo | URL) => {
    const url = String(input).replace('http://api.test/api/v1', '');
    calls.push(url);
    return new Response(JSON.stringify(url.startsWith('/stations/s1/attendants') ? rows : []), { status: 200 });
  }) as unknown as typeof fetch;
  const api = new ApiClient({
    getBaseUrl: () => 'http://api.test',
    refreshStore: { get: async () => 'r', set: async () => {}, clear: async () => {} },
    fetchImpl,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } });
  await render(
    <SettingsProvider initial={{}}>
      <QueryClientProvider client={qc}>
        <ApiProvider client={api} user={owner}>
          <AttendantSales stationId="s1" />
        </ApiProvider>
      </QueryClientProvider>
    </SettingsProvider>,
  );
  return calls;
}

describe('sales by attendant (mobile)', () => {
  it("summarises today's takings per attendant and expands to each one", async () => {
    const calls = await setup([row('Mary Phiri', true, 41, 1500, 500, 200), row('PTS-2 user 3', false, 10, 500)]);
    expect(await screen.findByTestId('attendants-summary')).toHaveTextContent('2 attendants · K 2,000.00 · K 500.00 not named');
    expect(calls[0]).toMatch(/^\/stations\/s1\/attendants\?from=\d{4}-\d\d-\d\d&to=\d{4}-\d\d-\d\d$/); // today, station time
    await fireEvent.press(screen.getByTestId('attendants-toggle'));
    expect(screen.getByTestId('attendant-Mary Phiri')).toHaveTextContent(/41 sales.*75% of today/);
    expect(screen.getByTestId('attendant-Mary Phiri')).toHaveTextContent(/MoMo K 500\.00 · Card K 200\.00 · not tagged K 800\.00/);
    expect(screen.getByTestId('attendant-PTS-2 user 3')).toHaveTextContent(/Not linked to a named attendant/);
  });

  it('says when there were no sales today', async () => {
    await setup([]);
    expect(await screen.findByTestId('attendants-summary', {}, { timeout: 5000 })).toHaveTextContent('No sales today');
  });

  it('lists only the payment types that were used', () => {
    expect(paidText(row('A', true, 1, 100))).toBe('not tagged K 100.00');
    expect(paidText(row('A', true, 1, 100, 0, 0, 100))).toBe('Cash K 100.00');
  });
});
