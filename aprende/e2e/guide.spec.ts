import { test, expect, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

async function signUp(page: Page) {
  await page.goto('/#/cuenta-nueva');
  await page.getByLabel(/Nombre/i).fill('Ana Torres');
  await page.getByLabel(/Correo/i).fill(`ana-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@example.com`);
  await page.getByLabel(/Contraseña/i).fill('long-secure-password');
  await page.getByLabel(/18 años o más/i).check();
  await page.getByRole('button', { name: /Crear cuenta/i }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
}

test('the guide card says the one next thing, goes there, follows her progress and can be hidden', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/plan');                                          // lost on day 1: she skipped the first note
  const card = page.locator('section.guide');
  await expect(card).toContainText('Va en el día 1 de su plan.');
  await expect(card).toContainText('nota breve');
  const axe = await new AxeBuilder({ page }).include('section.guide').analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);
  await card.getByRole('link', { name: 'Leer la nota' }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
  await page.getByRole('button', { name: /Entendido/ }).click();
  await page.getByRole('button', { name: /Sí, acepto/ }).click();
  await page.getByLabel(/Nombre completo 1/).fill('Ana Torres');
  await page.getByRole('button', { name: /Continuar/ }).click();
  await expect(page).toHaveURL(/#\/(inicio\/espera|aprender)/);
  await page.goto('/#/aprender');
  await expect(page.locator('.bubble')).toContainText('El testamento');
  await expect(card).toHaveCount(0);                                   // the map shows today's lesson itself
  await page.goto('/#/preguntas');
  await expect(card).toContainText('«El testamento»');
  await expect(card.getByRole('link', { name: 'Ir a la lección' })).toHaveAttribute('href', '#/leccion/will');
  await card.getByRole('button', { name: 'Ocultar la guía' }).click();
  await expect(card).toHaveCount(0);
  await page.goto('/#/plan');
  await expect(page.getByRole('heading', { name: 'Mi plan' })).toBeVisible();
  await expect(card).toHaveCount(0);                                   // hidden for the day
});

test('after a no, the card points to a person at the office and opens the chat', async ({ page }) => {
  await signUp(page);
  await page.getByRole('button', { name: /Entendido/ }).click();
  await page.getByRole('button', { name: 'No acepto', exact: true }).click();
  await expect(page).toHaveURL(/#\/inicio\/no-acepto/);
  // the lessons come first; once none is left to take, the card shows the refused step (the server's answer is played back)
  await page.route('**/journey/guide?*', (r) => r.fulfill({ json: { step: 'refused', route: '/inicio/no-acepto', plan_date: null,
    lesson: null, behind: false, day: 1, say: null, reminders: false } }));
  await page.goto('/#/plan');
  const card = page.locator('section.guide');
  await expect(card).toContainText('sin inteligencia artificial');
  await expect(card.getByRole('link', { name: 'Cambiar mi respuesta' })).toHaveAttribute('href', '#/inicio/consentimiento');
  await card.getByRole('link', { name: 'Escribir a una persona de la oficina' }).click();
  await expect(page.getByRole('dialog', { name: 'Hablar con una persona' })).toBeVisible();
  await expect(page).toHaveURL(/#\/plan\?chat=1/);
});
