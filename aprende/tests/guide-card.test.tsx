import { h, render } from 'preact';
import { act } from 'preact/test-utils';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { setPlatform } from '../src/platform';
import { route } from '../src/core/router';
import { lang } from '../src/core/i18n';
import { GuideCard, type Guide } from '../src/ui/GuideCard';

const store: Record<string, string> = {};
let guide: Guide;

async function show(at: string) {
  route.value = at;
  const el = document.createElement('div');
  document.body.appendChild(el);
  await act(async () => { render(h(GuideCard, null), el); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}

describe('GuideCard', () => {
  beforeEach(() => {
    for (const k of Object.keys(store)) delete store[k];
    lang.value = 'es';
    setPlatform({
      storage: { get: async (k: string) => store[k] ?? null, set: async (k: string, v: string) => { store[k] = v; },
        remove: async (k: string) => { delete store[k]; } },
      getMicrophone: async () => null, notify: async () => {}, openUrl: () => {}, scheduleReminder: async () => {},
    });
    guide = { step: 'confirm', route: '/resumen', lesson: null, behind: false, day: 4, say: null, reminders: false };
    (globalThis as unknown as { fetch: unknown }).fetch = vi.fn(async () => new Response(JSON.stringify(guide), { status: 200 }));
  });

  it('says where the client is and links to the one next thing', async () => {
    const el = await show('/plan');
    expect(el.textContent).toContain('Va en el día 4');
    expect(el.textContent).toContain('Falta confirmar sus documentos');
    expect(el.querySelector('a.btn')?.getAttribute('href')).toBe('#/resumen');
    expect(el.querySelector('a.guide-link')?.getAttribute('href')).toBe('#/perfil');   // reminders are off: offer them
  });

  it('names the lesson in her language and stays off the map, which shows it already', async () => {
    guide = { ...guide, step: 'lesson', route: '/leccion/will', lesson: { es: 'El testamento', en: 'The will' }, behind: true };
    lang.value = 'en';
    const el = await show('/preguntas');
    expect(el.textContent).toContain('"The will"');
    expect(el.textContent).toContain("let's pick up where you left off");
    expect((await show('/aprender')).querySelector('.guide')).toBeNull();
  });

  it('hides when dismissed, until the next step', async () => {
    const el = await show('/plan');
    await act(async () => { (el.querySelector('button.guide-close') as HTMLButtonElement).click(); });
    expect(el.querySelector('.guide')).toBeNull();
    expect((await show('/perfil')).querySelector('.guide')).toBeNull();
    guide = { ...guide, step: 'agreement', route: '/acuerdo' };
    expect((await show('/plan')).textContent).toContain('Su acuerdo con la oficina está listo');
  });

  it("says the host's own line when the model wrote one, and asks in her language and look", async () => {
    guide = { ...guide, say: 'Sus documentos le esperan; confirmarlos es rápido.' };
    const el = await show('/plan');
    expect(el.textContent).toContain('Sus documentos le esperan; confirmarlos es rápido.');
    expect(el.textContent).not.toContain('Falta confirmar sus documentos');
    const url = (globalThis.fetch as unknown as ReturnType<typeof vi.fn>).mock.calls.at(-1)![0] as string;
    expect(url).toMatch(/^\/journey\/guide\?lang=es&theme=\w+$/);
  });

  it('is not shown on the screens a step leads to', async () => {
    const el = await show('/resumen');
    expect(el.querySelector('.guide')).toBeNull();
  });
});
