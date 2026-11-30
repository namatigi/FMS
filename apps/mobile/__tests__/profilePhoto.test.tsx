import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook, waitFor } from '@testing-library/react-native';
import * as ImagePicker from 'expo-image-picker';
import React from 'react';
import { ApiProvider } from '../src/api/ApiContext';
import { ApiClient } from '../src/api/client';
import type { User } from '../src/api/types';
import { PHOTO_MAX_BYTES, resetProfilePhotoForTests, useProfilePhoto, useProfilePhotoActions } from '../src/profilePhoto';

const PNG = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==';

jest.mock('expo-image-picker', () => ({
  requestMediaLibraryPermissionsAsync: jest.fn(async () => ({ granted: true })),
  requestCameraPermissionsAsync: jest.fn(async () => ({ granted: false })),
  launchImageLibraryAsync: jest.fn(),
  launchCameraAsync: jest.fn(),
}));

const user: User = { id: 'u1', email: 'o@x', full_name: 'Zambezi Owner', role: 'owner', company_id: 'c1', province_id: null };

/** A fake cloud: /me, and PUT / GET / DELETE /me/avatar. */
function fakeCloud(initialVersion: number | null) {
  let version = initialVersion;
  const calls: string[] = [];
  const fetchImpl = jest.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    const u = new URL(String(url));
    const method = init?.method ?? 'GET';
    calls.push(`${method} ${u.pathname}`);
    if (u.pathname === '/api/v1/me') return new Response(JSON.stringify({ ...user, avatar_version: version }), { status: 200 });
    if (u.pathname === '/api/v1/me/avatar' && method === 'PUT') {
      version = 1700000000123;
      return new Response(JSON.stringify({ avatar_version: version }), { status: 200 });
    }
    if (u.pathname === '/api/v1/me/avatar' && method === 'DELETE') {
      version = null;
      return new Response(JSON.stringify({ success: true }), { status: 200 });
    }
    if (u.pathname === '/api/v1/me/avatar') {
      if (version == null) return new Response(JSON.stringify({ error: { code: 'not_found', message: 'x' } }), { status: 404 });
      return new Response(Uint8Array.from([0x89, 0x50, 0x4e, 0x47]), { status: 200, headers: { 'Content-Type': 'image/png' } });
    }
    return new Response('{}', { status: 404 });
  }) as unknown as typeof fetch;
  return { fetchImpl, calls };
}

async function setup(initialVersion: number | null) {
  resetProfilePhotoForTests();
  const cloud = fakeCloud(initialVersion);
  const api = new ApiClient({
    getBaseUrl: () => 'http://api.test',
    refreshStore: { get: async () => 'r', set: async () => {}, clear: async () => {} },
    fetchImpl: cloud.fetchImpl,
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, refetchInterval: false } } });
  const wrapper = ({ children }: { children: React.ReactNode }) => (
    <QueryClientProvider client={qc}>
      <ApiProvider client={api} user={user}>
        {children}
      </ApiProvider>
    </QueryClientProvider>
  );
  const hook = await renderHook(() => ({ photo: useProfilePhoto(), actions: useProfilePhotoActions() }), { wrapper });
  return { ...hook, cloud };
}

describe('profile photo on the account', () => {
  it('shows the saved picture, fetched with the sign-in token', async () => {
    const { result, cloud } = await setup(42);
    await waitFor(() => expect(result.current.photo).toBe('data:image/png;base64,iVBORw=='));
    expect(cloud.calls).toContain('GET /api/v1/me/avatar');
  });

  it('uploads a chosen photo, shows it at once, and removes it', async () => {
    (ImagePicker.launchImageLibraryAsync as jest.Mock).mockResolvedValueOnce({
      canceled: false,
      assets: [{ uri: 'file:///pick.png', base64: PNG, mimeType: 'image/png' }],
    });
    const { result, cloud } = await setup(null);
    await waitFor(() => expect(cloud.calls).toContain('GET /api/v1/me'));
    expect(result.current.photo).toBeNull();

    await act(async () => {
      expect(await result.current.actions.choose('library')).toBe('saved');
    });
    expect(ImagePicker.launchImageLibraryAsync).toHaveBeenCalledWith(expect.objectContaining({ allowsEditing: true, aspect: [1, 1], base64: true }));
    expect(cloud.calls).toContain('PUT /api/v1/me/avatar');
    // Shown from the upload itself: no download of what was just sent.
    expect(result.current.photo).toBe(`data:image/png;base64,${PNG}`);
    expect(cloud.calls).not.toContain('GET /api/v1/me/avatar');

    await act(async () => {
      await result.current.actions.remove();
    });
    expect(cloud.calls).toContain('DELETE /api/v1/me/avatar');
    expect(result.current.photo).toBeNull();
  });

  it('refuses a photo over the limit without uploading it', async () => {
    const big = 'A'.repeat(Math.ceil((PHOTO_MAX_BYTES * 4) / 3) + 8);
    (ImagePicker.launchImageLibraryAsync as jest.Mock).mockResolvedValueOnce({ canceled: false, assets: [{ uri: 'x', base64: big }] });
    const { result, cloud } = await setup(null);
    await act(async () => {
      expect(await result.current.actions.choose('library')).toBe('too_large');
    });
    expect(cloud.calls).not.toContain('PUT /api/v1/me/avatar');
  });

  it('reports a refused camera permission without opening the camera', async () => {
    const { result } = await setup(null);
    await act(async () => {
      expect(await result.current.actions.choose('camera')).toBe('denied');
    });
    expect(ImagePicker.launchCameraAsync).not.toHaveBeenCalled();
  });
});
