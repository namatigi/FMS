import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderRouter, screen } from 'expo-router/testing-library';
import React from 'react';
import { Text } from 'react-native';
import { ApiProvider, visibleTabs } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import type { User, UserRole } from '../src/api/types';
import TabsLayout from '../src/app/(app)/(tabs)/_layout';
import { SettingsProvider } from '../src/settings/SettingsProvider';

// Icon fonts need expo-asset, which is not installed for tests.
jest.mock('@expo/vector-icons/Ionicons', () => ({ __esModule: true, default: () => null }));

const user = (role: UserRole): User => ({ id: 'u', email: 'u@x', full_name: 'U', role, company_id: 'c1', province_id: null });

describe('visibleTabs', () => {
  it('gives operators Forecourt, Shift, Deliveries, Alerts and Settings', () => {
    const v = visibleTabs(user('operator'));
    expect(Object.entries(v).filter(([, on]) => on).map(([k]) => k)).toEqual(['index', 'shift', 'deliveries', 'alerts', 'settings']);
  });

  it('keeps the owner and manager tabs unchanged', () => {
    const on = (r: UserRole) => Object.entries(visibleTabs(user(r))).filter(([, x]) => x).map(([k]) => k);
    expect(on('owner')).toEqual(['index', 'stations', 'alerts', 'prices', 'settings']);
    expect(on('manager')).toEqual(['index', 'stations', 'alerts', 'settings']);
  });
});

describe('tab bar', () => {
  async function renderTabs(role: UserRole) {
    const api = new ApiClient({
      getBaseUrl: () => 'http://api.test',
      refreshStore: { get: async () => 'r', set: async () => {}, clear: async () => {} },
      fetchImpl: (async () => new Response(JSON.stringify({ error: { code: 'x', message: 'x' } }), { status: 503 })) as unknown as typeof fetch,
    });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } });
    const stub = (name: string) =>
      function Stub() {
        return <Text>{`screen:${name}`}</Text>;
      };
    function Wrapper({ children }: { children: React.ReactNode }) {
      return (
        <SettingsProvider initial={{}}>
          <QueryClientProvider client={qc}>
            <ApiProvider client={api} user={user(role)}>
              {children}
            </ApiProvider>
          </QueryClientProvider>
        </SettingsProvider>
      );
    }
    await renderRouter(
      {
        '(tabs)/_layout': TabsLayout,
        '(tabs)/index': stub('index'),
        '(tabs)/stations': stub('stations'),
        '(tabs)/shift': stub('shift'),
        '(tabs)/deliveries': stub('deliveries'),
        '(tabs)/alerts': stub('alerts'),
        '(tabs)/prices': stub('prices'),
        '(tabs)/settings': stub('settings'),
      },
      { initialUrl: '/', wrapper: Wrapper },
    );
  }

  const tabLabels = () =>
    screen
      .getAllByRole('button')
      .map((b) => (b.props.accessibilityLabel as string | undefined) ?? '')
      .filter(Boolean);

  it('shows the station-level tabs to an operator', async () => {
    await renderTabs('operator');
    const labels = tabLabels().join(' | ');
    for (const l of ['Forecourt', 'Shift', 'Deliveries', 'Alerts', 'Settings']) expect(labels).toContain(l);
    for (const l of ['Home', 'Stations', 'Prices']) expect(labels).not.toContain(l);
  });

  it('shows the company tabs to an owner', async () => {
    await renderTabs('owner');
    const labels = tabLabels().join(' | ');
    for (const l of ['Home', 'Stations', 'Alerts', 'Prices', 'Settings']) expect(labels).toContain(l);
    for (const l of ['Forecourt', 'Shift', 'Deliveries']) expect(labels).not.toContain(l);
  });
});
