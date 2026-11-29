import { fireEvent, render, screen } from '@testing-library/react-native';
import React from 'react';
import type { Delivery, Transaction } from '../src/api/types';
import { RecentDeliveries, RecentTransactions } from '../src/screens/StationDetailScreen';
import { SettingsProvider } from '../src/settings/SettingsProvider';

jest.mock('expo-router', () => ({ useRouter: () => ({ push: jest.fn() }), Stack: { Screen: () => null } }));

const tx = (id: number, amount: number, fiscal_status: Transaction['fiscal_status']): Transaction => ({
  id,
  ended_at: '2026-11-29T08:41:00+02:00',
  pump_no: 1,
  nozzle_no: 1,
  product_code: 'PETROL',
  volume_l: amount / 31.85,
  price: 31.85,
  amount,
  tag: null,
  fiscal_status,
  zra_rcpt_no: fiscal_status === 'signed' ? `R-${id}` : null,
});

const wrap = (ui: React.ReactElement) => render(<SettingsProvider initial={{}}>{ui}</SettingsProvider>);

describe('RecentTransactions', () => {
  it('is collapsed by default, summarising the count and total, and expands on tap', async () => {
    await wrap(<RecentTransactions transactions={[tx(1, 500, 'signed'), tx(2, 250.5, 'pending')]} />);
    expect(screen.getByTestId('recent-tx-summary')).toHaveTextContent('2 today · K 750.50 · 1 awaiting ZRA');
    expect(screen.queryByTestId('tx-1')).toBeNull();
    expect(screen.getByTestId('recent-tx-toggle').props.accessibilityState).toMatchObject({ expanded: false });

    await fireEvent.press(screen.getByTestId('recent-tx-toggle'));
    expect(screen.getByTestId('tx-1')).toHaveTextContent(/R-1/);
    expect(screen.getByTestId('tx-2')).toHaveTextContent(/pending/);
    expect(screen.getByText('Hide ▴')).toBeTruthy();

    await fireEvent.press(screen.getByTestId('recent-tx-toggle'));
    expect(screen.queryByTestId('tx-1')).toBeNull();
  });

  it('says "Latest" when the list is a full page, since there may be more today', async () => {
    await wrap(<RecentTransactions limit={2} transactions={[tx(1, 500, 'signed'), tx(2, 250.5, 'signed')]} />);
    expect(screen.getByTestId('recent-tx-summary')).toHaveTextContent('Latest 2 · K 750.50');
  });

  it('says when there are no transactions and offers nothing to expand', async () => {
    await wrap(<RecentTransactions transactions={[]} />);
    expect(screen.getByTestId('recent-tx-summary')).toHaveTextContent('None today');
    expect(screen.queryByText('Show ▾')).toBeNull();
  });
});

const delivery = (id: number, received: number, invoiced: number | null): Delivery => ({
  id,
  tank_no: 1,
  product_code: 'PETROL',
  started_at: '2026-11-28T09:00:00+02:00',
  ended_at: '2026-11-28T09:40:00+02:00',
  start_volume_l: 5000,
  end_volume_l: 5000 + received,
  received_volume_l: received,
  delivery_note_no: `DN-${id}`,
  supplier: 'Puma Energy',
  invoiced_volume_l: invoiced,
});

describe('RecentDeliveries', () => {
  it('is collapsed by default with count, litres and invoice differences, and expands on tap', async () => {
    await wrap(<RecentDeliveries deliveries={[delivery(1, 20000, 20000), delivery(2, 14880, 15000)]} />);
    expect(screen.getByTestId('deliveries-summary')).toHaveTextContent('2 deliveries · 34,880 L received · 1 differ from invoice');
    expect(screen.queryByTestId('delivery-1')).toBeNull();

    await fireEvent.press(screen.getByTestId('deliveries-toggle'));
    expect(screen.getByTestId('delivery-1')).toHaveTextContent(/DN-1/);
    expect(screen.getByTestId('delivery-2')).toHaveTextContent(/difference -120 L/);

    await fireEvent.press(screen.getByTestId('deliveries-toggle'));
    expect(screen.queryByTestId('delivery-2')).toBeNull();
  });

  it('says when there are none, or when deliveries could not be loaded', async () => {
    const { rerender } = await wrap(<RecentDeliveries deliveries={[]} />);
    expect(screen.getByTestId('deliveries-summary')).toHaveTextContent('None recorded');
    expect(screen.queryByText('Show ▾')).toBeNull();
    await rerender(
      <SettingsProvider initial={{}}>
        <RecentDeliveries deliveries={undefined} failed />
      </SettingsProvider>,
    );
    expect(screen.getByTestId('deliveries-summary')).toHaveTextContent('Deliveries unavailable');
  });
});
