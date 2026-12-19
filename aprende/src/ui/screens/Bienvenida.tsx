import { useEffect, useRef, useState } from 'preact/hooks';
import { t, lang, setLang, type Lang } from '../../core/i18n';
import type { I18nKey } from '../../core/i18n-keys';
import { theme } from '../../core/theme';
import { apiFetch, setToken } from '../../core/api';
import { applyAccountPrefs, landingRoute } from '../../core/account';
import { navigate } from '../../core/router';
import { host, nameKey } from '../../core/character/cast';
import { CharacterStage } from '../CharacterStage';
import { ThemePicker } from '../ThemePicker';
import { DemoBadge } from '../DemoBadge';
import './bienvenida.css';

type Step = 'lang' | 'theme' | 'email' | 'sent';
const NUMBER: Record<Step, number> = { theme: 1, lang: 2, email: 3, sent: 3 };
const LANGS: [Lang, string][] = [['es', 'Español'], ['en', 'English']];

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
// «Iniciar sesión» → «Reciba un código o un enlace por correo» (#/bienvenida?entrar=1): a returning client goes straight to
// the email. The look and language stay as this device has them, and the account's saved ones win at sign-in.
const signingIn = () => typeof window !== 'undefined' && /[?&]entrar=1\b/.test(window.location.hash);

function setPending(email: string | null) {
  try {
    if (email) localStorage.setItem(PENDING, JSON.stringify({ email, at: Date.now() }));
    else localStorage.removeItem(PENDING);
  } catch { /* the code screen lasts this visit */ }
}

/** The front door: the theme's host on its stage, the promise, and three short steps: the look first (all five themes, the
 *  whole page changes as the client picks), then the language, then an email (only the email for a returning client). The email carries a 6-digit code, typed on
 *  this screen, and a one-time link; either signs in (the account is made then). The code signs in here even when the
 *  phone opens the link in another browser. Password sign-in stays one link away. */
export function Bienvenida() {
  const [waiting] = useState(pendingEmail);
  const [signin] = useState(signingIn);
  const [step, setStep] = useState<Step>(waiting ? 'sent' : signin ? 'email' : 'theme');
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
      const res = await apiFetch('/auth/link', { method: 'POST', json: { email, adult, lang: lang.value, theme: theme.value, signin } });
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
          <button type="button" class="btn quiet" onClick={() => { setError(null); if (signin) navigate('/entrar'); else setStep('lang'); }}>{t('onb.back')}</button>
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
        {step === 'lang' ? (
          <section class="welcome-say" aria-label={t('bienvenida.host', { name: t(nameKey(host())) })}>
            <p class="bubble">{t('bienvenida.what.body')}</p>
          </section>
        ) : null}
        <section class="welcome-steps" aria-label={t('onb.label')}>
          {signin ? null : (
            <p class="onb-count">
              <span>{t('onb.step', { n: NUMBER[step], total: 3 })}</span>
              <span class="onb-bar" aria-hidden="true">{[1, 2, 3].map((n) => <i key={n} class={n <= NUMBER[step] ? 'on' : ''} />)}</span>
            </p>
          )}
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
