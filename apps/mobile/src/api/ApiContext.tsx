import React, { createContext, useContext } from 'react';
import type { ApiClient } from './client';
import type { User } from './types';

const ApiContext = createContext<ApiClient | null>(null);
const UserContext = createContext<User | null>(null);

export function ApiProvider({ client, user, children }: { client: ApiClient; user?: User | null; children: React.ReactNode }) {
  return (
    <ApiContext.Provider value={client}>
      <UserContext.Provider value={user ?? null}>{children}</UserContext.Provider>
    </ApiContext.Provider>
  );
}

export function useApi(): ApiClient {
  const c = useContext(ApiContext);
  if (!c) throw new Error('useApi must be used inside <ApiProvider>');
  return c;
}

/** Signed-in user (null when signed out). */
export function useCurrentUser(): User | null {
  return useContext(UserContext);
}

export function canEditPrices(user: User | null): boolean {
  return user?.role === 'owner' || user?.role === 'platform_admin';
}

/** Station operators work at a single station and get a station-level app. */
export function isOperator(user: User | null): boolean {
  return user?.role === 'operator';
}

export type TabName = 'index' | 'stations' | 'shift' | 'deliveries' | 'alerts' | 'prices';

/**
 * Which tabs a user sees. Operators: Forecourt (the index tab), Shift, Deliveries, Alerts.
 * Everyone else: Home, Stations, Alerts, Prices (owners/admins). Settings is a stack screen opened
 * from the profile picture, not a tab.
 */
export function visibleTabs(user: User | null): Record<TabName, boolean> {
  const op = isOperator(user);
  return {
    index: true,
    stations: !op,
    shift: op,
    deliveries: op,
    alerts: true,
    prices: !op && canEditPrices(user),
  };
}
