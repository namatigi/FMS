import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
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
      <MemoryRouter initialEntries={[`/stations/${station.id}/zra-device`]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('Station > ZRA device', () => {
  it('a platform admin sets the device and key; the key is never shown', async () => {
    const user = userEvent.setup();
    await renderAs('admin@fms.local');
    expect(await screen.findByText(/Not set for this station/, {}, { timeout: 10000 })).toBeInTheDocument();

    await user.type(screen.getByLabelText('VSDC URL'), 'https://vsdc.test:8080/');
    await user.type(screen.getByLabelText('Device serial'), 'DVC-TEST-1');
    await user.type(screen.getByLabelText('Communication key'), 'top-secret');
    await user.click(screen.getByRole('button', { name: 'Save device' }));

    expect(await screen.findByText(/Saved\. The cloud uses this device/)).toBeInTheDocument();
    expect(screen.getByText('key set')).toBeInTheDocument();
    expect(screen.getByText('https://vsdc.test:8080')).toBeInTheDocument();
    expect(screen.queryByText('top-secret')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Communication key')).toHaveValue('');

    vi.spyOn(window, 'confirm').mockReturnValue(true);
    await user.click(screen.getByRole('button', { name: 'Remove' }));
    expect(await screen.findByText(/Not set for this station/)).toBeInTheDocument();
  }, 15_000); // types into a form field by field: slow on a busy machine

  it('an owner can see the device but not change it', async () => {
    await renderAs('owner@zambezi.local');
    expect(await screen.findByText('ZRA device (VSDC)', {}, { timeout: 10000 })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save device' })).not.toBeInTheDocument();
  });
});
