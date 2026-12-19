import { test, expect, chromium, type BrowserContext, type Page } from '@playwright/test';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

// Decision EXT-PAY (Kevin, 2026-12-18, option A): in the side panel, "Pagar con Stripe" opens Stripe in a new tab and the
// panel sees the payment itself. Needs `npm run build:ext`. The API is played back; the server side is proven in pytest
// and in the release journey (release-sidepanel.spec.ts).
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const EXT_PATH = path.resolve(__dirname, '../../dist/extension');
const EXECUTABLE = process.env.PW_CHROMIUM;
const STRIPE = 'https://checkout.stripe.test/c/pay/cs_test_tab';
const WEB_RETURN = 'https://carbon.bailment.test/aprende/#/pago/listo?session_id=cs_test_tab';
const JOURNEY = { id: 'j1', user_id: 'u1', day: 5, facts: { consent: 'x' }, conflict: 'clear',
  gates: { may_pay: true, may_chat: false }, documents: { tentative: [], confirmed: ['will'] }, timeline: [] };

async function open(): Promise<{ context: BrowserContext; panel: Page; asked: string[]; pay: () => void }> {
  const context = await chromium.launchPersistentContext('', {
    headless: false,
    viewport: { width: 360, height: 800 },
    ...(EXECUTABLE ? { executablePath: EXECUTABLE } : {}),
    args: ['--headless=new', '--disable-webgl', `--disable-extensions-except=${EXT_PATH}`, `--load-extension=${EXT_PATH}`],
  });
  const sw = context.serviceWorkers()[0] ?? await context.waitForEvent('serviceworker');
  const extId = new URL(sw.url()).host;
  let paid = false;
  const asked: string[] = [];
  // nothing reaches the production API: anything not played back below is a 404
  await context.route('https://carbon-law.onrender.com/**', (r) => r.fulfill({ status: 404, json: { detail: 'not in this test' } }));
  await context.route('**/settings/public', (r) => r.fulfill({ json: { switches: { ai_chat: true, voice_recording: true, extension: true } } }));
  await context.route(/\/journey$/, (r) => r.fulfill({ json: { ...JOURNEY, facts: paid ? { ...JOURNEY.facts, paid: 'x' } : JOURNEY.facts } }));
  await context.route('**/journey/messages', (r) => r.fulfill({ json: { messages: [], unread: 0, details_ok: true } }));
  await context.route('**/payments/quote**', (r) => r.fulfill({ json: { items: [], total: 300000, currency: 'usd', test_mode: true } }));
  await context.route('**/payments/config', (r) => r.fulfill({ json: { mode: 'test', provider: 'stripe', ready: true } }));
  await context.route('**/payments/checkout', (r) => r.fulfill({ json: { provider: 'stripe', url: STRIPE, session_id: 'cs_test_tab', mode: 'test' } }));
  await context.route('**/payments/return**', (r) => { asked.push(new URL(r.request().url()).searchParams.get('session_id') ?? ''); return r.fulfill({ json: { paid } }); });
  await context.route('https://checkout.stripe.test/**', (r) => r.fulfill({ body: '<h1>Stripe test page</h1>', contentType: 'text/html' }));
  await context.route('https://carbon.bailment.test/**', (r) => r.fulfill({ body: '<h1>Memento Mori web</h1>', contentType: 'text/html' }));
  const panel = await context.newPage();
  await panel.goto(`chrome-extension://${extId}/sidepanel.html`);
  await panel.evaluate(async () => { await chrome.storage.session.set({ aprende_token: 'tok-ana' }); });
  await panel.goto(`chrome-extension://${extId}/sidepanel.html#/pago`);
  return { context, panel, asked, pay: () => { paid = true; } };
}

test('the side panel opens Stripe in a new tab, stays on Pagar, and shows "Pago recibido" when the client comes back', async () => {
  const { context, panel, asked, pay } = await open();
  await expect(panel.getByText('Total a pagar: $3,000')).toBeVisible();
  const tab = context.waitForEvent('page');
  await panel.getByRole('button', { name: 'Pagar con Stripe' }).click();
  const stripe = await tab;
  await expect(stripe).toHaveURL(STRIPE);
  await expect(panel.getByRole('status')).toHaveText('Abrimos la página segura de Stripe en una pestaña nueva. Pague allí y regrese aquí: esta pantalla se actualiza sola.');
  expect(new URL(panel.url()).hash).toBe('#/pago');                      // the panel itself never left for Stripe
  await expect(panel.getByRole('button', { name: 'Pagar con Stripe' })).toHaveCount(0);   // no second payment while the tab is open
  pay();                                                                 // Stripe took the card and sends her to the web app
  await stripe.goto(WEB_RETURN);
  await expect(panel.getByText('¡Pago recibido!', { exact: false })).toBeVisible();
  await expect(panel.getByRole('link', { name: 'Mi plan' }).last()).toBeVisible();
  expect(new Set(asked)).toEqual(new Set(['cs_test_tab']));
  await context.close();
});

test('closing the Stripe tab without paying brings the pay button back', async () => {
  const { context, panel } = await open();
  const tab = context.waitForEvent('page');
  await panel.getByRole('button', { name: 'Pagar con Stripe' }).click();
  const stripe = await tab;
  await expect(panel.getByText('Abrimos la página segura de Stripe', { exact: false })).toBeVisible();
  await stripe.close();
  await expect(panel.getByRole('button', { name: 'Pagar con Stripe' })).toBeVisible();
  await expect(panel.getByText('¡Pago recibido!', { exact: false })).toHaveCount(0);
  await context.close();
});
