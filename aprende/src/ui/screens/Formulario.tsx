import { h } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { t, lang } from '../../core/i18n';
import type { I18nKey } from '../../core/i18n-keys';
import { apiFetch } from '../../core/api';
import { navigate } from '../../core/router';
import { SECTIONS, ONE_LINE, sectionKey, problems, changed, type IntakeQuestion, type Problem } from '../../core/intake';
import { Icon, type IconName } from '../Icons';
import './datos.css';
import './formulario.css';

const ICON: Record<string, IconName> = { cliente: 'perfil', familia: 'vela', bienes: 'casa', herederos: 'testamento', fiduciarios: 'llave', salud: 'salud', contacto: 'pluma' };
type Data = { questions: IntakeQuestion[]; locked: boolean; documents: string[] };
type Load = 'loading' | 'gate' | 'failed' | 'ready';
type Saving = 'idle' | 'saving' | 'saved' | 'failed';

/** The intake form: every "Tus datos" question on one page, by topic. Same answers as the character's questions. */
export function Formulario() {
  const [load, setLoad] = useState<Load>('loading');
  const [data, setData] = useState<Data | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, Problem>>({});
  const [saving, setSaving] = useState<Saving>('idle');
  const [sent, setSent] = useState(false);
  const summary = useRef<HTMLDivElement>(null);

  const fetchData = async () => {
    const r = await apiFetch(`/datos?lang=${lang.value}`).catch(() => null);
    if (r?.status === 409) { setLoad('gate'); return; }
    if (!r?.ok) { setLoad('failed'); return; }
    const d = (await r.json()) as Data;
    setData(d);
    setValues((v) => Object.fromEntries(d.questions.map((q) => [q.id, q.id in v && v[q.id].trim() !== (q.answer ?? '') ? v[q.id] : (q.answer ?? '')])));
    setLoad('ready');
  };
  useEffect(() => { void fetchData(); }, [lang.value]);

  /** Sends the changed fields; with `finish`, the server checks the required ones and closes the form. The buttons stay
   *  enabled while a field saves on blur: leaving a field by clicking "Enviar" must still send. */
  const save = async (finish: boolean, only?: string) => {
    if (!data || data.locked) return null;
    const diff = changed(data.questions, values);
    const answers = only ? (only in diff ? { [only]: diff[only] } : {}) : diff;
    if (!finish && !Object.keys(answers).length) return { finished: false };
    setSaving('saving');
    const r = await apiFetch('/datos', { method: 'PUT', json: { answers, finish } }).catch(() => null);
    if (r?.status === 409) { setSaving('idle'); await fetchData(); return null; }
    if (!r?.ok) { setSaving('failed'); return null; }
    const res = (await r.json()) as { finished: boolean; problems: Record<string, Problem> };
    setSaving('saved');
    await fetchData();
    return res;
  };

  const send = async (e: Event) => {
    e.preventDefault();
    if (!data) return;
    const found = problems(data.questions, values);
    setErrors(found);
    if (Object.keys(found).length) { summary.current?.focus(); return; }
    const res = await save(true);
    if (res && !res.finished) { setErrors((res as { problems: Record<string, Problem> }).problems ?? {}); summary.current?.focus(); return; }
    if (res) setSent(true);
  };
  const later = async () => { if ((await save(false)) !== null) navigate('/aprender'); };

  if (load === 'loading') return h('p', { role: 'status' }, t('form.loading'));
  if (load === 'gate') return h('section', { class: 'screen datos-page' }, h('h1', null, t('form.title')), h('p', null, t('form.gate')),
    h('a', { class: 'btn', href: '#/aprender' }, t('datos.done.back')));
  if (load === 'failed' || !data) return h('section', { class: 'screen datos-page' }, h('h1', null, t('form.title')),
    h('p', { class: 'gate-error', role: 'alert' }, t('datos.serverError')),
    h('button', { class: 'btn', type: 'button', onClick: () => void fetchData() }, t('datos.retry')));
  if (sent) return h('section', { class: 'screen datos-page' }, h('h1', null, t('form.sent.title')), h('p', null, t('form.sent.body')),
    h('a', { class: 'btn', href: '#/resumen' }, t('form.toResumen')), h('a', { class: 'btn secondary', href: '#/aprender' }, t('datos.done.back')));

  const { questions, locked } = data;
  const answered = questions.filter((q) => (values[q.id] ?? '').trim()).length;
  const docNames = data.documents.map((d) => t(`doc.${d}` as I18nKey)).join(', ');
  const wrong = Object.keys(errors);

  const field = (q: IntakeQuestion) => {
    const id = `form-${q.id}`;
    const problem = errors[q.id];
    const notes = [problem ? `${id}-error` : '', `${id}-for`].filter(Boolean).join(' ');
    const control = ONE_LINE.has(q.id) ? 'input' : 'textarea';
    return h('div', { key: q.id, class: `form-q${problem ? ' invalid' : ''}` },
      h('label', { for: id }, q.text, q.required ? h('span', { class: 'req' }, ` ${t('form.required')}`) : null),
      h('p', { id: `${id}-for`, class: 'form-for' },
        q.docs.length ? t('form.for', { docs: q.docs.map((d) => t(`doc.${d}` as I18nKey)).join(' · ') }) : t('form.forAll'),
        q.status === 'skipped' && !(values[q.id] ?? '').trim() ? ` · ${t('form.skipped')}` : ''),
      h(control, { id, name: q.id, value: values[q.id] ?? '', readOnly: locked, required: q.required, maxLength: 4000,
        rows: control === 'textarea' ? 3 : undefined, type: control === 'input' ? 'text' : undefined,
        autocomplete: q.id === 'nombre' ? 'name' : 'off', 'aria-invalid': problem ? 'true' : undefined, 'aria-describedby': notes,
        onInput: (e: Event) => { const v = (e.currentTarget as HTMLInputElement).value; setValues((s) => ({ ...s, [q.id]: v })); setSaving('idle'); },
        onChange: () => void save(false, q.id) }),
      problem ? h('p', { id: `${id}-error`, class: 'gate-error' }, t(`form.error.${problem}.${q.id === 'contacto' || q.id === 'nacimiento' ? q.id : 'any'}` as I18nKey)) : null);
  };

  return h('section', { class: 'screen datos-page form-page' },
    h('div', { class: 'datos-head' }, h('h1', null, t('form.title')),
      h('span', { class: 'chip' }, t('form.progress', { n: answered, total: questions.length }))),
    h('p', null, t('form.intro')),
    h('p', { class: 'note' }, t('form.docs', { docs: docNames }), ' ', locked ? null : h('a', { href: '#/documentos' }, t('form.changeDocs'))),
    locked ? h('p', { class: 'card form-locked', role: 'status' }, t('form.locked')) : null,
    h('div', { ref: summary, tabIndex: -1, class: wrong.length ? 'card form-summary' : 'visually-hidden', role: wrong.length ? 'alert' : undefined },
      wrong.length ? [h('p', { key: 'p' }, t('form.fix', { count: wrong.length, n: wrong.length })),
        h('ul', { key: 'l' }, wrong.map((qid) => h('li', { key: qid }, h('a', { href: `#/formulario`, onClick: (e: Event) => { e.preventDefault(); document.getElementById(`form-${qid}`)?.focus(); } },
          questions.find((q) => q.id === qid)?.text ?? qid))))] : null),
    h('form', { class: 'intake-form', noValidate: true, onSubmit: (e: Event) => void send(e) },
      SECTIONS.filter((s) => questions.some((q) => q.section === s)).map((s) => h('fieldset', { key: s, class: 'card form-section' },
        h('legend', null, h(Icon, { name: ICON[s] }), h('span', null, t(sectionKey(s)))),
        questions.filter((q) => q.section === s).map(field))),
      h('p', { class: 'form-saving', role: 'status' }, saving === 'idle' ? '' : t(`form.saving.${saving}` as I18nKey)),
      locked ? null : h('div', { class: 'resumen-actions' },
        h('button', { class: 'btn', type: 'submit' }, t('form.send')),
        h('button', { class: 'btn secondary', type: 'button', onClick: () => void later() }, t('form.later')))));
}
