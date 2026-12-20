import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import * as ImagePicker from 'expo-image-picker';
import React from 'react';
import { Alert } from 'react-native';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import type { User } from '../src/api/types';
import { resetProfilePhotoForTests } from '../src/profilePhoto';
import SettingsScreen from '../src/screens/SettingsScreen';
import { SettingsProvider } from '../src/settings/SettingsProvider';

const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';
const user: User = { id: 'u1', email: 'owner@zambezi.local', full_name: 'Zambezi Owner', role: 'owner', company_id: 'c1', province_id: null };

const mockLogout = jest.fn(async () => {});
jest.mock('../src/auth/AuthProvider', () => ({
  useAuth: () => ({ user: { id: 'u1', email: 'owner@zambezi.local', full_name: 'Zambezi Owner', role: 'owner' }, logout: mockLogout }),
  biometricAvailable: async () => false,
  biometricPrompt: async () => false,
}));
jest.mock('../src/notifications/push', () => ({ unregisterPush: jest.fn(async () => {}), syncNotificationPrefs: jest.fn(async () => true) }));
jest.mock('expo-image-picker', () => ({
  requestMediaLibraryPermissionsAsync: jest.fn(async () => ({ granted: true })),
  requestCameraPermissionsAsync: jest.fn(async () => ({ granted: false })),
  launchImageLibraryAsync: jest.fn(),
  launchCameraAsync: jest.fn(),
}));

/** Press the button of the last Alert.alert with this text. */
function pressAlertButton(alertSpy: jest.SpyInstance, title: string, button: string) {
  const call = [...alertSpy.mock.calls].reverse().find((c) => c[0] === title);
  expect(call).toBeTruthy();
  const btn = (call![2] as { text: string; onPress?: () => void }[]).find((b) => b.text === button);
  return btn!.onPress!();
}

async function setup() {
  resetProfilePhotoForTests();
  let version: number | null = null;
  const calls: string[] = [];
  const fetchImpl = jest.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(url)).pathname;
    const method = init?.method ?? 'GET';
    calls.push(`${method} ${path}`);
    if (path === '/api/v1/me') return new Response(JSON.stringify({ ...user, avatar_version: version }), { status: 200 });
    if (path === '/api/v1/me/avatar' && method === 'PUT') {
      version = 99;
      return new Response(JSON.stringify({ avatar_version: 99 }), { status: 200 });
    }
    if (path === '/api/v1/me/avatar' && method === 'DELETE') {
      version = null;
      return new Response('{"success":true}', { status: 200 });
    }
    return new Response('{}', { status: 200 });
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
        <ApiProvider client={api} user={user}>
          <SettingsScreen />
        </ApiProvider>
      </QueryClientProvider>
    </SettingsProvider>,
  );
  return { calls };
}

describe('SettingsScreen', () => {
  let alertSpy: jest.SpyInstance;
  beforeEach(() => {
    alertSpy = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
    mockLogout.mockClear();
  });
  afterEach(() => alertSpy.mockRestore());

  it('shows the profile with initials until a photo is set', async () => {
    await setup();
    expect(await screen.findByText('Zambezi Owner')).toBeTruthy();
    expect(screen.getByText('owner@zambezi.local')).toBeTruthy();
    expect(screen.getByTestId('settings-avatar')).toHaveTextContent('ZO');
    expect(screen.queryByTestId('photo-remove')).toBeNull();
  });

  it('uploads a chosen photo, then removes it after confirming', async () => {
    (ImagePicker.launchImageLibraryAsync as jest.Mock).mockResolvedValueOnce({
      canceled: false,
      assets: [{ uri: 'file:///p.png', base64: PNG, mimeType: 'image/png' }],
    });
    const { calls } = await setup();
    await fireEvent.press(await screen.findByTestId('photo-choose'));
    expect(await screen.findByTestId('settings-avatar-photo')).toBeTruthy();
    expect(calls).toContain('PUT /api/v1/me/avatar');

    await fireEvent.press(screen.getByTestId('photo-remove'));
    expect(calls).not.toContain('DELETE /api/v1/me/avatar'); // asks first
    await pressAlertButton(alertSpy, 'Remove photo?', 'Remove');
    await waitFor(() => expect(screen.queryByTestId('settings-avatar-photo')).toBeNull());
    expect(calls).toContain('DELETE /api/v1/me/avatar');
  });

  it('explains a refused camera permission', async () => {
    await setup();
    await fireEvent.press(await screen.findByTestId('photo-take'));
    expect(await screen.findByText('Allow camera access in the phone settings to take a photo.')).toBeTruthy();
  });

  it('signs out only after confirming', async () => {
    await setup();
    await fireEvent.press(await screen.findByTestId('logout'));
    expect(mockLogout).not.toHaveBeenCalled();
    await pressAlertButton(alertSpy, 'Sign out?', 'Sign out');
    expect(mockLogout).toHaveBeenCalled();
  });
});
