import { useEffect, useRef, useState } from 'preact/hooks';
import { t, lang } from '../../core/i18n';
import type { I18nKey } from '../../core/i18n-keys';
import { theme } from '../../core/theme';
import { apiFetch, setToken } from '../../core/api';
import { applyAccountPrefs, landingRoute } from '../../core/account';
import { navigate } from '../../core/router';
import { host } from '../../core/character/cast';
import { CharacterStage } from '../CharacterStage';
import { LangToggle } from '../LangToggle';
import { DemoBadge } from '../DemoBadge';
import { isIos, isStandalone } from '../../core/pwa';
import './bienvenida.css';

type Step = 'email' | 'sent';

const ERROR: Record<number, I18nKey> = { 400: 'error.adult', 422: 'onb.error.email', 429: 'onb.error.tooMany', 503: 'onb.error.noEmail' };
const CODE_ERROR: Record<string, I18nKey> = { code_wrong: 'onb.code.wrong', code_expired: 'onb.code.expired', code_locked: 'onb.code.locked',
                                               too_many_requests: 'onb.code.tooMany' };

// The email this screen is waiting on, so the code screen comes back if the phone reloads the app while the client reads
// the email in another app. Kept as long as the code lasts.
const PENDING = 'aprende_signin_pending';
const CODE_LIFE_MS = 15 * 60 * 1000;
function pendingEmail(): string {
  try {
    const p = JSON.parse(localStorage.getItem(PENDING) ?? 'null') as { email: string; at: number } | null;
    return p && Date.now() - p.at < CODE_LIFE_MS ? p.email : '';
  } catch { return ''; }
}
function setPending(email: string | null) {
  try {
    if (email) localStorage.setItem(PENDING, JSON.stringify({ email, at: Date.now() }));
    else localStorage.removeItem(PENDING);
  } catch { /* the code screen lasts this visit */ }
}

/** The front door is the sign-in (Kevin, 2026-12-20): the host on its stage, the promise, the Español | English toggle and
 *  an email. The email carries a 6-digit code, typed on this screen, and a one-time link; either signs in (the account is
 *  made then, and a new client picks the look next). The code signs in here even when the phone opens the link in another
 *  browser. Password sign-in stays one link away. A returning client keeps the account's saved look and language
 *  (`signin: true`), unless the language is tapped here. */
export function Bienvenida() {
  const [waiting] = useState(pendingEmail);
  const [step, setStep] = useState<Step>(waiting ? 'sent' : 'email');
  const [email, setEmail] = useState(waiting);
  const [adult, setAdult] = useState(!!waiting);        // a waiting email was asked for with the attestation
  const [error, setError] = useState<I18nKey | null>(null);
  const [sending, setSending] = useState(false);
  const [resent, setResent] = useState(false);
  const [code, setCode] = useState('');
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
      const res = await apiFetch('/auth/link', { method: 'POST', json: { email, adult, lang: lang.value, theme: theme.value, signin: true } });
      if (!res.ok) { setError(ERROR[res.status] ?? (res.status >= 500 ? 'error.server' : 'error.invalid')); return; }
      setPending(email);
      setCode('');
      setStep('sent');
      setResent(again);
    } catch {
      setError('error.network');
    } finally {
      setSending(false);
    }
  }

  async function enter() {
    const digits = code.replace(/\D/g, '');            // pasted with or without the space, or with the email's words
    if (digits.length !== 6) { setError('onb.code.format'); return; }
    setSending(true);
    setError(null);
    setResent(false);
    try {
      const res = await apiFetch('/auth/code/verify', { method: 'POST', json: { email, code: digits } });
      if (!res.ok) {
        const detail = ((await res.json().catch(() => ({}))) as { detail?: unknown }).detail;
        setError(CODE_ERROR[String(detail)] ?? (res.status >= 500 ? 'error.server' : 'onb.code.wrong'));
        return;
      }
      const data = await res.json();
      setPending(null);
      await setToken(data.token as string);
      applyAccountPrefs(data.user ?? {});
      navigate(await landingRoute());
    } catch {
      setError('error.network');
    } finally {
      setSending(false);
    }
  }

  const errorId = error ? 'onb-error' : undefined;
  let body;
  if (step === 'email') {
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
          <button type="submit" class="btn" disabled={sending}>{t('onb.email.submit')}</button>
        </div>
      </form>
    );
  } else {
    body = (
      <>
        <h2 ref={heading} tabIndex={-1}>{t('onb.sent.title')}</h2>
        <p>{t('onb.sent.body', { email })}</p>
        <form class="onb-code" onSubmit={(e) => { e.preventDefault(); void enter(); }}>
          <label class="field">
            {t('onb.code.label')}
            <input name="code" inputMode="numeric" autocomplete="one-time-code" value={code}
                   onInput={(e) => setCode((e.target as HTMLInputElement).value)}
                   aria-invalid={!!error} aria-describedby={error ? 'onb-code-hint onb-error' : 'onb-code-hint'} />
          </label>
          <p id="onb-code-hint" class="note">{t('onb.code.hint')}</p>
          {error ? <p id="onb-error" class="error" role="alert">{t(error)}</p> : null}
          <button type="submit" class="btn" disabled={sending}>{t('onb.code.submit')}</button>
        </form>
        <p class="note">{t('onb.sent.note')}</p>
        {isIos() && isStandalone() ? <p class="note">{t('onb.code.homeScreen')}</p> : null}
        {resent ? <p role="status">{t('onb.sent.again')}</p> : null}
        <div class="onb-nav">
          <button type="button" class="btn quiet" onClick={() => { setError(null); setPending(null); setStep('email'); }}>{t('onb.sent.change')}</button>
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
        <section class="welcome-steps" aria-label={t('onb.label')}>
          <LangToggle />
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
