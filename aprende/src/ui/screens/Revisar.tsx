import { h } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { t, lang } from '../../core/i18n';
import type { I18nKey } from '../../core/i18n-keys';
import { apiFetch } from '../../core/api';
import { navigate } from '../../core/router';
import { demo, askDemo } from '../DemoBadge';
import { documentName } from '../../core/documents';
import { LoadFailed, problemOf, type LoadProblem } from '../LoadFailed';
import { Milestone } from '../Milestone';
import './datos.css';
import './revisar.css';
import { host, nameKey } from '../../core/character/cast';
import { utterance } from '../../core/character/voice';

type Summary = { article: number; text: string };
type Courtesy = { status: 'pending' } | { status: 'approved'; content: string };
type Doc = { id: string; name: string; version: number; content: string; decision: 'ok' | 'change' | null; summary: Summary[];
  courtesy?: Courtesy | null };

const CHANGE_TYPES = ['Beneficiary change', 'Fiduciary change', 'Asset change', 'Guardian change', 'Distribution age change', 'Title change', 'Contact or address change', 'Appointment change', 'Document scope change'];

type CardProps = { d: Doc; editing: string | null; setEditing: (id: string | null) => void; changeType: string; setChangeType: (v: string) => void;
  note: string; setNote: (v: string) => void; sending: boolean; failed: boolean; speak: (text: string) => void; decideOk: (id: string) => Promise<void>;
  sendChange: (id: string) => Promise<void> };

function DocCard({ d, editing, setEditing, changeType, setChangeType, note, setNote, sending, failed, speak, decideOk, sendChange }: CardProps) {
  return h('section', { key: d.id, class: 'card', 'aria-label': documentName(d.name) },
    h('h2', null, documentName(d.name)),
    h('ol', { class: 'parts' }, d.summary.map((s: Summary) => h('li', { key: s.article }, h('strong', null, t('revisar.part', { n: s.article })), ' ', s.text))),
    h('button', { class: 'btn secondary', type: 'button', onClick: () => speak(d.summary.map((s: Summary) => s.text).join(' ')) }, t('revisar.listen')),
    h('details', null,
      h('summary', null, t(d.courtesy ? 'revisar.full.en' : 'revisar.full')),
      h('div', { class: 'document-text', lang: 'en' }, d.content)),
    d.courtesy?.status === 'approved'
      ? h('details', { class: 'courtesy' },
          h('summary', null, t('revisar.courtesy')),
          h('p', null, t('revisar.courtesy.note')),
          h('div', { class: 'document-text', lang: 'es' }, d.courtesy.content))
      : d.courtesy ? h('p', { class: 'courtesy-pending' }, t('revisar.courtesy.pending')) : null,
    d.decision === 'ok'
      ? h('p', { role: 'status' }, t('revisar.decided.ok'))
      : d.decision === 'change'
        ? h('p', { role: 'status' }, t('revisar.decided.change'))
        : h('div', { class: 'revisar-actions' },
            h('button', { class: 'btn', type: 'button', onClick: () => void decideOk(d.id) }, t('revisar.ok')),
            h('button', { class: 'btn secondary', type: 'button', 'aria-expanded': editing === d.id,
              onClick: () => setEditing(editing === d.id ? null : d.id) }, t('revisar.change')),
            editing === d.id ? h('form', { class: 'composer', onSubmit: (e: Event) => { e.preventDefault(); void sendChange(d.id); } },
              h('label', { class: 'field' }, t('revisar.change.type'),
                h('select', { value: changeType, onChange: (e: Event) => setChangeType((e.currentTarget as HTMLSelectElement).value) },
                  ...CHANGE_TYPES.map((ct) => h('option', { key: ct, value: ct }, t(`change.${ct}` as I18nKey))))),
              h('label', { class: 'field' }, t('revisar.change.note'),
                h('textarea', { value: note, rows: 4, required: true, onInput: (e: Event) => setNote((e.currentTarget as HTMLTextAreaElement).value) })),
              h('button', { class: 'btn', type: 'submit', disabled: sending }, t('revisar.change.send'))) : null),
    failed ? h('p', { class: 'gate-error', role: 'alert' }, t('datos.error')) : null);
}

export function Revisar() {
  askDemo();
  const [docs, setDocs] = useState<Doc[]>([]);
  const [loading, setLoading] = useState(true);
  const [problem, setProblem] = useState<LoadProblem | null>(null);
  const [failedId, setFailedId] = useState<string | null>(null);
  const [wait, setWait] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [changeType, setChangeType] = useState(CHANGE_TYPES[0]);
  const [note, setNote] = useState('');
  const [sending, setSending] = useState(false);

  const load = async () => {
    setLoading(true);
    setProblem(null);
    const r = await apiFetch(`/review/documents?lang=${lang.value}`).catch(() => null);
    if (r?.status === 409) { setWait(true); setDocs([]); setLoading(false); return; }
    if (!r?.ok) { setProblem(problemOf(r)); setLoading(false); return; }
    const data = await r.json();
    setDocs(data.documents as Doc[]);
    setWait(false);
    setLoading(false);
  };
  useEffect(() => { void load(); }, []);

  const speak = (text: string) => {
    const synth = typeof window !== 'undefined' ? window.speechSynthesis : null;
    if (!synth) return;
    synth.cancel();
    synth.speak(utterance(text, host(), lang.value));
  };

  const decideOk = async (id: string) => {
    const r = await apiFetch(`/review/documents/${id}`, { method: 'POST', json: { decision: 'ok' } }).catch(() => null);
    setFailedId(r?.ok ? null : id);
    if (r?.ok) setDocs((prev) => prev.map((d) => d.id === id ? { ...d, decision: 'ok' } : d));
  };

  const sendChange = async (id: string) => {
    if (!note.trim()) return;
    setSending(true);
    const r = await apiFetch(`/review/documents/${id}`, { method: 'POST', json: { decision: 'change', change_type: changeType, note: note.trim() } }).catch(() => null);
    setSending(false);
    setFailedId(r?.ok ? null : id);
    if (r?.ok) {
      setDocs((prev) => prev.map((d) => d.id === id ? { ...d, decision: 'change' } : d));
      setEditing(null);
      setNote('');
    }
  };

  if (loading) return h('p', { role: 'status' }, t('leccion.loading'));
  if (problem) return h(LoadFailed, { title: 'revisar.title', problem, retry: () => void load() });
  if (wait) return h('section', { class: 'screen' }, h('h1', null, t('revisar.title')), h('p', null, t('revisar.wait')),
    h('a', { class: 'btn', href: '#/aprender' }, t('empty.today')));

  const allOk = docs.length > 0 && docs.every((d) => d.decision === 'ok');

  return h('section', { class: 'screen datos-page' },
    h('h1', null, t('revisar.title')),
    allOk ? h(Milestone, { title: t('revisar.done.title'),
      action: h('button', { class: 'btn', type: 'button', onClick: () => navigate('/cita?kind=signing') }, t('revisar.book')) },
      h('p', null, t('revisar.all')))
      : h('p', null, t(demo.value ? 'revisar.body.demo' : 'revisar.body', { name: t(nameKey(host())) })),
    docs.map((d) => h(DocCard, { key: d.id, d, editing, setEditing, changeType, setChangeType, note, setNote, sending, failed: failedId === d.id, speak, decideOk, sendChange })));
}
