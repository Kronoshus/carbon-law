import { useEffect, useState } from 'preact/hooks';
import { route } from '../core/router';
import { t, lang } from '../core/i18n';
import type { I18nKey } from '../core/i18n-keys';
import { apiFetch } from '../core/api';
import { getPlatform } from '../platform';
import { host, nameKey } from '../core/character/cast';
import { theme } from '../core/theme';
import { Icon } from './Icons';
import './guide.css';

export type GuideStep = 'disclosure' | 'consent' | 'refused' | 'names' | 'datos' | 'documents' | 'lesson' | 'confirm'
  | 'agreement' | 'pay' | 'review' | 'signing' | 'done' | 'rest' | 'wait';

/** `GET /journey/guide`: the one next thing, worked out on the server from the gates, the lessons and the timeline. */
export interface Guide {
  step: GuideStep;
  route: string;
  lesson: { es: string; en: string } | null;
  behind: boolean;
  day: number;
  /** The host's own line for the step, written by the model; null means the fixed text below. */
  say: string | null;
  reminders: boolean;
}

const TEXT: Record<GuideStep, { body: I18nKey; cta: I18nKey }> = {
  disclosure: { body: 'guide.disclosure.body', cta: 'guide.disclosure.cta' },
  consent: { body: 'guide.consent.body', cta: 'guide.consent.cta' },
  refused: { body: 'guide.refused.body', cta: 'guide.refused.cta' },
  names: { body: 'guide.names.body', cta: 'guide.names.cta' },
  datos: { body: 'guide.datos.body', cta: 'guide.datos.cta' },
  documents: { body: 'guide.documents.body', cta: 'guide.documents.cta' },
  lesson: { body: 'guide.lesson.body', cta: 'guide.lesson.cta' },
  confirm: { body: 'guide.confirm.body', cta: 'guide.confirm.cta' },
  agreement: { body: 'guide.agreement.body', cta: 'guide.agreement.cta' },
  pay: { body: 'guide.pay.body', cta: 'guide.pay.cta' },
  review: { body: 'guide.review.body', cta: 'guide.review.cta' },
  signing: { body: 'guide.signing.body', cta: 'guide.signing.cta' },
  done: { body: 'guide.done.body', cta: 'guide.done.cta' },
  rest: { body: 'guide.rest.body', cta: 'guide.rest.cta' },
  wait: { body: 'guide.wait.body', cta: 'guide.wait.cta' },
};

/** The card greets the client on the main tabs only; the screens a step leads to explain themselves. */
const SHOWN_ON = ['/aprender', '/plan', '/preguntas', '/perfil'];
/** The map already shows today's lesson and the rest-of-day message with the host. */
const ON_MAP: GuideStep[] = ['lesson', 'rest'];
const DISMISSED = 'aprende_guide_dismissed';
const BASE = import.meta.env.BASE_URL;

/** Dismissed for the rest of the day, or until the next step comes. */
const dismissKey = (g: Guide) => `${g.route}|${new Date().toDateString()}`;

export function GuideCard() {
  const r = route.value;
  const shown = SHOWN_ON.includes(r);
  const [guide, setGuide] = useState<Guide | null>(null);
  const [dismissed, setDismissed] = useState<string | null>(null);

  useEffect(() => {
    if (!shown) return;
    let cancelled = false;
    (async () => {
      const [res, d] = await Promise.all([apiFetch(`/journey/guide?lang=${lang.value}&theme=${theme.value}`).catch(() => null), getPlatform().storage.get(DISMISSED)]);
      const g = res?.ok ? ((await res.json()) as Guide) : null;
      if (!cancelled) { setDismissed(d); setGuide(g); }
    })();
    return () => { cancelled = true; };
  }, [r]);

  if (!shown || !guide || dismissed === dismissKey(guide) || (r === '/aprender' && ON_MAP.includes(guide.step))) return null;

  const dismiss = () => {
    const key = dismissKey(guide);
    setDismissed(key);
    void getPlatform().storage.set(DISMISSED, key);
  };
  const text = TEXT[guide.step];
  const name = t(nameKey(host()));
  const title = guide.lesson ? guide.lesson[lang.value] ?? guide.lesson.es : '';
  const here = guide.route.split('?')[0] === r;
  // declined AI: the way on is a person at the office, in the chat on this same screen
  const href = guide.step === 'refused' ? `#${r}?chat=1` : '#' + guide.route;
  return (
    <section class="card guide" aria-label={t('guide.label', { name })}>
      <div class="guide-head">
        <img src={`${BASE}img/${host()}-face.png`} alt="" width={48} height={48} />
        <p class="guide-where">{t(guide.behind ? 'guide.behind' : 'guide.where', { day: guide.day })}</p>
        <button type="button" class="guide-close" aria-label={t('guide.dismiss')} onClick={dismiss}>
          <Icon name="cerrar" />
        </button>
      </div>
      <p>{guide.say ?? t(text.body, { title })}</p>
      {here ? null : <a class="btn" href={href}>{t(text.cta)}</a>}
      {guide.step === 'refused' ? <a class="guide-link" href="#/inicio/consentimiento">{t('guide.refused.change')}</a> : null}
      {guide.reminders || r === '/perfil' ? null : <a class="guide-link" href="#/perfil">{t('guide.reminders')}</a>}
    </section>
  );
}
