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

test('a signed-in client opening the map never sees the welcome page first', async ({ page }) => {
  await signUp(page);
  await page.addInitScript(() => {
    new MutationObserver(() => { if (document.querySelector('.welcome-shell')) (window as unknown as { sawWelcome: boolean }).sawWelcome = true; })
      .observe(document, { childList: true, subtree: true });
  });
  await page.goto('/#/aprender');
  await page.reload();
  await expect(page.locator('.bubble')).toContainText('El testamento');
  expect(await page.evaluate(() => (window as unknown as { sawWelcome?: boolean }).sawWelcome ?? false)).toBe(false);
});

test('the course map: today\'s lesson, the price, locked days and their reason', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/aprender');
  await expect(page.getByRole('heading', { name: /^Día 1 de 1\d$/ })).toBeVisible();   // usually 14; the attorney's business days make it longer on some start days
  await expect(page.locator('.bubble')).toContainText('El testamento');
  await expect(page.locator('.card.price')).toContainText('$3,000');
  await expect(page.locator('.card.price')).toContainText('Cada lección completada baja $100 el precio del testamento. Completar «Sus datos» baja $100 el precio del testamento.');
  await expect(page.locator('.card.price .seals')).toHaveAttribute('aria-label', '0 de 5 pasos con descuento completados');
  const start = page.getByRole('link', { name: 'Empezar' });
  await expect(start).toHaveAttribute('href', '#/leccion/will');
  await expect(page.locator('.node.locked').filter({ hasText: 'El fideicomiso en vida' })).toContainText('Se abre después de la lección anterior');
  await expect(page.locator('.node.locked').filter({ hasText: 'Cuide sus documentos' })).toContainText('Se abre después de la firma');
  const axe = await new AxeBuilder({ page }).analyze();
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
  await start.click();
  await expect(page).toHaveURL(/#\/leccion\/will/);
});

test('the pay step on the map opens the agreement when it is ready to sign, then the payment', async ({ page }) => {
  await signUp(page);
  const gates = { may_sign_engagement: true, may_pay: false };
  await page.route(/\/journey$/, async (r) => {
    const j = await r.fetch().then((res) => res.json()).catch(() => null);
    if (!j) return;                                     // the reload below dropped this request while it was in flight
    Object.assign(j.gates, gates);
    await r.fulfill({ json: j });
  });
  await page.goto('/#/aprender');
  await expect(page.getByRole('link', { name: /Su plan y su pago/ })).toHaveAttribute('href', '#/acuerdo');
  gates.may_pay = true;
  await page.reload();
  await page.getByRole('link', { name: /Su plan y su pago/ }).click();
  await expect(page).toHaveURL(/#\/pago$/);
  await expect(page.getByRole('heading', { name: 'Pagar' })).toBeVisible();
});
