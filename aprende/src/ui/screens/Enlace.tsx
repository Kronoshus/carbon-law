import { useState } from 'preact/hooks';
import { t } from '../../core/i18n';
import { navigate } from '../../core/router';
import { apiFetch, setToken } from '../../core/api';
import { applyAccountPrefs, landingRoute } from '../../core/account';
import { host } from '../../core/character/cast';

const BASE = import.meta.env.BASE_URL;

/** The page the email's sign-in link opens. One tap signs in (not on load: some mail scanners open links, and a link
 *  works once). New clients go on to the day-1 gates; returning ones to where they left off. */
export function Enlace() {
  const [token] = useState(() => {                    // read once, then taken out of the address bar and the history
    const m = window.location.hash.match(/^#\/enlace\?t=([\w-]+)/);
    if (m) history.replaceState(null, '', '#/enlace');
    return m ? m[1] : '';
  });
  const [state, setState] = useState<'ready' | 'busy' | 'invalid' | 'network'>(token ? 'ready' : 'invalid');

  async function enter() {
    setState('busy');
    try {
      const res = await apiFetch('/auth/link/verify', { method: 'POST', json: { token } });
      if (!res.ok) { setState(res.status >= 500 ? 'network' : 'invalid'); return; }
      const data = await res.json();
      await setToken(data.token as string);
      applyAccountPrefs(data.user ?? {});
      navigate(await landingRoute());
    } catch {
      setState('network');
    }
  }

  return (
    <div class="shell">
      <header class="topbar"><span class="topbar-title">{t('bienvenida.title')}</span></header>
      <main class="screen enlace">
        <div class="host">
          <img src={`${BASE}characters/${host()}.png`} alt="" width={72} height={72} />
          <p class="bubble">{t(state === 'invalid' ? 'enlace.invalid.say' : 'enlace.say')}</p>
        </div>
        <h1>{t(state === 'invalid' ? 'enlace.invalid.title' : 'enlace.title')}</h1>
        {state === 'invalid' ? (
          <>
            <p>{t('enlace.invalid.body')}</p>
            <a class="btn" href="#/bienvenida">{t('enlace.invalid.again')}</a>
          </>
        ) : (
          <>
            <p>{t('enlace.body')}</p>
            {state === 'network' ? <p class="error" role="alert">{t('error.network')}</p> : null}
            <button class="btn" type="button" disabled={state === 'busy'} onClick={() => void enter()}>{t('enlace.enter')}</button>
          </>
        )}
        <p class="note"><a href="#/entrar">{t('enlace.password')}</a></p>
      </main>
    </div>
  );
}
