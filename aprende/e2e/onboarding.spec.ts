import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { API } from './journey-steps';

// Onboarding: on first open the client picks a language and a look, then types an email and gets a one-time sign-in link.
// The test backend keeps the last link per email (/e2e/magic-link) instead of sending mail.
async function lastLink(email: string): Promise<string> {
  const r = await fetch(`${API}/e2e/magic-link?email=${encodeURIComponent(email)}`);
  expect(r.status).toBe(200);
  return ((await r.json()) as { link: string }).link;
}

test('first open: Orchard (huerto) first, then English, an email link, and the new client meets the day-1 gate in her choices', async ({ page, browser }) => {
  const email = `onb-${Date.now()}@example.com`;
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/');
  await expect(page.getByText('Paso 1 de 3')).toBeVisible();                       // the look comes first, all five themes
  await expect(page.getByRole('heading', { name: /Choose how the app looks/ })).toBeVisible();
  await expect(page.getByRole('radio')).toHaveCount(5);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.getByRole('radio', { name: /Huerto/ }).check();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'huerto');
  await expect(page.getByRole('figure', { name: /^Colibrí,/ })).toBeVisible();      // the theme's own host, live
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.getByRole('button', { name: 'Continuar' }).click();

  await page.getByRole('button', { name: 'English' }).click();
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');

  await page.getByLabel('Email').fill(email);
  await page.getByLabel(/18/).check();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.getByRole('button', { name: 'Send me the link' }).click();
  await expect(page.getByRole('heading', { name: 'Check your email' })).toBeVisible();

  const link = await lastLink(email);
  expect(link).toMatch(/\/#\/enlace\?t=[\w-]{40,}$/);
  await page.goto(link);
  await expect(page).toHaveURL(/#\/enlace$/);                                         // the token is out of the address bar
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'huerto');

  // the account keeps the choices: another device signs in with them
  const token = await page.evaluate(() => localStorage.getItem('aprende_token'));
  const me = await (await fetch(`${API}/auth/me`, { headers: { Authorization: `Bearer ${token}` } })).json();
  expect([me.lang, me.theme]).toEqual(['en', 'huerto']);

  // a link works once
  const other = await browser.newPage();
  await other.goto(link);
  await other.getByRole('button', { name: 'Entrar' }).click();
  await expect(other.getByRole('heading', { name: 'Este enlace ya no sirve' })).toBeVisible();
  await other.close();
});

test('a returning client signs in by link to the same account and lands where she left off', async ({ page }) => {
  const email = `onb-back-${Date.now()}@example.com`;
  const signup = await fetch(`${API}/auth/signup`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: 'Ana', email, password: 'long-secure-password', source: 'aprende', adult: true }) });
  const { user } = await signup.json();
  await page.goto('/#/bienvenida');
  await page.getByRole('button', { name: 'Continuar' }).click();
  await page.getByRole('button', { name: 'Español' }).click();
  await page.getByLabel('Correo electrónico').fill(email);
  await page.getByLabel(/mayor de 18/).check();
  await page.getByRole('button', { name: 'Enviarme el enlace' }).click();
  await expect(page.getByRole('heading', { name: 'Revise su correo' })).toBeVisible();
  await page.goto(await lastLink(email));
  await page.getByRole('button', { name: 'Entrar' }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
  const token = await page.evaluate(() => localStorage.getItem('aprende_token'));
  const me = await (await fetch(`${API}/auth/me`, { headers: { Authorization: `Bearer ${token}` } })).json();
  expect(me.id).toBe(user.id);
});
