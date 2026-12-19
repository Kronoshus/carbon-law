import { test, expect, type Page } from '@playwright/test';
import { asStaff, asClient, journey, signUp, disclosureAndConsent, giveNames, dbCounts, FAKES, type ClientApp } from './journey-steps';

/* The payment plan (Kevin, 2026-12-18): next to paying in full, 4 payments, one every 3 months. Against the real backend
   and the fake Stripe (scripts/e2e-fakes.py): Checkout in subscription mode takes the first payment, the journey counts as
   paid from it, the backend asks Stripe to end the subscription after the 4th, and the later payments arrive as webhooks.
   A failed payment shows the client what happened and the office phone; nothing else stops. */

const fakes = (page: Page, path: string, data?: unknown) =>
  page.request.fetch(`${FAKES}${path}`, data ? { method: 'POST', data } : {}).then((r) => r.json());

async function readyToPay(c: ClientApp, name: string) {
  await signUp(c, name);
  await disclosureAndConsent(c, 'Sí, acepto');
  await giveNames(c, [name, 'Persona Ficticia']);
  const j = await journey(c);
  expect((await asStaff('paralegal', 'POST', `/conflicts/${j.id}/decision`, { result: 'cleared' })).status).toBe(200);
  expect((await asClient(c, 'POST', '/journey/events', { type: 'documents_tentative', payload: { codes: ['will'] } })).status).toBe(200);
  expect((await asStaff('attorney', 'POST', `/staff/journeys/${j.id}/scope-approval`)).status).toBe(200);
  expect((await asClient(c, 'POST', '/journey/events', { type: 'documents_confirmed', payload: { codes: ['will'] } })).status).toBe(200);
  await c.go('/acuerdo');
  await c.page.getByLabel('Escriba su nombre completo').fill(name);
  await c.page.getByLabel('Leí este acuerdo y lo acepto').check();
  await c.page.getByRole('button', { name: 'Firmar' }).click();
  await expect(c.page.getByText('Usted firmó el acuerdo', { exact: false })).toBeVisible();
  expect((await asStaff('attorney', 'POST', `/staff/journeys/${j.id}/engagement/countersign`)).status).toBe(200);
  return j.id;
}

test('the client pays the first of 4 quarterly payments; the plan ends itself after the 4th; a failed payment shows the office phone', async ({ page, context }) => {
  const c: ClientApp = { page, context, go: (h) => page.goto('/#' + h).then(() => undefined),
    token: async () => (await page.evaluate(() => localStorage.getItem('aprende_token')))! };
  const jid = await readyToPay(c, 'Ana Plan');
  const quote = (await asClient(c, 'GET', '/payments/quote?codes=will')).body as { total: number; plan: { amount: number; due: string }[] };
  expect(quote.plan.map((p) => p.amount).reduce((a, b) => a + b)).toBe(quote.total);

  await c.go('/plan');                                                   // the price card shows the plan too
  await expect(page.getByText('O en 4 pagos, uno cada 3 meses, si empieza hoy:')).toBeVisible();
  await expect(page.locator('.price-plan li')).toHaveCount(4);

  await c.go('/pago');
  await expect(page.getByRole('group', { name: '¿Cómo quiere pagar?' })).toBeVisible();
  await expect(page.getByLabel(/^Pagar todo: \$3,000 hoy$/)).toBeChecked();
  const plan = page.getByLabel('4 pagos trimestrales, uno cada 3 meses');
  await plan.check();
  const items = page.locator('#pay-quarterly-list li');
  await expect(items).toHaveCount(4);
  await expect(items.first()).toHaveText('$750 hoy');
  const day = new Intl.DateTimeFormat('es-US', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
    .format(new Date(`${quote.plan[1].due}T12:00:00Z`));
  await expect(items.nth(1)).toHaveText(`$750 el ${day}`);
  await expect(page.getByText('El total es el mismo que al pagar todo: $3,000.')).toBeVisible();

  await page.getByRole('button', { name: 'Pagar con Stripe' }).click();
  await expect(page.getByText('Total: $750')).toBeVisible();           // Stripe takes only the first payment now
  await page.getByRole('button', { name: 'Pagar (prueba)' }).click();
  await expect(page.getByText('¡Pago recibido!', { exact: false })).toBeVisible();
  await expect(page.getByText('1 de 4 pagos recibidos.')).toBeVisible();
  const sessionId = new URLSearchParams(page.url().split('?')[1]).get('session_id')!;
  expect(Object.keys((await journey(c)).facts)).toContain('paid');   // work starts after the first payment
  expect(dbCounts(jid).payments).toBe(1);
  await c.go('/plan');
  await expect(page.locator('.price .row').first()).toBeVisible();
  await expect(page.locator('.price-plan')).toHaveCount(0);             // paid: no plan offered any more
  await c.go('/pago');

  const schedules = await fakes(page, '/schedules') as { subscription: string; update: Record<string, string> }[];
  const mine = schedules.find((s) => s.subscription === sessionId.replace('cs_test_e2e_', 'sub_e2e_'))!;
  expect(mine.update.end_behavior).toBe('cancel');
  expect(mine.update['phases[0][duration][interval_count]']).toBe('12');   // 4 payments of $750, 3 months apart, then it ends

  await fakes(page, '/invoice', { session_id: sessionId, type: 'invoice.payment_failed', n: 2, amount: 75000 });
  await c.go('/pago');
  await expect(page.getByRole('alert')).toHaveText('No pudimos cobrar su pago 2 de 4 ($750). Llame a la oficina para resolverlo.');
  await expect(page.getByRole('link', { name: /Llamar a la oficina/ })).toHaveAttribute('href', /^tel:\+1\d{10}$/);
  await expect(page.getByRole('main').getByRole('link', { name: 'Mi plan' })).toBeVisible();
  expect(Object.keys((await journey(c)).facts)).toContain('paid');   // nothing stops on its own: a person decides

  await fakes(page, '/invoice', { session_id: sessionId, type: 'invoice.paid', n: 2, amount: 75000 });
  await page.reload();
  await expect(page.getByText('2 de 4 pagos recibidos.')).toBeVisible();
  await expect(page.getByRole('alert')).toHaveCount(0);
});
