import * as Notifications from 'expo-notifications';
import { type Href, Redirect, Stack, useRouter } from 'expo-router';
import React, { useEffect } from 'react';
import { useApi } from '../../api/ApiContext';
import { useAuth } from '../../auth/AuthProvider';
import { Loading, Screen } from '../../components/ui';
import { useFont } from '../../fonts';
import { registerForPush, routeForNotification } from '../../notifications/push';
import { font, useTheme } from '../../theme';

export default function AppLayout() {
  const { status } = useAuth();
  const api = useApi();
  const router = useRouter();
  const t = useTheme();
  const { face } = useFont();

  useEffect(() => {
    if (status !== 'signedIn') return;
    registerForPush(api);
    const sub = Notifications.addNotificationResponseReceivedListener((resp) => {
      const to = routeForNotification(resp.notification);
      if (to) router.push(to as Href);
    });
    return () => sub.remove();
  }, [status, api, router]);

  if (status === 'loading') return <Screen><Loading /></Screen>;
  if (status !== 'signedIn') return <Redirect href="/login" />;

  return (
    <Stack
      screenOptions={{
        headerStyle: { backgroundColor: t.surface },
        headerTintColor: t.text,
        headerTitleStyle: { fontSize: font.lg, ...face('800') },
        contentStyle: { backgroundColor: t.bg },
      }}
    >
      <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
      <Stack.Screen name="station/[id]" options={{ title: 'Station' }} />
      <Stack.Screen name="alert/[id]" options={{ title: 'Alert' }} />
      <Stack.Screen name="shift/[id]" options={{ title: 'Shift' }} />
      <Stack.Screen name="performance" options={{ title: 'Station performance' }} />
      {/* Opened from the profile picture at the top of the first tab, not from the tab bar. */}
      <Stack.Screen name="settings" options={{ title: 'Settings' }} />
    </Stack>
  );
}
