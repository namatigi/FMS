import React, { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ApiProvider } from '../api/ApiContext';
import { ApiClient, ApiError } from '../api/client';
import type { AuthResponse, User } from '../api/types';
import { DEFAULT_ANALYTICS_URL, DEFAULT_API_URL } from '../config';
import { useSettings } from '../settings/SettingsProvider';
import { biometricAvailable, biometricPrompt } from './biometrics';
import { KEYS, secureRefreshStore, secureStorage } from './secureStorage';

export type AuthStatus = 'loading' | 'signedOut' | 'locked' | 'signedIn';

interface AuthCtx {
  status: AuthStatus;
  user: User | null;
  /** True when restored without reaching the server (cached session, offline). */
  offlineSession: boolean;
  login: (email: string, password: string, totpCode?: string) => Promise<User>;
  logout: () => Promise<void>;
  /** Biometric unlock of a stored session. Resolves false if cancelled/failed. */
  unlock: () => Promise<boolean>;
  /** Forget the stored session and show the password form. */
  switchToPassword: () => Promise<void>;
}

const Ctx = createContext<AuthCtx | null>(null);

export { biometricAvailable, biometricPrompt };

export function AuthProvider({ children, onSignedOut }: { children: React.ReactNode; onSignedOut?: () => void }) {
  const { settings, loaded } = useSettings();
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [user, setUser] = useState<User | null>(null);
  const [offlineSession, setOfflineSession] = useState(false);

  const baseUrls = {
    api: settings.apiUrlOverride || DEFAULT_API_URL,
    analytics: settings.analyticsUrlOverride || settings.apiUrlOverride || DEFAULT_ANALYTICS_URL || DEFAULT_API_URL,
  };
  // The API client is created once and reads the current URLs / sign-out callback through refs,
  // kept up to date after each render (refs must not be written during render).
  const urls = useRef(baseUrls);
  const onSignedOutRef = useRef(onSignedOut);
  useLayoutEffect(() => {
    urls.current = baseUrls;
    onSignedOutRef.current = onSignedOut;
  });

  const client = useMemo(
    () =>
      // The getters read the refs when a request is made, never during render.
      // eslint-disable-next-line react-hooks/refs
      new ApiClient({
        getBaseUrl: () => urls.current.api,
        getAnalyticsUrl: () => urls.current.analytics,
        refreshStore: secureRefreshStore,
        onAuthResponse: (res: AuthResponse) => {
          setUser(res.user);
          secureStorage.set(KEYS.user, JSON.stringify(res.user)).catch(() => {});
        },
        onSessionExpired: () => {
          secureStorage.remove(KEYS.user);
          setUser(null);
          setStatus('signedOut');
          onSignedOutRef.current?.();
        },
      }),
    [],
  );

  /** Restore a stored session by refreshing; tolerate offline using the cached user. */
  const restore = useCallback(async (): Promise<boolean> => {
    try {
      await client.refresh();
      setOfflineSession(false);
      setStatus('signedIn');
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.isNetwork) {
        const cached = await secureStorage.get(KEYS.user);
        if (cached) {
          setUser(JSON.parse(cached) as User);
          setOfflineSession(true);
          setStatus('signedIn');
          return true;
        }
      }
      setStatus('signedOut');
      return false;
    }
  }, [client]);

  // Boot: wait for settings, then decide signedOut / locked / signedIn.
  const booted = useRef(false);
  useEffect(() => {
    if (!loaded || booted.current) return;
    booted.current = true;
    (async () => {
      const rt = await secureRefreshStore.get();
      if (!rt) return setStatus('signedOut');
      const cached = await secureStorage.get(KEYS.user);
      if (cached) setUser(JSON.parse(cached) as User);
      if (settings.biometricEnabled && (await biometricAvailable())) {
        setStatus('locked');
        return;
      }
      await restore();
    })();
  }, [loaded, settings.biometricEnabled, restore]);

  const login = useCallback(
    async (email: string, password: string, totpCode?: string) => {
      const res = await client.login(email.trim().toLowerCase(), password, totpCode);
      setOfflineSession(false);
      setStatus('signedIn');
      return res.user;
    },
    [client],
  );

  const logout = useCallback(async () => {
    await client.logout();
    await secureStorage.remove(KEYS.user);
    setUser(null);
    setStatus('signedOut');
    onSignedOutRef.current?.();
  }, [client]);

  const unlock = useCallback(async () => {
    const ok = await biometricPrompt('Unlock FMS');
    if (!ok) return false;
    return restore();
  }, [restore]);

  const switchToPassword = useCallback(async () => {
    await client.clearSession();
    await secureStorage.remove(KEYS.user);
    setUser(null);
    setStatus('signedOut');
    onSignedOutRef.current?.();
  }, [client]);

  const value = useMemo<AuthCtx>(
    () => ({ status, user, offlineSession, login, logout, unlock, switchToPassword }),
    [status, user, offlineSession, login, logout, unlock, switchToPassword],
  );

  return (
    <Ctx.Provider value={value}>
      <ApiProvider client={client} user={status === 'signedIn' ? user : null}>
        {children}
      </ApiProvider>
    </Ctx.Provider>
  );
}

export function useAuth(): AuthCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error('useAuth must be used inside <AuthProvider>');
  return c;
}
