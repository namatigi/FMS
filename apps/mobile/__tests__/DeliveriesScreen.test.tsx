import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import type { Delivery, Station } from '../src/api/types';
import DeliveriesScreen, { deliveryPatch } from '../src/screens/DeliveriesScreen';
import { SettingsProvider } from '../src/settings/SettingsProvider';

jest.mock('expo-router', () => ({ useRouter: () => ({ push: jest.fn() }) }));

const station: Station = {
  id: 's1', code: 'ZMB-001', name: 'Zambezi Lusaka Central', company_id: 'c1', company_name: 'Zambezi', province_id: 2,
  province_name: 'Lusaka', district: null, town: 'Lusaka', latitude: null, longitude: null, status: 'active',
  connectivity: 'degraded', controller_last_seen_at: null,
};

const delivery: Delivery = {
  id: 41, tank_no: 2, product_code: 'DIESEL', started_at: '2026-11-28T09:00:00Z', ended_at: '2026-11-28T09:40:00Z',
  start_volume_l: 4000, end_volume_l: 18920, received_volume_l: 14920,
  delivery_note_no: null, supplier: null, invoiced_volume_l: null,
};

describe('DeliveriesScreen', () => {
  it('records delivery paperwork with PATCH and flags a received vs invoiced difference over 50 L', async () => {
    const calls: { url: string; method: string; body: unknown }[] = [];
    let current: Delivery = { ...delivery };
    const fetchImpl = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input).replace('http://api.test/api/v1', '');
      const method = init?.method ?? 'GET';
      const body = init?.body ? JSON.parse(String(init.body)) : undefined;
      calls.push({ url, method, body });
      const json = (v: unknown) => new Response(JSON.stringify(v), { status: 200 });
      if (method === 'PATCH') {
        current = { ...current, ...body };
        const { start_volume_l: _s, end_volume_l: _e, ...rest } = current; // server omits these
        return json({ ...rest, station_id: 's1' });
      }
      if (url.startsWith('/stations/s1/deliveries')) return json({ items: [current], next_cursor: null });
      if (url.startsWith('/stations')) return json({ items: [station], next_cursor: null });
      return new Response('{}', { status: 404 });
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
          <ApiProvider client={api} user={{ id: 'u9', email: 'op@x', full_name: 'Op', role: 'operator', company_id: 'c1', province_id: 2 }}>
            <DeliveriesScreen />
          </ApiProvider>
        </QueryClientProvider>
      </SettingsProvider>,
    );

    expect(await screen.findByTestId('delivery-41')).toHaveTextContent(/Tank 2 · Diesel/);
    expect(screen.getByTestId('delivery-41-received')).toHaveTextContent('14,920 L');
    expect(screen.getByText('No invoice recorded yet.')).toBeTruthy();

    await fireEvent.press(screen.getByTestId('delivery-41-edit'));
    await fireEvent.changeText(screen.getByTestId('delivery-41-note'), 'DN-7781');
    await fireEvent.changeText(screen.getByTestId('delivery-41-supplier'), 'Puma Energy');
    expect(screen.getByTestId('delivery-41-invoiced').props.keyboardType).toBe('decimal-pad');
    await fireEvent.changeText(screen.getByTestId('delivery-41-invoiced'), '15000');
    await fireEvent.press(screen.getByTestId('delivery-41-save'));

    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true));
    const patch = calls.find((c) => c.method === 'PATCH')!;
    expect(patch.url).toBe('/deliveries/41');
    expect(patch.body).toEqual({ delivery_note_no: 'DN-7781', supplier: 'Puma Energy', invoiced_volume_l: 15000 });

    // After saving: received (start/end volumes kept from the list) vs invoiced, flagged (> 50 L)
    expect(await screen.findByText('PAPERWORK SAVED')).toBeTruthy();
    await waitFor(() =>
      expect(screen.getByTestId('delivery-41-diff')).toHaveTextContent('Invoiced 15,000 L · difference -80 L — check with the supplier'),
    );
    expect(screen.getByTestId('delivery-41')).toHaveTextContent(/Puma Energy · note DN-7781/);
  });

  it('builds a patch of only the changed fields', () => {
    const d = { delivery_note_no: 'DN-1', supplier: 'Puma', invoiced_volume_l: 1000 };
    expect(deliveryPatch(d, { note: 'DN-1', supplier: '', invoiced: '1000' })).toEqual({ body: { supplier: null }, error: null });
    expect(deliveryPatch(d, { note: 'DN-1', supplier: 'Puma', invoiced: '10x' }).error).toMatch(/number/);
  });
});
