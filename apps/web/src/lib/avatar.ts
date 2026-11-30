import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { api } from '../api/endpoints';
import type { User } from '../types';

/**
 * The signed-in user's profile picture, stored on the account (shared with the mobile app).
 * /me carries avatar_version (null: no picture); the image itself is fetched with the sign-in
 * token as an object URL, keyed by version so a new picture is a new fetch.
 */
export function useMe() {
  return useQuery({ queryKey: ['me'], queryFn: api.meDetails, staleTime: 60_000 });
}

export function useAvatar(): string | null {
  const me = useMe();
  const version = me.data?.avatar_version ?? null;
  const img = useQuery({
    queryKey: ['avatar', me.data?.id, version],
    queryFn: () => api.avatarUrl(version as number),
    enabled: version != null,
    staleTime: Infinity,
  });
  const url = version == null ? null : (img.data ?? null);
  // Free the object URL when the picture changes or the page goes away.
  useEffect(() => () => {
    if (url?.startsWith('blob:')) URL.revokeObjectURL(url);
  }, [url]);
  return url;
}

/** Up to two initials: "Mary Banda" → "MB", "mary@x.zm" → "M". */
export function initials(name: string | null | undefined): string {
  const words = (name ?? '').replace(/@.*/, '').split(/[\s._-]+/).filter(Boolean);
  if (!words.length) return '?';
  return (words.length === 1 ? words[0][0] : words[0][0] + words[words.length - 1][0]).toUpperCase();
}

/** The cloud's limit; resized pictures are far below it. */
export const AVATAR_MAX_BYTES = 700 * 1024;
const SIDE = 512;

/**
 * A square JPEG data URL of the picture, centre-cropped and scaled to 512 px (a phone photo is
 * several MB; this is ~50 KB).
 */
export async function squareJpeg(file: Blob): Promise<string> {
  const bitmap = await createImageBitmap(file);
  const side = Math.min(bitmap.width, bitmap.height);
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = Math.min(SIDE, side);
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('This browser cannot resize images.');
  ctx.drawImage(bitmap, (bitmap.width - side) / 2, (bitmap.height - side) / 2, side, side, 0, 0, canvas.width, canvas.height);
  bitmap.close?.();
  return canvas.toDataURL('image/jpeg', 0.85);
}

/** Set (from a file the user picked) or remove the picture; updates /me in place (no refetch). */
export function useAvatarActions() {
  const qc = useQueryClient();
  const setVersion = (avatar_version: number | null) =>
    qc.setQueryData<User>(['me'], (me) => (me ? { ...me, avatar_version } : me));
  const set = useMutation({
    mutationFn: async (file: File) => {
      if (!file.type.startsWith('image/')) throw new Error('Choose an image file (JPEG, PNG or WebP).');
      const data = await squareJpeg(file);
      if ((data.length - data.indexOf(',') - 1) * 0.75 > AVATAR_MAX_BYTES) throw new Error('That picture is too large. Choose a smaller one.');
      return api.setAvatar(data);
    },
    onSuccess: (r) => setVersion(r.avatar_version),
  });
  const remove = useMutation({
    mutationFn: api.removeAvatar,
    onSuccess: () => {
      setVersion(null);
      qc.removeQueries({ queryKey: ['avatar'] });
    },
  });
  return { set, remove };
}
