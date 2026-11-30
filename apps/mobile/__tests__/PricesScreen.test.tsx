import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react-native';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import PricesScreen from '../src/screens/PricesScreen';
import { SettingsProvider } from '../src/settings/SettingsProvider';

jest.mock('expo-router', () => ({ useRouter: () => ({ push: jest.fn() }), Stack: { Screen: () => null } }));

const STATION = { id: 's1', code: 'LUS-0001', name: 'Zambezi Cairo Road', province_id: 5 };
const DETAIL = {
  ...STATION,
  tanks: [],
  nozzles: [],
  health: {},
  fuel_grades: [
    { id: 'g1', pts_grade_id: 1, name: 'Unleaded Petrol', product_code: 'PETROL', price: 31.85, erb_cap: 32.15 },
    { id: 'g2', pts_grade_id: 2, name: 'Diesel LSD', product_code: 'DIESEL', price: 29.95, erb_cap: null },
  ],
};

function setup(fetchImpl: typeof fetch) {
  const api = new ApiClient({
    getBaseUrl: () => 'http://api.test',
    refreshStore: { get: async () => 'r', set: async () => {}, clear: async () => {} },
    fetchImpl,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { refetchInterval: false, retry: false } } });
  return render(
    <SettingsProvider initial={{}}>
      <QueryClientProvider client={qc}>
        <ApiProvider client={api} user={{ id: 'u1', email: 'o@x', full_name: 'Owner', role: 'owner', company_id: 'c1', province_id: null }}>
          <PricesScreen />
        </ApiProvider>
      </QueryClientProvider>
    </SettingsProvider>,
  );
}

describe('PricesScreen', () => {
  it('shows the ERB cap from station detail without asking the regulator endpoint', async () => {
    const urls: string[] = [];
    const fetchMock = jest.fn(async (url: RequestInfo | URL) => {
      const u = String(url);
      urls.push(u);
      if (u.includes('/auth/refresh')) return new Response(JSON.stringify({ access_token: 'a', refresh_token: 'r' }), { status: 200 });
      if (/\/stations\/s1$/.test(u)) return new Response(JSON.stringify(DETAIL), { status: 200 });
      if (/\/stations(\?|$)/.test(u)) return new Response(JSON.stringify({ items: [STATION], next_cursor: null }), { status: 200 });
      return new Response(JSON.stringify({ error: { code: 'forbidden', message: 'no' } }), { status: 403 });
    }) as unknown as typeof fetch;
    await setup(fetchMock);
    expect(await screen.findByText('K 32.15')).toBeTruthy();
    expect(screen.getByText('none set')).toBeTruthy();
    expect(urls.some((u) => u.includes('/regulator/prices'))).toBe(false);
  });
});
