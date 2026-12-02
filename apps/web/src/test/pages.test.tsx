import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setupServer } from 'msw/node';
import { http, HttpResponse } from 'msw';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { handlers } from '../mocks/handlers';
import { AuthProvider } from '../auth/AuthContext';
import { tokenStore } from '../auth/tokenStore';
import { api } from '../api/endpoints';
import Dashboard from '../pages/owner/Dashboard';
import Login from '../pages/Login';
import Compliance from '../pages/erb/Compliance';
import Provinces, { ProvinceDetail } from '../pages/erb/Provinces';
import PumpsTab from '../pages/station/PumpsTab';
import ShiftsTab from '../pages/station/ShiftsTab';
import Receipts from '../pages/zra/Receipts';
import App from '../App';

// Leaflet needs real SVG/layout, which jsdom lacks: render the province map as a list of its props.
vi.mock('../components/ProvinceMap', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../components/ProvinceMap')>();
  return {
    ...actual,
    default: ({ provinces, focusId, stations }: { provinces: { province_id: number }[]; focusId?: number; stations?: { code: string }[] }) => (
      <div role="img" aria-label={focusId == null ? 'Map of Zambia by province' : 'Province map'}>
        {provinces.length} provinces{focusId != null ? `, focus ${focusId}` : ''}{stations ? `, stations ${stations.map((s) => s.code).join(' ')}` : ''}
      </div>
    ),
  };
});

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
afterAll(() => server.close());
afterEach(() => tokenStore.clear());

function wrap(ui: ReactNode, path = '/') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>{ui}</AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function loginAs(email: string) {
  tokenStore.setSession(await api.login(email, 'ChangeMe123!'));
}

describe('pages with MSW mocks', () => {
  it('owner dashboard renders KPIs and sales by product', async () => {
    await loginAs('owner@zambezi.local');
    wrap(<Dashboard />);
    expect(await screen.findByText('Sales today (amount)')).toBeInTheDocument();
    expect(screen.getByText('Stations online')).toBeInTheDocument();
    // owner sees only Zambezi stations (5 in fixtures)
    expect(screen.getByText(/\/ 5$/)).toBeInTheDocument();
    const table = screen.getByRole('table', { name: 'Sales today by product' });
    expect(within(table).getByText('Petrol')).toBeInTheDocument();
    expect(within(table).getAllByText(/^K [\d,]+\.\d{2}$/).length).toBeGreaterThan(0);
  });

  it('login page signs in and routes the ERB provincial user to the regulator portal', async () => {
    wrap(
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="/*" element={<App />} />
      </Routes>,
      '/login',
    );
    await userEvent.type(screen.getByLabelText('Email'), 'erb.cop@erb.local');
    await userEvent.type(screen.getByLabelText('Password'), 'ChangeMe123!');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByRole('heading', { name: 'Copperbelt overview' }, { timeout: 5000 })).toBeInTheDocument();
  });

  it('shows an error for wrong credentials', async () => {
    wrap(<Login />, '/login');
    await userEvent.type(screen.getByLabelText('Email'), 'owner@zambezi.local');
    await userEvent.type(screen.getByLabelText('Password'), 'wrong');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect email or password');
  });

  it('asks for a TOTP code when the API answers mfa_required', async () => {
    let sentTotp: string | undefined;
    server.use(
      http.post('*/api/v1/auth/login', async ({ request }) => {
        const b = (await request.json()) as { totp_code?: string };
        sentTotp = b.totp_code;
        if (!b.totp_code) return HttpResponse.json({ error: { code: 'mfa_required', message: 'TOTP code required' } }, { status: 401 });
        return HttpResponse.json({ error: { code: 'invalid_mfa_code', message: 'invalid TOTP code' } }, { status: 401 });
      }),
    );
    wrap(<Login />, '/login');
    await userEvent.type(screen.getByLabelText('Email'), 'erb@erb.local');
    await userEvent.type(screen.getByLabelText('Password'), 'ChangeMe123!');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));
    const totp = await screen.findByLabelText('Authentication code');
    await userEvent.type(totp, '654321');
    await userEvent.click(screen.getByRole('button', { name: /sign in/i }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Incorrect authentication code');
    expect(sentTotp).toBe('654321');
    server.resetHandlers();
  });

  it('compliance shows the full count of each list and says when a list is cut', async () => {
    let overviewLimit: string | null = null;
    server.use(
      http.get('*/api/v1/regulator/compliance', ({ request }) => {
        overviewLimit = new URL(request.url).searchParams.get('limit');
        const row = { station_id: 's1', code: 'COP-1006', name: 'Kitwe Station 6', business_date: '2026-12-02', kind: 'totalizer', alert_id: 37311 };
        return HttpResponse.json({
          price_violations: [],
          offline_stations: [],
          variance_anomalies: [row],
          fiscal_failures: [],
          counts: { price_violations: 0, offline_stations: 0, variance_anomalies: 6700, fiscal_failures: 0 },
        });
      }),
    );
    try {
      await loginAs('erb@erb.local');
      wrap(<Compliance />);
      expect(await screen.findByTestId('compliance-shown-variance_anomalies')).toHaveTextContent('Showing the first 1 of 6,700');
      expect(screen.getByText('6,700')).toBeInTheDocument();
      expect(screen.getByText('37311')).toBeInTheDocument(); // an alert id, not "37,311"
      expect(overviewLimit).toBeNull(); // the compliance page takes the default (200 per list)
    } finally {
      server.resetHandlers();
    }
  });

  it('erb_provincial compliance hides the province selector', async () => {
    await loginAs('erb.cop@erb.local');
    wrap(<Compliance />);
    expect(await screen.findByText('Price violations')).toBeInTheDocument();
    expect(screen.getByText('Province: Copperbelt')).toBeInTheDocument();
    expect(screen.queryByLabelText('Province')).not.toBeInTheDocument();
    // Copperbelt fixture has an offline station (Ndola)
    const offline = screen.getByRole('table', { name: 'Offline stations' });
    expect(within(offline).getByText('Copper Fuels Ndola Broadway')).toBeInTheDocument();
  });

  it('province stations link code and name to the station page', async () => {
    await loginAs('erb@erb.local');
    wrap(
      <Routes>
        <Route path="/erb/provinces/:id" element={<ProvinceDetail />} />
      </Routes>,
      '/erb/provinces/2',
    );
    const table = await screen.findByRole('table', { name: 'Stations in Copperbelt' });
    const code = within(table).getByRole('link', { name: 'COP-0002' });
    const name = within(table).getByRole('link', { name: 'Copper Fuels Ndola Broadway' });
    expect(code.getAttribute('href')).toMatch(/^\/stations\/[^/]+$/);
    expect(name.getAttribute('href')).toBe(code.getAttribute('href'));
  });

  it('pumps tab shows each pump with its number and nozzle totalizers', async () => {
    await loginAs('owner@zambezi.local');
    const stations = await api.stations();
    wrap(<PumpsTab stationId={stations[0].id} refetchInterval={0} />);
    const pump1 = await screen.findByRole('article', { name: 'Pump 1' });
    expect(within(pump1).getByText('Idle')).toBeInTheDocument();
    expect(within(await screen.findByRole('article', { name: 'Pump 2' })).getByText('Offline')).toBeInTheDocument();
    expect(within(pump1).getByRole('img', { name: /Pump 1 with \d nozzles?/ })).toBeInTheDocument();
    const totals = within(pump1).getByRole('table', { name: 'Pump 1 totalizers' });
    expect(within(totals).getByText('Volume totalizer')).toBeInTheDocument();
    expect(within(totals).getAllByText(/^[\d,]+\.\d{2} L$/).length).toBeGreaterThan(0);
    expect(within(totals).getAllByText(/^K [\d,]+\.\d{2}$/).length).toBeGreaterThan(0);
  });

  it('shifts tab shows takings by payment type, results and shifts that need attention', async () => {
    await loginAs('owner@zambezi.local');
    const stations = await api.stations();
    wrap(<ShiftsTab stationId={stations[0].id} />);
    const table = await screen.findByRole('table', { name: 'Shifts' });
    // short by K 200 with a reason, sales before it with no shift open
    expect(within(table).getByText('▼ Short K 200.00')).toBeInTheDocument();
    expect(within(table).getByText('K 200 float paid to the bank')).toBeInTheDocument();
    expect(within(table).getByText(/K 1,310\.40 · 4 sales/)).toBeInTheDocument();
    expect(within(table).getAllByText('Handed over').length).toBe(2);
    expect(within(table).getByText('Fingerprint / face')).toBeInTheDocument();
    expect(within(table).getByText('K 4,500.00')).toBeInTheDocument(); // mobile money
    // the shift closed without an approval is flagged
    expect(within(table).getByText('None')).toBeInTheDocument();
    const kpis = screen.getByLabelText('Shift totals');
    expect(within(kpis).getByText('Short K 200.00')).toBeInTheDocument();
    expect(within(kpis).getByText('K 1,310.40')).toBeInTheDocument();
    expect(within(kpis).getByText('2')).toBeInTheDocument(); // need attention: the short shift and the unapproved one
    // how staff tagged the sales, and tagged mobile money that was not declared (K 2,600 tagged, K 2,100 declared)
    expect(within(table).getByText(/MoMo K 2,600\.00 · Cash K 300\.00/)).toBeInTheDocument();
    expect(within(table).getByText(/Not declared: MoMo K 500\.00/)).toBeInTheDocument();
    expect(within(table).getByText(/MoMo K 4,500\.00 · Card K 1,500\.00/)).toBeInTheDocument();
    expect(within(table).getByText('1 (1 failed)')).toBeInTheDocument(); // reprints
    expect(within(kpis).getByText('K 8,600.00')).toBeInTheDocument(); // tagged mobile money and card
    expect(within(kpis).getByText('K 500.00 not declared in 1 shift')).toBeInTheDocument();
    expect(within(kpis).getByText('1 failed or expired')).toBeInTheDocument();

    // sales by attendant for the same period, and how much is not linked to a named attendant
    const att = await screen.findByRole('table', { name: 'Sales by attendant' });
    const mary = within(att).getByText('Mary Phiri').closest('tr')!;
    expect(mary).toHaveTextContent(/41/);
    expect(mary).toHaveTextContent(/K 15,820\.00/);
    expect(mary).toHaveTextContent(/50%/); // 15,820 of 31,485.25
    expect(mary).toHaveTextContent(/K 4,500\.00/); // mobile money
    expect(within(att).getByText('PTS-2 user 3')).toHaveClass('muted');
    expect(screen.getByTestId('attendants-unnamed')).toHaveTextContent('K 15,665.25 of K 31,485.25 is not linked to a named attendant.');
  });

  it('fiscal receipts open a receipt card with its scannable QR code', async () => {
    await loginAs('zra@zra.local');
    wrap(<Receipts />);
    const buttons = await screen.findAllByRole('button', { name: /Show QR code for receipt/ }, { timeout: 10_000 });
    const user = userEvent.setup();
    await user.click(buttons[0]);
    const dialog = await screen.findByRole('dialog');
    const img = await within(dialog).findByAltText('ZRA receipt QR code');
    expect(img.getAttribute('src')).toMatch(/^data:image\/png;base64,/);
    const receipt = within(dialog).getByTestId('legal-receipt');
    expect(receipt).toHaveTextContent(/^\*\*\* START OF LEGAL RECEIPT \*\*\*/);
    expect(receipt).toHaveTextContent(/\*\*\* END OF LEGAL RECEIPT \*\*\*$/);
    expect(within(dialog).getByTestId('receipt-issuer')).toHaveTextContent(/TPIN: \d{10}/);
    expect(receipt).toHaveTextContent(/PUMP: \d{2}\s+NOZZLE: \d/);
    expect(receipt).toHaveTextContent(/Total excl\. tax:/);
    // no tax at the station: prices are tax-inclusive, so tax is 0 and excl. = incl.
    expect(receipt).toHaveTextContent(/Total tax:0\.00/);
    const excl = receipt.textContent!.match(/Total excl\. tax:([\d,.]+)/)![1];
    expect(receipt).toHaveTextContent(new RegExp(`Total incl\\. taxK ${excl.replace(/[.,]/g, '\\$&')}`));
    expect(receipt).toHaveTextContent(/Receipt verification code/);
    expect(within(dialog).getByRole('link', { name: 'Open verification page' }).getAttribute('href')).toMatch(/^https:\/\/vsdc\.zra\.org\.zm\/verify\?rcpt=/);
    const details = within(dialog).getByTestId('receipt-details');
    expect(details).toHaveTextContent(/Invoice no:/);
    // the QR code sits at the bottom of the receipt, after the details
    expect(details.compareDocumentPosition(img) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    await user.click(within(dialog).getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  }, 15_000); // renders the receipts list and draws QR codes: slow on a busy machine

  it('station staff reprint a receipt at an edge station, not at a direct one', async () => {
    await loginAs('owner@zambezi.local');
    wrap(<Receipts />);
    const user = userEvent.setup();
    const buttons = await screen.findAllByRole('button', { name: /Show QR code for receipt/ }, { timeout: 10_000 });
    let reprint: HTMLElement | null = null;
    for (const b of buttons) {
      await user.click(b);
      const dialog = await screen.findByRole('dialog');
      reprint = within(dialog).queryByTestId('reprint-button');
      if (reprint) break;
      expect(within(dialog).getByText(/No receipt printer/)).toBeInTheDocument(); // direct station
      await user.click(within(dialog).getByRole('button', { name: 'Close' }));
    }
    expect(reprint).not.toBeNull();
    await user.click(reprint!);
    expect(await screen.findByTestId('reprint-status')).toHaveTextContent(/Reprint requested at \d\d:\d\d: waiting for the station/);
  }, 15_000); // renders the receipts list and draws QR codes: slow on a busy machine

  it('receipt tiles count every matching receipt, not just the page shown', async () => {
    await loginAs('zra@zra.local');
    const full = (await api.receipts({})) as { items: unknown[] };
    const cursors: (string | null)[] = [];
    server.use(
      http.get('*/api/v1/fiscal/receipts', ({ request }) => {
        const cursor = new URL(request.url).searchParams.get('cursor');
        cursors.push(cursor);
        return cursor
          ? HttpResponse.json({ items: full.items.slice(2, 3), next_cursor: null })
          : HttpResponse.json({ items: full.items.slice(0, 2), next_cursor: 'more' });
      }),
      http.get('*/api/v1/fiscal/receipts/summary', () => HttpResponse.json({ total: 45729, pending: 3, signed: 45338, printed: 388, failed: 0 })),
    );
    try {
      wrap(<Receipts />);
      expect(await screen.findByText('45,729', {}, { timeout: 10_000 })).toBeInTheDocument();
      expect(screen.getByText('45,726')).toBeInTheDocument(); // signed + printed
      const pendingTile = screen.getAllByText('Pending').find((el) => el.classList.contains('kpi-label'))!;
      expect(pendingTile.parentElement).toHaveTextContent('Pending3');
      expect(await screen.findByTestId('receipts-shown')).toHaveTextContent('Receipts 1–2 of 45,729, newest first');
      // the next page asks the API with the cursor it was given
      const user = userEvent.setup();
      await user.click(screen.getByRole('button', { name: 'Next →' }));
      expect(await screen.findByTestId('receipts-shown')).toHaveTextContent('Receipts 101–101 of 45,729');
      expect(cursors).toContain('more');
      expect(screen.getByRole('button', { name: 'Next →' })).toBeDisabled();
      expect(screen.getByRole('button', { name: '← Previous' })).toBeEnabled();
    } finally {
      server.resetHandlers();
    }
  }, 15_000);

  it('ZRA auditors see receipts without a reprint button', async () => {
    await loginAs('zra@zra.local');
    wrap(<Receipts />);
    const user = userEvent.setup();
    await user.click((await screen.findAllByRole('button', { name: /Show QR code for receipt/ }, { timeout: 10_000 }))[0]);
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).queryByTestId('reprint-button')).toBeNull();
    expect(within(dialog).queryByText(/No receipt printer/)).toBeNull();
  }, 15_000); // renders the receipts list and draws QR codes: slow on a busy machine

  it('admin configures attendant tags as a second choice, off by default for a new station', async () => {
    await loginAs('admin@fms.local');
    const user = userEvent.setup();
    wrap(
      <Routes>
        <Route path="/*" element={<App />} />
      </Routes>,
      '/admin/stations',
    );
    await user.click(await screen.findByRole('button', { name: 'New station' }));
    const setting = await screen.findByRole('checkbox', { name: 'Attendant tags set the payment type (second choice)' });
    expect(setting).not.toBeChecked(); // the app stays the only method unless switched on
    expect(screen.getByText(/Off: the app only/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    await user.click(await screen.findByRole('link', { name: 'Attendant tags' }));
    await user.click(await screen.findByRole('button', { name: 'New attendant tag' }));
    const stations = await api.stations();
    await user.selectOptions(await screen.findByLabelText('Station *'), stations[0].id);
    await user.type(screen.getByLabelText('Tag ID *'), 'A1B2C3');
    await user.selectOptions(screen.getByLabelText('Payment type *'), 'card');
    await user.type(screen.getByLabelText('Label'), 'Mary - card fob');
    await user.click(screen.getByRole('button', { name: 'Create' }));
    const table = await screen.findByRole('table');
    expect(await within(table).findByText('A1B2C3')).toBeInTheDocument();
    expect(within(table).getByText('Mary - card fob')).toBeInTheDocument();
  });

  it('provinces page shows the province map and the detail page shows the full province', async () => {
    await loginAs('erb@erb.local');
    wrap(
      <Routes>
        <Route path="/erb/provinces" element={<Provinces />} />
      </Routes>,
      '/erb/provinces',
    );
    expect(await screen.findByRole('img', { name: 'Map of Zambia by province' })).toHaveTextContent('provinces');
    expect(screen.getByRole('table', { name: 'Province summary' })).toBeInTheDocument();
  });

  it('province detail shows KPIs, stock, map with stations, sales and stations', async () => {
    await loginAs('erb@erb.local');
    wrap(
      <Routes>
        <Route path="/erb/provinces/:id" element={<ProvinceDetail />} />
      </Routes>,
      '/erb/provinces/2',
    );
    expect(await screen.findByRole('heading', { name: 'Copperbelt province' })).toBeInTheDocument();
    expect(await screen.findByText('Stations reporting')).toBeInTheDocument();
    expect(screen.getByText('Compliance issues')).toBeInTheDocument();
    expect(await screen.findByRole('img', { name: 'Province map' })).toHaveTextContent(/focus 2, stations .*COP-/);
    expect(await screen.findByRole('table', { name: 'Stations in Copperbelt' })).toBeInTheDocument();
    expect(await screen.findByText('Sales, last 7 days')).toBeInTheDocument();
  });
});
