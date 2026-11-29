import React from 'react';
import { Pressable, View } from 'react-native';
import { useCurrentUser } from '../api/ApiContext';
import { ApiError } from '../api/client';
import { useSetNextPayment } from '../api/queries';
import type { PaymentType, Pump } from '../api/types';
import { formatTimeHHMM } from '../lib/format';
import { font, radius, space, TAP, useTheme } from '../theme';
import { PAYMENT_LABEL } from './Receipt';
import { Row, T } from './ui';

const STAFF = ['platform_admin', 'owner', 'manager', 'operator'];

/**
 * "Next sale paid by" on a pump card. ZRA signs a sale seconds after the nozzle hangs up, so the
 * attendant sets the payment type while the customer is fuelling; the next sale ending on this pump
 * is signed with it (cloud migration 012). Tapping the chosen type again clears it.
 */
export function NextPaymentPicker({ stationId, pump }: { stationId: string; pump: Pump }) {
  const t = useTheme();
  const user = useCurrentUser();
  const set = useSetNextPayment(stationId);
  if (!user || !STAFF.includes(user.role)) return null;
  const current = set.isPending ? set.variables?.payment_type ?? null : pump.next_payment?.payment_type ?? null;
  const id = `pump-${pump.pump_no}-next`;
  return (
    <View style={{ gap: space.xs }} testID={id}>
      <T style={{ fontWeight: '700' }}>Next sale paid by</T>
      <Row gap={0} style={{ borderRadius: radius.md, overflow: 'hidden', borderWidth: 2, borderColor: current ? t.primary : t.border }}>
        {(Object.keys(PAYMENT_LABEL) as PaymentType[]).map((p) => {
          const on = current === p;
          return (
            <Pressable
              key={p}
              testID={`${id}-${p}`}
              accessibilityRole="button"
              accessibilityState={{ selected: on }}
              accessibilityLabel={`Pump ${pump.pump_no}: next sale paid by ${PAYMENT_LABEL[p]}`}
              onPress={() => set.mutate({ pumpNo: pump.pump_no, payment_type: on ? null : p })}
              style={{ flex: 1, minHeight: TAP, alignItems: 'center', justifyContent: 'center', backgroundColor: on ? t.primary : t.surface }}
            >
              <T style={{ fontWeight: '800', fontSize: font.sm }} color={on ? t.primaryText : t.text}>
                {PAYMENT_LABEL[p]}
              </T>
            </Pressable>
          );
        })}
      </Row>
      {set.isError ? (
        <T color={t.danger} testID={`${id}-error`}>{set.error instanceof ApiError ? set.error.message : 'Could not save. Try again.'}</T>
      ) : (
        <T variant="small" testID={`${id}-hint`}>
          {current
            ? `The next sale ending on pump ${pump.pump_no} goes to ZRA as ${PAYMENT_LABEL[current].toLowerCase()}${
                pump.next_payment && !set.isPending ? ` (set ${formatTimeHHMM(pump.next_payment.set_at)}, for 15 min)` : ''
              }. Tap again to clear.`
            : 'Set while the customer fuels. Not set: the sale goes to ZRA as cash.'}
        </T>
      )}
    </View>
  );
}
