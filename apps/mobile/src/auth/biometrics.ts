import * as LocalAuthentication from 'expo-local-authentication';

/** True when the device has a fingerprint/face sensor with something enrolled (always false on web). */
export async function biometricAvailable(): Promise<boolean> {
  try {
    return (await LocalAuthentication.hasHardwareAsync()) && (await LocalAuthentication.isEnrolledAsync());
  } catch {
    return false;
  }
}

/** Shows the system fingerprint/face prompt. Resolves false when cancelled or not recognised. */
export async function biometricPrompt(reason: string): Promise<boolean> {
  try {
    const r = await LocalAuthentication.authenticateAsync({
      promptMessage: reason,
      cancelLabel: 'Cancel',
      disableDeviceFallback: false,
    });
    return r.success;
  } catch {
    return false;
  }
}
