import { h, render } from 'preact';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { PersonChat, hoursLines } from '../src/ui/PersonChat';
import { setLang } from '../src/core/i18n';
import { setPlatform } from '../src/platform';

const tick = () => new Promise((r) => setTimeout(r, 0));
async function until(ok: () => boolean) {
  for (let i = 0; i < 100 && !ok(); i++) await new Promise((r) => setTimeout(r, 10));
  expect(ok()).toBe(true);
}

describe('hoursLines', () => {
  it('joins consecutive days with the same hours', () => {
    const lines = hoursLines({ mon: [['09:00', '17:00']], tue: [['09:00', '17:00']], wed: [['09:00', '17:00']], sat: [['10:00', '12:00']] }, 'en-US', 'to');
    expect(lines).toEqual(['Monday to Wednesday: 9:00 AM–5:00 PM', 'Saturday: 10:00 AM–12:00 PM']);
  });
});

describe('PersonChat', () => {
  let calls: { url: string; init?: RequestInit }[];
  const thread = {
    messages: [
      { id: '1', from: 'client', author: null, body: '¿Puedo cambiar la cita?', created_at: '2026-12-17T18:00:00' },
      { id: '2', from: 'staff', author: 'Marta Ruiz', body: 'Sí, con gusto.', created_at: '2026-12-17T19:00:00' },
    ],
    unread: 1, details_ok: false,
  };

  beforeEach(async () => {
    setLang('es');
    const store: Record<string, string> = { aprende_token: 't' };
    setPlatform({
      storage: { get: async (k: string) => store[k] ?? null, set: async (k: string, v: string) => { store[k] = v; }, remove: async (k: string) => { delete store[k]; } },
    } as unknown as Parameters<typeof setPlatform>[0]);
    calls = [];
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.setAttribute('open', ''); };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.removeAttribute('open'); };
    vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      if (url.endsWith('/journey/messages') && init?.method === 'POST') {
        return new Response(JSON.stringify({ id: '3', messages: [...thread.messages, { id: '3', from: 'client', author: null, body: 'Gracias', created_at: '2026-12-17T20:00:00' }] }));
      }
      return new Response(JSON.stringify(url.endsWith('/read') ? { unread: 0 } : thread));
    }));
  });
  afterEach(() => { vi.unstubAllGlobals(); });

  it('shows unread replies on the button, then the human thread, and sends a message', async () => {
    const box = document.createElement('div');
    document.body.appendChild(box);
    render(h(PersonChat, { aboveTabs: true }), box);
    await until(() => !!box.querySelector('.person-chat-badge'));
    const fab = box.querySelector<HTMLButtonElement>('.person-chat-fab')!;
    expect(fab.getAttribute('aria-label')).toContain('1 mensaje nuevo');
    expect(box.querySelector('.person-chat-badge')?.textContent).toBe('1');

    fab.click();
    await until(() => calls.some((c) => c.url.endsWith('/journey/messages/read')) && !!box.querySelector('.person-chat-caution'));
    expect(calls.some((c) => c.url.endsWith('/journey/messages/read'))).toBe(true);
    const panel = box.querySelector('dialog')!;
    expect(panel.hasAttribute('open')).toBe(true);
    expect(panel.textContent).toContain('no un personaje de la app ni una inteligencia artificial');
    expect(panel.textContent).toContain('Marta Ruiz, Carbon Law Group');
    expect(panel.textContent).toContain('Horario de oficina (hora del Pacífico)');   // the office hours (office.json), not the booking hours
    const hours = [...panel.querySelectorAll('.person-chat-about li')].map((li) => li.textContent ?? '');
    expect(hours).toHaveLength(1);
    expect(hours[0]).toMatch(/^lunes a viernes: 9:00\s?a\.?\s?m\.?–5:00\s?p\.?\s?m\.?$/);
    expect(panel.querySelector('a[href="tel:+13235434453"]')?.textContent).toBe('323-543-4453');
    expect(panel.querySelector('.person-chat-caution')).not.toBeNull();   // before the conflict check: no personal details

    const input = panel.querySelector('textarea')!;
    input.value = 'Gracias';
    input.dispatchEvent(new Event('input'));
    await tick();
    panel.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }));
    await until(() => box.querySelectorAll('.person-chat-msg').length === 3);
    const sent = calls.find((c) => c.init?.method === 'POST' && c.url.endsWith('/journey/messages'));
    expect(JSON.parse(String(sent?.init?.body))).toEqual({ body: 'Gracias' });
    expect(panel.textContent).toContain('Gracias');
    render(null, box);
  });
});
