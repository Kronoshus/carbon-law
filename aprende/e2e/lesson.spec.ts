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
const question = (page: Page) => page.locator('h1[id^="q-"]');
const celebration = (page: Page) => page.getByRole('heading', { name: '¡Lección completada!' });

/** Continue through explanation screens until the next question (or the end); none of them has a question on it. */
async function continueTo(page: Page, until: (page: Page) => ReturnType<Page['locator']>) {
  for (let i = 0; i < 40; i++) {
    await expect(until(page).or(page.locator('.bubble')).first()).toBeVisible();
    if (await until(page).isVisible()) break;
    await expect(page.getByRole('radio')).toHaveCount(0);
    await cont(page).click();
  }
  await expect(until(page)).toBeVisible();
}

async function skipAllQuestions(page: Page) {
  await page.getByRole('button', { name: 'Saltar todas las preguntas de esta lección' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Saltar todas', exact: true }).click();
}

test('the will lesson: explanations together, a wrong answer that comes back, sources, resume', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/leccion/will');
  await expect(page.locator('.bubble')).toContainText('Un testamento no es solo para quien tiene mucho');
  expect(await page.locator('.bubble p').count()).toBeGreaterThan(1);       // the explanations in a row: one screen, one Continuar
  await expect(page.getByLabel('Avance de la lección')).toHaveAttribute('value', '0');
  await continueTo(page, question);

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
  await continueTo(page, question);                                         // will.1.6 explanation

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

test('back and forward: earlier screens can be seen again, an answered question shows its answer and is not answered twice', async ({ page }) => {
  await signUp(page);
  const attempts: string[] = [];
  page.on('request', (r) => { if (r.url().endsWith('/learn/attempts')) attempts.push(r.url()); });
  await page.goto('/#/leccion/will');
  const backBtn = page.getByRole('button', { name: 'Atrás' }), fwd = page.getByRole('button', { name: 'Adelante' });
  await expect(backBtn).toBeDisabled();
  await expect(fwd).toBeDisabled();                                         // never past the furthest screen reached
  await continueTo(page, question);
  await page.getByRole('radio', { name: 'Ninguno' }).check();
  await page.getByRole('button', { name: 'Comprobar' }).click();
  await expect(page.locator('.feedback')).toContainText('+10');
  await cont(page).click();
  await expect(page.getByRole('heading', { name: /escrito totalmente a mano/ })).toBeVisible();

  await backBtn.click();                                                    // the answered question, as she left it
  await expect(page.getByRole('heading', { name: /Cuántos testigos/ })).toBeVisible();
  await expect(page.getByRole('radio', { name: 'Ninguno' })).toBeChecked();
  await expect(page.getByRole('radio', { name: 'Ninguno' })).toBeDisabled();
  await expect(page.locator('.feedback')).toContainText('Casi');
  await expect(page.locator('.feedback .gain')).toHaveCount(0);             // the petals were counted once
  await expect(page.getByRole('button', { name: 'Saltar esta pregunta' })).toHaveCount(0);
  while (await backBtn.isEnabled()) await backBtn.click();                  // back to the first explanations
  await expect(page.locator('.bubble')).toContainText('Un testamento no es solo para quien tiene mucho');
  while (!(await question(page).isVisible())) await fwd.click();
  await expect(page.getByRole('heading', { name: /Cuántos testigos/ })).toBeVisible();
  await cont(page).click();                                                 // Continuar on a question seen again moves forward
  await expect(page.getByRole('heading', { name: /escrito totalmente a mano/ })).toBeVisible();
  await expect(fwd).toBeDisabled();
  await expect(page.getByRole('radio', { name: 'Cierto' })).not.toBeChecked();
  expect(attempts).toHaveLength(1);
});

test('questions are optional, explanations are not: skip one, then the rest after a warning, and the lesson still completes', async ({ page }) => {
  await page.addInitScript(() => {                                          // what the character says, without a real voice
    const w = window as unknown as { __said: string[] };
    w.__said = [];
    speechSynthesis.speak = (u: SpeechSynthesisUtterance) => { w.__said.push(u.text); setTimeout(() => u.onend?.(new Event('end') as SpeechSynthesisEvent), 30); };
  });
  const said = () => page.evaluate(() => (window as unknown as { __said: string[] }).__said.length);
  await signUp(page);
  await page.goto('/#/leccion/will');
  await expect(page.locator('.bubble')).toContainText('Un testamento no es solo para quien tiene mucho');
  await expect(page.getByRole('button', { name: 'Saltar esta pregunta' })).toHaveCount(0);      // never on an explanation
  await continueTo(page, question);

  await expect(page.getByRole('heading', { name: /Cuántos testigos/ })).toBeVisible();
  const axe = await new AxeBuilder({ page }).exclude('canvas').analyze();
  expect(axe.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(' ')).join(', ')}`)).toEqual([]);
  await page.getByRole('button', { name: 'Saltar esta pregunta' }).click();
  await expect(page.getByRole('heading', { name: /escrito totalmente a mano/ })).toBeVisible();   // no feedback sheet, no comeback

  await page.getByRole('button', { name: 'Saltar todas las preguntas de esta lección' }).click();
  const warning = page.getByRole('dialog');
  await expect(warning).toContainText('¿Saltar todas las preguntas de esta lección?');
  await warning.getByRole('button', { name: 'Cancelar' }).click();          // she changed her mind: nothing was skipped
  await expect(warning).toBeHidden();
  await expect(page.getByRole('heading', { name: /escrito totalmente a mano/ })).toBeVisible();
  await expect.poll(said, { timeout: 30000 }).toBeGreaterThan(0);           // the character has been talking
  await skipAllQuestions(page);

  const before = await said();
  await continueTo(page, celebration);                                      // every explanation left still has to be seen
  await expect(page.getByLabel('Avance de la lección')).toHaveAttribute('value', '31');
  expect(await said()).toBe(before);                                        // after skipping, the character stays quiet
  const done = await page.evaluate(async () => {                         // the server agrees: the lesson is done
    const r = await fetch('/learn/map', { headers: { Authorization: `Bearer ${localStorage.getItem('aprende_token')}` } });
    return (await r.json()).units.flatMap((u: { lessons: { id: string; status: string }[] }) => u.lessons).find((l: { id: string }) => l.id === 'will').status;
  });
  expect(done).toBe('done');
});

test('a skip-all choice survives a reload', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/leccion/will');
  await continueTo(page, question);
  await skipAllQuestions(page);
  await expect(page.locator('.bubble')).toContainText('Usted puede cambiar o anular su testamento');
  await cont(page).click();
  await page.waitForLoadState('networkidle');
  await page.reload();
  await expect(page.locator('.bubble')).toContainText('El albacea es la persona de confianza');
  await continueTo(page, celebration);
});

test('a finished lesson stays finished and can be redone, without earning petals again', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/leccion/will');
  await continueTo(page, question);
  await page.getByRole('radio', { name: 'Ninguno' }).check();               // wrong, and still +10
  await page.getByRole('button', { name: 'Comprobar' }).click();
  await expect(page.locator('.feedback')).toContainText('+10');
  await cont(page).click();
  await skipAllQuestions(page);
  await continueTo(page, celebration);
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
  await continueTo(page, question);
  await page.getByRole('radio', { name: 'Dos, presentes al mismo tiempo' }).check();
  await page.getByRole('button', { name: 'Comprobar' }).click();
  await expect(page.locator('.feedback')).toContainText('¡Muy bien!');
  await expect(page.locator('.feedback .gain')).toHaveCount(0);             // no petals on a redo
  await cont(page).click();
  await page.getByRole('button', { name: 'Saltar esta pregunta' }).click(); // skipping still works
  await expect(page.locator('.bubble')).toContainText('Usted puede cambiar o anular su testamento');
  await continueTo(page, question);                                         // will.1.6, then will.2.1 and will.2.2 together
  await skipAllQuestions(page);
  await continueTo(page, celebration);
  await page.getByRole('button', { name: 'Volver al mapa' }).click();
  await expect(petals).toContainText('170');
  await expect(page.getByRole('link', { name: /El testamento.*Repetir/ })).toBeVisible();
});

test('a locked lesson says so', async ({ page }) => {
  await signUp(page);
  await page.goto('/#/leccion/trust');
  await expect(page.getByRole('alert')).toContainText('todavía no está abierta');
});

/** A voice that keeps talking until it is cancelled; what it was asked to say is in window.__said. */
async function recordVoice(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as { __said: string[] };
    w.__said = [];
    let now: SpeechSynthesisUtterance | null = null;
    speechSynthesis.speak = (u: SpeechSynthesisUtterance) => { w.__said.push(u.text); now = u; };
    speechSynthesis.cancel = () => { const u = now; now = null; u?.onend?.(new Event('end') as SpeechSynthesisEvent); };
  });
  return () => page.evaluate(() => (window as unknown as { __said: string[] }).__said);
}

test('each screen is said once when the host changes to the Piñata and back', async ({ page, browserName }) => {
  // Linux WebKit (the iphone and ipad projects) draws 3D in software: the Piñata's character, loaded while La Calavera's
  // is still loading on the same canvas, does not finish in time there. Open: check this switch on a real iPhone (IOS-6).
  test.skip(browserName === 'webkit', 'the second 3D character does not finish loading in software WebGL');
  await page.addInitScript(() => {                                          // a voice that finishes each line after 0.4 s
    const w = window as unknown as { __said: string[] };
    w.__said = [];
    speechSynthesis.speak = (u: SpeechSynthesisUtterance) => { w.__said.push(u.text); setTimeout(() => u.onend?.(new Event('end') as SpeechSynthesisEvent), 400); };
  });
  const said = () => page.evaluate(() => (window as unknown as { __said: string[] }).__said);
  await signUp(page);
  await page.evaluate(() => localStorage.setItem('aprende.lesson.will', JSON.stringify({ step: 1, item: 'will.2.4' })));
  await page.goto('/#/leccion/will');                                       // La Calavera's question, just before the Piñata's game
  const prompt = 'Una cada palabra con su significado';
  await page.getByRole('button', { name: 'Saltar esta pregunta' }).click();
  await expect(page.getByRole('heading', { name: prompt })).toBeVisible();
  await expect.poll(async () => (await said()).includes(prompt), { timeout: 15_000 }).toBe(true);
  await page.waitForTimeout(3000);                                          // the Piñata's own voice is ready by now
  await page.getByRole('button', { name: 'Saltar esta pregunta' }).click();  // back to La Calavera
  await expect.poll(async () => (await said()).some((s) => s.startsWith('En su testamento puede nombrar a un tutor')), { timeout: 15_000 }).toBe(true);
  await page.waitForTimeout(3000);
  const lines = await said();
  expect(lines.filter((s, i) => lines.indexOf(s) !== i)).toEqual([]);       // no line twice
});

test('leaving the lesson stops the voice: the rest of the screen is not said', async ({ page }) => {
  const said = await recordVoice(page);
  await signUp(page);
  await page.goto('/#/leccion/will');
  await expect.poll(async () => (await said()).length, { timeout: 10_000 }).toBe(1);   // the first of the screen's lines
  await page.getByRole('button', { name: /Salir de la lección/ }).click();
  await page.waitForTimeout(1500);
  expect(await said()).toHaveLength(1);
});
