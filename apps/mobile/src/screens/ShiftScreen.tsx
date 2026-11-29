import { Stack, useRouter } from 'expo-router';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, TextInput, useWindowDimensions, View } from 'react-native';
import { ApiError, errorMessage } from '../api/client';
import { useCloseShift, useCurrentShift, useOpenShift, usePumps, useShift, useShiftHistory, useSinceLastShift } from '../api/queries';
import type { Pump, ShiftApproval, ShiftDetail, Station } from '../api/types';
import { biometricAvailable, biometricPrompt } from '../auth/biometrics';
import { AttendantSales } from '../components/AttendantSales';
import { StationHeader, WithMyStation } from '../components/MyStation';
import { cashDiffStyle, ShiftSummary } from '../components/ShiftSummary';
import { Badge, Button, Card, Empty, ErrorBox, Field, Loading, OfflineBanner, Row, Screen, Section, T, useIsOnline } from '../components/ui';
import { formatDateTime, formatLitres, formatNumber, formatTimeHHMM, formatZmw, productLabel, toNum } from '../lib/format';
import { manualReadings, nozzleRefs, parseDecimal, type NozzleRef } from '../lib/shift';
import { font, radius, space, TAP, useTheme } from '../theme';

/** Message for a failed open/close, with clear wording for the 409 races. */
export function shiftErrorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.code === 'shift_already_open') {
      return 'A shift is already open at this station, probably opened on another device. It is shown below.';
    }
    if (e.code === 'shift_not_open') {
      return 'This shift is no longer open, probably closed on another device. The screen has been refreshed.';
    }
  }
  return errorMessage(e);
}

function Toggle({ label, value, onChange, testID }: { label: string; value: boolean; onChange: (v: boolean) => void; testID?: string }) {
  const t = useTheme();
  return (
    <Pressable
      testID={testID}
      accessibilityRole="switch"
      accessibilityState={{ checked: value }}
      accessibilityLabel={label}
      onPress={() => onChange(!value)}
      style={{
        minHeight: TAP,
        flexDirection: 'row',
        alignItems: 'center',
        gap: space.md,
        paddingHorizontal: space.md,
        borderRadius: radius.md,
        borderWidth: 2,
        borderColor: value ? t.primary : t.border,
        backgroundColor: t.surface,
      }}
    >
      <View
        style={{
          width: 24,
          height: 24,
          borderRadius: 6,
          borderWidth: 2,
          borderColor: value ? t.primary : t.border,
          backgroundColor: value ? t.primary : 'transparent',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {value ? <T color={t.primaryText} style={{ fontWeight: '900', fontSize: font.sm }}>✓</T> : null}
      </View>
      <T style={{ flex: 1, fontWeight: '700' }}>{label}</T>
    </Pressable>
  );
}

/**
 * Manual totaliser entry ("from the pump display") per pump/nozzle.
 *
 * Each field shows the nozzle's current totaliser, i.e. what its pump display reads: the value
 * reported with its latest sale. Fields follow the live pump data (refetched when the editor
 * opens, then every 30 s) until the operator types in one; typed fields keep the typed value.
 */
function useReadingsEntry(pumps: Pump[] | undefined, refresh?: () => void) {
  const [enabled, setEnabledState] = useState(false);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const refs: NozzleRef[] | null = useMemo(() => (enabled ? nozzleRefs(pumps ?? [], productLabel) : null), [enabled, pumps]);
  const values: Record<string, string> = useMemo(
    () => Object.fromEntries((refs ?? []).map((r) => [r.key, edits[r.key] ?? r.initial])),
    [refs, edits],
  );
  const setEnabled = (on: boolean) => {
    setEnabledState(on);
    setEdits({});
    setErrors({});
    if (on) refresh?.(); // show the totalisers as they are now, not the cached copy
  };
  const edit = (key: string, v: string) => setEdits((cur) => ({ ...cur, [key]: v }));
  /** Back to the value the pump reported. */
  const reset = (key: string) => {
    setEdits(({ [key]: _drop, ...rest }) => rest);
    setErrors(({ [key]: _gone, ...rest }) => rest);
  };
  /** Readings to send (undefined = all automatic), or null when some input is invalid. */
  const collect = () => {
    if (!refs) return undefined;
    const res = manualReadings(refs, values);
    setErrors(res.errors);
    if (Object.keys(res.errors).length) return null;
    return res.readings.length ? res.readings : undefined;
  };
  return { refs, values, edit, reset, edited: (key: string) => key in edits, editedCount: Object.keys(edits).length, errors, enabled, setEnabled, collect };
}

/**
 * Faster entry walking the forecourt: the keyboard's Next key moves to the following nozzle, focusing
 * a field selects its value so typing replaces it, and an edited field can go back to the pump value.
 */
function ReadingsEditor({ entry, phase }: { entry: ReturnType<typeof useReadingsEntry>; phase: 'open' | 'close' }) {
  const t = useTheme();
  const inputs = useRef<(React.ComponentRef<typeof TextInput> | null)[]>([]);
  if (!entry.refs) return null;
  if (!entry.refs.length) return <Empty text="No pumps reported yet; readings will be taken automatically." />;
  const last = entry.refs.length - 1;
  return (
    <View style={{ gap: space.md }}>
      <T variant="muted">
        Each nozzle shows its current totaliser, as on the pump display, and updates as sales come in. Change only a
        nozzle whose pump display shows something different; the others are recorded as shown. Use Next on the
        keyboard to go from nozzle to nozzle.
      </T>
      <T variant="small" testID={`${phase}-readings-progress`}>
        {entry.editedCount
          ? `${entry.editedCount} of ${entry.refs.length} nozzles changed by you`
          : `All ${entry.refs.length} nozzles as reported by the pumps`}
      </T>
      {entry.refs.map((r, i) => (
        <View key={r.key} style={{ gap: 2 }}>
          <Field
            ref={(el) => {
              inputs.current[i] = el;
            }}
            testID={`${phase}-reading-${r.key}`}
            label={`${r.label} (litres)`}
            keyboardType="decimal-pad"
            inputMode="decimal"
            selectTextOnFocus
            returnKeyType={i < last ? 'next' : 'done'}
            submitBehavior={i < last ? 'submit' : 'blurAndSubmit'}
            onSubmitEditing={() => inputs.current[i + 1]?.focus()}
            value={entry.values[r.key] ?? ''}
            placeholder="Totaliser litres"
            error={entry.errors[r.key]}
            onChangeText={(v) => entry.edit(r.key, v)}
          />
          <Row style={{ justifyContent: 'space-between' }}>
            <T variant="small" testID={`${phase}-reading-${r.key}-asof`} style={{ flex: 1 }}>
              {entry.edited(r.key)
                ? 'Entered by you'
                : r.asOf
                  ? `Pump display as at ${formatTimeHHMM(r.asOf)}`
                  : 'No sale reported yet'}
            </T>
            {entry.edited(r.key) ? (
              <Pressable
                testID={`${phase}-reading-${r.key}-reset`}
                accessibilityRole="button"
                accessibilityLabel={`Use the pump value for ${r.label}`}
                onPress={() => entry.reset(r.key)}
                hitSlop={12}
              >
                <T color={t.primary} style={{ fontWeight: '700' }}>Use pump value</T>
              </Pressable>
            ) : null}
          </Row>
        </View>
      ))}
    </View>
  );
}

function OpenShiftForm({
  station,
  pumps,
  refreshPumps,
  onConflict,
}: {
  station: Station;
  pumps: Pump[] | undefined;
  refreshPumps?: () => void;
  onConflict: () => void;
}) {
  const t = useTheme();
  const online = useIsOnline();
  const open = useOpenShift(station.id);
  const entry = useReadingsEntry(pumps, refreshPumps);
  const [notes, setNotes] = useState('');
  const [error, setError] = useState<string | null>(null);

  const submit = () => {
    setError(null);
    const readings = entry.collect();
    if (readings === null) return setError('Fix the highlighted readings.');
    open.mutate(
      { ...(readings ? { readings } : {}), ...(notes.trim() ? { notes: notes.trim() } : {}) },
      {
        onError: (e) => {
          setError(shiftErrorMessage(e));
          if (e instanceof ApiError && e.status === 409) onConflict();
        },
      },
    );
  };

  return (
    <Card testID="open-shift-form">
      <Row style={{ justifyContent: 'space-between' }}>
        <T variant="h2">No open shift</T>
        <Badge label="CLOSED" color={t.warning} />
      </Row>
      <T variant="muted">Opening a shift records each nozzle&apos;s totaliser as the starting meter reading.</T>
      <SinceLastShift stationId={station.id} />
      <Toggle
        testID="open-manual-toggle"
        label="Enter readings from the pump display"
        value={entry.enabled}
        onChange={entry.setEnabled}
      />
      <ReadingsEditor entry={entry} phase="open" />
      <Field testID="open-notes" label="Notes (optional)" value={notes} onChangeText={setNotes} multiline placeholder="e.g. handover from night shift" />
      {error ? <T color={t.danger} style={{ fontWeight: '700' }} testID="open-shift-error">{error}</T> : null}
      <Button
        testID="open-shift-button"
        title={entry.enabled ? 'Open shift with these readings' : 'Open shift'}
        onPress={submit}
        loading={open.isPending}
        disabled={!online}
      />
      {!online ? <T variant="muted">You are offline. Connect to open a shift.</T> : null}
    </Card>
  );
}

/** While no shift is open: sales since the last one closed are in no shift. */
function SinceLastShift({ stationId }: { stationId: string }) {
  const t = useTheme();
  const q = useSinceLastShift(stationId);
  const g = q.data;
  if (!g || g.tx_count === 0) return null;
  return (
    <View
      testID="since-last-shift"
      accessibilityRole="alert"
      style={{ gap: 2, padding: space.md, borderRadius: radius.md, borderWidth: 2, borderColor: t.warning }}
    >
      <T style={{ fontWeight: '800' }} color={t.warning}>
        ▲ {formatNumber(g.tx_count)} {g.tx_count === 1 ? 'sale' : 'sales'} with no shift open
      </T>
      <T variant="muted">
        {formatLitres(g.volume_l, 2)} ({formatZmw(g.amount)}) sold since the last shift closed at {formatTimeHHMM(g.since)}. These are not
        counted in any shift. Open a shift now, and use &quot;Hand over&quot; when closing so the next shift starts straight away.
      </T>
    </View>
  );
}

/** Message for a failed approval (wrong/missing password, lockout). */
function approvalErrorMessage(e: unknown): string | null {
  if (e instanceof ApiError) {
    if (e.code === 'approval_failed') return 'That password is not correct. Try again.';
    if (e.code === 'approval_required') return 'Enter your password to approve.';
    if (e.code === 'account_locked') return 'Too many wrong passwords. Try again in 15 minutes.';
  }
  return null;
}

/** The close form shown in the bottom sheet: cash vs expected, optional readings and notes, then approval. */
function CloseShiftForm({
  station,
  shift,
  pumps,
  refreshPumps,
  onClosed,
  onConflict,
  onCancel,
}: {
  station: Station;
  shift: ShiftDetail;
  pumps: Pump[] | undefined;
  refreshPumps?: () => void;
  onClosed: (s: ShiftDetail) => void;
  onConflict: () => void;
  onCancel: () => void;
}) {
  const t = useTheme();
  const online = useIsOnline();
  const close = useCloseShift(station.id);
  const entry = useReadingsEntry(pumps, refreshPumps);
  const [cash, setCash] = useState('');
  const [cashError, setCashError] = useState<string | null>(null);
  const [momo, setMomo] = useState('');
  const [card, setCard] = useState('');
  const [nonCashError, setNonCashError] = useState<string | null>(null);
  const [notes, setNotes] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<{
    cash: number;
    momo: number;
    card: number;
    readings: ReturnType<typeof entry.collect>;
  } | null>(null);
  const [password, setPassword] = useState('');
  const [approvalError, setApprovalError] = useState<string | null>(null);
  const [bioReady, setBioReady] = useState(false);
  const [notesError, setNotesError] = useState<string | null>(null);
  // Open the next shift straight away from the closing readings (no fuel falls between shifts).
  const [handover, setHandover] = useState(true);

  // PTS-2 sales carry no payment method: the operator declares mobile money and card from the MoMo
  // statement and card terminal report, and the drawer should hold the rest of the sales.
  const sales = toNum(shift.summary.totals.recorded_amount) ?? 0;
  const amountOf = (v: string) => {
    const n = parseDecimal(v);
    return n === null ? 0 : n; // blank = none
  };
  const momoN = amountOf(momo);
  const cardN = amountOf(card);
  const nonCashOk = !Number.isNaN(momoN) && !Number.isNaN(cardN);
  const nonCash = nonCashOk ? momoN + cardN : 0;
  const expected = Math.round((sales - nonCash) * 100) / 100;
  const typed = parseDecimal(cash);
  const typedOk = typed !== null && !Number.isNaN(typed);
  // Declared takings (cash + mobile money + card) against recorded sales.
  const diffValue = typedOk && nonCashOk ? Math.round((typed + nonCash - sales) * 100) / 100 : null;
  const diff = cashDiffStyle(t, diffValue);
  // Above this difference a note explaining it is required (the API enforces the same rule).
  const noteThreshold = toNum(shift.summary.cash_note_threshold) ?? 50;
  const noteRequired = diffValue !== null && Math.abs(diffValue) > noteThreshold;

  useEffect(() => {
    let live = true;
    biometricAvailable().then((ok) => {
      if (live) setBioReady(ok);
    });
    return () => {
      live = false;
    };
  }, []);

  const review = () => {
    setError(null);
    if (!typedOk) {
      setCashError(typed === null ? 'Enter the cash counted' : 'Enter an amount in Kwacha, e.g. 12500.50');
      return;
    }
    setCashError(null);
    if (!nonCashOk) {
      setNonCashError('Enter mobile money and card in Kwacha, e.g. 1500.00, or leave them blank.');
      return;
    }
    setNonCashError(null);
    if (noteRequired && !notes.trim()) {
      const by = formatZmw(Math.abs(diffValue ?? 0));
      setNotesError(`The takings are ${(diffValue ?? 0) < 0 ? 'short' : 'over'} by ${by}. Explain the difference before closing.`);
      return;
    }
    setNotesError(null);
    const readings = entry.collect();
    if (readings === null) return setError('Fix the highlighted readings.');
    setApprovalError(null);
    setPassword('');
    setConfirm({ cash: typed, momo: momoN, card: cardN, readings });
  };

  const submit = (approval: ShiftApproval) => {
    if (!confirm) return;
    setApprovalError(null);
    close.mutate(
      {
        shiftId: shift.id,
        body: {
          approval,
          cash_declared: confirm.cash,
          ...(confirm.momo > 0 ? { mobile_money_declared: confirm.momo } : {}),
          ...(confirm.card > 0 ? { card_declared: confirm.card } : {}),
          ...(handover ? { handover: true } : {}),
          ...(confirm.readings ? { readings: confirm.readings } : {}),
          ...(notes.trim() ? { notes: notes.trim() } : {}),
        },
      },
      {
        onSuccess: (s) => {
          setConfirm(null);
          setPassword('');
          onClosed(s);
        },
        onError: (e) => {
          const msg = approvalErrorMessage(e);
          if (msg) {
            // Stay on the approval step so the operator can try again.
            setPassword('');
            setApprovalError(msg);
            return;
          }
          setConfirm(null);
          if (e instanceof ApiError && e.code === 'note_required') {
            setNotesError(`${e.message.charAt(0).toUpperCase()}${e.message.slice(1)}.`);
            return;
          }
          setError(shiftErrorMessage(e));
          if (e instanceof ApiError && e.status === 409) onConflict();
        },
      },
    );
  };

  const approveWithBiometrics = async () => {
    setApprovalError(null);
    if (await biometricPrompt('Approve closing the shift')) submit({ method: 'biometric' });
    else setApprovalError('Fingerprint or face not recognised. Use your password instead.');
  };

  const approveWithPassword = () => {
    if (!password) return setApprovalError('Enter your password to approve.');
    submit({ method: 'password', password });
  };

  return (
    <View testID="close-shift-form" style={{ gap: space.md }}>
      <Row style={{ justifyContent: 'space-between' }}>
        <T variant="h2">Close shift</T>
        <Pressable testID="close-sheet-cancel" accessibilityRole="button" onPress={onCancel} style={{ minHeight: TAP, justifyContent: 'center' }}>
          <T color={t.primary} style={{ fontWeight: '700' }}>
            Cancel
          </T>
        </Pressable>
      </Row>

      <View
        testID="close-expected"
        style={{ gap: 2, padding: space.md, borderRadius: radius.md, backgroundColor: t.bg, borderWidth: 1, borderColor: t.border }}
      >
        <Row style={{ justifyContent: 'space-between' }}>
          <T variant="muted">Expected cash</T>
          <T style={{ fontWeight: '800' }}>{formatZmw(expected)}</T>
        </Row>
        <T variant="small">
          {nonCash > 0
            ? `Sales ${formatZmw(sales)} (${formatNumber(shift.summary.totals.tx_count)}) less mobile money and card.`
            : `Sales recorded so far (${formatNumber(shift.summary.totals.tx_count)} sales). Enter mobile money and card below.`}
        </T>
      </View>

      <Row gap={space.md}>
        <View style={{ flex: 1 }}>
          <Field
            testID="close-momo"
            label="Mobile money (K)"
            keyboardType="decimal-pad"
            inputMode="decimal"
            value={momo}
            onChangeText={(v) => {
              setMomo(v);
              setNonCashError(null);
              setConfirm(null);
            }}
            placeholder="None"
          />
        </View>
        <View style={{ flex: 1 }}>
          <Field
            testID="close-card"
            label="Card (K)"
            keyboardType="decimal-pad"
            inputMode="decimal"
            value={card}
            onChangeText={(v) => {
              setCard(v);
              setNonCashError(null);
              setConfirm(null);
            }}
            placeholder="None"
          />
        </View>
      </Row>
      {nonCashError ? (
        <T color={t.danger} variant="muted" testID="close-noncash-error">
          {nonCashError}
        </T>
      ) : null}
      {(() => {
        // Sales tagged as mobile money / card in the app during the shift: a guide, not the declaration.
        const tagged = shift.summary.payments?.tagged;
        if (!tagged || !(tagged.mobile_money || tagged.card)) return null;
        const fill = () => {
          setMomo(tagged.mobile_money ? tagged.mobile_money.toFixed(2) : '');
          setCard(tagged.card ? tagged.card.toFixed(2) : '');
          setNonCashError(null);
          setConfirm(null);
        };
        // Below what was tagged, the cloud alerts the owner when the shift closes (UndeclaredNonCash):
        // say so before closing, so a typo can be fixed rather than becoming an alert.
        const short = [
          nonCashOk && tagged.mobile_money - momoN > 0.5 ? `mobile money ${formatZmw(tagged.mobile_money - momoN)}` : null,
          nonCashOk && tagged.card - cardN > 0.5 ? `card ${formatZmw(tagged.card - cardN)}` : null,
        ].filter(Boolean);
        return (
          <View style={{ gap: space.xs }}>
            <Row style={{ justifyContent: 'space-between' }}>
              <T variant="small" style={{ flex: 1 }} testID="close-tagged">
                Tagged in the app: mobile money {formatZmw(tagged.mobile_money)} · card {formatZmw(tagged.card)}
              </T>
              <Pressable testID="close-use-tagged" accessibilityRole="button" onPress={fill} hitSlop={12}>
                <T color={t.primary} style={{ fontWeight: '700' }}>Use these</T>
              </Pressable>
            </Row>
            {short.length ? (
              <T color={t.warning} style={{ fontWeight: '700' }} testID="close-undeclared-warning">
                ⚠ Less than tagged: {short.join(' and ')}. If you close like this, the owner is alerted.
              </T>
            ) : null}
          </View>
        );
      })()}

      <Field
        testID="close-cash"
        label="Cash counted (K)"
        keyboardType="decimal-pad"
        inputMode="decimal"
        value={cash}
        onChangeText={(v) => {
          setCash(v);
          setConfirm(null);
        }}
        placeholder="Type the amount counted"
        error={cashError}
      />
      {typedOk ? (
        <View style={{ flexDirection: 'row', justifyContent: 'space-between' }} testID="close-cash-diff">
          <T variant="muted">Difference</T>
          <T style={{ fontWeight: '800' }} color={diff.color}>
            {diff.label}
          </T>
        </View>
      ) : null}

      <Toggle
        testID="close-manual-toggle"
        label="Enter closing readings from the pump display"
        value={entry.enabled}
        onChange={(v) => {
          entry.setEnabled(v);
          setConfirm(null);
        }}
      />
      <ReadingsEditor entry={entry} phase="close" />
      <Field
        testID="close-notes"
        label={noteRequired ? 'Reason for the difference (required)' : 'Notes (optional)'}
        value={notes}
        onChangeText={(v) => {
          setNotes(v);
          setNotesError(null);
          setConfirm(null);
        }}
        multiline
        placeholder={noteRequired ? 'e.g. K 200 paid by mobile money' : undefined}
        error={notesError}
      />
      <Toggle
        testID="close-handover-toggle"
        label="Hand over: open the next shift straight away"
        value={handover}
        onChange={(v) => {
          setHandover(v);
          setConfirm(null);
        }}
      />
      <T variant="small">
        {handover
          ? 'The next shift starts from these closing readings, so no sale falls between shifts.'
          : 'No shift will be open until someone opens one. Sales in between are not counted in any shift.'}
      </T>
      {error ? (
        <T color={t.danger} style={{ fontWeight: '700' }} testID="close-shift-error">
          {error}
        </T>
      ) : null}

      {confirm ? (
        <View
          testID="close-confirm"
          accessibilityRole="alert"
          style={{ gap: space.sm, padding: space.md, borderRadius: radius.md, borderWidth: 2, borderColor: t.warning }}
        >
          <T style={{ fontWeight: '800' }}>
            Close this shift with {formatZmw(confirm.cash)} cash
            {confirm.momo > 0 ? `, ${formatZmw(confirm.momo)} mobile money` : ''}
            {confirm.card > 0 ? `, ${formatZmw(confirm.card)} card` : ''} declared
            {confirm.readings ? ` and ${confirm.readings.length} manual reading${confirm.readings.length > 1 ? 's' : ''}` : ''}
            {handover ? ', then open the next shift' : ''}? This can&apos;t be undone.
          </T>
          <T variant="muted">{bioReady ? 'Approve with your fingerprint or face, or with your password.' : 'Approve with your password.'}</T>
          {bioReady ? (
            <Button
              testID="close-approve-biometric"
              title="Approve with fingerprint or face"
              variant="danger"
              onPress={approveWithBiometrics}
              loading={close.isPending}
              disabled={!online}
            />
          ) : null}
          <Field
            testID="close-password"
            label={bioReady ? 'Or your password' : 'Your password'}
            secureTextEntry
            autoCapitalize="none"
            autoComplete="current-password"
            textContentType="password"
            value={password}
            onChangeText={(v) => {
              setPassword(v);
              setApprovalError(null);
            }}
            onSubmitEditing={approveWithPassword}
            error={approvalError}
          />
          <Button
            testID="close-approve-password"
            title="Approve and close shift"
            variant={bioReady ? 'secondary' : 'danger'}
            onPress={approveWithPassword}
            loading={close.isPending}
            disabled={!online}
          />
          <Button testID="close-cancel-button" title="Back" variant="secondary" onPress={() => setConfirm(null)} />
        </View>
      ) : (
        <Button testID="close-shift-button" title="Review and close" onPress={review} disabled={!online} />
      )}
      {!online ? <T variant="muted">You are offline. Connect to close the shift.</T> : null}
    </View>
  );
}

/** Pinned under the open shift: expected cash and the button that opens the close sheet. */
function CloseShiftBar({ shift, onPress }: { shift: ShiftDetail; onPress: () => void }) {
  const t = useTheme();
  const online = useIsOnline();
  return (
    <View
      testID="close-shift-bar"
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        gap: space.md,
        paddingHorizontal: space.lg,
        paddingVertical: space.sm,
        borderTopWidth: 1,
        borderTopColor: t.border,
        backgroundColor: t.surface,
      }}
    >
      <View style={{ flex: 1 }}>
        <T variant="small">Sales so far</T>
        <T style={{ fontWeight: '800' }} numberOfLines={1}>
          {formatZmw(shift.summary.totals.recorded_amount)}
        </T>
      </View>
      <View style={{ flex: 1 }}>
        <Button testID="close-shift-open" title="Close shift" onPress={onPress} disabled={!online} />
      </View>
    </View>
  );
}

/** Bottom sheet holding the close form. */
function CloseShiftSheet({ visible, onDismiss, children }: { visible: boolean; onDismiss: () => void; children: React.ReactNode }) {
  const t = useTheme();
  const { height } = useWindowDimensions();
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onDismiss}>
      <View style={{ flex: 1, justifyContent: 'flex-end', backgroundColor: 'rgba(0,0,0,0.55)' }}>
        <Pressable style={{ flex: 1 }} onPress={onDismiss} accessibilityLabel="Close the sheet" testID="close-sheet-backdrop" />
        <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <View
            testID="close-sheet"
            style={{
              maxHeight: height * 0.9,
              backgroundColor: t.surface,
              borderTopLeftRadius: radius.lg,
              borderTopRightRadius: radius.lg,
              borderTopWidth: 1,
              borderColor: t.border,
            }}
          >
            <View style={{ alignSelf: 'center', width: 40, height: 4, borderRadius: 2, backgroundColor: t.border, marginTop: space.sm }} />
            <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ padding: space.lg, paddingBottom: space.xl }}>
              {children}
            </ScrollView>
          </View>
        </KeyboardAvoidingView>
      </View>
    </Modal>
  );
}

function ShiftHistory({ stationId, currentId }: { stationId: string; currentId?: ShiftDetail['id'] }) {
  const t = useTheme();
  const router = useRouter();
  const q = useShiftHistory(stationId, 20);
  const rows = (q.data ?? []).filter((s) => String(s.id) !== String(currentId ?? ''));
  return (
    <Section title="Shift history">
      {q.isPending ? <Loading /> : null}
      {q.isError && !q.data ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : null}
      {q.isSuccess && rows.length === 0 ? <Empty text="No earlier shifts." /> : null}
      {rows.map((s) => (
        <Card
          key={String(s.id)}
          testID={`shift-row-${s.id}`}
          onPress={() => router.push(`/shift/${s.id}`)}
          accessibilityLabel={`Shift opened ${formatDateTime(s.opened_at)}, ${s.status}`}
        >
          <Row style={{ justifyContent: 'space-between' }}>
            <T style={{ fontWeight: '800', flex: 1 }}>
              {formatDateTime(s.opened_at)} – {s.closed_at ? formatDateTime(s.closed_at) : 'now'}
            </T>
            <Badge label={s.status.toUpperCase()} color={s.status === 'open' ? t.success : t.textMuted} />
          </Row>
          {s.status === 'closed' && s.cash_difference != null ? (
            (() => {
              const d = cashDiffStyle(t, s.cash_difference);
              return (
                <Row>
                  <Badge label={`${d.icon} ${d.label}`.toUpperCase()} color={d.color} testID={`shift-row-${s.id}-result`} />
                  {s.recorded_amount != null ? <T variant="small">sales {formatZmw(s.recorded_amount)}</T> : null}
                </Row>
              );
            })()
          ) : null}
          <T variant="muted">
            {s.opened_by_name ?? '—'}
            {s.closed_by_name && s.closed_by_name !== s.opened_by_name ? ` → ${s.closed_by_name}` : ''}
            {s.cash_declared != null ? ` · cash ${formatZmw(s.cash_declared)}` : ''}
            {toNum(s.mobile_money_declared) ? ` · MoMo ${formatZmw(s.mobile_money_declared)}` : ''}
            {toNum(s.card_declared) ? ` · card ${formatZmw(s.card_declared)}` : ''}
          </T>
        </Card>
      ))}
    </Section>
  );
}

function ShiftView({ station }: { station: Station }) {
  const t = useTheme();
  const current = useCurrentShift(station.id);
  const pumps = usePumps(station.id);
  const [lastClosed, setLastClosed] = useState<ShiftDetail | null>(null);
  const [closing, setClosing] = useState(false);
  const shift = current.data ?? null;
  const refetch = () => {
    current.refetch();
    pumps.refetch();
  };

  return (
    <View style={{ flex: 1, backgroundColor: t.bg }}>
      <Screen refreshing={current.isRefetching} onRefresh={refetch} updatedAt={current.dataUpdatedAt || undefined}>
        <OfflineBanner updatedAt={current.dataUpdatedAt || undefined} failed={current.isError && current.data !== undefined} />
        <StationHeader station={station} />

        {lastClosed ? (
          <View testID="closed-shift-result" style={{ gap: space.md }}>
            <Card style={{ borderWidth: 2, borderColor: t.success }}>
              <T variant="title">{lastClosed.next_shift ? 'Shift closed and handed over' : 'Shift closed'}</T>
              <T variant="muted">
                {lastClosed.next_shift ? 'The next shift is open. ' : ''}Check the cash difference and unrecorded litres below.
              </T>
            </Card>
            <ShiftSummary shift={lastClosed} testID="closed-shift-summary" />
            <Button testID="dismiss-closed" title="Done" variant="secondary" onPress={() => setLastClosed(null)} />
          </View>
        ) : null}

        {current.isPending ? <Loading label="Loading shift…" /> : null}
        {current.isError && current.data === undefined ? <ErrorBox error={current.error} onRetry={refetch} /> : null}

        {current.isSuccess || current.data !== undefined ? (
          shift ? (
            <>
              <Section title="Current shift">
                <ShiftSummary shift={shift} testID="open-shift-summary" />
                <T variant="small">Meter litres update with each sale while the shift is open.</T>
              </Section>
            </>
          ) : (
            <OpenShiftForm station={station} pumps={pumps.data} refreshPumps={() => pumps.refetch()} onConflict={refetch} />
          )
        ) : null}

        <AttendantSales stationId={station.id} />

        <ShiftHistory stationId={station.id} currentId={shift?.id} />
      </Screen>
      {shift ? (
        <>
          <CloseShiftBar shift={shift} onPress={() => setClosing(true)} />
          <CloseShiftSheet visible={closing} onDismiss={() => setClosing(false)}>
            <CloseShiftForm
              key={String(shift.id)}
              station={station}
              shift={shift}
              pumps={pumps.data}
              refreshPumps={() => pumps.refetch()}
              onClosed={(s) => {
                setClosing(false);
                setLastClosed(s);
              }}
              onConflict={() => {
                setClosing(false);
                refetch();
              }}
              onCancel={() => setClosing(false)}
            />
          </CloseShiftSheet>
        </>
      ) : null}
    </View>
  );
}

export default function ShiftScreen() {
  return <WithMyStation>{(s) => <ShiftView station={s} />}</WithMyStation>;
}

/** A past shift's summary (route /shift/[id]). */
export function ShiftDetailScreen({ id }: { id: string }) {
  const q = useShift(id);
  return (
    <Screen refreshing={q.isRefetching} onRefresh={() => q.refetch()} updatedAt={q.dataUpdatedAt || undefined}>
      <Stack.Screen options={{ title: q.data ? `Shift ${formatDateTime(q.data.opened_at)}` : 'Shift' }} />
      <OfflineBanner updatedAt={q.dataUpdatedAt || undefined} failed={q.isError && !!q.data} />
      {q.isPending ? <Loading /> : null}
      {q.isError && !q.data ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : null}
      {q.data ? <ShiftSummary shift={q.data} /> : null}
    </Screen>
  );
}
