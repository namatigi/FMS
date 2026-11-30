import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setupServer } from 'msw/node';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { handlers } from '../mocks/handlers';
import { AuthProvider } from '../auth/AuthContext';
import { tokenStore } from '../auth/tokenStore';
import { api } from '../api/endpoints';
import { initials } from '../lib/avatar';
import App from '../App';

const server = setupServer(...handlers);
beforeAll(() => {
  server.listen({ onUnhandledRequest: 'bypass' });
  // jsdom has no image decoding or canvas: stand in for the resize step and object URLs.
  vi.stubGlobal('createImageBitmap', async () => ({ width: 1200, height: 900, close() {} }));
  HTMLCanvasElement.prototype.getContext = (() => ({ drawImage() {} })) as never;
  HTMLCanvasElement.prototype.toDataURL = () => 'data:image/jpeg;base64,/9j/4AAQSkZJRg==';
  URL.createObjectURL = vi.fn(() => 'blob:avatar');
  URL.revokeObjectURL = vi.fn();
});
afterAll(() => {
  server.close();
  vi.unstubAllGlobals();
});
afterEach(() => tokenStore.clear());

async function renderAt(path: string) {
  tokenStore.setSession(await api.login('owner@zambezi.local', 'ChangeMe123!'));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('profile picture', () => {
  it('makes initials from a name or an email', () => {
    expect(initials('Mary Chanda Banda')).toBe('MB');
    expect(initials('owner@x')).toBe('O');
    expect(initials('')).toBe('?');
  });

  it('links the top-bar picture to the profile page, uploads a picture and removes it', async () => {
    const user = userEvent.setup();
    await renderAt('/profile');
    const link = await screen.findByRole('link', { name: 'Your profile' });
    expect(link).toHaveAttribute('href', '/profile');
    expect(within(link).getByText('ZO')).toBeInTheDocument();

    await user.upload(await screen.findByLabelText('Profile picture file'), new File(['x'], 'me.jpg', { type: 'image/jpeg' }));
    // Shown in the top bar and on the page once saved.
    await waitFor(() => expect(link.querySelector('img')).toHaveAttribute('src', 'blob:avatar'));
    expect(screen.getByRole('button', { name: 'Change picture' })).toBeInTheDocument();

    vi.spyOn(window, 'confirm').mockReturnValueOnce(true);
    await user.click(screen.getByRole('button', { name: 'Remove picture' }));
    await waitFor(() => expect(link.querySelector('img')).toBeNull());
    expect(within(link).getByText('ZO')).toBeInTheDocument();
  });

  it('refuses a file that is not an image', async () => {
    const user = userEvent.setup({ applyAccept: false });
    await renderAt('/profile');
    await user.upload(await screen.findByLabelText('Profile picture file'), new File(['x'], 'notes.txt', { type: 'text/plain' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Choose an image file');
  });
});
