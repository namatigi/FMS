import { useQuery, useQueryClient } from '@tanstack/react-query';
import * as ImagePicker from 'expo-image-picker';
import { useCallback, useSyncExternalStore } from 'react';
import { Platform } from 'react-native';
import { useApi } from './api/ApiContext';
import { qk, useMe } from './api/queries';
import type { User } from './api/types';

/**
 * Profile picture, stored on the account (PUT/GET/DELETE /me/avatar), so it follows the user to
 * every phone and the web portal. /me carries avatar_version (null: no picture); the image is
 * fetched with the sign-in token as a data: URL and kept in the query cache (so it shows offline).
 */

/** The cloud's limit (700 KB). Checked here first so a large photo fails without uploading. */
export const PHOTO_MAX_BYTES = 700 * 1024;
const RECENT_MS = 30_000;

// /me is read from a replica, so for a short while after a change it can still report the old
// version: the change made here wins until then.
let recent: { version: number | null } | null = null;
let expiry: ReturnType<typeof setTimeout> | null = null;
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());
function setRecent(version: number | null) {
  recent = { version };
  if (expiry) clearTimeout(expiry);
  expiry = setTimeout(() => {
    recent = null;
    emit();
  }, RECENT_MS);
  emit();
}

export const avatarKey = (userId: string | undefined, version: number | null | undefined) => ['avatar', userId, version] as const;

function useAvatarVersion(): number | null {
  const me = useMe();
  const local = useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => recent,
  );
  if (local) return local.version;
  return me.data?.avatar_version ?? null;
}

/** The signed-in user's picture as an image URI, or null (initials are shown). */
export function useProfilePhoto(): string | null {
  const api = useApi();
  const me = useMe();
  const version = useAvatarVersion();
  const q = useQuery({
    queryKey: avatarKey(me.data?.id, version),
    queryFn: () => api.imageDataUrl('/me/avatar', { v: version }),
    enabled: !!me.data?.id && version != null,
    staleTime: Infinity, // a new picture has a new version, so a new key
  });
  return version == null ? null : (q.data ?? null);
}

export type PhotoSource = 'library' | 'camera';
export type PhotoResult = 'saved' | 'cancelled' | 'denied' | 'too_large';

/** Choose / take a photo (cropped square) and save it on the account, or remove it. */
export function useProfilePhotoActions() {
  const api = useApi();
  const qc = useQueryClient();

  const choose = useCallback(
    async (source: PhotoSource): Promise<PhotoResult> => {
      if (Platform.OS !== 'web') {
        const perm =
          source === 'camera' ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
        if (!perm.granted) return 'denied';
      }
      const options: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], allowsEditing: true, aspect: [1, 1], quality: 0.4, base64: true };
      const result = source === 'camera' ? await ImagePicker.launchCameraAsync(options) : await ImagePicker.launchImageLibraryAsync(options);
      const asset = result.canceled ? undefined : result.assets[0];
      if (!asset?.base64) return 'cancelled';
      if ((asset.base64.length * 3) / 4 > PHOTO_MAX_BYTES) return 'too_large';

      const dataUrl = `data:${asset.mimeType ?? 'image/jpeg'};base64,${asset.base64}`;
      const { avatar_version } = await api.request<{ avatar_version: number }>('/me/avatar', { method: 'PUT', body: { data: dataUrl } });
      const me = qc.getQueryData<User>(qk.me);
      // Show it at once from what was uploaded, and record the version on /me (no refetch).
      qc.setQueryData(avatarKey(me?.id, avatar_version), dataUrl);
      if (me) qc.setQueryData<User>(qk.me, { ...me, avatar_version });
      setRecent(avatar_version);
      return 'saved';
    },
    [api, qc],
  );

  const remove = useCallback(async () => {
    await api.request('/me/avatar', { method: 'DELETE' });
    const me = qc.getQueryData<User>(qk.me);
    if (me) qc.setQueryData<User>(qk.me, { ...me, avatar_version: null });
    qc.removeQueries({ queryKey: ['avatar'] });
    setRecent(null);
  }, [api, qc]);

  return { choose, remove };
}

/** Test hook: forget the last local change. */
export function resetProfilePhotoForTests() {
  if (expiry) clearTimeout(expiry);
  expiry = null;
  recent = null;
}
