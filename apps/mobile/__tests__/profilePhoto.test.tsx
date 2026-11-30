import AsyncStorage from '@react-native-async-storage/async-storage';
import { act, renderHook, waitFor } from '@testing-library/react-native';
import * as ImagePicker from 'expo-image-picker';
import { chooseProfilePhoto, removeProfilePhoto, useProfilePhoto } from '../src/profilePhoto';

jest.mock('@react-native-async-storage/async-storage', () => require('@react-native-async-storage/async-storage/jest/async-storage-mock'));

const copied: string[] = [];
const deleted: string[] = [];
jest.mock('expo-file-system', () => {
  class File {
    uri: string;
    constructor(...parts: (string | { uri: string })[]) {
      this.uri = parts.map((p) => (typeof p === 'string' ? p : p.uri)).join('/');
    }
    get exists() {
      return true;
    }
    async copy(dest: { uri: string }) {
      copied.push(dest.uri);
    }
    delete() {
      deleted.push(this.uri);
    }
  }
  return { File, Paths: { document: { uri: 'file:///docs' } } };
});

jest.mock('expo-image-picker', () => ({
  requestMediaLibraryPermissionsAsync: jest.fn(async () => ({ granted: true })),
  requestCameraPermissionsAsync: jest.fn(async () => ({ granted: false })),
  launchImageLibraryAsync: jest.fn(async () => ({ canceled: false, assets: [{ uri: 'file:///tmp/pick.jpg' }] })),
  launchCameraAsync: jest.fn(),
}));

describe('profile photo', () => {
  it('keeps a picked photo on the phone, shows it, and removes it', async () => {
    const { result } = await renderHook(() => useProfilePhoto('u1'));
    expect(result.current).toBeNull();

    await act(async () => {
      expect(await chooseProfilePhoto('u1', 'library')).toBe('saved');
    });
    expect(ImagePicker.launchImageLibraryAsync).toHaveBeenCalledWith(expect.objectContaining({ allowsEditing: true, aspect: [1, 1] }));
    expect(copied[0]).toMatch(/^file:\/\/\/docs\/profile-u1-\d+\.jpg$/);
    await waitFor(() => expect(result.current).toBe(copied[0]));
    expect(await AsyncStorage.getItem('fms.profilePhoto.u1')).toBe(copied[0]);

    await act(async () => {
      await removeProfilePhoto('u1');
    });
    expect(result.current).toBeNull();
    expect(deleted).toContain(copied[0]);
    expect(await AsyncStorage.getItem('fms.profilePhoto.u1')).toBeNull();
  });

  it('reports a refused camera permission without opening the camera', async () => {
    expect(await chooseProfilePhoto('u2', 'camera')).toBe('denied');
    expect(ImagePicker.launchCameraAsync).not.toHaveBeenCalled();
  });
});
