import { h } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { t, formatMoney, formatDay } from '../../core/i18n';
import type { I18nKey } from '../../core/i18n-keys';
import { apiFetch } from '../../core/api';
import { platform } from '../../platform';
import { OFFICE, officeTel } from '../../core/office';
import { LoadFailed, problemOf, type LoadProblem } from '../LoadFailed';
import { PlanPayments, type Installment } from '../PriceCard';
import { Milestone } from '../Milestone';
import './datos.css';
import './acuerdo.css';
import './pago.css';

const money = formatMoney;

/** Why paying did not work, in the client's words. `office` adds the office phone: the client cannot fix it herself. */
export type PayProblem = 'unavailable' | 'provider' | 'offline' | 'server' | 'declined' | 'card' | 'fields' | 'unconfirmed' | 'busy' | 'nothing';
const MESSAGE: Record<PayProblem, I18nKey> = {
  unavailable: 'pago.error.unavailable', provider: 'pago.error.provider', offline: 'error.network', server: 'error.server',
  declined: 'pago.error.declined', card: 'pago.error.card', fields: 'pago.error.fields', unconfirmed: 'pago.error.unconfirmed',
  busy: 'pago.error.busy', nothing: 'pago.error.nothing',
};
const NO_RETRY = new Set<PayProblem>(['unavailable', 'unconfirmed', 'nothing']);

/** The server's answer to a payment request, as a problem (null: it worked). */
export async function payProblemOf(r: Response | null): Promise<PayProblem | null> {
  if (r === null) return 'offline';
  if (r.ok) return null;
  const error = await r.clone().json().then((j: { error?: string }) => j.error, () => undefined);
  const known: Record<string, PayProblem> = { not_configured: 'unavailable', live_not_approved: 'unavailable', provider: 'provider',
    declined: 'declined', unconfirmed: 'unconfirmed', busy: 'busy', nothing_to_pay: 'nothing', unknown_session: 'server' };
  return (error && known[error]) || 'server';
}

/** A payment that did not go through: what happened, what to do, and always the office's phone. */
export function PayFailed({ problem, retry }: { problem: PayProblem; retry?: () => void }) {
  return h('div', { class: 'pay-problem' },
    h('p', { class: 'gate-error', role: 'alert' }, t(MESSAGE[problem])),
    h('div', { class: 'pay-actions' },
      !retry || NO_RETRY.has(problem) ? null : h('button', { class: 'btn secondary', type: 'button', onClick: retry }, t('load.retry')),
      h('a', { class: 'btn secondary', href: officeTel }, t('pago.call', { phone: OFFICE.phone }))));
}

type State = { may: boolean; paid: boolean; total: number; mode: string; provider: string; ready: boolean; plan: Installment[] | null };
type Choice = 'full' | 'quarterly';
type LawPaySession = { session_id: string; public_key: string; amount_cents: number };

/** Day 5: the server's total, then the provider's own page (Stripe) or fields (LawPay). The app never sees a card number. */
export function Pago() {
  const [state, setState] = useState<State | null>(null);
  const [problem, setProblem] = useState<LoadProblem | null>(null);
  const [failed, setFailed] = useState<PayProblem | null>(null);
  const [busy, setBusy] = useState(false);
  const [card, setCard] = useState<LawPaySession | null>(null);
  const [paid, setPaid] = useState(false);
  const [tab, setTab] = useState<{ url: string; sid: string } | null>(null);
  const [choice, setChoice] = useState<Choice>('full');
  const load = async () => {
    setProblem(null); setFailed(null);
    const get = async (path: string) => {
      const r = await apiFetch(path).catch(() => null);
      if (r?.ok) return r.json();
      setProblem(problemOf(r));
      return null;
    };
    const j = await get('/journey');
    if (!j) return;
    const codes = j.documents.confirmed.join(',');
    const quote = codes ? await get(`/payments/quote?codes=${codes}`) : { total: 0 };
    const config = quote && await get('/payments/config');
    if (config) setState({ may: j.gates.may_pay, paid: !!j.facts.paid, total: quote.total, mode: config.mode, provider: config.provider ?? 'stripe', ready: config.ready !== false, plan: quote.plan ?? null });
  };
  useEffect(() => { void load(); }, []);
  const pay = async () => {
    setBusy(true); setFailed(null);
    // Stripe sends the client back to this same page (the app may live under a sub-path, e.g. /aprende/)
    const r = await apiFetch('/payments/checkout', { method: 'POST', json: { return_to: location.origin + location.pathname, plan: choice } }).catch(() => null);
    if (r?.status === 409 && (await r.clone().json().catch(() => ({}))).error === 'gate') { setBusy(false); await load(); return; }
    const p = await payProblemOf(r);
    if (p || !r) { setFailed(p ?? 'offline'); setBusy(false); return; }
    const body = await r.json();
    if (body.provider === 'lawpay') { setCard(body); setBusy(false); return; }
    // the side panel cannot go to Stripe and back (Stripe returns to the web app's address): Stripe opens in a new tab
    if (platform.openTab) { setTab({ url: body.url, sid: body.session_id }); setBusy(false); return; }
    location.assign(body.url);
  };
  if (paid) return h(Paid, null);                       // a confirmed payment, even if reading the journey again fails
  if (problem) return h(LoadFailed, { title: 'pago.title', problem, retry: () => void load() });
  if (!state) return h('section', { class: 'screen datos-page' }, h('h1', null, t('pago.title')));
  if (state.paid) return h(Paid, null);
  const lawpay = state.provider === 'lawpay';
  const body = !state.may
    ? [h('p', { key: 'l' }, t('pago.locked')), h('a', { key: 'a', class: 'btn', href: '#/acuerdo' }, t('pago.toAgreement'))]
    : !state.ready
      ? [h(PayFailed, { key: 'u', problem: 'unavailable', retry: () => void load() })]
      : [
          h('p', { key: 't', class: 'pay-total' }, t('pago.total', { total: money(state.total) })),
          state.plan && !card && !tab ? h(PlanChoice, { key: 'p', total: state.total, plan: state.plan, choice, onChoose: setChoice }) : null,
          h('p', { key: 'n' }, t(lawpay ? 'pago.note.lawpay' : 'pago.note')),
          card ? h(CardForm, { key: 'c', session: card, onPaid: () => setPaid(true) })
          : tab ? h(StripeTab, { key: 's', ...tab, onPaid: () => { setPaid(true); void load(); }, onClosed: () => setTab(null) }) : [
            failed ? h(PayFailed, { key: 'e', problem: failed, retry: () => void pay() }) : null,
            failed && NO_RETRY.has(failed) ? null
              : h('button', { key: 'b', class: 'btn', type: 'button', disabled: busy, onClick: () => void pay() }, t(lawpay ? 'pago.button.lawpay' : 'pago.button'))]];
  return h('section', { class: 'screen datos-page' },
    h('h1', null, t('pago.title')),
    state.mode === 'test' ? h('p', { class: 'test-banner', role: 'note' }, t('pago.test')) : null,
    body);
}

/** Pay in full or the payment plan, each with its amounts and dates. Discounts were taken off before the split, and the
 *  plan's 4 payments add up to the same total. */
function PlanChoice({ total, plan, choice, onChoose }: { total: number; plan: Installment[]; choice: Choice; onChoose: (c: Choice) => void }) {
  const option = (value: Choice, label: string, extra?: unknown) => h('div', { class: 'pay-option' },
    h('input', { type: 'radio', id: `pay-${value}`, name: 'pay-choice', value, checked: choice === value, onChange: () => onChoose(value),
      'aria-describedby': extra ? `pay-${value}-list` : undefined }),
    h('label', { for: `pay-${value}` }, label),
    extra ?? null);
  return h('fieldset', { class: 'pay-choice' },
    h('legend', null, t('pago.choose')),
    option('full', t('pago.choice.full', { total: money(total) })),
    option('quarterly', t('pago.choice.plan'), h(PlanPayments, { plan, id: 'pay-quarterly-list' })),
    choice === 'quarterly' ? h('p', { class: 'small' }, t('pago.plan.note', { total: money(total) })) : null);
}

/* LawPay (8am) hosted fields: the card number and CVV are typed into LawPay's own iframes; the page only ever holds the
   one-time token LawPay returns (developers.8am.com/collect/create-payment-form-hosted-fields.html). */
const HOSTED_FIELDS = 'https://cdn.affinipay.com/hostedfields/1.5.3/fieldGen_1.5.3.js';
const HOSTED_FIELDS_SRI = 'sha384-OInNoiApwwsc6xI2N+o4KHZ522+EmLGDTJFLwDEmuUum73mVEuytiQgy1/xpoEJO';
type HostedFields = { getState(): { isReady?: boolean } | null; getPaymentToken(form: Record<string, string>): Promise<{ id: string }> };
type AffiniPay = { HostedFields: { initializeFields(config: unknown, cb: (s: { isReady: boolean }) => void): HostedFields } };

function loadHostedFields(): Promise<AffiniPay> {
  const w = window as unknown as { AffiniPay?: AffiniPay };
  if (w.AffiniPay) return Promise.resolve(w.AffiniPay);
  return new Promise((resolve, reject) => {
    const s = Object.assign(document.createElement('script'), { src: HOSTED_FIELDS, integrity: HOSTED_FIELDS_SRI, crossOrigin: 'anonymous' });
    s.onload = () => (w.AffiniPay ? resolve(w.AffiniPay) : reject(new Error('no AffiniPay')));
    s.onerror = () => { s.remove(); reject(new Error('hosted fields did not load')); };
    document.head.append(s);
  });
}

/** The inside of LawPay's iframes in the theme's colors and type (the iframes cannot read the page's CSS). */
function fieldCss() {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string) => css.getPropertyValue(name).trim();
  return { 'font-family': v('--font-body') || 'system-ui, sans-serif', 'font-size': '18px', color: v('--text') || '#2E1640',
    background: 'transparent', border: 'none', width: '100%', outline: 'none' };
}

function CardForm({ session, onPaid }: { session: LawPaySession; onPaid: () => void }) {
  const fields = useRef<HostedFields | null>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState<PayProblem | null>(null);
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ name: '', exp_month: '', exp_year: '', postal_code: '' });
  const start = () => {
    setFailed(null);
    loadHostedFields().then((ap) => {
      document.querySelectorAll('#lp-card iframe, #lp-cvv iframe').forEach((f) => f.remove());
      const style = fieldCss();
      fields.current = ap.HostedFields.initializeFields({ publicKey: session.public_key, input: { css: style },
        fields: [{ selector: '#lp-card', input: { type: 'credit_card_number', css: style } }, { selector: '#lp-cvv', input: { type: 'cvv', css: style } }] },
      (s) => setReady(!!s.isReady));
    }, () => setFailed('fields'));
  };
  useEffect(start, []);
  const submit = async (e: Event) => {
    e.preventDefault();
    if (!fields.current || !ready) { setFailed('card'); return; }
    setBusy(true); setFailed(null);
    const token = await fields.current.getPaymentToken(form).then((r) => r.id, () => null);
    if (!token) { setFailed('card'); setBusy(false); return; }
    const r = await apiFetch('/payments/confirm', { method: 'POST', json: { session_id: session.session_id, token } }).catch(() => null);
    const p = await payProblemOf(r);
    // no answer at all: the card may have been charged, so the client must not pay again
    if (p === 'offline') { setFailed('unconfirmed'); setBusy(false); return; }
    if (p) { setFailed(p); setBusy(false); return; }
    onPaid();
  };
  const input = (key: keyof typeof form, label: I18nKey, attrs: Record<string, string>) => [
    h('label', { key: `${key}-l`, for: `lp-${key}` }, t(label)),
    h('input', { key: key, id: `lp-${key}`, ...attrs, value: form[key], required: true,
      onInput: (ev: Event) => setForm({ ...form, [key]: (ev.currentTarget as HTMLInputElement).value.trim() }) })];
  const stop = failed === 'unconfirmed' || failed === 'unavailable';
  return h('form', { class: 'composer sign-form card-form', onSubmit: submit, 'aria-busy': busy ? 'true' : 'false' },
    input('name', 'pago.card.name', { autocomplete: 'cc-name' }),
    h('label', { for: 'lp-card' }, t('pago.card.number')),
    h('div', { id: 'lp-card', class: 'hosted-field' }),
    h('div', { class: 'card-row' },
      h('div', { class: 'composer' }, input('exp_month', 'pago.card.month', { autocomplete: 'cc-exp-month', inputmode: 'numeric', maxlength: '2', placeholder: 'MM' })),
      h('div', { class: 'composer' }, input('exp_year', 'pago.card.year', { autocomplete: 'cc-exp-year', inputmode: 'numeric', maxlength: '4', placeholder: 'AAAA' }))),
    h('label', { for: 'lp-cvv' }, t('pago.card.cvv')),
    h('div', { id: 'lp-cvv', class: 'hosted-field' }),
    input('postal_code', 'pago.card.postal', { autocomplete: 'postal-code', inputmode: 'numeric', maxlength: '10' }),
    failed ? h(PayFailed, { problem: failed, retry: failed === 'fields' ? start : undefined }) : null,   // otherwise the pay button is the retry
    stop ? null : h('button', { class: 'btn', type: 'submit', disabled: busy }, t(busy ? 'pago.card.paying' : 'pago.card.submit', { total: money(session.amount_cents) })));
}

/** Stripe in its own tab (extension): the server is asked whether she paid every few seconds, as soon as the tab loads a
 *  page (Stripe's return) and when it closes. Closed without a payment, the pay button comes back. */
function StripeTab({ url, sid, onPaid, onClosed }: { url: string; sid: string; onPaid: () => void; onClosed: () => void }) {
  useEffect(() => {
    let done = false;
    const check = async (closed: boolean) => {
      const r = await apiFetch(`/payments/return?session_id=${encodeURIComponent(sid)}`).catch(() => null);
      const isPaid = !!r?.ok && !!(await r.json().catch(() => ({}))).paid;
      if (done || !(isPaid || closed)) return;
      done = true;
      if (isPaid) onPaid(); else onClosed();
    };
    const stop = platform.openTab!(url, (closed) => void check(closed));
    const timer = window.setInterval(() => void check(false), 3000);
    return () => { done = true; stop(); clearInterval(timer); };
  }, []);
  return h('p', { role: 'status' }, t('pago.tab.waiting'));
}

/** Back from Stripe: the server asks Stripe (and the webhook may already have recorded it). After a minute, a way out. */
export function PagoListo() {
  const [paid, setPaid] = useState(false);
  const [slow, setSlow] = useState(false);
  const [round, setRound] = useState(0);
  useEffect(() => {
    const sid = new URLSearchParams(location.hash.split('?')[1] ?? '').get('session_id') ?? '';
    const until = Date.now() + 60_000;
    let timer = 0;
    setSlow(false);
    const tick = async () => {
      const r = await apiFetch(`/payments/return?session_id=${encodeURIComponent(sid)}`).catch(() => null);
      if (r?.ok && (await r.json()).paid) { setPaid(true); return; }
      if (Date.now() < until) timer = window.setTimeout(() => void tick(), 2000);
      else setSlow(true);
    };
    void tick();
    return () => clearTimeout(timer);
  }, [round]);
  if (paid) return h(Paid, null);
  return h('section', { class: 'screen datos-page' }, h('h1', null, t('pago.title')),
    slow ? [h('p', { key: 's', role: 'status' }, t('pago.slow')),
      h('div', { key: 'a', class: 'pay-actions' },
        h('button', { class: 'btn secondary', type: 'button', onClick: () => setRound(round + 1) }, t('pago.checkAgain')),
        h('a', { class: 'btn secondary', href: officeTel }, t('pago.call', { phone: OFFICE.phone })))]
      : h('p', { role: 'status' }, t('pago.waiting')));
}

type PlanState = { payments: Installment[]; paid: number; status: 'active' | 'late' | 'completed' };

/** Paid (in full, or the plan's first payment): the way on to the plan, and for the payment plan, where it stands. */
function Paid() {
  const [plan, setPlan] = useState<PlanState | null>(null);
  useEffect(() => {
    void apiFetch('/payments/plan').then((r) => (r.ok ? r.json() : null)).then((b) => setPlan(b?.plan ?? null), () => {});
  }, []);
  return h('section', { class: 'screen datos-page' },
    h('h1', null, t('pago.paid.title')),
    h(Milestone, { title: t('pago.paid.headline'), action: h('a', { class: 'btn', href: '#/plan' }, t('plan.title')) },
      h('p', null, t('pago.done'))),
    plan ? h(PlanStatus, { plan }) : null);
}

/** The plan's payments, paid or to come. A payment Stripe could not collect: what happened and the office's phone. */
function PlanStatus({ plan }: { plan: PlanState }) {
  const count = plan.payments.length;
  const late = plan.status === 'late' ? plan.payments[plan.paid] : undefined;
  return h('section', { class: 'pay-plan' },
    h('h2', null, t('pago.plan.title')),
    late ? h('div', { class: 'pay-problem' },
      h('p', { class: 'gate-error', role: 'alert' }, t('pago.plan.late', { n: plan.paid + 1, count, amount: formatMoney(late.amount) })),
      h('div', { class: 'pay-actions' }, h('a', { class: 'btn secondary', href: officeTel }, t('pago.call', { phone: OFFICE.phone })))) : null,
    h('p', null, t('pago.plan.paid', { paid: plan.paid, count })),
    h('ol', { class: 'plan-payments' }, plan.payments.map((p, i) => h('li', { key: p.due },
      t(i < plan.paid ? 'pago.plan.row.paid' : 'pago.plan.row.due', { amount: formatMoney(p.amount), date: formatDay(p.due) })))));
}
