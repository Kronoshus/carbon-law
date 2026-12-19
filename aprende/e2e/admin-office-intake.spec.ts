import { test, expect, type Request } from '@playwright/test';

// The no-AI path (Kevin, 2026-12-18) in web/admin.html#clients: staff start the intake at the office for a client who said
// no to AI, enter the names, the answers and the documents, and the attorney uploads the hand-made draft. API answers are played back.
const ADMIN = `http://127.0.0.1:${process.env.E2E_ADMIN_PORT || '5174'}`;
const ROW = { journey_id: 'j1', client_name: 'Ana Torres', day: 3, next_step: 'pay', late: [], due: null, conflict: 'pending',
  datos: { done: 0, total: 2, complete: false }, payment: { paid: false, paid_cents: 0, refunded_cents: 0 }, drafts_waiting: 0,
  appointments: [], questions: { open: 0, answered: 0 }, messages: { unread: 0, waiting: false } };
const INTAKE = [{ id: 'nombre', section: 'cliente', docs: [], required: true, text: 'Your full legal name', status: 'open', answer: null },
  { id: 'albacea', section: 'fiduciarios', docs: ['will'], required: false, text: 'Who should be your executor?', status: 'open', answer: null }];

test('staff do the intake at the office for a client who said no to AI', async ({ page }) => {
  const user = { id: 'attorney', role: 'attorney', name: 'Pankaj Raval', email: 'attorney@example.com' };
  const detail = { ...ROW, timeline: [], questions: [], intake: INTAKE, consent: 'no', office_intake: false, names_submitted: false,
    documents: { tentative: [] as string[], confirmed: [] as string[] } };
  const sent: Request[] = [];
  await page.addInitScript((u) => { localStorage.setItem('carbon_token', 'tok'); localStorage.setItem('carbon_user', JSON.stringify(u)); }, user);
  await page.route('https://carbon-law.onrender.com/**', (r) => r.fulfill({ json: [] }));
  await page.route('**/auth/me', (r) => r.fulfill({ json: user }));
  await page.route(/\/staff\/journeys$/, (r) => r.fulfill({ json: [ROW] }));
  await page.route(/\/staff\/journeys\/j1$/, (r) => r.fulfill({ json: detail }));
  await page.route(/\/staff\/journeys\/j1\/messages$/, (r) => r.fulfill({ json: { messages: [] } }));
  await page.route(/\/staff\/journeys\/j1\/generations$/, (r) => r.fulfill({ json: { conflict: detail.conflict, documents: [], generations: [] } }));
  await page.route(/\/staff\/journeys\/j1\/(office-intake|names|datos\/\w+|documents|drafts)$/, (r) => {
    sent.push(r.request());
    const path = new URL(r.request().url()).pathname;
    if (path.endsWith('/office-intake')) detail.office_intake = true;
    if (path.endsWith('/names')) { detail.names_submitted = true; detail.conflict = 'clear'; }
    if (path.endsWith('/documents')) detail.documents.confirmed = r.request().postDataJSON().codes;
    if (path.endsWith('/drafts')) return r.fulfill({ json: { id: 'd1', name: 'Last will and testament', version: 1 } });
    return r.fulfill({ json: { ok: true, conflict: detail.conflict, documents: detail.documents } });
  });
  await page.goto(`${ADMIN}/admin.html#clients`);
  await page.locator('#clientes').getByRole('button', { name: 'Ana Torres' }).click();
  const box = page.locator('#clienteDetail');
  await expect(box).toContainText('AI and recording consent: No (declined AI and recording)');

  await box.getByRole('button', { name: 'Do the intake at the office (no AI)' }).click();
  await expect(box.getByRole('heading', { name: 'Intake at the office (no AI)' })).toBeVisible();
  await box.getByLabel('Family names (one full name per line)').fill('Ana Torres\nLuis Torres\n');
  await box.getByRole('button', { name: 'Check the names for conflicts' }).click();
  await expect(box).toContainText('Family names sent. Conflict check: Clear');

  await box.getByLabel('Your full legal name (required)').fill('Ana María Torres');
  await box.getByRole('button', { name: 'Save answer' }).first().click();
  await box.getByRole('button', { name: 'Skip (for the attorney)' }).nth(1).click();
  await box.getByLabel('Will').check();
  await box.getByRole('button', { name: 'Confirm documents' }).click();
  await expect(box).toContainText('Confirmed.');

  detail.payment = { paid: true, paid_cents: 100000, refunded_cents: 0 };
  await page.locator('#clientes').getByRole('button', { name: 'Ana Torres' }).click();
  await box.getByLabel('Word file').setInputFiles({ name: 'will.docx', mimeType: 'application/octet-stream', buffer: Buffer.from('PK fake docx') });
  await box.getByRole('button', { name: 'Upload the draft (.docx)' }).click();
  await expect(page.locator('#clientesMessage')).toContainText('Last will and testament v1 uploaded');

  await expect.poll(() => sent.length).toBe(6);
  const calls = sent.map((r) => [r.method(), new URL(r.url()).pathname.replace('/staff/journeys/j1', ''), r.postDataJSON()]);
  expect(calls.slice(0, 5)).toEqual([
    ['POST', '/office-intake', {}],
    ['POST', '/names', { names: ['Ana Torres', 'Luis Torres'] }],
    ['PUT', '/datos/nombre', { answer: 'Ana María Torres' }],
    ['PUT', '/datos/albacea', { skipped: true }],
    ['POST', '/documents', { codes: ['will'], confirmed: true }],
  ]);
  expect(calls[5][1]).toBe('/drafts');
  expect(calls[5][2]).toMatchObject({ code: 'will', filename: 'will.docx' });
});
