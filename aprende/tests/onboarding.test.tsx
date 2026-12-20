import { h, render, type ComponentChild } from 'preact';
import { act } from 'preact/test-utils';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { setPlatform } from '../src/platform';
import { TOKEN_KEY } from '../src/core/api';
import { lang, setLang } from '../src/core/i18n';
import { theme, setTheme } from '../src/core/theme';
import { Bienvenida } from '../src/ui/screens/Bienvenida';
import { Enlace } from '../src/ui/screens/Enlace';

let store: Record<string, string>;
let fetchMock: ReturnType<typeof vi.fn>;

function respond(routes: Record<string, [number, unknown]>) {
  fetchMock = vi.fn(async (url: string) => {
    const [status, body] = routes[url] ?? [404, {}];
    return new Response(JSON.stringify(body), { status });
  });
  (globalThis as unknown as { fetch: unknown }).fetch = fetchMock;
}

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
function mount(node: ComponentChild) {
  const root = document.createElement('div');
  document.body.replaceChildren(root);
  render(node, root);
  return root;
}
const button = (root: HTMLElement, text: string) =>
  [...root.querySelectorAll('button')].find((b) => b.textContent === text) as HTMLButtonElement;

beforeEach(() => {
  store = {};
  setPlatform({
    storage: {
      get: async (k: string) => store[k] ?? null,
      set: async (k: string, v: string) => { store[k] = v; },
      remove: async (k: string) => { delete store[k]; },
    },
  } as unknown as Parameters<typeof setPlatform>[0]);
  setLang('es');
  setTheme('muertos');
  localStorage.clear();
});

async function toCodeScreen(root: HTMLElement) {
  const input = root.querySelector('input[type="email"]') as HTMLInputElement;
  await act(() => { input.value = 'ana@example.com'; input.dispatchEvent(new Event('input', { bubbles: true })); });
  await act(() => { (root.querySelector('input[name="adult"]') as HTMLInputElement).click(); });
  await act(() => button(root, 'Enviarme el código').click());
  await flush();
}

async function typeCode(root: HTMLElement, value: string) {
  const input = root.querySelector('input[name="code"]') as HTMLInputElement;
  await act(() => { input.value = value; input.dispatchEvent(new Event('input', { bubbles: true })); });
  await act(() => button(root, 'Entrar').click());
  await flush();
}

describe('onboarding (Bienvenida)', () => {
  it('the sign-in comes first: no look step; Español | English switches the page at once and that choice is kept after sign-in', async () => {
    respond({
      '/auth/link': [202, { ok: true }],
      '/auth/code/verify': [200, { token: 'session-3', user: { lang: 'es', theme: 'vela' }, created: false }],
      '/auth/prefs': [200, {}],
      '/journey': [200, { facts: { ai_disclosed: 'x' }, conflict: 'pending' }],
    });
    const root = mount(h(Bienvenida, null));
    expect(root.querySelector('h2')!.textContent).toBe('Entre o cree su cuenta');
    expect(root.querySelectorAll('input[name="theme"]')).toHaveLength(0);
    expect(theme.value).toBe('muertos');

    await act(() => button(root, 'English').click());
    expect(lang.value).toBe('en');
    expect(document.documentElement.lang).toBe('en');
    expect(localStorage.getItem('aprende_lang')).toBe('en');
    expect(root.querySelector('h2')!.textContent).toBe('Sign in or create your account');
    expect(button(root, 'English').getAttribute('aria-pressed')).toBe('true');

    const input = root.querySelector('input[type="email"]') as HTMLInputElement;
    await act(() => { input.value = 'ana@example.com'; input.dispatchEvent(new Event('input', { bubbles: true })); });
    await act(() => button(root, 'Send me the code').click());
    const linkCalls = () => fetchMock.mock.calls.filter(([u]) => u === '/auth/link');
    expect(linkCalls()).toHaveLength(0);                                        // not without the attestation
    expect(root.querySelector('[role="alert"]')).not.toBeNull();

    await act(() => { (root.querySelector('input[name="adult"]') as HTMLInputElement).click(); });
    await act(() => button(root, 'Send me the code').click());
    await flush();
    const [[, init]] = linkCalls();
    expect(JSON.parse(init.body)).toEqual({ email: 'ana@example.com', adult: true, lang: 'en', theme: 'muertos', signin: true });
    expect(root.textContent).toContain('Check your email');
    expect(root.querySelector('a[href="#/entrar"]')).not.toBeNull();             // password sign-in stays one tap away

    const code = root.querySelector('input[name="code"]') as HTMLInputElement;   // the account says Spanish; the tap here wins
    await act(() => { code.value = '482913'; code.dispatchEvent(new Event('input', { bubbles: true })); });
    await act(() => button(root, 'Sign in').click());
    await flush();
    expect([lang.value, theme.value]).toEqual(['en', 'vela']);
    const prefs = fetchMock.mock.calls.find(([u]) => u === '/auth/prefs')!;
    expect(JSON.parse(prefs[1].body)).toEqual({ lang: 'en', theme: 'vela' });
  });

  it('too many requests says to wait, in the chosen language', async () => {
    respond({ '/auth/link': [429, { detail: 'too_many_requests' }] });
    const root = mount(h(Bienvenida, null));
    const input = root.querySelector('input[type="email"]') as HTMLInputElement;
    await act(() => { input.value = 'ana@example.com'; input.dispatchEvent(new Event('input', { bubbles: true })); });
    await act(() => { (root.querySelector('input[name="adult"]') as HTMLInputElement).click(); });
    await act(() => button(root, 'Enviarme el código').click());
    await flush();
    expect(root.querySelector('[role="alert"]')!.textContent).toContain('Espere 15 minutos');
  });
});

describe('the 6-digit code on the screen that asked for it', () => {
  it('a labelled numeric one-time-code field; a pasted code with its space signs in here, with the account choices', async () => {
    respond({
      '/auth/link': [202, { ok: true }],
      '/auth/code/verify': [200, { token: 'session-2', user: { lang: 'en', theme: 'vela' }, created: true }],
      '/journey': [200, { facts: {}, conflict: 'pending' }],
    });
    const root = mount(h(Bienvenida, null));
    await toCodeScreen(root);
    expect(root.querySelector('h2')!.textContent).toBe('Revise su correo');
    const input = root.querySelector('input[name="code"]') as HTMLInputElement;
    expect([input.inputMode, input.getAttribute('autocomplete')]).toEqual(['numeric', 'one-time-code']);
    expect(input.closest('label')!.textContent).toContain('Código de 6 dígitos');
    await typeCode(root, '482 913');
    const call = fetchMock.mock.calls.find(([u]) => u === '/auth/code/verify')!;
    expect(JSON.parse(call[1].body)).toEqual({ email: 'ana@example.com', code: '482913' });
    expect(store[TOKEN_KEY]).toBe('session-2');
    expect([lang.value, theme.value]).toEqual(['en', 'vela']);
    expect(window.location.hash).toBe('#/inicio/tema');                          // a new client picks the look next
    expect(localStorage.getItem('aprende_signin_pending')).toBeNull();
  });

  it('says what went wrong: too short, wrong, expired, too many tries', async () => {
    respond({ '/auth/link': [202, { ok: true }] });
    const root = mount(h(Bienvenida, null));
    await toCodeScreen(root);
    const alert = () => root.querySelector('[role="alert"]')!.textContent;
    await typeCode(root, '4829');
    expect(alert()).toBe('Escriba los 6 números del código.');
    expect(fetchMock.mock.calls.some(([u]) => u === '/auth/code/verify')).toBe(false);
    for (const [detail, says] of [['code_wrong', 'no es correcto'], ['code_expired', 'Pida un correo nuevo'],
                                  ['code_locked', 'Demasiados intentos con ese código. Pida un correo nuevo.']]) {
      respond({ '/auth/code/verify': [400, { detail }] });
      await typeCode(root, '482913');
      expect(alert()).toContain(says);
    }
    expect((root.querySelector('input[name="code"]') as HTMLInputElement).getAttribute('aria-invalid')).toBe('true');
    expect(store[TOKEN_KEY]).toBeUndefined();
    respond({ '/auth/link': [202, { ok: true }] });
    await act(() => button(root, 'Enviar un correo nuevo').click());
    await flush();
    expect(root.querySelector('[role="status"]')!.textContent).toBe('Le enviamos otro correo.');
    expect(root.querySelector('[role="alert"]')).toBeNull();
  });

  it('comes back to the code screen if the app reloads while the client reads the email, for 15 minutes', async () => {
    respond({ '/auth/link': [202, { ok: true }] });
    await toCodeScreen(mount(h(Bienvenida, null)));
    let root = mount(h(Bienvenida, null));
    expect(root.querySelector('h2')!.textContent).toBe('Revise su correo');
    expect(root.textContent).toContain('ana@example.com');
    await act(() => button(root, 'Enviar un correo nuevo').click());          // the attestation was given with the email
    await flush();
    const asks = fetchMock.mock.calls.filter(([u]) => u === '/auth/link');
    expect(asks).toHaveLength(2);
    expect(JSON.parse(asks[1][1].body)).toMatchObject({ email: 'ana@example.com', adult: true });
    expect(root.querySelector('[role="status"]')!.textContent).toBe('Le enviamos otro correo.');
    const pending = JSON.parse(localStorage.getItem('aprende_signin_pending')!);
    localStorage.setItem('aprende_signin_pending', JSON.stringify({ ...pending, at: Date.now() - 16 * 60_000 }));
    root = mount(h(Bienvenida, null));
    expect(root.querySelector('h2')!.textContent).toBe('Entre o cree su cuenta');
  });
});

describe('the sign-in link page (Enlace)', () => {
  it('reads the token, removes it from the address, and one tap signs in with the account choices', async () => {
    window.location.hash = '#/enlace?t=abcdefghijklmnopqrstuvwxyz_0123456789-ABC';
    respond({
      '/auth/link/verify': [200, { token: 'session-1', user: { lang: 'en', theme: 'sol' }, created: true }],
      '/journey': [200, { facts: {}, conflict: 'pending' }],
    });
    const root = mount(h(Enlace, null));
    expect(window.location.hash).toBe('#/enlace');
    expect(fetchMock).not.toHaveBeenCalled();                                   // not on load: mail scanners open links
    await act(() => button(root, 'Entrar').click());
    await flush();
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ token: 'abcdefghijklmnopqrstuvwxyz_0123456789-ABC' });
    expect(store[TOKEN_KEY]).toBe('session-1');
    expect([lang.value, theme.value]).toEqual(['en', 'sol']);
    expect(window.location.hash).toBe('#/inicio/tema');                         // a new client picks the look, then the day-1 gates
  });

  it('a used or expired link says so and offers a new one', async () => {
    window.location.hash = '#/enlace?t=abcdefghijklmnopqrstuvwxyz_0123456789-XYZ';
    respond({ '/auth/link/verify': [400, { detail: 'link_invalid' }] });
    const root = mount(h(Enlace, null));
    await act(() => button(root, 'Entrar').click());
    await flush();
    expect(root.querySelector('h1')!.textContent).toBe('Este enlace ya no sirve');
    expect(root.querySelector('a[href="#/bienvenida"]')).not.toBeNull();
    expect(store[TOKEN_KEY]).toBeUndefined();
  });
});
