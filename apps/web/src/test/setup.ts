import '@testing-library/jest-dom/vitest';

// jsdom lacks ResizeObserver (used by Recharts ResponsiveContainer).
class RO {
  observe() {}
  unobserve() {}
  disconnect() {}
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
(globalThis as any).ResizeObserver ??= RO;
if (!window.matchMedia) {
  window.matchMedia = ((q: string) => ({ matches: false, media: q, onchange: null, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {}, dispatchEvent: () => false })) as unknown as typeof window.matchMedia;
}

// Node 25+ defines its own global `localStorage`/`sessionStorage`, which is undefined unless node
// runs with --localstorage-file. It shadows jsdom's Storage in the test environment, so code that
// calls localStorage.setItem crashes. Install an in-memory Storage when the global one is unusable.
class MemoryStorage implements Storage {
  private m = new Map<string, string>();
  get length() {
    return this.m.size;
  }
  clear() {
    this.m.clear();
  }
  getItem(k: string) {
    return this.m.has(k) ? this.m.get(k)! : null;
  }
  key(i: number) {
    return [...this.m.keys()][i] ?? null;
  }
  removeItem(k: string) {
    this.m.delete(k);
  }
  setItem(k: string, v: string) {
    this.m.set(k, String(v));
  }
}
for (const name of ['localStorage', 'sessionStorage'] as const) {
  let usable = false;
  try {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    usable = typeof (globalThis as any)[name]?.setItem === 'function';
  } catch {
    usable = false;
  }
  if (!usable) Object.defineProperty(globalThis, name, { value: new MemoryStorage(), configurable: true, writable: true });
}
