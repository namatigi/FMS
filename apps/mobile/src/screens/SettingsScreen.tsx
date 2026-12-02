import React, { useEffect, useState } from 'react';
import { Pressable, Switch, Text, View } from 'react-native';
import { showAlert } from '../lib/dialog';
import { useApi } from '../api/ApiContext';
import { errorMessage } from '../api/client';
import { useMe } from '../api/queries';
import { biometricAvailable, biometricPrompt, useAuth } from '../auth/AuthProvider';
import { Avatar, Button, Card, Field, KV, Row, Screen, Section, T } from '../components/ui';
import { API_ENVIRONMENTS, APP_VERSION, DEFAULT_API_URL } from '../config';
import { deviceDiffersFromStationTime, STATION_TIME_ZONE_LABEL } from '../lib/format';
import { syncNotificationPrefs, unregisterPush } from '../notifications/push';
import { useProfilePhoto, useProfilePhotoActions, type PhotoSource } from '../profilePhoto';
import { useSettings, type NotificationPrefs } from '../settings/SettingsProvider';
import { useFontsLoaded } from '../fonts';
import { font, radius, space, TAP, useTheme } from '../theme';
import { FONT_OPTIONS, fontFace, type FontChoice } from '../typography';

const ROLE_LABEL: Record<string, string> = {
  owner: 'Owner',
  manager: 'Station manager',
  operator: 'Station operator',
  platform_admin: 'Platform admin',
  erb_national: 'ERB (national)',
  erb_provincial: 'ERB (provincial)',
  zra_auditor: 'ZRA auditor',
};

function ToggleRow({ label, sub, value, onChange, testID }: {
  label: string;
  sub?: string;
  value: boolean;
  onChange: (v: boolean) => void;
  testID?: string;
}) {
  const t = useTheme();
  return (
    <Row style={{ justifyContent: 'space-between', minHeight: TAP }}>
      <View style={{ flex: 1, paddingRight: space.md }}>
        <T style={{ fontWeight: '700' }}>{label}</T>
        {sub ? <T variant="small">{sub}</T> : null}
      </View>
      <Switch
        testID={testID}
        accessibilityLabel={label}
        value={value}
        onValueChange={onChange}
        trackColor={{ true: t.primary, false: t.border }}
      />
    </Row>
  );
}

/** Pick the app's typeface: each option is shown in its own font, with figures and look-alike letters. */
function FontPicker({ value, onChange }: { value: FontChoice; onChange: (f: FontChoice) => void }) {
  const t = useTheme();
  const loaded = useFontsLoaded();
  return (
    <View style={{ gap: space.sm }} accessibilityRole="radiogroup" testID="font-picker">
      {FONT_OPTIONS.map((o) => {
        const on = value === o.id;
        return (
          <Pressable
            key={o.id}
            testID={`font-${o.id}`}
            accessibilityRole="radio"
            accessibilityState={{ checked: on }}
            accessibilityLabel={`Font: ${o.label}. ${o.description}`}
            onPress={() => onChange(o.id)}
            style={({ pressed }) => ({
              minHeight: TAP,
              padding: space.md,
              borderRadius: radius.md,
              borderWidth: 2,
              borderColor: on ? t.primary : t.border,
              backgroundColor: on ? t.surfaceAlt : t.surface,
              opacity: pressed ? 0.85 : 1,
              flexDirection: 'row',
              alignItems: 'center',
              gap: space.md,
            })}
          >
            <View
              style={{
                width: 22,
                height: 22,
                borderRadius: 11,
                borderWidth: 2,
                borderColor: on ? t.primary : t.textMuted,
                alignItems: 'center',
                justifyContent: 'center',
              }}
            >
              {on ? <View style={{ width: 10, height: 10, borderRadius: 5, backgroundColor: t.primary }} /> : null}
            </View>
            <View style={{ flex: 1, gap: 2 }}>
              <Text style={[{ color: t.text, fontSize: 17, lineHeight: 22 }, fontFace(o, '700', loaded)]}>{o.label}</Text>
              <Text style={[{ color: t.text, fontSize: 15, lineHeight: 20, fontVariant: ['tabular-nums'] }, fontFace(o, '400', loaded)]}>
                K 12,345.67 · 0O 1lI · Diesel LSD
              </Text>
              <T variant="small">{o.description}</T>
            </View>
          </Pressable>
        );
      })}
    </View>
  );
}

export default function SettingsScreen() {
  const t = useTheme();
  const api = useApi();
  const { user, logout } = useAuth();
  const me = useMe();
  const { settings, update } = useSettings();
  const [bioAvailable, setBioAvailable] = useState(false);
  const [apiUrl, setApiUrl] = useState(settings.apiUrlOverride);
  const [analyticsUrl, setAnalyticsUrl] = useState(settings.analyticsUrlOverride);
  const profile = me.data ?? user;
  const photo = useProfilePhoto();
  const photoActions = useProfilePhotoActions();
  const [photoMsg, setPhotoMsg] = useState<string | null>(null);
  const [photoBusy, setPhotoBusy] = useState(false);

  const pickPhoto = async (source: PhotoSource) => {
    setPhotoMsg(null);
    setPhotoBusy(true);
    try {
      const r = await photoActions.choose(source);
      if (r === 'denied') {
        setPhotoMsg(source === 'camera' ? 'Allow camera access in the phone settings to take a photo.' : 'Allow photo access in the phone settings to choose a photo.');
      } else if (r === 'too_large') {
        setPhotoMsg('That photo is too large (over 700 KB). Crop it closer or choose another one.');
      }
    } catch (e) {
      setPhotoMsg(errorMessage(e));
    } finally {
      setPhotoBusy(false);
    }
  };

  const removePhoto = async () => {
    setPhotoMsg(null);
    setPhotoBusy(true);
    try {
      await photoActions.remove();
    } catch (e) {
      setPhotoMsg(errorMessage(e));
    } finally {
      setPhotoBusy(false);
    }
  };

  useEffect(() => {
    biometricAvailable().then(setBioAvailable);
  }, []);

  const toggleBiometric = async (v: boolean) => {
    if (v) {
      const ok = await biometricPrompt('Confirm to enable biometric unlock');
      if (!ok) return;
    }
    update({ biometricEnabled: v, biometricOffered: true });
  };

  const setPref = (k: keyof NotificationPrefs, v: boolean) => {
    const next = { ...settings.notifications, [k]: v };
    update({ notifications: next });
    syncNotificationPrefs(api, next);
  };

  const applyEnv = (url: string, analytics: string) => {
    showAlert('Switch API environment?', `${url || DEFAULT_API_URL}\n\nYou will be signed out.`, [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Switch',
        style: 'destructive',
        onPress: async () => {
          await unregisterPush(api);
          await logout();
          update({ apiUrlOverride: url, analyticsUrlOverride: analytics });
        },
      },
    ]);
  };

  const onLogout = () =>
    showAlert('Sign out?', 'Cached data on this device will be cleared.', [
      { text: 'Cancel', style: 'cancel' },
      {
        text: 'Sign out',
        style: 'destructive',
        onPress: async () => {
          await unregisterPush(api);
          await logout();
        },
      },
    ]);

  const onRemovePhoto = () =>
    showAlert('Remove photo?', 'Your initials will be shown instead.', [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Remove', style: 'destructive', onPress: removePhoto },
    ]);

  return (
    <Screen>
      <Section title="Profile">
        <Card>
          <Row gap={space.lg}>
            <Avatar testID="settings-avatar" size={80} name={profile?.full_name || profile?.email} photo={photo} />
            <View style={{ flex: 1, gap: space.sm }}>
              <Button title={photo ? 'Change photo' : 'Choose photo'} variant="secondary" onPress={() => pickPhoto('library')} disabled={photoBusy} testID="photo-choose" />
              <Button title="Take photo" variant="secondary" onPress={() => pickPhoto('camera')} disabled={photoBusy} testID="photo-take" />
            </View>
          </Row>
          {photo ? (
            <Button title="Remove photo" variant="danger" onPress={onRemovePhoto} disabled={photoBusy} testID="photo-remove" />
          ) : null}
          {photoMsg ? <T variant="muted">{photoMsg}</T> : null}
          <T variant="muted">Your photo is saved to your account and shows on all your devices.</T>
          <T variant="h2">{profile?.full_name ?? '—'}</T>
          <KV k="Email" v={profile?.email ?? '—'} />
          <KV k="Role" v={ROLE_LABEL[profile?.role ?? ''] ?? profile?.role ?? '—'} />
        </Card>
      </Section>

      <Section title="Notifications">
        <Card>
          <ToggleRow label="Critical alerts" sub="Leaks, totaliser mismatch, station offline" value={settings.notifications.critical_alerts} onChange={(v) => setPref('critical_alerts', v)} />
          <ToggleRow label="Warning alerts" value={settings.notifications.warning_alerts} onChange={(v) => setPref('warning_alerts', v)} />
          <ToggleRow label="Low stock" sub="Tank below low-level threshold" value={settings.notifications.low_stock} onChange={(v) => setPref('low_stock', v)} />
          <ToggleRow label="Daily summary" value={settings.notifications.daily_summary} onChange={(v) => setPref('daily_summary', v)} />
        </Card>
      </Section>

      <Section title="Security">
        <Card>
          <ToggleRow
            testID="biometric-toggle"
            label="Biometric unlock"
            sub={bioAvailable ? 'Use fingerprint / Face ID to open the app' : 'Not available on this device'}
            value={settings.biometricEnabled}
            onChange={toggleBiometric}
          />
        </Card>
      </Section>

      <Section title="Appearance">
        <Row gap={0} style={{ borderRadius: radius.md, overflow: 'hidden', borderWidth: 2, borderColor: t.border }}>
          {(['system', 'light', 'dark'] as const).map((m) => (
            <Pressable
              key={m}
              accessibilityRole="button"
              accessibilityState={{ selected: settings.theme === m }}
              onPress={() => update({ theme: m })}
              style={{ flex: 1, minHeight: TAP, alignItems: 'center', justifyContent: 'center', backgroundColor: settings.theme === m ? t.primary : t.surface }}
            >
              <T style={{ fontWeight: '800', fontSize: font.md }} color={settings.theme === m ? t.primaryText : t.text}>
                {m === 'system' ? 'Auto' : m === 'light' ? 'Light (sun)' : 'Dark'}
              </T>
            </Pressable>
          ))}
        </Row>
        <T variant="label" style={{ marginTop: space.sm }}>Font</T>
        <FontPicker value={settings.font} onChange={(f) => update({ font: f })} />
        <T variant="small" testID="settings-station-time">
          Times are shown in Zambia time ({STATION_TIME_ZONE_LABEL}, UTC+2), as at the stations
          {deviceDiffersFromStationTime() ? ', not this phone’s time zone.' : '.'}
        </T>
      </Section>

      {__DEV__ ? (
        <Section title="API environment (dev only)">
          <Card>
            <KV k="Current" v={settings.apiUrlOverride || DEFAULT_API_URL} />
            {API_ENVIRONMENTS.map((e) => (
              <Button key={e.key} variant="secondary" title={`${e.label}`} onPress={() => applyEnv(e.key === 'default' ? '' : e.url, e.key === 'default' ? '' : e.analyticsUrl ?? '')} />
            ))}
            <Field label="Custom API origin" value={apiUrl} onChangeText={setApiUrl} autoCapitalize="none" autoCorrect={false} placeholder="http://192.168.1.10:8080" keyboardType="url" />
            <Field label="Analytics origin (optional)" value={analyticsUrl} onChangeText={setAnalyticsUrl} autoCapitalize="none" autoCorrect={false} placeholder="http://192.168.1.10:8090" keyboardType="url" />
            <Button title="Use custom" onPress={() => applyEnv(apiUrl.trim(), analyticsUrl.trim())} disabled={!apiUrl.trim()} />
          </Card>
        </Section>
      ) : null}

      <Button title="Sign out" variant="danger" onPress={onLogout} testID="logout" />
      <T variant="small" style={{ textAlign: 'center' }}>FMS mobile v{APP_VERSION}</T>
    </Screen>
  );
}
