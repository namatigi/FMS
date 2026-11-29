import Ionicons from '@expo/vector-icons/Ionicons';
import { Tabs } from 'expo-router';
import React from 'react';
import type { ColorValue } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { isOperator, useCurrentUser, visibleTabs } from '../../../api/ApiContext';
import { useOverview } from '../../../api/queries';
import { useFont } from '../../../fonts';
import { badgeText } from '../../../lib/format';
import { font, useTheme } from '../../../theme';

type IconName = React.ComponentProps<typeof Ionicons>['name'];
const icon = (name: IconName) =>
  function TabIcon({ color, size }: { color: ColorValue; size: number }) {
    return <Ionicons name={name} color={color as string} size={size + 2} />;
  };

/** Tab bar height above the safe-area inset: padding + icon + one 17 px label line. */
const TAB_BAR_HEIGHT = 72;

export default function TabsLayout() {
  const t = useTheme();
  const { face } = useFont();
  const insets = useSafeAreaInsets();
  const user = useCurrentUser();
  const overview = useOverview();
  const show = visibleTabs(user);
  const op = isOperator(user);
  // href: null keeps a route registered but removes it from the tab bar.
  const href = (visible: boolean) => (visible ? undefined : null);
  const openAlerts = (overview.data?.open_alerts.critical ?? 0) + (overview.data?.open_alerts.warning ?? 0);

  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: t.surface },
        headerTintColor: t.text,
        headerTitleStyle: { fontSize: font.xl, ...face('800') },
        // Tall enough for the icon plus a full label line, plus the device's bottom safe-area
        // inset (gesture bar / home indicator). The old fixed 68 px clipped label descenders and
        // ignored the inset.
        tabBarStyle: {
          backgroundColor: t.surface,
          borderTopColor: t.border,
          height: TAB_BAR_HEIGHT + insets.bottom,
          paddingTop: 6,
          paddingBottom: 8 + insets.bottom,
        },
        tabBarActiveTintColor: t.primary,
        tabBarInactiveTintColor: t.textMuted,
        // lineHeight leaves room for descenders (g, y, p) under the bold 13 px labels.
        tabBarLabelStyle: { fontSize: 13, lineHeight: 17, ...face('700') },
        sceneStyle: { backgroundColor: t.bg },
      }}
    >
      <Tabs.Screen
        name="index"
        options={op ? { title: 'Forecourt', tabBarIcon: icon('car') } : { title: 'Home', tabBarIcon: icon('speedometer') }}
      />
      <Tabs.Screen name="stations" options={{ title: 'Stations', tabBarIcon: icon('business'), href: href(show.stations) }} />
      <Tabs.Screen name="shift" options={{ title: 'Shift', tabBarIcon: icon('time'), href: href(show.shift) }} />
      <Tabs.Screen name="deliveries" options={{ title: 'Deliveries', tabBarIcon: icon('download'), href: href(show.deliveries) }} />
      <Tabs.Screen
        name="alerts"
        options={{
          title: 'Alerts',
          tabBarIcon: icon('warning'),
          tabBarBadge: badgeText(openAlerts),
          tabBarBadgeStyle: {
            backgroundColor: t.danger,
            color: '#FFFFFF',
            fontSize: 11,
            minWidth: 22,
            paddingHorizontal: 4,
            ...face('800'),
          },
          tabBarAccessibilityLabel: openAlerts > 0 ? `Alerts, ${openAlerts} open` : 'Alerts',
        }}
      />
      <Tabs.Screen
        name="prices"
        options={{ title: 'Prices', tabBarIcon: icon('pricetag'), href: href(show.prices) }}
      />
      <Tabs.Screen name="settings" options={{ title: 'Settings', tabBarIcon: icon('settings') }} />
    </Tabs>
  );
}
