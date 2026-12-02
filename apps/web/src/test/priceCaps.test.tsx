import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setupServer } from 'msw/node';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { handlers } from '../mocks/handlers';
import { STATIONS } from '../mocks/data';
import { AuthProvider } from '../auth/AuthContext';
import { tokenStore } from '../auth/tokenStore';
import { api } from '../api/endpoints';
import App from '../App';

const server = setupServer(...handlers);
beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
afterAll(() => server.close());
afterEach(() => {
  tokenStore.clear();
  vi.restoreAllMocks();
});

const station = STATIONS[0];

async function renderAs(email: string) {
  tokenStore.setSession(await api.login(email, 'ChangeMe123!'));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[`/stations/${station.id}/prices`]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Station > Prices', () => {
  it('an owner sees the ERB cap from station detail and is warned before saving a price above it', async () => {
    const regPrices = vi.spyOn(api, 'regPrices');
    const user = userEvent.setup();
    await renderAs('owner@zambezi.local');
    const petrol = (await screen.findByText('Unleaded Petrol', {}, { timeout: 10000 })).closest('tr')!;
    expect(within(petrol).getByText('K 32.15')).toBeInTheDocument();
    expect(within(screen.getByText('Diesel LSD').closest('tr')!).getByText('K 30.29')).toBeInTheDocument();
    expect(regPrices).not.toHaveBeenCalled();

    const input = screen.getByLabelText('New price for Unleaded Petrol');
    await user.clear(input);
    await user.type(input, '33');
    expect(await within(petrol).findByText('Above ERB cap K 32.15')).toBeInTheDocument();
  }, 15_000); // types into a form field: slow on a busy machine
});
