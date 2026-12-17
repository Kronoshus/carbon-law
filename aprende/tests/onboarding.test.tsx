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
});

describe('onboarding (Bienvenida)', () => {
  it('a live theme first (all five), then the language, then an email with the 18+ attestation asks for a link with both choices', async () => {
    respond({ '/auth/link': [202, { ok: true }] });
    const root = mount(h(Bienvenida, null));
    expect(root.textContent).toContain('Paso 1 de 3');
    expect([...root.querySelectorAll('input[name="theme"]')].map((i) => (i as HTMLInputElement).value))
      .toEqual(['muertos', 'sol', 'huerto', 'vela', 'codice']);
    const vela = root.querySelector('input[value="vela"]') as HTMLInputElement;
    await act(() => { vela.click(); });
    expect(theme.value).toBe('vela');
    expect(document.documentElement.dataset.theme).toBe('vela');               // the whole app, at once
    await act(() => button(root, 'Continuar').click());

    await act(() => button(root, 'English').click());
    expect(lang.value).toBe('en');
    expect(document.documentElement.lang).toBe('en');
    expect(root.textContent).toContain('Step 3 of 3');

    const input = root.querySelector('input[type="email"]') as HTMLInputElement;
    await act(() => { input.value = 'ana@example.com'; input.dispatchEvent(new Event('input', { bubbles: true })); });
    await act(() => button(root, 'Send me the link').click());
    const linkCalls = () => fetchMock.mock.calls.filter(([u]) => u === '/auth/link');
    expect(linkCalls()).toHaveLength(0);                                        // not without the attestation
    expect(root.querySelector('[role="alert"]')).not.toBeNull();

    await act(() => { (root.querySelector('input[name="adult"]') as HTMLInputElement).click(); });
    await act(() => button(root, 'Send me the link').click());
    await flush();
    const [[, init]] = linkCalls();
    expect(JSON.parse(init.body)).toEqual({ email: 'ana@example.com', adult: true, lang: 'en', theme: 'vela' });
    expect(root.textContent).toContain('Check your email');
    expect(root.querySelector('a[href="#/entrar"]')).not.toBeNull();             // password sign-in stays one tap away
  });

  it('too many requests says to wait, in the chosen language', async () => {
    respond({ '/auth/link': [429, { detail: 'too_many_requests' }] });
    const root = mount(h(Bienvenida, null));
    await act(() => button(root, 'Continuar').click());
    await act(() => button(root, 'Español').click());
    const input = root.querySelector('input[type="email"]') as HTMLInputElement;
    await act(() => { input.value = 'ana@example.com'; input.dispatchEvent(new Event('input', { bubbles: true })); });
    await act(() => { (root.querySelector('input[name="adult"]') as HTMLInputElement).click(); });
    await act(() => button(root, 'Enviarme el enlace').click());
    await flush();
    expect(root.querySelector('[role="alert"]')!.textContent).toContain('Espere 15 minutos');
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
    expect(window.location.hash).toBe('#/inicio/ia');                           // a new client meets the day-1 gates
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
