import type { I18nKey } from './i18n-keys';

/** The intake form (docs/aprende-decisions.md, "Intake form"): the same "Tus datos" answers, by topic.
 *  The rules here are the server's (`backend/aprende/datos.py: problems`), so the client sees them before sending. */
export const SECTIONS = ['cliente', 'familia', 'bienes', 'herederos', 'fiduciarios', 'salud', 'contacto'] as const;
export type Section = (typeof SECTIONS)[number];
export type Problem = 'required' | 'format';
export interface IntakeQuestion {
  id: string; section: Section; docs: string[]; required: boolean; text: string;
  status: 'open' | 'answered' | 'skipped'; answer: string | null;
}

export const sectionKey = (s: Section) => `form.section.${s}` as I18nKey;
/** Short answers get one line; the rest a few. */
export const ONE_LINE = new Set(['nombre', 'nacimiento', 'domicilio']);

const EMAIL = /[^@\s]+@[^@\s]+\.[^@\s]+/;

export function problems(questions: IntakeQuestion[], values: Record<string, string>): Record<string, Problem> {
  const out: Record<string, Problem> = {};
  for (const q of questions) {
    const v = (values[q.id] ?? '').trim();
    if (q.required && !v) out[q.id] = 'required';
    else if (q.id === 'nacimiento' && v && !/\d/.test(v)) out[q.id] = 'format';
    else if (q.id === 'contacto' && v && !(EMAIL.test(v) || v.replace(/\D/g, '').length >= 10)) out[q.id] = 'format';
  }
  return out;
}

/** The fields whose text differs from what is saved (what a save sends). */
export function changed(questions: IntakeQuestion[], values: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const q of questions) {
    const v = values[q.id] ?? '';
    if (v.trim() !== (q.answer ?? '').trim()) out[q.id] = v;
  }
  return out;
}
