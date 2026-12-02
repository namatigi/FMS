import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import type { Pump, ShiftDetail, Station, User } from '../src/api/types';
import { manualReadings, nozzleRefs } from '../src/lib/shift';
import { ShiftSummary } from '../src/components/ShiftSummary';
import ShiftScreen from '../src/screens/ShiftScreen';
import { SettingsProvider } from '../src/settings/SettingsProvider';

jest.mock('expo-router', () => ({ useRouter: () => ({ push: jest.fn() }), Stack: { Screen: () => null } }));

const mockBiometricAvailable = jest.fn(async () => false);
const mockBiometricPrompt = jest.fn(async (_reason: string) => true);
jest.mock('../src/auth/biometrics', () => ({
  biometricAvailable: () => mockBiometricAvailable(),
  biometricPrompt: (reason: string) => mockBiometricPrompt(reason),
}));
beforeEach(() => {
  mockBiometricAvailable.mockReset().mockResolvedValue(false);
  mockBiometricPrompt.mockReset().mockResolvedValue(true);
});

const operator: User = { id: 'u9', email: 'op@x', full_name: 'Mary Phiri', role: 'operator', company_id: 'c1', province_id: 2 };

const station: Station = {
  id: 's1', code: 'ZMB-001', name: 'Zambezi Lusaka Central', company_id: 'c1', company_name: 'Zambezi', province_id: 2,
  province_name: 'Lusaka', district: null, town: 'Lusaka', latitude: null, longitude: null, status: 'active',
  connectivity: 'online', controller_last_seen_at: new Date().toISOString(),
};

const nz = { configured: true, pts_grade_id: 1, price: 31.85, last_sale_at: null, today_volume_l: 0, today_amount: 0, today_tx: 0, total_amount: null };
const pumps: Pump[] = [
  {
    pump_no: 1, configured: true, status: 'idle', last_sale_at: null, today_volume_l: 0, today_amount: 0, today_tx: 0,
    nozzles: [
      { ...nz, nozzle_no: 1, grade_name: 'Unleaded', product_code: 'PETROL', tank_no: 1, total_volume_l: 1000.25 },
      { ...nz, nozzle_no: 2, grade_name: 'Diesel', product_code: 'DIESEL', tank_no: 2, total_volume_l: 5000 },
    ],
  },
];

function shift(over: Partial<ShiftDetail> = {}): ShiftDetail {
  return {
    id: 7, station_id: 's1', status: 'open', opened_at: '2026-11-29T06:00:00+02:00', opened_by: { id: 'u9', name: 'Mary Phiri' },
    closed_at: null, closed_by: null, cash_declared: null, notes: null,
    readings: { open: [], close: [] },
    summary: {
      nozzles: [
        { pump_no: 1, nozzle_no: 1, product_code: 'PETROL', meter_volume_l: 312.5, recorded_volume_l: 300, recorded_amount: 9555, tx_count: 12, unrecorded_l: 12.5 },
        { pump_no: 1, nozzle_no: 2, product_code: 'DIESEL', meter_volume_l: 100, recorded_volume_l: 100, recorded_amount: 3245, tx_count: 4, unrecorded_l: 0 },
      ],
      totals: { meter_volume_l: 412.5, recorded_volume_l: 400, recorded_amount: 12800, tx_count: 16, unrecorded_l: 12.5 },
      cash_difference: null,
    },
    ...over,
  };
}

type Call = { url: string; method: string; body: unknown };

/** Routes requests by method + path; `current` decides GET /shifts/current. */
function server(opts: {
  current: () => ShiftDetail | null;
  post?: (url: string, body: unknown) => Response;
  pumps?: () => Pump[];
  since?: () => unknown;
  history?: () => unknown[];
}) {
  const calls: Call[] = [];
  const fetchImpl = jest.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input).replace('http://api.test/api/v1', '');
    const method = init?.method ?? 'GET';
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ url, method, body });
    const json = (v: unknown, status = 200) => new Response(JSON.stringify(v), { status });
    if (method !== 'GET') return opts.post ? opts.post(url, body) : json({}, 500);
    if (url.startsWith('/stations?') || url === '/stations') return json({ items: [station], next_cursor: null });
    if (url === '/stations/s1/shifts/current') return json({ shift: opts.current(), since_last_shift: opts.since ? opts.since() : null });
    if (url.startsWith('/stations/s1/shifts')) return json(opts.history ? opts.history() : []);
    if (url === '/stations/s1/pumps') return json(opts.pumps ? opts.pumps() : pumps);
    return json({ error: { code: 'not_found', message: `unexpected ${url}` } }, 404);
  }) as unknown as typeof fetch;
  return { calls, fetchImpl };
}

async function setup(fetchImpl: typeof fetch) {
  const api = new ApiClient({
    getBaseUrl: () => 'http://api.test',
    refreshStore: { get: async () => 'r', set: async () => {}, clear: async () => {} },
    fetchImpl,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false }, mutations: { retry: false } } });
  await render(
    <SettingsProvider initial={{}}>
      <QueryClientProvider client={qc}>
        <ApiProvider client={api} user={operator}>
          <ShiftScreen />
        </ApiProvider>
      </QueryClientProvider>
    </SettingsProvider>,
  );
}

describe('ShiftScreen', () => {
  it('opens a shift sending only the manual readings the operator changed', async () => {
    let current: ShiftDetail | null = null;
    const { calls, fetchImpl } = server({
      current: () => current,
      post: (url) => {
        current = shift();
        return new Response(JSON.stringify(current), { status: url === '/stations/s1/shifts' ? 201 : 500 });
      },
    });
    await setup(fetchImpl);

    expect(await screen.findByText('No open shift')).toBeTruthy();
    await waitFor(() => expect(calls.some((c) => c.url === '/stations/s1/pumps')).toBe(true));
    await fireEvent.press(screen.getByTestId('open-manual-toggle'));
    // Prefilled with the current totalisers
    expect(screen.getByTestId('open-reading-1-1').props.value).toBe('1000.25');
    expect(screen.getByTestId('open-reading-1-2').props.value).toBe('5000');
    expect(screen.getByTestId('open-reading-1-1').props.keyboardType).toBe('decimal-pad');
    await fireEvent.changeText(screen.getByTestId('open-reading-1-1'), '1001.5');
    await fireEvent.changeText(screen.getByTestId('open-notes'), 'Morning shift');
    await fireEvent.press(screen.getByTestId('open-shift-button'));

    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
    const post = calls.find((c) => c.method === 'POST')!;
    expect(post.url).toBe('/stations/s1/shifts');
    expect(post.body).toEqual({
      readings: [{ pump_no: 1, nozzle_no: 1, total_volume_l: 1001.5 }],
      notes: 'Morning shift',
    });
    // The running summary of the newly opened shift replaces the open form
    expect(await screen.findByTestId('open-shift-summary')).toBeTruthy();
    expect(screen.getByTestId('close-shift-bar')).toBeTruthy();
  });

  it('shows the current totaliser on the pump display, fetched fresh when the editor opens', async () => {
    // The cached pump data is older than what the pumps show now: opening the editor refetches.
    let totals = { p1n1: 1000.25, p1n2: 5000 };
    const at = '2026-11-29T08:41:00+02:00';
    const live = (): Pump[] => [
      {
        ...pumps[0],
        nozzles: [
          { ...pumps[0].nozzles[0], total_volume_l: totals.p1n1, last_sale_at: at },
          { ...pumps[0].nozzles[1], total_volume_l: totals.p1n2, last_sale_at: null },
        ],
      },
    ];
    const { calls, fetchImpl } = server({ current: () => null, pumps: live });
    await setup(fetchImpl);
    expect(await screen.findByText('No open shift')).toBeTruthy();
    await waitFor(() => expect(calls.filter((c) => c.url === '/stations/s1/pumps')).toHaveLength(1));

    totals = { p1n1: 1042.75, p1n2: 5000 }; // sales since the cache was filled
    await fireEvent.press(screen.getByTestId('open-manual-toggle'));
    await waitFor(() => expect(calls.filter((c) => c.url === '/stations/s1/pumps')).toHaveLength(2));
    await waitFor(() => expect(screen.getByTestId('open-reading-1-1').props.value).toBe('1042.75'));
    expect(screen.getByTestId('open-reading-1-1-asof').props.children).toMatch(/^Pump display as at \d{2}:\d{2}$/);
    expect(screen.getByTestId('open-reading-1-2-asof').props.children).toBe('No sale reported yet');

    // A field the operator typed in keeps the typed value when newer totalisers arrive.
    await fireEvent.changeText(screen.getByTestId('open-reading-1-2'), '5003');
    expect(screen.getByTestId('open-reading-1-2-asof').props.children).toBe('Entered by you');
  });

  it('opens with automatic readings (empty body) by default', async () => {
    const { calls, fetchImpl } = server({
      current: () => null,
      post: () => new Response(JSON.stringify(shift()), { status: 201 }),
    });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('open-shift-button'));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({});
  });

  it('explains a 409 when another device already opened the shift', async () => {
    let current: ShiftDetail | null = null;
    const { fetchImpl } = server({
      current: () => current,
      post: () => {
        current = shift();
        return new Response(JSON.stringify({ error: { code: 'shift_already_open', message: 'A shift is already open' } }), { status: 409 });
      },
    });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('open-shift-button'));
    expect(await screen.findByTestId('open-shift-summary')).toBeTruthy();
  });

  it('closes the shift from the sheet after password approval and shows the closed summary', async () => {
    let current: ShiftDetail | null = shift();
    const closed = shift({
      status: 'closed',
      closed_at: '2026-11-29T14:00:00+02:00',
      closed_by: { id: 'u9', name: 'Mary Phiri' },
      cash_declared: 12700,
      summary: { ...shift().summary, cash_difference: -100 },
    });
    const { calls, fetchImpl } = server({
      current: () => current,
      post: (url) => {
        current = null;
        return new Response(JSON.stringify(closed), { status: url === '/shifts/7/close' ? 200 : 500 });
      },
    });
    await setup(fetchImpl);

    // Running summary while open: unrecorded litres flagged per nozzle
    expect(await screen.findByTestId('open-shift-summary')).toBeTruthy();
    expect(screen.getByTestId('shift-nozzle-1-1')).toHaveTextContent(/12\.50 L/);

    // The pinned bar shows the expected cash and opens the close sheet
    expect(screen.getByTestId('close-shift-bar')).toHaveTextContent(/K 12,800\.00/);
    expect(screen.queryByTestId('close-shift-form')).toBeNull();
    await fireEvent.press(screen.getByTestId('close-shift-open'));
    expect(screen.getByTestId('close-expected')).toHaveTextContent(/K 12,800\.00/);

    // Cash is required
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    expect(screen.getByText('Enter the cash counted')).toBeTruthy();

    // The difference against the expected cash shows while typing
    await fireEvent.changeText(screen.getByTestId('close-cash'), '12,700');
    expect(screen.getByTestId('close-cash-diff')).toHaveTextContent(/Short K 100.00/);
    await fireEvent.changeText(screen.getByTestId('close-cash'), '12800');
    expect(screen.getByTestId('close-cash-diff')).toHaveTextContent(/Balanced/);
    await fireEvent.changeText(screen.getByTestId('close-cash'), '12,700');

    // K 100 short is above the K 50 threshold: a reason is required
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    expect(screen.queryByTestId('close-confirm')).toBeNull();
    expect(screen.getByText('The takings are short by K 100.00. Explain the difference before closing.')).toBeTruthy();
    await fireEvent.changeText(screen.getByTestId('close-notes'), 'K 100 paid by card');
    // Close without handing over this time
    await fireEvent.press(screen.getByTestId('close-handover-toggle'));

    await fireEvent.press(screen.getByTestId('close-shift-button'));
    expect(screen.getByTestId('close-confirm')).toHaveTextContent(/K 12,700\.00/);
    // No biometrics on this device: password only, and it is required
    expect(screen.queryByTestId('close-approve-biometric')).toBeNull();
    await fireEvent.press(screen.getByTestId('close-approve-password'));
    expect(screen.getByText('Enter your password to approve.')).toBeTruthy();
    expect(calls.some((c) => c.method === 'POST')).toBe(false);

    await fireEvent.changeText(screen.getByTestId('close-password'), 'my-pass');
    await fireEvent.press(screen.getByTestId('close-approve-password'));

    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
    const post = calls.find((c) => c.method === 'POST')!;
    expect(post.url).toBe('/shifts/7/close');
    expect(post.body).toEqual({
      cash_declared: 12700,
      notes: 'K 100 paid by card',
      approval: { method: 'password', password: 'my-pass' },
    });

    const result = await screen.findByTestId('closed-shift-result');
    expect(result).toHaveTextContent(/Shift closed/);
    expect(screen.getByTestId('closed-shift-summary')).toBeTruthy();
    expect(screen.getAllByTestId('shift-meter-l')[0]).toHaveTextContent(/413 L/);
    expect(screen.getAllByTestId('shift-recorded-l')[0]).toHaveTextContent(/400 L/);
    expect(screen.getAllByTestId('shift-unrecorded-l')[0]).toHaveTextContent(/12\.5 L/);
    expect(screen.getAllByTestId('shift-amount')[0]).toHaveTextContent(/K 12,800\.00/);
    expect(screen.getByTestId('shift-cash')).toHaveTextContent(/K 12,700\.00/);
    expect(screen.getByTestId('shift-cash-diff')).toHaveTextContent('Short K 100.00');
    // No shift open any more: the open form is offered again and the close bar is gone
    expect(await screen.findByTestId('open-shift-form')).toBeTruthy();
    expect(screen.queryByTestId('close-shift-bar')).toBeNull();
  });

  it('keeps the approval step open when the password is wrong', async () => {
    const { calls, fetchImpl } = server({
      current: () => shift(),
      post: () =>
        new Response(JSON.stringify({ error: { code: 'approval_failed', message: 'that password is not correct' } }), { status: 400 }),
    });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('close-shift-open'));
    await fireEvent.changeText(screen.getByTestId('close-cash'), '100');
    await fireEvent.changeText(screen.getByTestId('close-notes'), 'float taken to the bank');
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    await fireEvent.changeText(screen.getByTestId('close-password'), 'wrong');
    await fireEvent.press(screen.getByTestId('close-approve-password'));
    expect(await screen.findByText('That password is not correct. Try again.')).toBeTruthy();
    expect(screen.getByTestId('close-confirm')).toBeTruthy();
    expect(screen.getByTestId('close-password').props.value).toBe('');
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1);
  });

  it('closes with biometric approval when the device supports it', async () => {
    mockBiometricAvailable.mockResolvedValue(true);
    mockBiometricPrompt.mockResolvedValue(true);
    let current: ShiftDetail | null = shift();
    const { calls, fetchImpl } = server({
      current: () => current,
      post: () => {
        current = null;
        return new Response(JSON.stringify(shift({ status: 'closed', closed_at: '2026-11-29T14:00:00+02:00', cash_declared: 12800 })), {
          status: 200,
        });
      },
    });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('close-shift-open'));
    await fireEvent.changeText(screen.getByTestId('close-cash'), '12800');
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    await fireEvent.press(await screen.findByTestId('close-approve-biometric'));
    expect(mockBiometricPrompt).toHaveBeenCalledWith('Approve closing the shift');
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ cash_declared: 12800, handover: true, approval: { method: 'biometric' } });
    expect(await screen.findByTestId('closed-shift-result')).toBeTruthy();
  });

  it('does not close when the fingerprint or face is not recognised', async () => {
    mockBiometricAvailable.mockResolvedValue(true);
    mockBiometricPrompt.mockResolvedValue(false);
    const { calls, fetchImpl } = server({ current: () => shift() });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('close-shift-open'));
    await fireEvent.changeText(screen.getByTestId('close-cash'), '100');
    await fireEvent.changeText(screen.getByTestId('close-notes'), 'float taken to the bank');
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    await fireEvent.press(await screen.findByTestId('close-approve-biometric'));
    expect(await screen.findByText('Fingerprint or face not recognised. Use your password instead.')).toBeTruthy();
    expect(calls.some((c) => c.method === 'POST')).toBe(false);
  });

  it('explains a 409 when the shift was already closed elsewhere', async () => {
    let current: ShiftDetail | null = shift();
    const { fetchImpl } = server({
      current: () => current,
      post: () => {
        current = null;
        return new Response(JSON.stringify({ error: { code: 'shift_not_open', message: 'not open' } }), { status: 409 });
      },
    });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('close-shift-open'));
    await fireEvent.changeText(screen.getByTestId('close-cash'), '100');
    await fireEvent.changeText(screen.getByTestId('close-notes'), 'float taken to the bank');
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    await fireEvent.changeText(screen.getByTestId('close-password'), 'my-pass');
    await fireEvent.press(screen.getByTestId('close-approve-password'));
    expect(await screen.findByTestId('open-shift-form')).toBeTruthy();
  });
  it('hands over to the next shift by default and keeps it open', async () => {
    let current: ShiftDetail | null = shift();
    const next = shift({ id: 8, previous_shift_id: 7, gap_before: { previous_shift_id: 7, since: '2026-11-29T14:00:00+02:00', handed_over: true, tx_count: 0, volume_l: 0, amount: 0, meter_volume_l: 0 } });
    const { calls, fetchImpl } = server({
      current: () => current,
      post: () => {
        current = next;
        const closed = shift({ status: 'closed', closed_at: '2026-11-29T14:00:00+02:00', cash_declared: 12800, close_approval: 'password', next_shift: next });
        return new Response(JSON.stringify(closed), { status: 200 });
      },
    });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('close-shift-open'));
    expect(screen.getByTestId('close-handover-toggle').props.accessibilityState).toEqual({ checked: true });
    await fireEvent.changeText(screen.getByTestId('close-cash'), '12800');
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    expect(screen.getByTestId('close-confirm')).toHaveTextContent(/then open the next shift/);
    await fireEvent.changeText(screen.getByTestId('close-password'), 'my-pass');
    await fireEvent.press(screen.getByTestId('close-approve-password'));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
    expect(calls.find((c) => c.method === 'POST')!.body).toMatchObject({ handover: true });
    expect(await screen.findByText('Shift closed and handed over')).toBeTruthy();
    expect(screen.getByTestId('shift-approval')).toHaveTextContent('Approved with password');
    // The next shift is the current one, with the close bar back
    expect(screen.getByTestId('open-shift-summary')).toBeTruthy();
    expect(screen.getByTestId('close-shift-bar')).toBeTruthy();
    expect(screen.getAllByTestId('shift-handed-over').length).toBeGreaterThan(0);
  });

  it('shows a note error from the server and keeps the form', async () => {
    const { fetchImpl } = server({
      current: () => shift(),
      post: () =>
        new Response(JSON.stringify({ error: { code: 'note_required', message: 'the cash is short by K 20.00; add a note explaining it' } }), {
          status: 400,
        }),
    });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('close-shift-open'));
    await fireEvent.changeText(screen.getByTestId('close-cash'), '12800');
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    await fireEvent.changeText(screen.getByTestId('close-password'), 'my-pass');
    await fireEvent.press(screen.getByTestId('close-approve-password'));
    expect(await screen.findByText('The cash is short by K 20.00; add a note explaining it.')).toBeTruthy();
    expect(screen.getByTestId('close-shift-button')).toBeTruthy();
  });

  it('takes mobile money and card off the expected cash', async () => {
    let current: ShiftDetail | null = shift();
    const { calls, fetchImpl } = server({
      current: () => current,
      post: () => {
        current = null;
        return new Response(JSON.stringify(shift({ status: 'closed', closed_at: '2026-11-29T14:00:00+02:00', cash_declared: 9800 })), {
          status: 200,
        });
      },
    });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('close-shift-open'));
    // K 12,800 of sales; K 2,000 mobile money and K 1,000 card leave K 9,800 expected in the drawer
    await fireEvent.changeText(screen.getByTestId('close-momo'), '2000');
    await fireEvent.changeText(screen.getByTestId('close-card'), '1,000');
    expect(screen.getByTestId('close-expected')).toHaveTextContent(/K 9,800\.00/);
    await fireEvent.changeText(screen.getByTestId('close-cash'), '9800');
    expect(screen.getByTestId('close-cash-diff')).toHaveTextContent(/Balanced/);
    await fireEvent.press(screen.getByTestId('close-handover-toggle'));
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    expect(screen.getByTestId('close-confirm')).toHaveTextContent(/K 2,000\.00 mobile money/);
    expect(screen.getByTestId('close-confirm')).toHaveTextContent(/K 1,000\.00 card/);
    await fireEvent.changeText(screen.getByTestId('close-password'), 'my-pass');
    await fireEvent.press(screen.getByTestId('close-approve-password'));
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true));
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      cash_declared: 9800,
      mobile_money_declared: 2000,
      card_declared: 1000,
      approval: { method: 'password', password: 'my-pass' },
    });
  });

  it('rejects a mobile money amount that is not a number', async () => {
    const { calls, fetchImpl } = server({ current: () => shift() });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('close-shift-open'));
    await fireEvent.changeText(screen.getByTestId('close-momo'), 'abc');
    await fireEvent.changeText(screen.getByTestId('close-cash'), '12800');
    await fireEvent.press(screen.getByTestId('close-shift-button'));
    expect(screen.getByTestId('close-noncash-error')).toBeTruthy();
    expect(screen.queryByTestId('close-confirm')).toBeNull();
    expect(calls.some((c) => c.method === 'POST')).toBe(false);
  });

  it('warns about sales made since the last shift closed', async () => {
    const { fetchImpl } = server({
      current: () => null,
      since: () => ({ last_shift_id: 6, since: '2026-11-29T09:25:00+02:00', tx_count: 3, volume_l: 141.6, amount: 4510.5 }),
    });
    await setup(fetchImpl);
    const warn = await screen.findByTestId('since-last-shift');
    expect(warn).toHaveTextContent(/3 sales with no shift open/);
    expect(warn).toHaveTextContent(/141\.60 L \(K 4,510\.50\)/);
  });
});

describe('ShiftSummary readings', () => {
  const rd = (pump_no: number, nozzle_no: number, total_volume_l: number, source: 'auto' | 'manual') => ({
    pump_no, nozzle_no, product_code: null, total_volume_l, total_amount: null, source,
  });

  it("shows each nozzle's opening and closing totaliser and where it came from", async () => {
    const closed = shift({
      status: 'closed', closed_at: '2026-11-29T14:00:00+02:00', closed_by: { id: 'u9', name: 'Mary Phiri' }, cash_declared: 12800,
      readings: {
        open: [rd(1, 1, 1000.25, 'auto'), rd(1, 2, 5000, 'manual')],
        close: [rd(1, 1, 1312.75, 'manual'), rd(1, 2, 5100, 'auto')],
      },
    });
    await render(<SettingsProvider initial={{}}><ShiftSummary shift={closed} /></SettingsProvider>);
    expect(screen.getByTestId('shift-nozzle-1-1-open')).toHaveTextContent(/1,000\.25 L.*from last sale/);
    expect(screen.getByTestId('shift-nozzle-1-1-close')).toHaveTextContent(/1,312\.75 L.*entered from pump display/);
    expect(screen.getByTestId('shift-nozzle-1-2-open')).toHaveTextContent(/5,000\.00 L.*entered from pump display/);
    expect(screen.getByTestId('shift-nozzle-1-2-close')).toHaveTextContent(/5,100\.00 L.*from last sale/);
  });

  it('says the closing reading is pending while the shift is open', async () => {
    await render(
      <SettingsProvider initial={{}}><ShiftSummary shift={shift({ readings: { open: [rd(1, 1, 1000.25, 'auto')], close: [] } })} /></SettingsProvider>,
    );
    expect(screen.getByTestId('shift-nozzle-1-1-open')).toHaveTextContent(/1,000\.25 L/);
    expect(screen.getByTestId('shift-nozzle-1-1-close')).toHaveTextContent(/shift still open/);
  });
});

describe('ShiftSummary gap and approval', () => {
  it('flags fuel sold while no shift was open before this one', async () => {
    const s = shift({ gap_before: { previous_shift_id: 6, since: '2026-11-29T08:28:00+02:00', handed_over: false, tx_count: 2, volume_l: 133.6, amount: 4253.2, meter_volume_l: 141.6 } });
    await render(<SettingsProvider initial={{}}><ShiftSummary shift={s} /></SettingsProvider>);
    const gap = screen.getByTestId('shift-gap-before');
    expect(gap).toHaveTextContent(/Fuel sold with no shift open/);
    expect(gap).toHaveTextContent(/141\.60 L in 2 sales \(K 4,253\.20\)/);
  });

  it('says nothing when there was no gap, and shows how a closed shift was approved', async () => {
    const s = shift({
      status: 'closed', closed_at: '2026-11-29T14:00:00+02:00', cash_declared: 12800, close_approval: 'biometric',
      gap_before: { previous_shift_id: 6, since: '2026-11-29T08:28:00+02:00', handed_over: false, tx_count: 0, volume_l: 0, amount: 0, meter_volume_l: 0 },
    });
    await render(<SettingsProvider initial={{}}><ShiftSummary shift={s} /></SettingsProvider>);
    expect(screen.queryByTestId('shift-gap-before')).toBeNull();
    expect(screen.getByTestId('shift-approval')).toHaveTextContent('Approved with fingerprint or face');
  });
});

describe('ShiftSummary idle nozzles', () => {
  const idleNozzle = { pump_no: 2, nozzle_no: 1, product_code: 'PETROL', meter_volume_l: 0, recorded_volume_l: 0, recorded_amount: 0, tx_count: 0, unrecorded_l: 0 };

  it('folds nozzles with no sales into one row that expands', async () => {
    const s = shift({ summary: { ...shift().summary, nozzles: [...shift().summary.nozzles, idleNozzle] } });
    await render(<SettingsProvider initial={{}}><ShiftSummary shift={s} /></SettingsProvider>);
    expect(screen.getByTestId('shift-nozzle-1-1')).toBeTruthy();
    expect(screen.queryByTestId('shift-nozzle-2-1')).toBeNull();
    expect(screen.getByTestId('shift-idle-toggle')).toHaveTextContent(/1 nozzle with no sales/);
    await fireEvent.press(screen.getByTestId('shift-idle-toggle'));
    expect(screen.getByTestId('shift-nozzle-2-1')).toBeTruthy();
    expect(screen.getByTestId('shift-idle-toggle')).toHaveTextContent(/Hide/);
  });

  it('says nothing was dispensed when every nozzle is idle', async () => {
    const s = shift({ summary: { ...shift().summary, nozzles: [idleNozzle] } });
    await render(<SettingsProvider initial={{}}><ShiftSummary shift={s} /></SettingsProvider>);
    expect(screen.getByTestId('shift-no-activity')).toHaveTextContent('No fuel dispensed yet.');
    expect(screen.getByTestId('shift-idle-toggle')).toBeTruthy();
  });
});

describe('manual shift readings', () => {
  const refs = nozzleRefs(pumps, (c) => c ?? '');
  it('marks closed shifts in the history as short, over or balanced, with an icon as well as a colour', async () => {
    const row = (id: number, diff: number | null, status = 'closed') => ({
      id, station_id: 's1', status, opened_at: '2026-11-28T06:00:00+02:00', opened_by_name: 'Mary Phiri',
      closed_at: status === 'closed' ? '2026-11-28T14:00:00+02:00' : null, closed_by_name: 'Mary Phiri',
      cash_declared: 1000, recorded_amount: 1120, cash_difference: diff,
    });
    const { fetchImpl } = server({ current: () => null, history: () => [row(1, -120), row(2, 35.5), row(3, 0), row(4, null, 'open')] });
    await setup(fetchImpl);
    expect(await screen.findByTestId('shift-row-1-result')).toHaveTextContent('▼ SHORT K 120.00');
    expect(screen.getByTestId('shift-row-2-result')).toHaveTextContent('▲ OVER K 35.50');
    expect(screen.getByTestId('shift-row-3-result')).toHaveTextContent('✓ BALANCED');
    expect(screen.queryByTestId('shift-row-4-result')).toBeNull(); // still open: nothing to judge yet
  });

  it('speeds up reading entry: Next moves on, a changed nozzle can go back to the pump value', async () => {
    const { fetchImpl } = server({ current: () => null });
    await setup(fetchImpl);
    expect(await screen.findByText('No open shift')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('open-manual-toggle'));
    await waitFor(() => expect(screen.getByTestId('open-reading-1-1').props.value).toBe('1000.25'));
    const first = await screen.findByTestId('open-reading-1-1');
    expect(first.props.selectTextOnFocus).toBe(true);
    expect(first.props.returnKeyType).toBe('next');
    expect(screen.getByTestId('open-reading-1-2').props.returnKeyType).toBe('done');
    expect(screen.getByTestId('open-readings-progress')).toHaveTextContent('All 2 nozzles as reported by the pumps');

    await fireEvent.changeText(first, '1010');
    expect(screen.getByTestId('open-readings-progress')).toHaveTextContent('1 of 2 nozzles changed by you');
    await fireEvent.press(screen.getByTestId('open-reading-1-1-reset'));
    expect(screen.getByTestId('open-reading-1-1').props.value).toBe('1000.25');
    expect(screen.queryByTestId('open-reading-1-1-reset')).toBeNull();
  });

  it('offers the mobile money and card totals tagged on sales during the shift', async () => {
    const open = shift();
    open.summary.payments = {
      cash: null, mobile_money: 0, card: 0, total_declared: null, expected_cash: 12800, recorded_amount: 12800, difference: null,
      tagged: { cash: 300, mobile_money: 1500, card: 250.5, tx_count: 6 },
    };
    const { fetchImpl } = server({ current: () => open });
    await setup(fetchImpl);
    await fireEvent.press(await screen.findByTestId('close-shift-open'));
    expect(screen.getByTestId('close-tagged')).toHaveTextContent('Tagged in the app: mobile money K 1,500.00 · card K 250.50');
    // nothing declared yet: below what was tagged, so the owner would be alerted
    expect(screen.getByTestId('close-undeclared-warning')).toHaveTextContent(
      '⚠ Less than tagged: mobile money K 1,500.00 and card K 250.50. If you close like this, the owner is alerted.',
    );
    await fireEvent.changeText(screen.getByTestId('close-momo'), '1200');
    expect(screen.getByTestId('close-undeclared-warning')).toHaveTextContent(/mobile money K 300\.00 and card K 250\.50/);
    await fireEvent.press(screen.getByTestId('close-use-tagged'));
    expect(screen.queryByTestId('close-undeclared-warning')).toBeNull();
    expect(screen.getByTestId('close-momo').props.value).toBe('1500.00');
    expect(screen.getByTestId('close-card').props.value).toBe('250.50');
    expect(screen.getByTestId('close-expected')).toHaveTextContent(/K 11,049\.50/);
  });

  it('omits unchanged and cleared nozzles and rejects non-numbers', () => {
    expect(manualReadings(refs, { '1-1': '1000.25', '1-2': '' }).readings).toEqual([]);
    expect(manualReadings(refs, { '1-1': '1000.25', '1-2': '5010' }).readings).toEqual([
      { pump_no: 1, nozzle_no: 2, total_volume_l: 5010 },
    ]);
    expect(manualReadings(refs, { '1-1': 'abc' }).errors['1-1']).toMatch(/Enter the litres/);
  });
});

describe('ShiftSummary meters that went backwards', () => {
  it('flags the nozzle and says the totals leave it out, instead of "all fuel recorded"', async () => {
    const reset = { pump_no: 2, nozzle_no: 1, product_code: 'PETROL', meter_volume_l: null, recorded_volume_l: 40, recorded_amount: 1274, tx_count: 2, unrecorded_l: null, meter_reset: true };
    const s = shift({
      summary: {
        ...shift().summary,
        nozzles: [shift().summary.nozzles[1], reset],
        totals: { meter_volume_l: 100, recorded_volume_l: 140, recorded_amount: 4519, tx_count: 6, unrecorded_l: 0, meter_resets: 1 },
      },
    });
    await render(<SettingsProvider initial={{}}><ShiftSummary shift={s} /></SettingsProvider>);
    expect(screen.getByTestId('shift-nozzle-2-1-meter-reset')).toHaveTextContent(/Meter went backwards/);
    const total = screen.getAllByTestId('shift-unrecorded-l')[0];
    expect(total).toHaveTextContent(/1 meter went backwards, not counted/);
    expect(total).not.toHaveTextContent(/all fuel recorded/);
  });
});
