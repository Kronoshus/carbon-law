import { test, expect } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import { API } from './journey-steps';

// Onboarding: on first open the client picks a language and a look, then types an email and gets a one-time sign-in link.
// The test backend keeps the last link and code per email (/e2e/magic-link) instead of sending mail.
async function lastEmail(email: string): Promise<{ link: string; code: string }> {
  const r = await fetch(`${API}/e2e/magic-link?email=${encodeURIComponent(email)}`);
  expect(r.status).toBe(200);
  return (await r.json()) as { link: string; code: string };
}
const lastLink = async (email: string) => (await lastEmail(email)).link;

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
  await page.getByRole('button', { name: 'Send me the code' }).click();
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
  await page.getByLabel(/18 años o más/).check();
  await page.getByRole('button', { name: 'Enviarme el código' }).click();
  await expect(page.getByRole('heading', { name: 'Revise su correo' })).toBeVisible();
  await page.goto(await lastLink(email));
  await page.getByRole('button', { name: 'Entrar' }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
  const token = await page.evaluate(() => localStorage.getItem('aprende_token'));
  const me = await (await fetch(`${API}/auth/me`, { headers: { Authorization: `Bearer ${token}` } })).json();
  expect(me.id).toBe(user.id);
});

test('a returning client who taps Iniciar sesión and asks for a code goes straight to the email, and keeps her saved look and language', async ({ page }) => {
  const email = `onb-again-${Date.now()}@example.com`;
  const signup = await fetch(`${API}/auth/signup`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name: 'Ana', email, password: 'long-secure-password', source: 'aprende', adult: true }) });
  const { token, user } = await signup.json();
  await fetch(`${API}/auth/prefs`, { method: 'PUT', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({ lang: 'en', theme: 'vela' }) });

  await page.goto('/#/bienvenida');                                                   // a new device: Spanish, the default look
  await page.getByRole('link', { name: 'Iniciar sesión' }).click();
  await page.getByRole('link', { name: 'Reciba un código o un enlace por correo' }).click();
  await expect(page.getByRole('heading', { name: '¿A qué correo le enviamos su código para entrar?' })).toBeVisible();
  await expect(page.getByRole('radio')).toHaveCount(0);                               // no look step, no language step
  await expect(page.getByText(/Paso \d de 3/)).toHaveCount(0);
  expect((await new AxeBuilder({ page }).exclude('canvas').analyze()).violations).toEqual([]);
  await page.getByRole('button', { name: 'Atrás' }).click();                          // back is the sign-in page
  await expect(page).toHaveURL(/#\/entrar$/);
  await page.getByRole('link', { name: 'Reciba un código o un enlace por correo' }).click();
  await expect(page.getByRole('heading', { name: '¿A qué correo le enviamos su código para entrar?' })).toBeVisible();

  await page.getByLabel('Correo electrónico').fill(email);
  await page.getByLabel(/18 años o más/).check();
  await page.getByRole('button', { name: 'Enviarme el código' }).click();
  await expect(page.getByRole('heading', { name: 'Revise su correo' })).toBeVisible();
  await page.getByLabel('Código de 6 dígitos').fill((await lastEmail(email)).code);
  await page.getByRole('button', { name: 'Entrar', exact: true }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'vela');
  const me = await (await fetch(`${API}/auth/me`, { headers: { Authorization: `Bearer ${await page.evaluate(() => localStorage.getItem('aprende_token'))}` } })).json();
  expect([me.id, me.lang, me.theme]).toEqual([user.id, 'en', 'vela']);
});

test('the code from the email signs in on the screen that asked for it; wrong codes say so, and the link is then used too', async ({ page, browser }) => {
  const email = `onb-code-${Date.now()}@example.com`;
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/#/bienvenida');
  await page.getByRole('radio', { name: /Vela/ }).check();
  await page.getByRole('button', { name: 'Continuar' }).click();
  await page.getByRole('button', { name: 'Español' }).click();
  await page.getByLabel('Correo electrónico').fill(email);
  await page.getByLabel(/18 años o más/).check();
  await page.getByRole('button', { name: 'Enviarme el código' }).click();
  await expect(page.getByRole('heading', { name: 'Revise su correo' })).toBeVisible();
  const field = page.getByLabel('Código de 6 dígitos');
  await expect(field).toHaveAttribute('inputmode', 'numeric');
  await expect(field).toHaveAttribute('autocomplete', 'one-time-code');

  const { link, code } = await lastEmail(email);
  expect(code).toMatch(/^\d{6}$/);
  const wrong = String((Number(code) + 1) % 1_000_000).padStart(6, '0');
  await field.fill(wrong);
  await page.getByRole('button', { name: 'Entrar', exact: true }).click();
  await expect(page.getByRole('alert')).toHaveText('Ese código no es correcto. Revíselo e intente otra vez.');
  expect((await new AxeBuilder({ page }).exclude('canvas').analyze()).violations).toEqual([]);

  await page.reload();                                                                // the phone reloads the app: the code screen is back
  await expect(page.getByRole('heading', { name: 'Revise su correo' })).toBeVisible();
  await page.getByLabel('Código de 6 dígitos').fill(`${code.slice(0, 3)} ${code.slice(3)}`);   // pasted as the email shows it
  await page.getByRole('button', { name: 'Entrar', exact: true }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'vela');

  const other = await browser.newPage();                                              // the same email's link no longer works
  await other.goto(link);
  await other.getByRole('button', { name: 'Entrar' }).click();
  await expect(other.getByRole('heading', { name: 'Este enlace ya no sirve' })).toBeVisible();
  await other.close();
});

test('five wrong codes end the sign-in: the screen asks for a new email, and the new code works', async ({ page }) => {
  const email = `onb-lock-${Date.now()}@example.com`;
  await page.goto('/#/bienvenida');
  await page.getByRole('button', { name: 'Continuar' }).click();
  await page.getByRole('button', { name: 'Español' }).click();
  await page.getByLabel('Correo electrónico').fill(email);
  await page.getByLabel(/18 años o más/).check();
  await page.getByRole('button', { name: 'Enviarme el código' }).click();
  await expect(page.getByRole('heading', { name: 'Revise su correo' })).toBeVisible();
  const { code } = await lastEmail(email);
  const wrong = String((Number(code) + 1) % 1_000_000).padStart(6, '0');
  const field = page.getByLabel('Código de 6 dígitos');
  for (let i = 0; i < 5; i++) {
    await field.fill(wrong);
    await page.getByRole('button', { name: 'Entrar', exact: true }).click();
    await expect(page.getByRole('alert')).toBeVisible();
  }
  await expect(page.getByRole('alert')).toHaveText('Demasiados intentos con ese código. Pida un correo nuevo.');
  await field.fill(code);
  await page.getByRole('button', { name: 'Entrar', exact: true }).click();
  await expect(page.getByRole('alert')).toHaveText('Demasiados intentos con ese código. Pida un correo nuevo.');
  await page.getByRole('button', { name: 'Enviar un correo nuevo' }).click();
  await expect(page.getByRole('status')).toHaveText('Le enviamos otro correo.');
  await field.fill((await lastEmail(email)).code);
  await page.getByRole('button', { name: 'Entrar', exact: true }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
});
