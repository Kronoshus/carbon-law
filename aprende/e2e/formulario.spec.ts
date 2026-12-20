import { test, expect, type Page } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

/* The intake form: the same "Tus datos" answers as the characters, on one page by topic. People are fictional. */
async function cleared(page: Page, docs: string[]) {
  await page.goto('/#/cuenta-nueva');
  await page.getByLabel(/Nombre/i).fill('Ana Torres');
  await page.getByLabel(/Correo/i).fill(`ana-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@example.com`);
  await page.getByLabel(/Contraseña/i).fill('long-secure-password');
  await page.getByLabel(/18 años o más/i).check();
  await page.getByRole('button', { name: /Crear cuenta/i }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
  await page.evaluate(async (codes) => {        // the e2e seed's conflict list does not match Ana Torres: an automatic clear
    const tok = localStorage.getItem('aprende_token');
    const post = (type: string, payload: object) => fetch('/journey/events', { method: 'POST',
      headers: { Authorization: `Bearer ${tok}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ type, payload }) });
    await post('ai_disclosed', {}); await post('consent', { answer: 'yes' }); await post('names_submitted', { names: ['Ana Torres'] });
    await post('documents_tentative', { codes });
  }, docs);
}

const api = (page: Page, path: string, init: object = {}) => page.evaluate(async ([p, i]) => {
  const tok = localStorage.getItem('aprende_token');
  const r = await fetch(p as string, { ...(i as object), headers: { Authorization: `Bearer ${tok}`, 'Content-Type': 'application/json' } });
  return r.json();
}, [path, init] as const);

const axeClean = async (page: Page) => {
  const axe = await new AxeBuilder({ page }).exclude('canvas').analyze();
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
};

test('the intake form: from Perfil, saved part-way, checked, sent, and the same answers in the summary', async ({ page }) => {
  await cleared(page, ['will']);
  await api(page, '/datos/hijos', { method: 'PUT', body: JSON.stringify({ answer: 'Sofía (30) y Luis (27)' }) });   // told to the character
  await page.goto('/#/aprender');
  await expect(page.locator('.path').first()).toBeVisible();
  await expect(page.getByRole('link', { name: /formulario/ })).toHaveCount(0);               // Kevin, 2026-12-20: not in the lessons
  await page.goto('/#/perfil');
  await page.getByRole('link', { name: /Llenar el formulario de datos/ }).click();
  await expect(page).toHaveURL(/#\/formulario/);
  await expect(page.getByRole('heading', { name: 'Formulario de datos' })).toBeVisible();
  await expect(page.getByText('Mostramos las preguntas para: Testamento.')).toBeVisible();
  await expect(page.getByRole('group', { name: 'Su familia, hijos y tutor' })).toBeVisible();
  await expect(page.getByRole('group', { name: /atención médica/ })).toHaveCount(0);          // no health care directive chosen
  await expect(page.getByLabel(/¿Tiene hijos\?/)).toHaveValue('Sofía (30) y Luis (27)');      // the character's answer is here
  await axeClean(page);

  const name = page.getByLabel(/nombre legal completo/);
  await name.fill('Ana María Torres');
  await name.blur();                                                                          // saved when the field is left
  await expect(page.getByRole('status').filter({ hasText: 'Guardado.' })).toBeVisible();
  expect((await api(page, '/datos')).questions.find((q: { id: string }) => q.id === 'nombre').answer).toBe('Ana María Torres');

  await page.getByLabel(/fecha de nacimiento/).fill('mayo');
  await page.getByRole('button', { name: 'Enviar el formulario' }).click();
  await expect(page.getByText(/Faltan \d+ respuestas necesarias/)).toBeVisible();
  await expect(page.getByText('Escriba la fecha con números, por ejemplo 5 de mayo de 1960.')).toBeVisible();
  await expect(page.getByLabel(/fecha de nacimiento/)).toHaveAttribute('aria-invalid', 'true');
  await axeClean(page);

  await page.getByLabel(/fecha de nacimiento/).fill('5 de mayo de 1960');
  await page.getByLabel(/ciudad, condado y estado/).fill('Fresno, California');
  await page.getByLabel(/casado o casada/).fill('Viuda');
  await page.getByLabel(/mejor número de teléfono/).fill('559-555-0134');
  await page.getByRole('button', { name: 'Guardar y seguir después' }).click();
  await expect(page).toHaveURL(/#\/perfil/);
  await page.goto('/#/formulario');                                                           // back later: all still there
  await expect(page.getByLabel(/ciudad, condado y estado/)).toHaveValue('Fresno, California');
  await page.getByRole('button', { name: 'Enviar el formulario' }).click();
  await expect(page.getByRole('heading', { name: '¡Gracias! Recibimos su formulario.' })).toBeVisible();
  expect((await api(page, '/journey')).facts.intake_completed).toBeTruthy();

  await page.getByRole('link', { name: 'Ver mi resumen' }).click();
  await expect(page.getByText('Ana María Torres', { exact: true })).toBeVisible();
  await expect(page.getByText('Fresno, California', { exact: true })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Llenar el formulario de datos' })).toBeVisible();
});

test('the intake form waits for the consent and conflict gates', async ({ page }) => {
  await page.goto('/#/cuenta-nueva');
  await page.getByLabel(/Nombre/i).fill('Ana Torres');
  await page.getByLabel(/Correo/i).fill(`ana-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@example.com`);
  await page.getByLabel(/Contraseña/i).fill('long-secure-password');
  await page.getByLabel(/18 años o más/i).check();
  await page.getByRole('button', { name: /Crear cuenta/i }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
  await page.goto('/#/formulario');
  await expect(page.getByText(/El formulario se abre después de su consentimiento/)).toBeVisible();
  await expect(page.getByRole('textbox')).toHaveCount(0);
});
