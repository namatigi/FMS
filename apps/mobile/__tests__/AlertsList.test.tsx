import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import { alertsIn } from '../src/api/queries';
import type { Alert } from '../src/api/types';
import AlertsScreen from '../src/screens/AlertsScreen';
import { SettingsProvider } from '../src/settings/SettingsProvider';

jest.mock('expo-router', () => ({ useRouter: () => ({ push: jest.fn() }), Stack: { Screen: () => null } }));

const alert = (id: number, severity: Alert['severity'], minutesAgo: number): Alert =>
  ({
    id,
    station_id: 's1',
    station_name: 'Zambezi Cairo Road',
    occurred_at: new Date(Date.now() - minutesAgo * 60_000).toISOString(),
    device_type: 'pump',
    device_no: 1,
    code: 'PumpOffline',
    severity,
    message: `alert ${id}`,
    data: null,
    acknowledged_at: null,
    status: 'open',
  }) as unknown as Alert;

function setup(fetchImpl: typeof fetch) {
  const api = new ApiClient({
    getBaseUrl: () => 'http://api.test',
    refreshStore: { get: async () => 'r', set: async () => {}, clear: async () => {} },
    fetchImpl,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { refetchInterval: false, retry: false } } });
  const view = render(
    <SettingsProvider initial={{}}>
      <QueryClientProvider client={qc}>
        <ApiProvider client={api} user={{ id: 'u1', email: 'o@x', full_name: 'Owner', role: 'owner', company_id: 'c1', province_id: null }}>
          <AlertsScreen />
        </ApiProvider>
      </QueryClientProvider>
    </SettingsProvider>,
  );
  return { view, qc };
}

describe('AlertsScreen', () => {
  it('loads older alerts page by page as the list scrolls', async () => {
    const urls: string[] = [];
    const fetchMock = jest.fn(async (url: RequestInfo | URL) => {
      const u = new URL(String(url));
      urls.push(u.search);
      const body = u.searchParams.get('cursor')
        ? { items: [alert(3, 'critical', 300)], next_cursor: null }
        : { items: [alert(1, 'warning', 1), alert(2, 'info', 2)], next_cursor: 'older' };
      return new Response(JSON.stringify(body), { status: 200 });
    }) as unknown as typeof fetch;
    const { view } = setup(fetchMock);
    await view;
    expect(await screen.findByTestId('alerts-footer')).toHaveTextContent('2 newest loaded · scroll for older');
    expect(urls[0]).toContain('limit=100');

    await act(async () => {
      fireEvent(screen.getByTestId('alerts-list'), 'onEndReached');
    });
    expect(await screen.findByText('All 3 open alerts')).toBeTruthy();
    expect(urls.some((s) => s.includes('cursor=older'))).toBe(true);
    // the older critical alert is now listed, first (most severe first)
    expect(screen.getAllByText(/^alert \d$/).map((e) => e.props.children)).toEqual(['alert 3', 'alert 1', 'alert 2']);
  });

  it('reads alerts from both the paged cache and an older array cache', () => {
    const a = alert(1, 'info', 1);
    expect(alertsIn([a])).toEqual([a]);
    expect(alertsIn({ pages: [{ items: [a], next_cursor: null }], pageParams: [undefined] })).toEqual([a]);
    expect(alertsIn(undefined)).toEqual([]);
  });
});
