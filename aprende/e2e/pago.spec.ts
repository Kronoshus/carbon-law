import { test, expect, type Page } from '@playwright/test';

async function signUp(page: Page) {
  await page.goto('/#/cuenta-nueva');
  await page.getByLabel(/Nombre/i).fill('Ana Torres');
  await page.getByLabel(/Correo/i).fill(`ana-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@example.com`);
  await page.getByLabel(/Contraseña/i).fill('long-secure-password');
  await page.getByLabel(/18 años o más/i).check();
  await page.getByRole('button', { name: /Crear cuenta/i }).click();
  await expect(page).toHaveURL(/#\/inicio\/ia/);
}

test('the payment page: test mode, the server total, Stripe opens, and there is no card field anywhere', async ({ page }) => {
  await signUp(page);
  await page.route(/\/journey$/, async (r) => {
    const j = await (await r.fetch()).json();
    j.gates.may_pay = true; j.documents.confirmed = ['will'];
    await r.fulfill({ json: j });
  });
  await page.route('**/payments/checkout', (r) => r.fulfill({ json: { provider: 'stripe', url: 'https://checkout.stripe.test/1', mode: 'test' } }));
  await page.route('https://checkout.stripe.test/**', (r) => r.fulfill({ body: '<h1>Stripe test page</h1>', contentType: 'text/html' }));
  await page.goto('/#/pago');
  await expect(page.getByText('Modo de prueba: no se cobra nada.')).toBeVisible();
  await expect(page.getByText(/Total a pagar: \$3,000/)).toBeVisible();
  for (const sel of ['input[autocomplete^="cc-"]', 'input[name*="card" i]', 'iframe[src*="stripe"]']) {
    await expect(page.locator(sel)).toHaveCount(0);
  }
  await page.getByRole('button', { name: 'Pagar con Stripe' }).click();
  await expect(page).toHaveURL('https://checkout.stripe.test/1');
});

test('coming back from Stripe waits for the webhook; the redirect alone is not a payment', async ({ page }) => {
  await signUp(page);
  await page.route('**/payments/return**', (r) => r.fulfill({ json: { paid: false } }));
  await page.goto('/#/pago/listo?session_id=cs_test_1');
  await expect(page.getByText('Estamos confirmando su pago con Stripe', { exact: false })).toBeVisible();
});

const ready = (page: Page, provider = 'stripe') => page.route('**/payments/config', (r) => r.fulfill({ json: { mode: 'test', provider, ready: true } }));
const mayPay = (page: Page) => page.route(/\/journey$/, async (r) => {
  const j = await (await r.fetch()).json();
  j.gates.may_pay = true; j.documents.confirmed = ['will'];
  await r.fulfill({ json: j });
});

test('without payment keys on the server, the page says so before any button and offers the office phone', async ({ page }) => {
  await signUp(page);
  await mayPay(page);
  await page.route('**/payments/config', (r) => r.fulfill({ json: { mode: 'test', provider: 'stripe', ready: false } }));
  await page.goto('/#/pago');
  await expect(page.getByRole('alert')).toHaveText('El pago en línea no está disponible en este momento. Llame a la oficina y le ayudamos a pagar.');
  await expect(page.getByRole('link', { name: /Llamar a la oficina/ })).toHaveAttribute('href', /^tel:\+1\d{10}$/);
  await expect(page.getByRole('button', { name: 'Pagar con Stripe' })).toHaveCount(0);
});

test('when Stripe does not open, the client reads why, can try again, and the second try goes to Stripe', async ({ page }) => {
  await signUp(page);
  await mayPay(page);
  await ready(page);
  let calls = 0;
  let sent: { return_to?: string } = {};
  await page.route('**/payments/checkout', (r) => {
    calls += 1;
    sent = r.request().postDataJSON();
    return calls === 1 ? r.fulfill({ status: 502, json: { error: 'provider' } }) : r.fulfill({ json: { provider: 'stripe', url: 'https://checkout.stripe.test/2', mode: 'test' } });
  });
  await page.route('https://checkout.stripe.test/**', (r) => r.fulfill({ body: '<h1>Stripe test page</h1>', contentType: 'text/html' }));
  await page.goto('/#/pago');
  await page.getByRole('button', { name: 'Pagar con Stripe' }).click();
  await expect(page.getByRole('alert')).toHaveText('No pudimos abrir la página de pago. Intente otra vez en unos minutos o llame a la oficina.');
  expect(sent.return_to).toBe(new URL(page.url()).origin + '/');
  await page.getByRole('button', { name: 'Intentar otra vez' }).click();
  await expect(page).toHaveURL('https://checkout.stripe.test/2');
});

/** LawPay's hosted fields, played back: the real library loads from LawPay's CDN, which tests never reach. */
const fakeHostedFields = async (page: Page) => {
  await page.route('https://cdn.affinipay.com/**', (r) => r.abort());
  // the app is already open (a hash change loads no new document), so the fake goes into the live page too
  const fake = `window.AffiniPay = { HostedFields: { initializeFields(config, cb) {
    for (const f of config.fields) document.querySelector(f.selector)?.append(Object.assign(document.createElement('iframe'), { title: f.selector }));
    setTimeout(() => cb({ isReady: true }), 0);
    return { getState: () => ({ isReady: true }), getPaymentToken: async (form) => ({ id: form.name === 'Rechazada' ? 'tok_declined' : 'tok_ok' }) };
  } } };`;
  await page.addInitScript({ content: fake });
  await page.evaluate(fake);
};

test('LawPay: the card goes into LawPay\'s fields, a declined card can be retried, and a paid card shows the receipt', async ({ page }) => {
  await signUp(page);
  await mayPay(page);
  await ready(page, 'lawpay');
  await fakeHostedFields(page);
  await page.route('**/payments/checkout', (r) => r.fulfill({ json: { provider: 'lawpay', session_id: 'lp_1', public_key: 'm_test', amount_cents: 300000, mode: 'test' } }));
  await page.route('**/payments/confirm', (r) => (r.request().postDataJSON().token === 'tok_declined'
    ? r.fulfill({ status: 402, json: { error: 'declined', code: 'card_declined' } }) : r.fulfill({ json: { paid: true } })));
  await page.goto('/#/pago');
  await expect(page.getByText('campos seguros de LawPay', { exact: false })).toBeVisible();
  await page.getByRole('button', { name: 'Pagar con tarjeta' }).click();
  await expect(page.locator('#lp-card iframe')).toHaveCount(1);
  await expect(page.locator('#lp-cvv iframe')).toHaveCount(1);
  await expect(page.locator('input[autocomplete="cc-number"], input[autocomplete="cc-csc"]')).toHaveCount(0);   // never on our page
  await page.getByLabel('Nombre como aparece en la tarjeta').fill('Rechazada');
  await page.getByLabel('Mes de vencimiento').fill('12');
  await page.getByLabel('Año de vencimiento').fill('2030');
  await page.getByLabel('Código postal').fill('91709');
  await page.getByRole('button', { name: 'Pagar $3,000' }).click();
  await expect(page.getByRole('alert')).toHaveText('Su banco no aprobó el pago. Revise los datos de su tarjeta o use otra tarjeta.');
  await page.getByLabel('Nombre como aparece en la tarjeta').fill('Ana Torres');
  await page.getByRole('button', { name: 'Pagar $3,000' }).click();
  await expect(page.getByText('¡Pago recibido!', { exact: false })).toBeVisible();
});

test('LawPay: when the charge gets no answer, the client is told not to pay again and to expect a call', async ({ page }) => {
  await signUp(page);
  await mayPay(page);
  await ready(page, 'lawpay');
  await fakeHostedFields(page);
  await page.route('**/payments/checkout', (r) => r.fulfill({ json: { provider: 'lawpay', session_id: 'lp_2', public_key: 'm_test', amount_cents: 300000, mode: 'test' } }));
  await page.route('**/payments/confirm', (r) => r.abort('timedout'));
  await page.goto('/#/pago');
  await page.getByRole('button', { name: 'Pagar con tarjeta' }).click();
  for (const [label, value] of [['Nombre como aparece en la tarjeta', 'Ana Torres'], ['Mes de vencimiento', '12'], ['Año de vencimiento', '2030'], ['Código postal', '91709']]) {
    await page.getByLabel(label).fill(value);
  }
  await page.getByRole('button', { name: 'Pagar $3,000' }).click();
  await expect(page.getByRole('alert')).toContainText('no pague otra vez');
  await expect(page.getByRole('button', { name: /Pagar \$/ })).toHaveCount(0);
  await expect(page.getByRole('link', { name: /Llamar a la oficina/ })).toBeVisible();
});

test('back from Stripe, a payment still unconfirmed after a minute says so and offers to check again or call', async ({ page }) => {
  await signUp(page);
  await page.clock.install();
  await page.route('**/payments/return**', (r) => r.fulfill({ json: { paid: false } }));
  await page.goto('/#/pago/listo?session_id=cs_test_slow');
  await expect(page.getByText('Estamos confirmando su pago', { exact: false })).toBeVisible();
  await page.clock.runFor(62_000);
  await expect(page.getByText('Si ya pagó, no pague otra vez', { exact: false })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Revisar otra vez' })).toBeVisible();
  await expect(page.getByRole('link', { name: /Llamar a la oficina/ })).toBeVisible();
});

test('paying in full stays the default; the plan choice goes to the server', async ({ page }) => {
  await signUp(page);
  await mayPay(page);
  await ready(page);
  await page.route('**/payments/quote**', (r) => r.fulfill({ json: { items: [], total: 290003, currency: 'USD', test_mode: true,
    plan: [{ amount: 72500, due: '2026-11-30' }, { amount: 72500, due: '2027-02-28' }, { amount: 72500, due: '2027-05-30' }, { amount: 72503, due: '2027-08-30' }] } }));
  const sent: { plan?: string }[] = [];
  await page.route('**/payments/checkout', (r) => { sent.push(r.request().postDataJSON()); return r.fulfill({ json: { provider: 'stripe', url: 'https://checkout.stripe.test/3', mode: 'test' } }); });
  await page.route('https://checkout.stripe.test/**', (r) => r.fulfill({ body: '<h1>Stripe test page</h1>', contentType: 'text/html' }));
  await page.goto('/#/pago');
  await expect(page.getByLabel('Pagar todo: $2,900.03 hoy')).toBeChecked();
  await expect(page.locator('#pay-quarterly-list li')).toHaveText(['$725 hoy', '$725 el 28 de febrero de 2027', '$725 el 30 de mayo de 2027',
    '$725.03 el 30 de agosto de 2027']);                                        // the last payment absorbs the cents
  await page.getByLabel('4 pagos trimestrales, uno cada 3 meses').check();
  await page.getByRole('button', { name: 'Pagar con Stripe' }).click();
  await expect(page).toHaveURL('https://checkout.stripe.test/3');
  expect(sent[0].plan).toBe('quarterly');
});

test('in English: the amounts and dates of the plan read in English', async ({ page }) => {
  await signUp(page);
  await page.evaluate(() => localStorage.setItem('aprende_lang', 'en'));
  await mayPay(page);
  await ready(page);
  await page.route('**/payments/quote**', (r) => r.fulfill({ json: { items: [], total: 300000, currency: 'USD', test_mode: true,
    plan: [{ amount: 75000, due: '2026-12-19' }, { amount: 75000, due: '2027-03-19' }, { amount: 75000, due: '2027-06-19' }, { amount: 75000, due: '2027-09-19' }] } }));
  await page.goto('/#/pago');
  await page.reload();
  await expect(page.getByRole('group', { name: 'How would you like to pay?' })).toBeVisible();
  await expect(page.locator('#pay-quarterly-list li')).toHaveText(['$750 today', '$750 on March 19, 2027', '$750 on June 19, 2027', '$750 on September 19, 2027']);
});
