import { useState } from 'preact/hooks';
import { navigate } from '../../core/router';
import { t, lang, setLang } from '../../core/i18n';
import { apiFetch, setToken } from '../../core/api';
import { savePrefs } from '../../core/account';

export function CuentaNueva() {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [adult, setAdult] = useState(false);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(e: Event) {
    e.preventDefault();
    if (!adult) { setError(t('error.adult')); return; }
    setSubmitting(true);
    setError('');
    try {
      const res = await apiFetch('/auth/signup', {
        method: 'POST',
        json: { name, email, password, source: 'aprende', adult: true },
      });
      if (!res.ok) {
        let msg = t(res.status >= 500 ? 'error.server' : 'error.invalid');
        try {
          const body = await res.json();
          if (typeof body?.detail === 'string') msg = body.detail;
        } catch { /* ignore */ }
        setError(msg);
        return;
      }
      const data = await res.json();
      const token = data.token as string;
      await setToken(token);
      await savePrefs();
      navigate('/inicio/ia');
    } catch {
      setError(t('error.network'));                    // the server could not be reached: not a wrong password
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main class="screen cuenta">
      <h1>{t('cuenta.title')}</h1>
      <form onSubmit={onSubmit} autocomplete="on">
        <label class="field">
          {t('cuenta.name')}
          <input name="name" autocomplete="name" value={name} onInput={(e) => setName((e.target as HTMLInputElement).value)} required aria-invalid={!!error} aria-describedby={error ? "signup-error" : undefined} />
        </label>
        <label class="field">
          {t('cuenta.email')}
          <input type="email" name="email" autocomplete="email" value={email} onInput={(e) => setEmail((e.target as HTMLInputElement).value)} required aria-invalid={!!error} aria-describedby={error ? "signup-error" : undefined} />
        </label>
        <label class="field">
          {t('cuenta.password')}
          <input type="password" name="password" autocomplete="new-password" value={password} onInput={(e) => setPassword((e.target as HTMLInputElement).value)} required aria-invalid={!!error} aria-describedby={error ? "signup-error" : undefined} />
        </label>
        <label class="check">
          <input type="checkbox" name="adult" checked={adult} onChange={(e) => setAdult((e.target as HTMLInputElement).checked)} />
          {t('cuenta.adult')}
        </label>
        <label class="field">
          {t('cuenta.lang')}
          <select value={lang.value} onChange={(e) => setLang((e.target as HTMLSelectElement).value as 'es' | 'en')}>
            <option value="es">{'Español'}</option>
            <option value="en">{'English'}</option>
          </select>
        </label>
        {error ? <p id="signup-error" class="error" role="alert">{error}</p> : null}
        <button class="btn" type="submit" disabled={submitting}>{t('cuenta.submit')}</button>
      </form>
    </main>
  );
}
