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

// The booking rules are proven in the backend tests; here the screen is driven with the server's answers played back.
const SLOTS = [
  { start: '2027-03-16T16:00:00Z', local: '2027-03-16T09:00:00' },
  { start: '2027-03-16T16:30:00Z', local: '2027-03-16T09:30:00' },
  { start: '2027-03-17T17:00:00Z', local: '2027-03-17T10:00:00' },
];

test('book a consultation, then see it with cancel and change', async ({ page }) => {
  await signUp(page);
  let booked: { id: string; kind: string; start: string; local: string } | null = null;
  let tries = 0;
  await page.route('**/booking/slots**', (r) => r.fulfill({ json: { slots: SLOTS } }));
  await page.route(/\/booking$/, async (r) => {
    if (r.request().method() === 'GET') return r.fulfill({ json: booked ? [booked] : [] });
    tries += 1;
    const body = r.request().postDataJSON();
    if (tries === 1) return r.fulfill({ status: 409, json: { error: 'taken' } });           // someone was faster
    booked = { id: 'b1', kind: body.kind, start: body.start, local: SLOTS.find((s) => s.start === body.start)!.local };
    return r.fulfill({ json: booked });
  });
  await page.goto('/#/cita?kind=consultation');
  await expect(page.getByRole('heading', { name: 'Su cita' })).toBeVisible();
  await expect(page.getByRole('button', { name: /9:00/ })).toBeVisible();
  await expect(page.getByText(/martes,? 16 de marzo/i)).toBeVisible();                     // days in Spanish, Los Angeles time
  const axe = await new AxeBuilder({ page }).exclude('canvas').analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);

  await page.getByRole('button', { name: /9:00/ }).click();
  const dialog = page.getByRole('dialog', { name: '¿Confirmar esta cita?' });
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button', { name: 'Sí, reservar' }).click();
  await expect(page.getByText('Alguien acaba de reservar ese horario', { exact: false })).toBeVisible();

  await page.getByRole('button', { name: /9:30/ }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Sí, reservar' }).click();
  await expect(page.getByText(/Su cita: .*9:30/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Cancelar la cita' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Cambiar la hora' })).toBeVisible();
});

test('signing stays locked until the documents are approved', async ({ page }) => {
  await signUp(page);
  await page.route('**/booking/slots**', (r) => r.fulfill({ status: 409, json: { error: 'gate', missing: ['may_book_signing'] } }));
  await page.goto('/#/cita?kind=signing');
  await expect(page.getByText('Podrá reservar la firma cuando apruebe sus documentos.')).toBeVisible();
});

test('a signing booked before there were two offices is at Chino Hills, with a map link, and inside 24 hours the phone to call', async ({ page }) => {
  await signUp(page);
  const soon = new Date(Date.now() + 3 * 3_600_000).toISOString();
  await page.route('**/booking/slots**', (r) => r.fulfill({ json: { slots: SLOTS } }));
  await page.route(/\/booking$/, (r) => r.fulfill({ json: [{ id: 'b1', kind: 'signing', start: soon }] }));
  await page.goto('/#/cita?kind=signing');
  await expect(page.getByText('La firma es en la oficina:')).toBeVisible();
  await expect(page.getByRole('link', { name: 'Carbon Law Group, 13925 City Center Drive, Suite 200, Chino Hills, CA 91709' }))
    .toHaveAttribute('href', 'https://maps.google.com/?q=13925+City+Center+Drive+Suite+200+Chino+Hills+CA+91709');
  await expect(page.getByText('Faltan menos de 24 horas: para cambiarla, llame a la oficina:')).toBeVisible();
  await expect(page.getByRole('link', { name: '323-543-4453' })).toHaveAttribute('href', 'tel:+13235434453');

  await page.evaluate(() => localStorage.setItem('aprende_lang', 'en'));
  await page.reload();
  await expect(page.getByText('The signing is at the office:')).toBeVisible();
  await expect(page.getByText('Less than 24 hours left: to change it, call the office:')).toBeVisible();
  await expect(page.getByRole('link', { name: '323-543-4453' })).toHaveAttribute('href', 'tel:+13235434453');
});

test('a signing is at the office the client chose, the closer one picked for them', async ({ page }) => {
  await signUp(page);
  let posted: Record<string, unknown> | null = null;
  await page.route('**/booking/slots**', (r) => r.fulfill({ json: { slots: SLOTS, suggested_office: 'los-angeles' } }));
  await page.route(/\/booking$/, async (r) => {
    if (r.request().method() === 'GET') return r.fulfill({ json: posted ? [{ id: 'b1', kind: 'signing', start: '2099-03-16T16:00:00Z', office: posted.office }] : [] });
    posted = r.request().postDataJSON();
    return r.fulfill({ json: { id: 'b1', ...posted } });
  });
  await page.goto('/#/cita?kind=signing');
  const offices = page.getByRole('group', { name: '¿Qué oficina le queda más cerca?' });
  await expect(offices).toBeVisible();
  await expect(page.getByText('le sugerimos la oficina de Los Ángeles', { exact: false })).toBeVisible();
  await expect(offices.getByRole('radio', { name: /Los Ángeles/ })).toBeChecked();
  await expect(offices.getByRole('link', { name: 'Ver en el mapa (Chino Hills)' }))
    .toHaveAttribute('href', 'https://maps.google.com/?q=13925+City+Center+Drive+Suite+200+Chino+Hills+CA+91709');
  const axe = await new AxeBuilder({ page }).exclude('canvas').analyze();
  expect(axe.violations.map((v) => v.id)).toEqual([]);

  await offices.getByRole('radio', { name: /Chino Hills/ }).check();
  await page.getByRole('button', { name: /9:00/ }).click();
  const dialog = page.getByRole('dialog', { name: '¿Confirmar esta cita?' });
  await expect(dialog.getByText('13925 City Center Drive, Suite 200, Chino Hills', { exact: false })).toBeVisible();
  await dialog.getByRole('button', { name: 'Sí, reservar' }).click();
  await expect(page.getByRole('link', { name: 'Carbon Law Group, 13925 City Center Drive, Suite 200, Chino Hills, CA 91709' })).toBeVisible();
  expect(posted).toMatchObject({ kind: 'signing', office: 'chino-hills' });

  await page.evaluate(() => localStorage.setItem('aprende_lang', 'en'));
  posted = null;
  await page.reload();
  await expect(page.getByRole('group', { name: 'Which office is closer to you?' }).getByRole('radio', { name: /Los Angeles/ })).toBeChecked();
});

test('without a known city no office is picked, and a time cannot be booked until one is', async ({ page }) => {
  await signUp(page);
  await page.route('**/booking/slots**', (r) => r.fulfill({ json: { slots: SLOTS, suggested_office: null } }));
  await page.route(/\/booking$/, (r) => r.fulfill({ json: [] }));
  await page.goto('/#/cita?kind=signing');
  const offices = page.getByRole('group', { name: '¿Qué oficina le queda más cerca?' });
  await expect(offices.getByRole('radio')).toHaveCount(2);
  for (const radio of await offices.getByRole('radio').all()) await expect(radio).not.toBeChecked();
  await expect(page.getByText('le sugerimos', { exact: false })).toHaveCount(0);
  await page.getByRole('button', { name: /9:00/ }).click();
  await expect(page.getByRole('alert')).toHaveText('Primero elija la oficina donde firmará.');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await offices.getByRole('radio', { name: /Los Ángeles/ }).check();
  await expect(page.getByRole('alert')).toHaveCount(0);
  await page.getByRole('button', { name: /9:00/ }).click();
  await expect(page.getByRole('dialog').getByText('700 S. Flower Street, Suite 1000, Los Angeles', { exact: false })).toBeVisible();
});

test('a booked signing at Los Angeles shows that office', async ({ page }) => {
  await signUp(page);
  await page.route('**/booking/slots**', (r) => r.fulfill({ json: { slots: SLOTS, suggested_office: null } }));
  await page.route(/\/booking$/, (r) => r.fulfill({ json: [{ id: 'b1', kind: 'signing', start: '2099-03-16T17:00:00Z', office: 'los-angeles' }] }));
  await page.goto('/#/cita?kind=signing');
  await expect(page.getByRole('link', { name: 'Carbon Law Group, 700 S. Flower Street, Suite 1000, Los Angeles, CA 90017' }))
    .toHaveAttribute('href', 'https://maps.google.com/?q=700+S.+Flower+Street+Suite+1000+Los+Angeles+CA+90017');
  await page.getByRole('button', { name: 'Cambiar la hora' }).click();
  await expect(page.getByRole('group', { name: '¿Qué oficina le queda más cerca?' }).getByRole('radio', { name: /Los Ángeles/ })).toBeChecked();
});

test('a booked consultation names no place', async ({ page }) => {
  await signUp(page);
  await page.route('**/booking/slots**', (r) => r.fulfill({ json: { slots: SLOTS } }));
  await page.route(/\/booking$/, (r) => r.fulfill({ json: [{ id: 'b1', kind: 'consultation', start: '2099-03-16T17:00:00Z' }] }));
  await page.goto('/#/cita?kind=consultation');
  await expect(page.getByRole('button', { name: 'Cancelar la cita' })).toBeVisible();
  await expect(page.getByText('City Center Drive')).toHaveCount(0);
  await expect(page.getByRole('group', { name: '¿Qué oficina le queda más cerca?' })).toHaveCount(0);
});
