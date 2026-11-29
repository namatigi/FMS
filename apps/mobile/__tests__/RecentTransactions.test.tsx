import { fireEvent, render, screen } from '@testing-library/react-native';
import React from 'react';
import type { Transaction } from '../src/api/types';
import { RecentTransactions } from '../src/screens/StationDetailScreen';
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
