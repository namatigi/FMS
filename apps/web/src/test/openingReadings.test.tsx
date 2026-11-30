import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { handlers } from '../mocks/handlers';
import { STATIONS } from '../mocks/data';
import { AuthProvider } from '../auth/AuthContext';
import { tokenStore } from '../auth/tokenStore';
import { api } from '../api/endpoints';
import App from '../App';
import type { NozzleBaseline } from '../pages/station/OpeningReadings';

const station = STATIONS[0];
let rows: NozzleBaseline[] = [];
let sent: unknown = null;
const server = setupServer(
  http.get(`*/api/v1/stations/${station.id}/nozzle-baselines`, () => HttpResponse.json(rows)),
  http.put(`*/api/v1/stations/${station.id}/nozzle-baselines`, async ({ request }) => {
    sent = await request.json();
    rows = rows.map((r) =>
      r.pump_no === 1 && r.nozzle_no === 2 ? { ...r, total_volume_l: '45678.000', read_at: '2026-11-30T08:00:00Z', recorded_by_name: 'Zambezi Owner' } : r,
    );
    return HttpResponse.json(rows);
  }),
  ...handlers,
);
beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
afterAll(() => server.close());
afterEach(() => tokenStore.clear());

const blank = (pump_no: number, nozzle_no: number): NozzleBaseline => ({
  pump_no,
  nozzle_no,
  total_volume_l: null,
  total_amount: null,
  read_at: null,
  note: null,
  recorded_at: null,
  recorded_by_name: null,
});

describe('Station > Pumps > opening meter readings', () => {
  it('the owner records a reading for one nozzle; blank rows are left alone', async () => {
    rows = [blank(1, 1), blank(1, 2)];
    const user = userEvent.setup();
    tokenStore.setSession(await api.login('owner@zambezi.local', 'ChangeMe123!'));
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[`/stations/${station.id}/pumps`]}>
          <AuthProvider>
            <App />
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(await screen.findByText('Opening meter readings', {}, { timeout: 10000 })).toBeInTheDocument();
    expect(screen.getAllByText('not recorded')).toHaveLength(2);

    await user.type(screen.getByLabelText('New reading for pump 1 nozzle 2'), '45678');
    await user.click(screen.getByRole('button', { name: 'Save readings' }));

    expect(await screen.findByText(/Saved 1 reading\./)).toBeInTheDocument();
    expect(sent).toEqual({ readings: [{ pump_no: 1, nozzle_no: 2, total_volume_l: 45678 }] });
    expect(screen.getAllByText('not recorded')).toHaveLength(1);
    expect(screen.getByText(/· Zambezi Owner/)).toBeInTheDocument();
  }, 15_000); // types into a form field by field: slow on a busy machine
});
