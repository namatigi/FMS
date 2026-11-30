import AsyncStorage from '@react-native-async-storage/async-storage';
import { File, Paths } from 'expo-file-system';
import * as ImagePicker from 'expo-image-picker';
import { useEffect, useSyncExternalStore } from 'react';
import { Platform } from 'react-native';

/**
 * Profile picture, kept on this phone only (not uploaded): a square photo copied into the app's
 * documents folder (a data URI on web), with its location saved per user. It is removed on sign-out.
 */

const key = (userId: string) => `fms.profilePhoto.${userId}`;

const photos = new Map<string, string | null>();
const listeners = new Set<() => void>();
const emit = () => listeners.forEach((l) => l());

function set(userId: string, uri: string | null) {
  photos.set(userId, uri);
  emit();
}

async function load(userId: string) {
  if (photos.has(userId)) return;
  photos.set(userId, null);
  try {
    const uri = await AsyncStorage.getItem(key(userId));
    if (uri && (uri.startsWith('data:') || new File(uri).exists)) set(userId, uri);
  } catch {
    // No photo: the initials are shown.
  }
}

/** The user's photo URI, or null (initials are shown). Updates everywhere when it changes. */
export function useProfilePhoto(userId: string | undefined): string | null {
  useEffect(() => {
    if (userId) void load(userId);
  }, [userId]);
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => (userId ? (photos.get(userId) ?? null) : null),
  );
}

function deleteFile(uri: string | null | undefined) {
  if (!uri || uri.startsWith('data:')) return;
  try {
    const f = new File(uri);
    if (f.exists) f.delete();
  } catch {
    // Already gone.
  }
}

/** Remove the photo from this phone. */
export async function removeProfilePhoto(userId: string): Promise<void> {
  deleteFile(photos.get(userId) ?? (await AsyncStorage.getItem(key(userId))));
  await AsyncStorage.removeItem(key(userId));
  set(userId, null);
}

export type PhotoSource = 'library' | 'camera';

/**
 * Let the user pick (or take) a photo, cropped square, and keep it as their profile picture.
 * Returns 'saved', 'cancelled', or 'denied' (no permission to use the camera / photos).
 */
export async function chooseProfilePhoto(userId: string, source: PhotoSource): Promise<'saved' | 'cancelled' | 'denied'> {
  const web = Platform.OS === 'web';
  if (!web) {
    const perm =
      source === 'camera' ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) return 'denied';
  }
  const options: ImagePicker.ImagePickerOptions = {
    mediaTypes: ['images'],
    allowsEditing: true,
    aspect: [1, 1],
    quality: 0.5,
    base64: web,
  };
  const result = source === 'camera' ? await ImagePicker.launchCameraAsync(options) : await ImagePicker.launchImageLibraryAsync(options);
  const asset = result.canceled ? undefined : result.assets[0];
  if (!asset) return 'cancelled';

  let uri: string;
  if (web) {
    uri = asset.base64 ? `data:${asset.mimeType ?? 'image/jpeg'};base64,${asset.base64}` : asset.uri;
  } else {
    // A new name each time so the image is not served from the old one's cache.
    const dest = new File(Paths.document, `profile-${userId}-${Date.now()}.jpg`);
    await new File(asset.uri).copy(dest);
    uri = dest.uri;
  }
  const previous = photos.get(userId);
  await AsyncStorage.setItem(key(userId), uri);
  set(userId, uri);
  if (previous !== uri) deleteFile(previous);
  return 'saved';
}
