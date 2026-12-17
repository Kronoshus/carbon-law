import { useEffect, useRef, useState } from 'preact/hooks';
import { t, lang, setLang, type Lang } from '../../core/i18n';
import type { I18nKey } from '../../core/i18n-keys';
import { theme } from '../../core/theme';
import { apiFetch } from '../../core/api';
import { host, nameKey } from '../../core/character/cast';
import { CharacterStage } from '../CharacterStage';
import { ThemePicker } from '../ThemePicker';
import { DemoBadge } from '../DemoBadge';
import './bienvenida.css';

type Step = 'lang' | 'theme' | 'email' | 'sent';
const NUMBER: Record<Step, number> = { theme: 1, lang: 2, email: 3, sent: 3 };
const LANGS: [Lang, string][] = [['es', 'Español'], ['en', 'English']];

const ERROR: Record<number, I18nKey> = { 400: 'error.adult', 422: 'onb.error.email', 429: 'onb.error.tooMany', 503: 'onb.error.noEmail' };

/** The front door: the theme's host on its stage, the promise, and three short steps: the look first (all five themes, the
 *  whole page changes as the client picks), then the language, then an email for a one-time sign-in link (the account is
 *  made when the link is opened). Password sign-in stays one link away. */
export function Bienvenida() {
  const [step, setStep] = useState<Step>('theme');
  const [email, setEmail] = useState('');
  const [adult, setAdult] = useState(false);
  const [error, setError] = useState<I18nKey | null>(null);
  const [sending, setSending] = useState(false);
  const [resent, setResent] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const first = useRef(true);

  useEffect(() => {                                   // each new step is announced by moving focus to its question
    if (first.current) { first.current = false; return; }
    heading.current?.focus();
  }, [step]);

  async function send(again = false) {
    if (!adult) { setError('error.adult'); return; }
    setSending(true);
    setError(null);
    setResent(false);
    try {
      const res = await apiFetch('/auth/link', { method: 'POST', json: { email, adult, lang: lang.value, theme: theme.value } });
      if (!res.ok) { setError(ERROR[res.status] ?? (res.status >= 500 ? 'error.server' : 'error.invalid')); return; }
      setStep('sent');
      setResent(again);
    } catch {
      setError('error.network');
    } finally {
      setSending(false);
    }
  }

  const errorId = error ? 'onb-error' : undefined;
  let body;
  if (step === 'lang') {
    body = (
      <>
        <h2 ref={heading} tabIndex={-1}>{t('onb.lang.title')}</h2>
        <div class="onb-choice">
          {LANGS.map(([l, label]) => (
            <button key={l} type="button" lang={l} class={`btn${lang.value === l ? '' : ' secondary'}`} aria-pressed={lang.value === l}
                    onClick={() => { setLang(l); setStep('email'); }}>{label}</button>
          ))}
        </div>
        <div class="onb-nav">
          <button type="button" class="btn quiet" onClick={() => setStep('theme')}>{t('onb.back')}</button>
        </div>
      </>
    );
  } else if (step === 'theme') {
    body = (
      <>
        <h2 ref={heading} tabIndex={-1}>{t('onb.theme.title')}</h2>
        <p class="note">{t('onb.theme.note')}</p>
        <ThemePicker legend="onb.theme.legend" />
        <div class="onb-nav">
          <button type="button" class="btn" onClick={() => setStep('lang')}>{t('onb.next')}</button>
        </div>
      </>
    );
  } else if (step === 'email') {
    body = (
      <form onSubmit={(e) => { e.preventDefault(); void send(); }} autocomplete="on">
        <h2 ref={heading} tabIndex={-1}>{t('onb.email.title')}</h2>
        <p class="note">{t('onb.email.note')}</p>
        <label class="field">
          {t('cuenta.email')}
          <input type="email" name="email" autocomplete="email" inputMode="email" value={email} required
                 onInput={(e) => setEmail((e.target as HTMLInputElement).value)} aria-invalid={!!error} aria-describedby={errorId} />
        </label>
        <label class="check">
          <input type="checkbox" name="adult" checked={adult} onChange={(e) => setAdult((e.target as HTMLInputElement).checked)} />
          {t('cuenta.adult')}
        </label>
        {error ? <p id="onb-error" class="error" role="alert">{t(error)}</p> : null}
        <div class="onb-nav">
          <button type="button" class="btn quiet" onClick={() => { setError(null); setStep('lang'); }}>{t('onb.back')}</button>
          <button type="submit" class="btn" disabled={sending}>{t('onb.email.submit')}</button>
        </div>
      </form>
    );
  } else {
    body = (
      <>
        <h2 ref={heading} tabIndex={-1}>{t('onb.sent.title')}</h2>
        <p>{t('onb.sent.body', { email })}</p>
        <p class="note">{t('onb.sent.note')}</p>
        {resent ? <p role="status">{t('onb.sent.again')}</p> : null}
        {error ? <p id="onb-error" class="error" role="alert">{t(error)}</p> : null}
        <div class="onb-nav">
          <button type="button" class="btn quiet" onClick={() => { setError(null); setStep('email'); }}>{t('onb.sent.change')}</button>
          <button type="button" class="btn secondary" disabled={sending} onClick={() => void send(true)}>{t('onb.sent.resend')}</button>
        </div>
      </>
    );
  }

  return (
    <div class="shell welcome-shell">
      <header class="topbar"><span class="topbar-title">{t('bienvenida.title')}</span><DemoBadge /></header>
      <main class="welcome">
        <div class="welcome-stage">
          <CharacterStage character={host()} />
        </div>
        <h1 class="welcome-promise">{t('bienvenida.promise')}</h1>
        {step === 'theme' ? (
          <section class="welcome-say" aria-label={t('bienvenida.host', { name: t(nameKey(host())) })}>
            <p class="bubble">{t('bienvenida.what.body')}</p>
          </section>
        ) : null}
        <section class="welcome-steps" aria-label={t('onb.label')}>
          <p class="onb-count">
            <span>{t('onb.step', { n: NUMBER[step], total: 3 })}</span>
            <span class="onb-bar" aria-hidden="true">{[1, 2, 3].map((n) => <i key={n} class={n <= NUMBER[step] ? 'on' : ''} />)}</span>
          </p>
          {body}
        </section>
        <footer class="welcome-foot">
          <p class="note">{t('onb.password')} <a href="#/entrar">{t('bienvenida.signin')}</a></p>
          <p class="note">{t('bienvenida.note')}</p>
          <p class="note"><a href="#/privacidad">{t('privacy.link')}</a></p>
        </footer>
      </main>
    </div>
  );
}
