import Ionicons from '@expo/vector-icons/Ionicons';
import { useRouter } from 'expo-router';
import React from 'react';
import { Pressable, View } from 'react-native';
import { useCurrentUser } from '../api/ApiContext';
import { useProfilePhoto } from '../profilePhoto';
import { useSettings } from '../settings/SettingsProvider';
import { space, TAP, useColorMode, useTheme } from '../theme';
import { Avatar, Row, T } from './ui';

/**
 * Switches between light and dark in one tap: a moon in light mode, a sun in dark mode. It sets the
 * theme explicitly; "System" (follow the phone) stays available in Settings > Appearance.
 */
export function ThemeToggle({ size = 32 }: { size?: number }) {
  const t = useTheme();
  const mode = useColorMode();
  const { update } = useSettings();
  const next = mode === 'dark' ? 'light' : 'dark';
  return (
    <Pressable
      testID="theme-toggle"
      onPress={() => update({ theme: next })}
      accessibilityRole="button"
      accessibilityLabel={next === 'dark' ? 'Switch to dark theme' : 'Switch to light theme'}
      hitSlop={Math.max(0, (TAP - size) / 2)}
      style={({ pressed }) => ({
        width: size,
        height: size,
        borderRadius: size / 2,
        alignItems: 'center',
        justifyContent: 'center',
        backgroundColor: t.surface,
        borderWidth: 1,
        borderColor: t.border,
        opacity: pressed ? 0.7 : 1,
      })}
    >
      <Ionicons name={mode === 'dark' ? 'sunny' : 'moon'} size={Math.round(size * 0.5)} color={t.text} />
    </Pressable>
  );
}

/**
 * Screen heading with a light/dark toggle and the user's profile picture on the right, centred on
 * the two text lines.
 * The picture opens Settings (which is not on the tab bar). Without a title the second line is the
 * user's name.
 */
export function ProfileHeader({ title }: { title?: string }) {
  const router = useRouter();
  const user = useCurrentUser();
  const name = user?.full_name;
  const photo = useProfilePhoto(user?.id);
  return (
    <Row style={{ justifyContent: 'space-between', paddingVertical: space.xs }} gap={space.md}>
      <View style={{ flex: 1 }}>
        <T variant="muted" numberOfLines={1}>
          {title && name ? `Welcome, ${name}` : 'Welcome'}
        </T>
        <T variant={title ? 'title' : 'h2'} numberOfLines={title ? undefined : 1}>
          {title ?? name ?? ''}
        </T>
      </View>
      <ThemeToggle />
      <Avatar
        testID="profile-avatar"
        size={56}
        name={name || user?.email}
        photo={photo}
        onPress={() => router.push('/settings')}
        accessibilityLabel="Profile and settings"
      />
    </Row>
  );
}
