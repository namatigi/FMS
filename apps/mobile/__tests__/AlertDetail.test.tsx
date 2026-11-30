import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react-native';
import type * as Notifications from 'expo-notifications';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import type { Alert } from '../src/api/types';
import { routeForNotification } from '../src/notifications/push';
import { AlertDetailScreen } from '../src/screens/AlertsScreen';
import { SettingsProvider } from '../src/settings/SettingsProvider';

jest.mock('expo-router', () => ({ useRouter: () => ({ push: jest.fn() }), Stack: { Screen: () => null } }));

const alert: Alert = {
  id: 4242,
  station_id: 's1',
  station_code: 'LUS-0001',
  station_name: 'Zambezi Cairo Road',
  province_id: 5,
  occurred_at: '2026-11-29T08:00:00Z',
  device_type: 'tank',
  device_no: 2,
  code: 'TankLeakage',
  severity: 'critical',
  message: 'Level dropped 40 L in 10 min with no sales',
  data: null,
  acknowledged_at: null,
  acknowledged_by: null,
  received_at: '2026-11-29T08:00:01Z',
  status: 'open',
} as Alert;

function setup(fetchImpl: typeof fetch, id = '4242') {
  const api = new ApiClient({
    getBaseUrl: () => 'http://api.test',
    refreshStore: { get: async () => 'r', set: async () => {}, clear: async () => {} },
    fetchImpl,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { refetchInterval: false } } });
  return render(
    <SettingsProvider initial={{}}>
      <QueryClientProvider client={qc}>
        <ApiProvider client={api} user={{ id: 'u1', email: 'm@x', full_name: 'Manager', role: 'manager', company_id: 'c1', province_id: null }}>
          <AlertDetailScreen id={id} />
        </ApiProvider>
      </QueryClientProvider>
    </SettingsProvider>,
  );
}

describe('AlertDetailScreen', () => {
  it('loads the alert by id, even when it is not in any list', async () => {
    const urls: string[] = [];
    const fetchMock = jest.fn(async (url: RequestInfo | URL) => {
      urls.push(String(url));
      return new Response(JSON.stringify(alert), { status: 200 });
    }) as unknown as typeof fetch;
    await setup(fetchMock);
    expect(await screen.findByText('Level dropped 40 L in 10 min with no sales')).toBeTruthy();
    expect(screen.getByText('Zambezi Cairo Road')).toBeTruthy();
    expect(urls).toEqual(['http://api.test/api/v1/alerts/4242']);
  });

  it('says the alert was not found instead of loading forever', async () => {
    const fetchMock = jest.fn(
      async () => new Response(JSON.stringify({ error: { code: 'not_found', message: 'alert not found' } }), { status: 404 }),
    ) as unknown as typeof fetch;
    await setup(fetchMock, '999');
    expect(await screen.findByText(/Alert not found/)).toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(1); // a 404 is not retried
  });
});

describe('routeForNotification', () => {
  const tapped = (data: Record<string, unknown>) => ({ request: { content: { data } } }) as unknown as Notifications.Notification;

  it('opens the alert, or Home for the daily summary', () => {
    expect(routeForNotification(tapped({ type: 'alert', alert_id: 77, station_id: 's1' }))).toBe('/alert/77');
    expect(routeForNotification(tapped({ type: 'daily_summary', date: '2026-11-29' }))).toBe('/');
    expect(routeForNotification(tapped({ type: 'alert', alert_id: null }))).toBeNull();
  });
});
