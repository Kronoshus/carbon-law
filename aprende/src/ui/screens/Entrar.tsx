import { useState } from 'preact/hooks';
import { navigate } from '../../core/router';
import { t } from '../../core/i18n';
import { apiFetch, setToken } from '../../core/api';
import { applyAccountPrefs, landingRoute } from '../../core/account';
import { LangToggle } from '../LangToggle';

export function Entrar() {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(e: Event) {
    e.preventDefault();
    setSubmitting(true);
    setError('');
    try {
      const res = await apiFetch('/auth/login', {
        method: 'POST',
        json: { email, password },
      });
      if (!res.ok) { setError(t(res.status >= 500 ? 'error.server' : 'error.invalid')); return; }
      const data = await res.json();
      await setToken(data.token as string);
      applyAccountPrefs(data.user ?? {});
      navigate(await landingRoute());
    } catch {
      setError(t('error.network'));                    // the server could not be reached: not a wrong password
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main class="screen entrar">
      <LangToggle />
      <h1>{t('entrar.title')}</h1>
      <form onSubmit={onSubmit} autocomplete="on">
        <label class="field">
          {t('entrar.email')}
          <input type="email" name="email" autocomplete="username" value={email} onInput={(e) => setEmail((e.target as HTMLInputElement).value)} required aria-invalid={!!error} aria-describedby={error ? "signin-error" : undefined} />
        </label>
        <label class="field">
          {t('entrar.password')}
          <input type="password" name="password" autocomplete="current-password" value={password} onInput={(e) => setPassword((e.target as HTMLInputElement).value)} required aria-invalid={!!error} aria-describedby={error ? "signin-error" : undefined} />
        </label>
        {error ? <p id="signin-error" class="error" role="alert">{error}</p> : null}
        <button class="btn" type="submit" disabled={submitting}>{t('entrar.submit')}</button>
      </form>
      <p class="note">{t('entrar.link')} <a href="#/bienvenida">{t('entrar.linkAction')}</a></p>
    </main>
  );
}
