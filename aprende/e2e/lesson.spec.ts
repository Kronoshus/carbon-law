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

const cont = (page: Page) => page.getByRole('button', { name: 'Continuar' });

test('the will lesson: explain, a wrong answer that comes back, sources, resume', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/leccion/will');
  await expect(page.locator('.bubble')).toContainText('Un testamento no es solo para quien tiene mucho');
  await expect(page.getByLabel('Avance de la lección')).toHaveAttribute('value', '0');
  for (let i = 0; i < 4; i++) await cont(page).click();                     // four explanations

  await expect(page.getByRole('heading', { name: /Cuántos testigos/ })).toBeVisible();
  await page.getByRole('radio', { name: 'Ninguno' }).check();
  await page.getByRole('button', { name: 'Comprobar' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Casi' })).toBeVisible();
  await cont(page).click();

  await expect(page.getByRole('heading', { name: /escrito totalmente a mano/ })).toBeVisible();   // the true/false comes next
  await page.getByRole('radio', { name: 'Cierto' }).check();
  await page.getByRole('button', { name: 'Comprobar' }).click();
  const sheet = page.locator('.feedback');
  await expect(sheet).toContainText('¡Muy bien!');
  await expect(sheet.getByRole('link', { name: 'Código de Sucesiones de California, sección 6111' })).toHaveAttribute('href', /sectionNum=6111/);
  await expect(sheet).toContainText('Información general, no asesoría legal.');
  await expect(sheet).toContainText('+10');
  await cont(page).click();
  await expect(sheet).toBeHidden();                                         // two different "Continuar" buttons: one at a time
  await cont(page).click();                                                 // will.1.6 explanation

  await expect(page.getByRole('heading', { name: /Cuántos testigos/ })).toBeVisible();     // the wrong one came back
  await page.waitForLoadState('networkidle');                              // her place is saved
  await page.reload();                                                     // resume where she was
  await expect(page.getByRole('heading', { name: /Cuántos testigos/ })).toBeVisible();
  await page.getByRole('radio', { name: 'Dos, presentes al mismo tiempo' }).check();
  await page.getByRole('button', { name: 'Comprobar' }).click();
  await expect(page.locator('.feedback')).toContainText('sección 6110');

  const axe = await new AxeBuilder({ page }).exclude('canvas').analyze();
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
});

test('questions are optional, explanations are not: skip one, then the rest, and the lesson still completes', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/leccion/will');
  await expect(page.locator('.bubble')).toContainText('Un testamento no es solo para quien tiene mucho');
  await expect(page.getByRole('button', { name: 'Saltar esta pregunta' })).toHaveCount(0);      // never on an explanation
  for (let i = 0; i < 4; i++) await cont(page).click();

  await expect(page.getByRole('heading', { name: /Cuántos testigos/ })).toBeVisible();
  const axe = await new AxeBuilder({ page }).exclude('canvas').analyze();
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
  await page.getByRole('button', { name: 'Saltar esta pregunta' }).click();
  await expect(page.getByRole('heading', { name: /escrito totalmente a mano/ })).toBeVisible();   // no feedback sheet, no comeback
  await page.getByRole('button', { name: 'Saltar todas las preguntas de esta lección' }).click();

  for (let i = 0; i < 13; i++) {                                            // every explanation left still has to be seen
    await expect(page.locator('.bubble')).toBeVisible();
    await expect(page.getByRole('radio')).toHaveCount(0);
    await cont(page).click();
  }
  await expect(page.getByRole('heading', { name: '¡Lección completada!' })).toBeVisible();
  await expect(page.getByLabel('Avance de la lección')).toHaveAttribute('value', '29');
  const done = await page.evaluate(async () => {                         // the server agrees: the lesson is done
    const r = await fetch('/learn/map', { headers: { Authorization: `Bearer ${localStorage.getItem('aprende_token')}` } });
    return (await r.json()).units.flatMap((u: { lessons: { id: string; status: string }[] }) => u.lessons).find((l: { id: string }) => l.id === 'will').status;
  });
  expect(done).toBe('done');
});

test('a skip-all choice survives a reload', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/leccion/will');
  for (let i = 0; i < 4; i++) await cont(page).click();
  await page.getByRole('button', { name: 'Saltar todas las preguntas de esta lección' }).click();
  await expect(page.locator('.bubble')).toContainText('Usted puede cambiar o anular su testamento');
  await cont(page).click();
  await page.waitForLoadState('networkidle');
  await page.reload();
  await expect(page.locator('.bubble')).toContainText('El albacea es la persona de confianza');
  for (let i = 0; i < 12; i++) { await expect(page.getByRole('radio')).toHaveCount(0); await cont(page).click(); }
  await expect(page.getByRole('heading', { name: '¡Lección completada!' })).toBeVisible();
});

test('a finished lesson stays finished and can be redone, without earning petals again', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/leccion/will');
  for (let i = 0; i < 4; i++) await cont(page).click();
  await page.getByRole('radio', { name: 'Ninguno' }).check();               // wrong, and still +10
  await page.getByRole('button', { name: 'Comprobar' }).click();
  await expect(page.locator('.feedback')).toContainText('+10');
  await cont(page).click();
  await page.getByRole('button', { name: 'Saltar todas las preguntas de esta lección' }).click();
  for (let i = 0; i < 13; i++) await cont(page).click();
  await expect(page.getByRole('heading', { name: '¡Lección completada!' })).toBeVisible();
  await page.getByRole('button', { name: 'Volver al mapa' }).click();

  const petals = page.locator('.map-chips .chip').last();
  await expect(petals).toContainText('170');                                // 12 questions × 10 (answered, wrong or skipped) + the lesson's 50
  const redo = page.getByRole('link', { name: /El testamento.*completada.*Repetir/ });
  await expect(redo).toBeVisible();
  const axe = await new AxeBuilder({ page }).analyze();
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
  await redo.click();

  await expect(page.getByText('Está repitiendo esta lección')).toBeVisible();
  await expect(page.locator('.bubble')).toContainText('Un testamento no es solo para quien tiene mucho');   // from the top
  for (let i = 0; i < 4; i++) await cont(page).click();
  await page.getByRole('radio', { name: 'Dos, presentes al mismo tiempo' }).check();
  await page.getByRole('button', { name: 'Comprobar' }).click();
  await expect(page.locator('.feedback')).toContainText('¡Muy bien!');
  await expect(page.locator('.feedback .gain')).toHaveCount(0);             // no petals on a redo
  await cont(page).click();
  await page.getByRole('button', { name: 'Saltar esta pregunta' }).click(); // skipping still works
  for (let i = 0; i < 3; i++) await cont(page).click();                     // will.1.6, will.2.1, will.2.2
  await page.getByRole('button', { name: 'Saltar todas las preguntas de esta lección' }).click();
  for (let i = 0; i < 10; i++) await cont(page).click();
  await expect(page.getByRole('heading', { name: '¡Lección completada!' })).toBeVisible();
  await page.getByRole('button', { name: 'Volver al mapa' }).click();
  await expect(petals).toContainText('170');
  await expect(page.getByRole('link', { name: /El testamento.*Repetir/ })).toBeVisible();
});

test('a locked lesson says so', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/leccion/trust');
  await expect(page.getByRole('alert')).toContainText('todavía no está abierta');
});
