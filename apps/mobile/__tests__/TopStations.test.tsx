import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import type { DashboardOverview, StationPerformance, StationPerformanceRow } from '../src/api/types';
import HomeScreen from '../src/screens/HomeScreen';
import PerformanceScreen from '../src/screens/PerformanceScreen';
import { SettingsProvider } from '../src/settings/SettingsProvider';

const mockPush = jest.fn();
jest.mock('expo-router', () => ({ useRouter: () => ({ push: mockPush }) }));

const row = (rank: number, code: string | null, name: string | null, score: number, extra: Partial<StationPerformanceRow> = {}): StationPerformanceRow => ({
  rank,
  station_id: code ? `id-${code}` : null,
  code,
  name,
  province_name: code ? 'Lusaka' : null,
  company_name: 'Zambezi Petroleum Ltd',
  masked: !code,
  score,
  metrics: code ? { sales_volume_l: 21000 - rank * 1000, growth_pct: 12.5 - rank } : {},
  scores: {},
  ...extra,
});

const items = [
  row(1, 'LUS-0001', 'Zambezi Cairo Road', 92.4),
  row(2, null, null, 81),
  row(3, 'LUS-0002', 'Zambezi Great East Road', 66.6),
  row(4, 'CEN-0001', 'Zambezi Kabwe North', 40.2),
  row(5, 'SOU-0002', 'Zambezi Choma', 12),
];
const perf = (period = '7d'): StationPerformance => ({
  lens: 'operator',
  period: { key: period, from: '2026-12-10', to: '2026-12-16', days: 7 },
  weights: [
    { metric: 'sales_volume', weight: 0.2 },
    { metric: 'growth', weight: 0.2 },
    { metric: 'stock_accuracy', weight: 0.25 },
  ],
  metrics: [
    { key: 'sales_volume', label: 'Sales volume', unit: 'L', scoring: '' },
    { key: 'growth', label: 'Growth', unit: '%', scoring: '' },
    { key: 'stock_accuracy', label: 'Stock accuracy', unit: '%', scoring: '' },
  ],
  total: items.length,
  items,
  top: items.slice(0, 3),
  bottom: items.slice(3),
});

const overview: DashboardOverview = {
  stations_total: 5,
  stations_online: 5,
  stations_offline: 0,
  sales_today: { volume_l: 1000, amount: 31850, tx_count: 40 },
  by_product: [],
  low_stock_tanks: [],
  open_alerts: { critical: 0, warning: 0 },
};

// Every QueryClient a test creates; cleared after each test so no request or timer leaks into the next one.
const clients: QueryClient[] = [];

async function mount(ui: React.ReactElement, fetchImpl: typeof fetch) {
  const api = new ApiClient({
    getBaseUrl: () => 'http://api.test',
    refreshStore: { get: async () => 'r', set: async () => {}, clear: async () => {} },
    fetchImpl,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } });
  clients.push(qc);
  const view = await render(
    <SettingsProvider initial={{}}>
      <QueryClientProvider client={qc}>
        <ApiProvider client={api} user={{ id: 'u1', email: 'o@x', full_name: 'Zambezi Owner', role: 'owner', company_id: 'c1', province_id: null }}>
          {ui}
        </ApiProvider>
      </QueryClientProvider>
    </SettingsProvider>,
  );
  return Object.assign(view, { qc });
}

function fetchWith(perfFor: (url: URL) => Response) {
  return jest.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input));
    if (url.pathname === '/api/v1/performance/stations') return perfFor(url);
    if (url.pathname === '/api/v1/dashboard/overview') return new Response(JSON.stringify(overview), { status: 200 });
    return new Response(JSON.stringify({ id: 'u1', avatar_version: null }), { status: 200 });
  }) as unknown as jest.Mock & typeof fetch;
}

beforeEach(() => mockPush.mockClear());

afterEach(async () => {
  for (const qc of clients.splice(0)) {
    await qc.cancelQueries();
    qc.clear();
  }
});

describe('Top stations card on Home', () => {
  it('shows the top 3 of the last 7 days and opens the ranking', async () => {
    const f = fetchWith((url) => {
      expect(url.searchParams.get('period')).toBe('7d');
      expect(url.searchParams.get('n')).toBe('3');
      return new Response(JSON.stringify(perf()), { status: 200 });
    });
    await mount(<HomeScreen />, f);
    const card = await screen.findByTestId('top-stations');
    expect(card).toHaveTextContent(/Top stations · 7 days/);
    expect(screen.getByText('All 5 ›')).toBeTruthy();
    expect(screen.getByText('Zambezi Cairo Road')).toBeTruthy();
    expect(screen.getByText('92')).toBeTruthy();
    // a station the manager does not manage is masked
    expect(screen.getByText('Another company station')).toBeTruthy();
    expect(screen.queryByText('Zambezi Kabwe North')).toBeNull();
    await fireEvent.press(card);
    expect(mockPush).toHaveBeenCalledWith('/performance');
  });

  it('stays hidden when the ranking cannot be loaded', async () => {
    const f = fetchWith(() => new Response(JSON.stringify({ error: { code: 'forbidden', message: 'no' } }), { status: 403 }));
    await mount(<HomeScreen />, f);
    expect(await screen.findByText('Sales today')).toBeTruthy();
    await waitFor(() => expect(f.mock.calls.some(([u]) => String(u).includes('/performance/stations'))).toBe(true));
    expect(screen.queryByTestId('top-stations')).toBeNull();
  });
});

describe('PerformanceScreen', () => {
  it('lists every station with score, badges and weights, and switches period', async () => {
    const f = fetchWith((url) => new Response(JSON.stringify(perf(url.searchParams.get('period') ?? '7d')), { status: 200 }));
    const { qc } = await mount(<PerformanceScreen />, f);
    expect(await screen.findByText('Zambezi Choma')).toBeTruthy();
    expect(screen.getByTestId('performance-weights')).toHaveTextContent('Score out of 100: Sales volume 20%, Growth 20%, Stock accuracy 25%.');
    expect(screen.getAllByText('Top 3')).toHaveLength(2); // the masked #2 shows no detail line
    expect(screen.getAllByText('Bottom 3')).toHaveLength(2);
    expect(screen.getByText('20,000 L')).toBeTruthy();
    expect(screen.getByText('+11.5 % vs before')).toBeTruthy();

    await fireEvent.press(screen.getByLabelText('Rank 1, Zambezi Cairo Road, score 92.4'));
    expect(mockPush).toHaveBeenCalledWith('/station/id-LUS-0001');

    await fireEvent.press(screen.getByTestId('period-30d'));
    await waitFor(() =>
      expect(f.mock.calls.some(([u]) => String(u).includes('/performance/stations') && String(u).includes('period=30d'))).toBe(true),
    );
    // wait until the 30-day request has finished and rendered, so nothing is still in flight
    // when the test ends (an unfinished update would overlap the next test's render)
    await waitFor(() => expect(qc.isFetching()).toBe(0));
    expect(screen.getByText('Zambezi Choma')).toBeTruthy();
  });
  it('shows the API error with a retry', async () => {
    const f = fetchWith(() => new Response(JSON.stringify({ error: { code: 'internal', message: 'Database unavailable' } }), { status: 503 }));
    await mount(<PerformanceScreen />, f);
    expect(await screen.findByText('Database unavailable')).toBeTruthy();
    expect(screen.getByText('Try again')).toBeTruthy();
  });

});
