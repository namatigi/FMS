import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { setupServer } from 'msw/node';
import { http, HttpResponse } from 'msw';
import { api } from '../api/endpoints';

// The admin API pages its lists (200 rows by default); the console and its form drop-downs need every row.
const server = setupServer();
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('api.adminList', () => {
  it('follows next_cursor until every row is loaded', async () => {
    const seen: (string | null)[] = [];
    server.use(
      http.get('*/api/v1/admin/stations', ({ request }) => {
        const url = new URL(request.url);
        seen.push(url.searchParams.get('cursor'));
        expect(url.searchParams.get('limit')).toBe('1000');
        if (!url.searchParams.get('cursor')) {
          return HttpResponse.json({ items: [{ code: 'S-1' }, { code: 'S-2' }], next_cursor: 'page-2' });
        }
        return HttpResponse.json({ items: [{ code: 'S-3' }], next_cursor: null });
      }),
    );
    const rows = await api.adminList('stations');
    expect(rows.map((r) => r.code)).toEqual(['S-1', 'S-2', 'S-3']);
    expect(seen).toEqual([null, 'page-2']);
  });

  it('accepts a plain array', async () => {
    server.use(http.get('*/api/v1/admin/companies', () => HttpResponse.json([{ name: 'A' }])));
    expect(await api.adminList('companies')).toEqual([{ name: 'A' }]);
  });
});
