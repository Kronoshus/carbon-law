import { h, render } from 'preact';
import { act } from 'preact/test-utils';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { setPlatform, type Platform } from '../src/platform';
import { lang } from '../src/core/i18n';
import { Pago } from '../src/ui/screens/Pago';

/* Decision EXT-PAY: where the platform opens tabs (the extension's side panel), Stripe opens in a new tab and the panel
   asks the server about that session; elsewhere (web, PWA, Android) the page goes to Stripe as before. */
let paid = false;
const assign = vi.fn();
const JOURNEY = { gates: { may_pay: true }, facts: {}, documents: { confirmed: ['will'] } };

function answer(url: string): unknown {
  if (url.endsWith('/journey')) return { ...JOURNEY, facts: paid ? { paid: 'x' } : {} };
  if (url.includes('/payments/quote')) return { total: 300000 };
  if (url.endsWith('/payments/config')) return { mode: 'test', provider: 'stripe', ready: true };
  if (url.endsWith('/payments/checkout')) return { provider: 'stripe', url: 'https://checkout.stripe.test/cs_1', session_id: 'cs_1', mode: 'test' };
  if (url.includes('/payments/return?session_id=cs_1')) return { paid };
  if (url.endsWith('/payments/plan')) return { plan: null };
  throw new Error(`unexpected ${url}`);
}

const platformWith = (extra: Partial<Platform>): Platform => ({
  storage: { get: async () => 'tok', set: async () => {}, remove: async () => {} },
  getMicrophone: async () => null, notify: async () => {}, openUrl: () => {}, scheduleReminder: async () => {}, ...extra,
});

const settle = () => act(async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 0)); });

async function payPage() {
  const el = document.createElement('div');
  document.body.appendChild(el);
  await act(async () => { render(h(Pago, null), el); });
  await settle();
  await act(async () => { (el.querySelector('button.btn') as HTMLButtonElement).click(); });
  await settle();
  return el;
}

describe('Pago with Stripe in a new tab', () => {
  beforeEach(() => {
    paid = false;
    lang.value = 'es';
    assign.mockClear();
    vi.stubGlobal('location', { ...window.location, assign, origin: 'chrome-extension://abc', pathname: '/sidepanel.html', hash: '#/pago' });
    (globalThis as unknown as { fetch: unknown }).fetch = vi.fn(async (url: string) => new Response(JSON.stringify(answer(url)), { status: 200 }));
  });

  afterEach(() => { vi.unstubAllGlobals(); });

  it('opens the checkout in a tab, waits there, and shows the payment once the tab comes back paid', async () => {
    let changed: (closed: boolean) => void = () => {};
    const stop = vi.fn();
    const openTab = vi.fn((_url: string, cb: (closed: boolean) => void) => { changed = cb; return stop; });
    setPlatform(platformWith({ openTab }));
    const el = await payPage();
    expect(openTab).toHaveBeenCalledWith('https://checkout.stripe.test/cs_1', expect.any(Function));
    expect(assign).not.toHaveBeenCalled();
    expect(el.textContent).toContain('Abrimos la página segura de Stripe en una pestaña nueva.');
    changed(false);                                    // a page loaded in the tab, but she has not paid yet
    await settle();
    expect(el.textContent).not.toContain('¡Pago recibido!');
    paid = true;
    changed(false);                                    // Stripe sent her back
    await settle();
    expect(el.textContent).toContain('¡Pago recibido!');
    expect(stop).toHaveBeenCalled();                   // the tab is no longer watched
  });

  it('brings the pay button back when the tab closes without a payment', async () => {
    let changed: (closed: boolean) => void = () => {};
    setPlatform(platformWith({ openTab: (_url, cb) => { changed = cb; return () => {}; } }));
    const el = await payPage();
    changed(true);
    await settle();
    expect(el.querySelector('button.btn')?.textContent).toBe('Pagar con Stripe');
    expect(el.textContent).not.toContain('pestaña nueva');
  });

  it('without tabs (web, PWA, Android) the page itself goes to Stripe, as before', async () => {
    setPlatform(platformWith({}));
    await payPage();
    expect(assign).toHaveBeenCalledWith('https://checkout.stripe.test/cs_1');
  });
});
