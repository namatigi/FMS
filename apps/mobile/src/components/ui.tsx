import { onlineManager } from '@tanstack/react-query';
import React, { useState, useSyncExternalStore } from 'react';
import {
  ActivityIndicator,
  Image,
  Pressable,
  RefreshControl,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
  type StyleProp,
  type TextInputProps,
  type TextStyle,
  type ViewStyle,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';
import { errorMessage } from '../api/client';
import { useFont } from '../fonts';
import { formatTimeHHMM, initials, offlineMessage } from '../lib/format';
import { font, radius, space, TAP, useTheme, type Palette } from '../theme';
import { TABULAR, type } from '../typography';

export function useIsOnline(): boolean {
  return useSyncExternalStore(
    (cb) => onlineManager.subscribe(cb),
    () => onlineManager.isOnline(),
    () => true,
  );
}

/**
 * "Updated 14:05 · pull down to refresh": when the data on screen was last fetched, in station time.
 * Shown at the top of every screen that refreshes, so staff know how fresh the figures are.
 */
export function UpdatedStamp({ at, refreshing, testID = 'updated-stamp' }: { at?: number; refreshing?: boolean; testID?: string }) {
  if (!at) return null;
  return (
    <T variant="small" testID={testID} style={{ textAlign: 'center' }}>
      {refreshing ? 'Refreshing…' : `Updated ${formatTimeHHMM(at)} · pull down to refresh`}
    </T>
  );
}

export function Screen({
  children,
  refreshing,
  onRefresh,
  updatedAt,
  scroll = true,
  edges = ['left', 'right'],
}: {
  children: React.ReactNode;
  refreshing?: boolean;
  onRefresh?: () => void;
  /** When the data shown was fetched (ms); with onRefresh, shows the "Updated" stamp. */
  updatedAt?: number;
  scroll?: boolean;
  edges?: ('top' | 'bottom' | 'left' | 'right')[];
}) {
  const t = useTheme();
  return (
    <SafeAreaView edges={edges} style={{ flex: 1, backgroundColor: t.bg }}>
      {scroll ? (
        <ScrollView
          contentContainerStyle={{ padding: space.lg, paddingBottom: space.xl * 2, gap: space.lg }}
          refreshControl={
            onRefresh ? (
              <RefreshControl refreshing={!!refreshing} onRefresh={onRefresh} tintColor={t.primary} colors={[t.primary]} />
            ) : undefined
          }
        >
          {onRefresh ? <UpdatedStamp at={updatedAt} refreshing={refreshing} /> : null}
          {children}
        </ScrollView>
      ) : (
        children
      )}
    </SafeAreaView>
  );
}

type TextVariant = 'title' | 'section' | 'h2' | 'body' | 'label' | 'muted' | 'big' | 'small';

/**
 * App text. Sizes and line heights come from the type scale (typography.ts); the typeface is the one
 * chosen in Settings, applied last from the final weight so callers can still pass fontWeight.
 * `tabular` lines figures up in columns (on by default for big figures).
 */
export function T({
  children,
  variant = 'body',
  color,
  style,
  numberOfLines,
  testID,
  tabular,
  accessibilityRole,
  fit,
}: {
  children: React.ReactNode;
  variant?: TextVariant;
  color?: string;
  style?: StyleProp<TextStyle>;
  numberOfLines?: number;
  testID?: string;
  tabular?: boolean;
  accessibilityRole?: 'header';
  /** One line that shrinks to fit its box (Android / iOS), whatever the font's glyph widths. */
  fit?: boolean;
}) {
  const t = useTheme();
  const { face } = useFont();
  const scale = variant === 'big' ? type.display : type[variant];
  const base: TextStyle = {
    color: variant === 'muted' || variant === 'small' ? t.textMuted : t.text,
    fontSize: scale.fontSize,
    lineHeight: scale.lineHeight,
    fontWeight: String(scale.weight) as TextStyle['fontWeight'],
    ...(variant === 'label' ? { textTransform: 'uppercase', letterSpacing: 0.6 } : null),
  };
  const flat: TextStyle = StyleSheet.flatten([base, color ? { color } : null, style]) ?? base;
  // A caller that changes the size (e.g. a stat shrunk to fit) keeps the variant's line-height ratio.
  const resized = flat.fontSize !== scale.fontSize && !(style && StyleSheet.flatten(style)?.lineHeight);
  const merged: TextStyle = resized
    ? { ...flat, lineHeight: Math.round((flat.fontSize ?? scale.fontSize) * (scale.lineHeight / scale.fontSize)) }
    : flat;
  return (
    <Text
      testID={testID}
      numberOfLines={fit ? 1 : numberOfLines}
      adjustsFontSizeToFit={fit}
      minimumFontScale={fit ? 0.6 : undefined}
      accessibilityRole={accessibilityRole}
      style={[merged, tabular ?? variant === 'big' ? TABULAR : null, face(merged.fontWeight)]}
    >
      {children}
    </Text>
  );
}

export function Card({ children, style, onPress, testID, accessibilityLabel }: {
  children: React.ReactNode;
  style?: StyleProp<ViewStyle>;
  onPress?: () => void;
  testID?: string;
  accessibilityLabel?: string;
}) {
  const t = useTheme();
  const base: ViewStyle = {
    backgroundColor: t.surface,
    borderRadius: radius.lg,
    borderWidth: StyleSheet.hairlineWidth * 2,
    borderColor: t.border,
    padding: space.lg,
    gap: space.sm,
  };
  if (onPress) {
    return (
      <Pressable
        testID={testID}
        accessibilityRole="button"
        accessibilityLabel={accessibilityLabel}
        onPress={onPress}
        style={({ pressed }) => [base, { minHeight: TAP, opacity: pressed ? 0.75 : 1 }, style]}
      >
        {children}
      </Pressable>
    );
  }
  return (
    <View testID={testID} style={[base, style]}>
      {children}
    </View>
  );
}

export function Row({ children, style, gap = space.sm }: { children: React.ReactNode; style?: StyleProp<ViewStyle>; gap?: number }) {
  return <View style={[{ flexDirection: 'row', alignItems: 'center', gap }, style]}>{children}</View>;
}

export function Button({
  title,
  onPress,
  variant = 'primary',
  disabled,
  loading,
  testID,
}: {
  title: string;
  onPress: () => void;
  variant?: 'primary' | 'secondary' | 'danger';
  disabled?: boolean;
  loading?: boolean;
  testID?: string;
}) {
  const t = useTheme();
  const bg = variant === 'primary' ? t.primary : variant === 'danger' ? t.danger : t.surfaceAlt;
  const fg = variant === 'secondary' ? t.text : variant === 'danger' ? '#FFFFFF' : t.primaryText;
  return (
    <Pressable
      testID={testID}
      accessibilityRole="button"
      accessibilityState={{ disabled: !!disabled || !!loading }}
      disabled={disabled || loading}
      onPress={onPress}
      style={({ pressed }) => ({
        minHeight: TAP,
        borderRadius: radius.md,
        backgroundColor: bg,
        alignItems: 'center',
        justifyContent: 'center',
        paddingHorizontal: space.lg,
        opacity: disabled ? 0.5 : pressed ? 0.8 : 1,
        borderWidth: variant === 'secondary' ? 1 : 0,
        borderColor: t.border,
      })}
    >
      {loading ? <ActivityIndicator color={fg} /> : <T color={fg} style={{ fontSize: font.lg, fontWeight: '700' }}>{title}</T>}
    </Pressable>
  );
}

export function Field({
  label,
  error,
  ref,
  ...props
}: TextInputProps & { label: string; error?: string | null; ref?: React.Ref<React.ComponentRef<typeof TextInput>> }) {
  const t = useTheme();
  const { face } = useFont();
  return (
    <View style={{ gap: space.xs }}>
      <T variant="label">{label}</T>
      <TextInput
        ref={ref}
        placeholderTextColor={t.textMuted}
        accessibilityLabel={label}
        {...props}
        style={[
          {
            minHeight: TAP,
            borderWidth: 2,
            borderColor: error ? t.danger : t.border,
            borderRadius: radius.md,
            paddingHorizontal: space.md,
            fontSize: font.lg,
            color: t.text,
            backgroundColor: t.surface,
          },
          face('400'),
          props.style,
        ]}
      />
      {error ? <T color={t.danger} variant="muted">{error}</T> : null}
    </View>
  );
}

/**
 * Profile picture: the photo kept on this phone, else the user's initials, in a circle. With onPress
 * it is a button with a full-size tap target.
 */
export function Avatar({
  name,
  photo,
  size = 44,
  onPress,
  accessibilityLabel,
  testID,
}: {
  name: string | null | undefined;
  photo?: string | null;
  size?: number;
  onPress?: () => void;
  accessibilityLabel?: string;
  testID?: string;
}) {
  const t = useTheme();
  const { face } = useFont();
  const circle = (
    <View
      style={{
        width: size,
        height: size,
        borderRadius: size / 2,
        backgroundColor: t.primary,
        alignItems: 'center',
        justifyContent: 'center',
        // A ring so the circle reads as a profile picture on both light and dark backgrounds.
        borderWidth: 2,
        borderColor: t.border,
        overflow: 'hidden',
      }}
    >
      {photo ? (
        <Image testID={testID ? `${testID}-photo` : undefined} source={{ uri: photo }} style={{ width: '100%', height: '100%' }} accessibilityIgnoresInvertColors />
      ) : (
        <Text
          allowFontScaling={false}
          style={[{ color: t.primaryText, fontSize: Math.round(size * 0.4), lineHeight: Math.round(size * 0.5) }, face('700')]}
        >
          {initials(name)}
        </Text>
      )}
    </View>
  );
  if (!onPress) return <View testID={testID}>{circle}</View>;
  return (
    <Pressable
      testID={testID}
      onPress={onPress}
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      hitSlop={Math.max(0, (TAP - size) / 2)}
      style={({ pressed }) => ({ opacity: pressed ? 0.7 : 1 })}
    >
      {circle}
    </Pressable>
  );
}

export function Badge({ label, color, testID }: { label: string; color: string; testID?: string }) {
  const { face } = useFont();
  return (
    <View testID={testID} style={{ backgroundColor: color, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 3, alignSelf: 'flex-start' }}>
      <Text style={[{ color: '#FFFFFF', fontSize: 13, lineHeight: 18, letterSpacing: 0.3 }, face('800')]}>{label}</Text>
    </View>
  );
}

export function Dot({ color, size = 12, label }: { color: string; size?: number; label?: string }) {
  return (
    <View
      accessibilityLabel={label}
      style={{ width: size, height: size, borderRadius: size / 2, backgroundColor: color, borderWidth: 1, borderColor: '#00000033' }}
    />
  );
}

const STAT_FONT_MAX = 26;
const STAT_FONT_MIN = 14;
/** Average width of a bold digit/letter as a fraction of the font size (a little generous). */
const STAT_CHAR_EM = 0.64;

/**
 * Largest font size (STAT_FONT_MIN..STAT_FONT_MAX) at which `text` fits in `width` px on one line.
 * Width 0 (not measured yet) gives the maximum.
 */
export function statFontSize(text: string, width: number): number {
  if (width <= 0 || !text) return STAT_FONT_MAX;
  const fit = Math.floor(width / (text.length * STAT_CHAR_EM));
  return Math.max(STAT_FONT_MIN, Math.min(STAT_FONT_MAX, fit));
}

export function StatTile({ label, value, sub, color, testID }: { label: string; value: string; sub?: string; color?: string; testID?: string }) {
  // Shrink long values (e.g. "K 1,741,250.00") to fit the tile instead of cutting them off.
  // Measured rather than adjustsFontSizeToFit, which only works on iOS/Android, not web.
  const [width, setWidth] = useState(0);
  return (
    <Card style={{ flex: 1, minWidth: 140 }} testID={testID}>
      <T variant="label">{label}</T>
      <View onLayout={(e) => setWidth(e.nativeEvent.layout.width)}>
        <T variant="big" color={color} fit style={{ fontSize: statFontSize(value, width) }}>
          {value}
        </T>
      </View>
      {sub ? <T variant="muted">{sub}</T> : null}
    </Card>
  );
}

export function Section({ title, right, children }: { title: string; right?: React.ReactNode; children: React.ReactNode }) {
  return (
    <View style={{ gap: space.sm }}>
      <Row style={{ justifyContent: 'space-between' }}>
        <T variant="section" accessibilityRole="header">
          {title}
        </T>
        {right}
      </Row>
      {children}
    </View>
  );
}

/**
 * A titled section that starts collapsed: the header shows a one-line summary and expands to the
 * content on tap. testIDs: `${testID}-toggle`, `${testID}-summary`.
 */
export function CollapsibleSection({
  title,
  summary,
  testID,
  canExpand = true,
  defaultOpen = false,
  before,
  children,
}: {
  title: string;
  summary: string;
  testID: string;
  /** False when there is nothing to show (e.g. no rows): the header is then plain text. */
  canExpand?: boolean;
  defaultOpen?: boolean;
  /** Shown whether or not the section is expanded (e.g. an error box). */
  before?: React.ReactNode;
  children: React.ReactNode;
}) {
  const t = useTheme();
  const [open, setOpen] = useState(defaultOpen);
  const expanded = open && canExpand;
  return (
    <View style={{ gap: space.sm }}>
      <Pressable
        testID={`${testID}-toggle`}
        accessibilityRole="button"
        accessibilityState={{ expanded }}
        accessibilityLabel={`${title}, ${summary}.${canExpand ? (expanded ? ' Hide' : ' Show') : ''}`}
        onPress={() => setOpen((v) => !v)}
        disabled={!canExpand}
        style={{ minHeight: TAP, flexDirection: 'row', alignItems: 'center', gap: space.md }}
      >
        <View style={{ flex: 1, gap: 2 }}>
          <T variant="section">{title}</T>
          <T variant="muted" testID={`${testID}-summary`}>
            {summary}
          </T>
        </View>
        {canExpand ? (
          <T color={t.primary} style={{ fontWeight: '700' }}>
            {expanded ? 'Hide ▴' : 'Show ▾'}
          </T>
        ) : null}
      </Pressable>
      {before}
      {expanded ? children : null}
    </View>
  );
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  const t = useTheme();
  return (
    <View style={{ padding: space.xl, alignItems: 'center', gap: space.sm }}>
      <ActivityIndicator size="large" color={t.primary} />
      <T variant="muted">{label}</T>
    </View>
  );
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const t = useTheme();
  return (
    <Card style={{ borderColor: t.danger, borderWidth: 2 }}>
      <T variant="h2" color={t.danger}>Couldn’t load</T>
      <T>{errorMessage(error)}</T>
      {onRetry ? <Button title="Try again" variant="secondary" onPress={onRetry} /> : null}
    </Card>
  );
}

export function Empty({ text }: { text: string }) {
  return (
    <Card>
      <T variant="muted">{text}</T>
    </Card>
  );
}

/**
 * "Offline — showing data from HH:MM" when the device is offline, or the last fetch failed
 * but cached data is being shown.
 */
export function OfflineBanner({ updatedAt, failed }: { updatedAt?: number; failed?: boolean }) {
  const online = useIsOnline();
  const t = useTheme();
  const { face } = useFont();
  if (online && !failed) return null;
  return (
    <View
      testID="offline-banner"
      accessibilityRole="alert"
      style={{ backgroundColor: t.bannerBg, borderRadius: radius.md, padding: space.md }}
    >
      <Text style={[{ color: t.bannerText, fontSize: font.md, lineHeight: 22 }, face('800')]}>
        {online ? offlineMessage(updatedAt).replace('Offline', 'Can’t reach server') : offlineMessage(updatedAt)}
      </Text>
    </View>
  );
}

export function KV({ k, v, vColor }: { k: string; v: string; vColor?: string }) {
  return (
    <Row style={{ justifyContent: 'space-between' }}>
      <T variant="muted">{k}</T>
      <T style={{ fontWeight: '700', flexShrink: 1, textAlign: 'right' }} color={vColor} tabular>
        {v}
      </T>
    </Row>
  );
}

export type { Palette };
