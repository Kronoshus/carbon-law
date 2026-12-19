import { h } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import { t, lang, getLocale } from '../core/i18n';
import { apiFetch } from '../core/api';
import { route } from '../core/router';
import { OFFICE, officeTel } from '../core/office';
import { Icon } from './Icons';
import './person-chat.css';

export type PersonMessage = { id: string; from: 'client' | 'staff'; author: string | null; body: string; created_at: string };
type Hours = Record<string, string[][]>;
type Thread = { messages: PersonMessage[]; unread: number; details_ok: boolean };

const DAYS = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'];
const MAX_CHARS = 2000;

/** The firm's office hours as lines such as "lunes a viernes: 9:00 a.m.–5:00 p.m.", consecutive days with the same hours joined. */
export function hoursLines(hours: Hours, locale: string, through: string): string[] {
  const day = (i: number) => new Intl.DateTimeFormat(locale, { weekday: 'long', timeZone: 'UTC' }).format(new Date(Date.UTC(2024, 0, 1 + i)));
  const time = (hm: string) => new Intl.DateTimeFormat(locale, { hour: 'numeric', minute: '2-digit', timeZone: 'UTC' })
    .format(new Date(`2024-01-01T${hm}:00Z`));
  const spans = DAYS.map((d) => (hours[d] || []).map(([a, b]) => `${time(a)}–${time(b)}`).join(', '));
  const lines: string[] = [];
  for (let i = 0; i < 7; i++) {
    if (!spans[i]) continue;
    let j = i;
    while (j + 1 < 7 && spans[j + 1] === spans[i]) j++;
    lines.push(`${j > i ? `${day(i)} ${through} ${day(j)}` : day(i)}: ${spans[i]}`);
    i = j;
  }
  return lines;
}

function chatAsked(): boolean {
  return typeof window !== 'undefined' && /[?&]chat=1\b/.test(window.location.hash);
}

/** "Talk to a person": a button on every signed-in screen and a chat with the firm's staff (people, not the app's characters). */
export function PersonChat({ aboveTabs }: { aboveTabs: boolean }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const log = useRef<HTMLOListElement>(null);
  const [open, setOpen] = useState(false);
  const [thread, setThread] = useState<Thread | null>(null);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [error, setError] = useState(false);

  async function load(markRead: boolean) {
    try {
      const r = await apiFetch('/journey/messages');
      if (!r.ok) return;
      const next: Thread = await r.json();
      if (markRead && next.unread > 0) {
        await apiFetch('/journey/messages/read', { method: 'POST' });
        next.unread = 0;
      }
      setThread(next);
    } catch { /* offline: the next poll tries again */ }
  }

  // a staff reply's push, the declined-consent screen and the guide card open the chat with #/…?chat=1
  useEffect(() => {
    const asked = () => { if (chatAsked()) setOpen(true); };
    asked();
    window.addEventListener('hashchange', asked);
    return () => window.removeEventListener('hashchange', asked);
  }, []);

  useEffect(() => {
    if (open) dialog.current?.showModal(); else if (dialog.current?.open) dialog.current.close();
    void load(open);
    const every = window.setInterval(() => { if (!document.hidden) void load(open); }, open ? 15_000 : 60_000);
    return () => clearInterval(every);
  }, [open]);

  useEffect(() => { const el = log.current; if (el) el.scrollTop = el.scrollHeight; }, [thread?.messages.length, open]);

  function closed() {
    setOpen(false);
    if (chatAsked()) history.replaceState(null, '', '#' + route.value);
  }

  async function send(e: Event) {
    e.preventDefault();
    const body = draft.trim();
    if (!body || sending) return;
    setSending(true);
    setError(false);
    try {
      const r = await apiFetch('/journey/messages', { method: 'POST', json: { body } });
      if (!r.ok) throw new Error(String(r.status));
      const d = await r.json();
      setThread((old) => (old ? { ...old, messages: d.messages } : old));
      setDraft('');
    } catch {
      setError(true);
    } finally {
      setSending(false);
    }
  }

  const locale = getLocale(lang.value);
  const when = (iso: string) => new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(iso + 'Z'));
  const unread = thread?.unread ?? 0;
  const hours = hoursLines(OFFICE.hours, locale, t('persona.through'));        // the firm's office hours, not the booking hours

  return h('div', { class: 'person-chat' },
    h('button', {
      type: 'button', class: 'person-chat-fab' + (aboveTabs ? ' above-tabs' : ''), onClick: () => setOpen(true),
      'aria-haspopup': 'dialog', 'aria-label': unread ? `${t('persona.open')} (${t('persona.unread', { count: unread })})` : t('persona.open'),
    },
    h(Icon, { name: 'persona' }),
    unread ? h('span', { class: 'person-chat-badge', 'aria-hidden': 'true' }, String(unread)) : null),
    h('dialog', { ref: dialog, class: 'person-chat-panel', 'aria-labelledby': 'person-chat-title', onClose: closed },
      h('header', { class: 'person-chat-head' },
        h('h2', { id: 'person-chat-title' }, t('persona.title')),
        h('button', { type: 'button', class: 'person-chat-close', onClick: () => dialog.current?.close(), 'aria-label': t('persona.close') },
          h(Icon, { name: 'cerrar' }))),
      h('div', { class: 'person-chat-about' },
        h('p', null, t('persona.human', { firm: OFFICE.name })),
        h('p', { class: 'note' }, t('persona.replyTime')),
        h('div', { class: 'note' }, h('strong', null, t('persona.hours')), h('ul', null, hours.map((l) => h('li', { key: l }, l)))),
        h('p', { class: 'note' }, t('persona.call'), ' ', h('a', { href: officeTel }, OFFICE.phone)),
        thread && !thread.details_ok ? h('p', { class: 'person-chat-caution' }, t('persona.noDetails')) : null),
      h('ol', { ref: log, class: 'person-chat-log', 'aria-live': 'polite', 'aria-label': t('persona.title') },
        thread && thread.messages.length === 0 ? h('li', { class: 'note' }, t('persona.empty')) : null,
        (thread?.messages ?? []).map((m) => h('li', { key: m.id, class: 'person-chat-msg ' + m.from },
          h('p', { class: 'person-chat-who' },
            m.from === 'client' ? t('persona.you') : (m.author ? t('persona.staffNamed', { name: m.author, firm: OFFICE.name }) : OFFICE.name),
            ' · ', h('time', { dateTime: m.created_at }, when(m.created_at))),
          h('p', { class: 'person-chat-body' }, m.body)))),
      h('form', { class: 'person-chat-form', onSubmit: send },
        h('label', { for: 'person-chat-input', class: 'visually-hidden' }, t('persona.label')),
        h('textarea', {
          id: 'person-chat-input', rows: 3, maxLength: MAX_CHARS, value: draft, placeholder: t('persona.placeholder'),
          onInput: (e: Event) => setDraft((e.target as HTMLTextAreaElement).value),
        }),
        error ? h('p', { class: 'error', role: 'alert' }, t('persona.error')) : null,
        h('button', { type: 'submit', class: 'btn', disabled: sending || !draft.trim() }, sending ? t('persona.sending') : t('persona.send')))));
}
