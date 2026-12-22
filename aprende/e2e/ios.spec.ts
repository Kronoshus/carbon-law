import { test, expect, type Page } from '@playwright/test';

// The iPhone and iPad home-screen app (IOS-1 … IOS-6), in Safari's engine with the device's screen and user agent
// (the 'iphone' and 'ipad' projects only). "Added to the home screen" is navigator.standalone, as Safari reports it.

async function signUp(page: Page) {
  await page.goto('/#/cuenta-nueva');
  await page.getByLabel(/Nombre/i).fill('Ana Torres');
  await page.getByLabel(/Correo/i).fill(`ana-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@example.com`);
  await page.getByLabel(/Contraseña/i).fill('long-secure-password');
  await page.getByLabel(/18 años o más/i).check();
  await page.getByRole('button', { name: /Crear cuenta/i }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
}

const homeScreen = (page: Page) => page.addInitScript(() => Object.defineProperty(navigator, 'standalone', { get: () => true }));

test('Add to Home Screen: its own name and a 180 px icon, full screen under the notch', async ({ page, request }) => {
  await page.goto('/#/bienvenida');
  await expect(page.locator('meta[name="viewport"]')).toHaveAttribute('content', /viewport-fit=cover/);
  await expect(page.locator('meta[name="apple-mobile-web-app-capable"]')).toHaveAttribute('content', 'yes');
  await expect(page.locator('meta[name="apple-mobile-web-app-title"]')).toHaveAttribute('content', 'Memento Mori');
  const icon = await page.locator('link[rel="apple-touch-icon"]').getAttribute('href');
  const png = await request.get(new URL(icon!, page.url()).href);
  expect(png.headers()['content-type']).toContain('image/png');
  const bytes = await png.body();
  expect([bytes.readUInt32BE(16), bytes.readUInt32BE(20)]).toEqual([180, 180]);
});

test('in Safari, Perfil shows how to add the app and says reminders need it; no install button', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/perfil');
  await expect(page.getByRole('heading', { name: 'Agregar a la pantalla de inicio' })).toBeVisible();
  await expect(page.getByText('toque el botón Compartir')).toBeVisible();
  await expect(page.getByText(/los avisos solo llegan a la app de su pantalla de inicio/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Instalar la aplicación' })).toHaveCount(0);
});

test('from the home screen, Perfil has no install hint', async ({ page }) => {
  await homeScreen(page);
  await signUp(page);
  await page.goto('/#/perfil');
  await expect(page.getByRole('heading', { name: 'Perfil', level: 1 })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Agregar a la pantalla de inicio' })).toHaveCount(0);
  await expect(page.getByText(/los avisos solo llegan a la app de su pantalla de inicio/)).toHaveCount(0);
});

test('from the home screen, the sign-in says to type the code (the link opens in Safari)', async ({ page }) => {
  await homeScreen(page);
  await page.route('**/auth/link', (r) => r.fulfill({ json: { ok: true } }));
  await page.goto('/#/bienvenida');
  await page.getByLabel(/Correo/i).fill('ana@example.com');
  await page.getByLabel(/18 años o más/i).check();
  await page.getByRole('button', { name: 'Enviarme el código' }).click();
  await expect(page.getByLabel('Código de 6 dígitos')).toBeVisible();
  await expect(page.getByText('El enlace del correo se abre en Safari, no en esta app. Para entrar aquí, escriba el código.')).toBeVisible();
});

test('the first tap lets the voice through: an empty line is said inside it', async ({ page }) => {
  await page.addInitScript(() => {
    const w = window as unknown as { __said: string[] };
    w.__said = [];
    speechSynthesis.speak = (u: SpeechSynthesisUtterance) => { w.__said.push(u.text); };
  });
  await page.goto('/#/bienvenida');
  await page.getByRole('button', { name: 'English' }).click();
  expect(await page.evaluate(() => (window as unknown as { __said: string[] }).__said)).toEqual(['']);
});

test('the top bar, tabs and lesson keep inside the screen; nothing scrolls sideways', async ({ page }) => {
  await signUp(page);
  for (const hash of ['/#/aprender', '/#/perfil', '/#/leccion/will']) {
    await page.goto(hash);
    await page.waitForLoadState('networkidle');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
});
