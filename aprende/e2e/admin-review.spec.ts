import { test, expect } from '@playwright/test';

// web/admin.html is served from a static server (playwright.config: a webServer for ../web on E2E_ADMIN_PORT, default 5174);
// it calls the production API base, so every API answer here is played back.
const DRAFT = '**DRAFT — FOR ATTORNEY REVIEW — NOT FOR SIGNING**\n\nYellow [ATTORNEY TO COMPLETE] marks facts the client did not give.\n\n# LAST WILL\n\n## ARTICLE ONE\n\nExecutor: [ATTORNEY TO COMPLETE - executor\'s address]. ' +
  'Bond waived [ATTORNEY TO CONFIRM - bond waived].\n\n<script>window.__pwned = 1</script><img src="x" onerror="window.__pwned = 2">';
const ADMIN = `http://127.0.0.1:${process.env.E2E_ADMIN_PORT || '5174'}`;

test('the attorney reads a draft with its marks, and no script in a draft runs', async ({ page }) => {
  const user = { id: 'att', role: 'attorney', name: 'Pankaj Raval', email: 'a@example.com' };
  await page.addInitScript((u) => { localStorage.setItem('carbon_token', 'tok'); localStorage.setItem('carbon_user', JSON.stringify(u)); }, user);
  // Playwright tries the most recently added route first: the catch-all goes first, the specific answers after it.
  await page.route('https://carbon-law.onrender.com/**', (r) => r.fulfill({ json: [] }));
  await page.route('**/auth/me', (r) => r.fulfill({ json: user }));
  await page.route('**/staff/review-queue', (r) => r.fulfill({ json: [{ journey_id: 'j1', client_name: 'Ana Torres', due: '2026-12-09', late: false, note: null,
    documents: [{ id: 'd1', name: 'Last will and testament', version: 1 }] }] }));
  await page.route('**/staff/drafts/d1', (r) => r.fulfill({ json: { id: 'd1', name: 'Last will and testament', version: 1, content: DRAFT } }));
  await page.goto(`${ADMIN}/admin.html#review`);
  await page.getByRole('button', { name: /Ana Torres/ }).click();
  await expect(page.locator('mark.complete')).toHaveText("[ATTORNEY TO COMPLETE - executor's address]");
  await expect(page.locator('mark.confirm')).toHaveText('[ATTORNEY TO CONFIRM - bond waived]');
  await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeDisabled();             // something is left to complete
  expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
  await expect(page.locator('.draft script, .draft img')).toHaveCount(0);
});

test('a draft whose only "[ATTORNEY TO COMPLETE]" is the notice can be approved', async ({ page }) => {
  const user = { id: 'att', role: 'attorney', name: 'Pankaj Raval', email: 'a@example.com' };
  await page.addInitScript((u) => { localStorage.setItem('carbon_token', 'tok'); localStorage.setItem('carbon_user', JSON.stringify(u)); }, user);
  await page.route('https://carbon-law.onrender.com/**', (r) => r.fulfill({ json: [] }));
  await page.route('**/auth/me', (r) => r.fulfill({ json: user }));
  await page.route('**/staff/review-queue', (r) => r.fulfill({ json: [{ journey_id: 'j1', client_name: 'Ana Torres', due: '2026-12-09', late: false, note: null,
    documents: [{ id: 'd1', name: 'Last will and testament', version: 1 }] }] }));
  await page.route('**/staff/drafts/d1', (r) => r.fulfill({ json: { id: 'd1', name: 'Last will and testament', version: 1,
    content: 'Yellow [ATTORNEY TO COMPLETE] marks facts the client did not give.\n\n# LAST WILL\n\nDone.' } }));
  await page.goto(`${ADMIN}/admin.html#review`);
  await page.getByRole('button', { name: /Ana Torres/ }).click();
  await expect(page.locator('mark.complete')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeEnabled();
});


test('beside each paragraph the AI wrote, the attorney reads the client\'s own words; the client\'s copy has none of it', async ({ page }) => {
  const user = { id: 'att', role: 'attorney', name: 'Pankaj Raval', email: 'a@example.com' };
  await page.addInitScript((u) => { localStorage.setItem('carbon_token', 'tok'); localStorage.setItem('carbon_user', JSON.stringify(u)); }, user);
  await page.route('https://carbon-law.onrender.com/**', (r) => r.fulfill({ json: [] }));
  await page.route('**/auth/me', (r) => r.fulfill({ json: user }));
  await page.route('**/staff/review-queue', (r) => r.fulfill({ json: [{ journey_id: 'j1', client_name: 'Ana Torres', due: '2026-12-09', late: false, note: null,
    documents: [{ id: 'd1', name: 'Last will and testament', version: 1 }] }] }));
  const sources = { linked: true, links: [{ text: 'I nominate my sister Rosa Pérez of Fresno as executor.', answer_ids: ['albacea'] },
    { text: 'A paragraph the attorney rewrote.', answer_ids: ['nombre'] }],
    answers: [{ id: 'nombre', question: 'Your full legal name?', answer: 'Ana María Torres' },
      { id: 'albacea', question: 'Who should be your executor?', answer: 'Mi hermana Rosa Pérez, de Fresno' }] };
  await page.route('**/staff/drafts/d1', (r) => r.fulfill({ json: { id: 'd1', name: 'Last will and testament', version: 1, sources,
    content: '# LAST WILL\n\n## ARTICLE ONE\n\nI declare this my will.\n\n1.2 Executor. I nominate my sister Rosa Pérez of Fresno as executor.' } }));
  await page.goto(`${ADMIN}/admin.html#review`);
  await page.getByRole('button', { name: /Ana Torres/ }).click();
  const row = page.locator('.draft-row').filter({ hasText: '1.2 Executor.' });
  await expect(row.locator('p').first()).toHaveText('1.2 Executor. I nominate my sister Rosa Pérez of Fresno as executor.');
  const note = row.getByRole('complementary');
  await expect(note).toContainText("Client's own words (attorney only, not in the document)");
  await expect(note.locator('blockquote')).toHaveText('Mi hermana Rosa Pérez, de Fresno');
  await expect(page.locator('.draft p', { hasText: 'I declare this my will.' })).toHaveCount(1);
  await expect(page.locator('.draft-row', { hasText: 'I declare this my will.' })).toHaveCount(0);   // no answer fed it: no note
  await expect(page.locator('.source-lost')).toContainText('A paragraph the attorney rewrote.');
  await page.getByText(/All of the client's answers/).click();
  await expect(page.locator('.source-answers dd')).toHaveText(['Ana María Torres', 'Mi hermana Rosa Pérez, de Fresno']);
  // the corrected-text box (what becomes the next version and the client's copy) holds the draft only
  await expect(page.locator('#draft-d1')).not.toHaveValue(/Mi hermana/);
});

test('the named reviewer reads the Spanish beside the English and approves the courtesy copy', async ({ page }) => {
  const user = { id: 'para', role: 'paralegal', name: 'Lucía Paralegal', email: 'p@example.com' };
  await page.addInitScript((u) => { localStorage.setItem('carbon_token', 'tok'); localStorage.setItem('carbon_user', JSON.stringify(u)); }, user);
  const copy = { document_id: 'd1', journey_id: 'j1', client_name: 'Ana Torres', name: 'Last will and testament', version: 2, status: 'ready',
    flags: 1, reviewer: { id: 'para', name: 'Lucía Paralegal' }, approved_by: null as string | null, approved_at: null, requested_at: '2026-12-18T10:00:00',
    can_approve: true, can_assign: false };
  const approvals: string[] = [];
  await page.route('https://carbon-law.onrender.com/**', (r) => r.fulfill({ json: [] }));
  await page.route('**/auth/me', (r) => r.fulfill({ json: user }));
  await page.route('**/staff/courtesy-copies', (r) => r.fulfill({ json: [copy] }));
  await page.route('**/staff/courtesy-copies/d1', (r) => r.fulfill({ json: { ...copy, error: null,
    notice: { es: 'Traducción de cortesía, solo para su comprensión. La versión en inglés es la que vale y la que usted firma.',
      en: 'Courtesy translation for your understanding only. The English version controls and is the one you sign.' },
    units: [{ en: 'I nominate my sister Rosa Pérez as executor.', es: 'Nombro a mi hermana Rosa Pérez como albacea.' }],
    flag_list: [{ kind: 'number added', text: '5', context: 'Nombro a mi hermana Rosa Pérez y 5 más.' }] } }));
  await page.route('**/staff/courtesy-copies/d1/approve', (r) => {
    approvals.push(r.request().method());
    copy.status = 'approved'; copy.approved_by = 'p@example.com';
    return r.fulfill({ json: copy });
  });
  await page.goto(`${ADMIN}/admin.html#review`);
  await expect(page.locator('#courtesyRows')).toContainText('Ready for review · 1 to check');
  await page.getByRole('button', { name: 'Ana Torres' }).click();
  const table = page.locator('.courtesy-units');
  await expect(table.locator('td').nth(0)).toHaveText('I nominate my sister Rosa Pérez as executor.');
  await expect(table.locator('td[lang="es"]')).toHaveText('Nombro a mi hermana Rosa Pérez como albacea.');
  await expect(page.locator('.courtesy-card')).toContainText('La versión en inglés es la que vale y la que usted firma.');
  await expect(page.locator('.courtesy-card .gen-flags')).toContainText('number added: 5');
  await expect(page.getByLabel('Who reviews the translation')).toHaveCount(0);           // only the attorney names the reviewer
  await page.getByRole('button', { name: 'Approve translation for the client' }).click();
  await expect(page.locator('#courtesyRows')).toContainText('Approved by p@example.com');
  expect(approvals).toEqual(['POST']);
});

test('while a draft is still being written the attorney cannot approve; with every draft ready she can', async ({ page }) => {
  const user = { id: 'att', role: 'attorney', name: 'Pankaj Raval', email: 'a@example.com' };
  await page.addInitScript((u) => { localStorage.setItem('carbon_token', 'tok'); localStorage.setItem('carbon_user', JSON.stringify(u)); }, user);
  const will = { id: 'd1', name: 'Pour-over will', version: 1 };
  const trust = { id: 'd2', name: 'Revocable living trust', version: 1 };
  let row = { journey_id: 'j1', client_name: 'Ana Torres', due: '2026-12-09', late: false, note: null, drafts_expected: 2, drafts_ready: 1, documents: [will] };
  await page.route('https://carbon-law.onrender.com/**', (r) => r.fulfill({ json: [] }));
  await page.route('**/auth/me', (r) => r.fulfill({ json: user }));
  await page.route('**/staff/review-queue', (r) => r.fulfill({ json: [row] }));
  await page.route('**/staff/drafts/d*', (r) => r.fulfill({ json: { ...(r.request().url().endsWith('d1') ? will : trust), content: '# DRAFT\n\nDone.' } }));
  await page.goto(`${ADMIN}/admin.html#review`);
  await expect(page.locator('#reviewQueueRows')).toContainText('Still drafting: 1 of 2 ready');
  await page.getByRole('button', { name: 'Ana Torres' }).click();
  const approve = page.getByRole('button', { name: 'Approve', exact: true });
  await expect(page.locator('.review-actions')).toContainText('Still drafting: 1 of 2 ready');
  await expect(approve).toBeDisabled();
  row = { ...row, drafts_ready: 2, documents: [will, trust] };                 // the trust is written
  await page.getByRole('button', { name: 'Check again' }).click();
  await expect(page.locator('#reviewDetail h3')).toHaveText(['Pour-over will v1', 'Revocable living trust v1']);
  await expect(page.getByText('Still drafting')).toHaveCount(0);
  await expect(approve).toBeEnabled();
});
