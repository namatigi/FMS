import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { setupServer } from 'msw/node';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { handlers } from '../mocks/handlers';
import { AuthProvider } from '../auth/AuthContext';
import { tokenStore } from '../auth/tokenStore';
import { api } from '../api/endpoints';
import StationPerformance, { METRIC_VALUE, performanceCsv, scoreTone, standing } from '../pages/performance/StationPerformance';
import type { StationPerformance as Perf } from '../types';

const download = vi.hoisted(() => vi.fn());
vi.mock('../lib/csv', async (importOriginal) => ({ ...(await importOriginal<typeof import('../lib/csv')>()), downloadBlob: download }));

const server = setupServer(...handlers);
const seen: URL[] = [];
beforeAll(() => {
  server.listen({ onUnhandledRequest: 'bypass' });
  server.events.on('request:start', ({ request }) => {
    if (request.url.includes('/performance/stations')) seen.push(new URL(request.url));
  });
});
afterAll(() => server.close());
afterEach(() => {
  tokenStore.clear();
  seen.length = 0;
});

async function renderAs(email: string) {
  tokenStore.setSession(await api.login(email, 'ChangeMe123!'));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <AuthProvider>
          <StationPerformance />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const table = () => screen.findByRole('table', { name: 'Station ranking' });
const bodyRows = (t: HTMLElement) => within(t).getAllByRole('row').slice(1);

describe('standing / scoreTone', () => {
  it('gives top 3 and bottom 3 badges without overlap', () => {
    expect([1, 2, 3, 4, 5, 6, 7, 8].map((r) => standing(r, 8))).toEqual(['top', 'top', 'top', null, null, 'bottom', 'bottom', 'bottom']);
    // 4 stations: top 3, bottom 1
    expect([1, 2, 3, 4].map((r) => standing(r, 4))).toEqual(['top', 'top', 'top', 'bottom']);
    expect(standing(1, 1)).toBe('top');
  });
  it('colours scores', () => {
    expect([90, 60, 10, null].map(scoreTone)).toEqual(['good', 'warn', 'bad', 'neutral']);
  });
  it('formats metric values', () => {
    expect(METRIC_VALUE.growth({ growth_pct: 12.345 })).toBe('+12.3 %');
    expect(METRIC_VALUE.fiscal_compliance({ fiscal_signed_pct: 98, fiscal_failed: 2 })).toBe('98.0 % signed · 2 failed');
    expect(METRIC_VALUE.price_compliance({ price_violations_now: 2, over_cap_volume_pct: 0 })).toBe('2 prices above cap');
    expect(METRIC_VALUE.cash_accuracy({})).toBe('—');
  });
});

describe('Station performance page', () => {
  it('ERB national: ERB weighting, ranked table with badges, company filter', async () => {
    await renderAs('erb@erb.local');
    const t = await table();
    expect(screen.getByText(/Ranked for the Energy Regulation Board/)).toBeInTheDocument();
    expect(bodyRows(t)).toHaveLength(14);
    expect(within(t).getByText('Top 1')).toBeInTheDocument();
    expect(within(t).getAllByText('Bottom')).toHaveLength(3);
    // weighted metric columns only, with their weights
    expect(within(t).getByRole('button', { name: /Sales volume · 30%/ })).toBeInTheDocument();
    expect(within(t).queryByRole('button', { name: /Cash accuracy/ })).toBeNull();
    expect(within(t).queryByRole('button', { name: /Revenue/ })).toBeNull();
    expect(screen.getByLabelText('Company')).toBeInTheDocument();
    expect(seen.at(-1)?.searchParams.get('period')).toBe('7d');

    await userEvent.selectOptions(screen.getByLabelText('Company'), '22222222-2222-2222-2222-222222222222');
    await waitFor(() => expect(seen.at(-1)?.searchParams.get('company_id')).toBe('22222222-2222-2222-2222-222222222222'));
    await waitFor(async () => expect(bodyRows(await table())).toHaveLength(5));
  });

  it('switches period and shows every metric on request', async () => {
    await renderAs('erb@erb.local');
    await table();
    await userEvent.click(screen.getByRole('radio', { name: '30 days' }));
    await waitFor(() => expect(seen.at(-1)?.searchParams.get('period')).toBe('30d'));
    await userEvent.click(screen.getByRole('radio', { name: 'Custom' }));
    await waitFor(() => expect(seen.at(-1)?.searchParams.get('period')).toBe('custom'));
    expect(seen.at(-1)?.searchParams.get('from')).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    await userEvent.click(screen.getByLabelText('All metrics'));
    expect(within(await table()).getByRole('button', { name: /Revenue/ })).toBeInTheDocument();
  });

  it('sorts by a metric column', async () => {
    await renderAs('erb@erb.local');
    const t = await table();
    await userEvent.click(within(t).getByRole('button', { name: /Uptime/ }));
    const cells = bodyRows(t).map((r) => within(r).getAllByRole('cell'));
    const idx = within(t).getAllByRole('columnheader').findIndex((h) => /Uptime/.test(h.textContent ?? ''));
    const vals = cells.map((c) => parseFloat(c[idx].textContent ?? '')).filter((v) => !Number.isNaN(v));
    expect(vals.length).toBeGreaterThan(5);
    expect([...vals].sort((a, b) => a - b)).toEqual(vals);
  });

  it('ERB provincial: locked to the province, no company filter', async () => {
    await renderAs('erb.cop@erb.local');
    const t = await table();
    expect(screen.getByText('Province: Copperbelt')).toBeInTheDocument();
    expect(screen.queryByLabelText('Company')).toBeNull();
    expect(screen.queryByLabelText('Province')).toBeNull();
    for (const r of bodyRows(t)) expect(within(r).getByText('Copperbelt')).toBeInTheDocument();
  });

  it('ZRA: fiscal compliance and revenue', async () => {
    await renderAs('zra@zra.local');
    const t = await table();
    expect(screen.getByText(/Ranked for the Zambia Revenue Authority/)).toBeInTheDocument();
    expect(within(t).getByRole('button', { name: /Fiscal compliance · 60%/ })).toBeInTheDocument();
    expect(within(t).getByRole('button', { name: /Revenue · 40%/ })).toBeInTheDocument();
  });

  it('manager: ranked against the company, other stations masked, no company column', async () => {
    await renderAs('manager@zambezi.local');
    const t = await table();
    expect(screen.getByText(/Ranked for owners and managers/)).toBeInTheDocument();
    expect(within(t).getAllByText('Another company station').length).toBeGreaterThan(0);
    expect(within(t).getByText('Zambezi Cairo Road')).toBeInTheDocument();
    expect(within(t).queryByRole('button', { name: /^Company/ })).toBeNull();
    expect(within(t).getByRole('button', { name: /Cash accuracy · 20%/ })).toBeInTheDocument();
  });

  it('exports the ranking as CSV', async () => {
    await renderAs('owner@zambezi.local');
    await table();
    await userEvent.click(screen.getByRole('button', { name: 'Export CSV' }));
    expect(download).toHaveBeenCalledTimes(1);
    const [text, name] = download.mock.calls[0] as [string, string];
    expect(name).toMatch(/^station-performance_\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}\.csv$/);
    const [header, ...lines] = text.trim().split('\r\n');
    expect(header).toContain('rank,station_code,station_name,province,company,score');
    expect(header).toContain('score_cash_accuracy');
    expect(lines).toHaveLength(5);
  });
});

describe('performanceCsv', () => {
  it('keeps only rank and score for masked rows', () => {
    const d = {
      metrics: [{ key: 'sales_volume', label: 'Sales volume', unit: 'L', scoring: '' }],
      items: [
        { rank: 1, station_id: 's1', code: 'A-1', name: 'Alpha', province_id: 5, province_name: 'Lusaka', company_id: 'c', company_name: 'Co', masked: false, score: 80, coverage: 1, metrics: { sales_volume_l: 10 }, scores: { sales_volume: 100 } },
        { rank: 2, station_id: null, code: null, name: null, province_id: null, province_name: null, company_id: 'c', company_name: 'Co', masked: true, score: 40, coverage: 1, metrics: {}, scores: {} },
      ],
    } as unknown as Perf;
    expect(performanceCsv(d).split('\r\n')).toEqual([
      'rank,station_code,station_name,province,company,score,sales_volume_l,score_sales_volume',
      '1,A-1,Alpha,Lusaka,Co,80,10,100',
      '2,,Another company station,,Co,40,,',
      '',
    ]);
  });
});
