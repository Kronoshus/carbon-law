import type { ComponentChildren } from 'preact';
import { route, navigate } from '../core/router';
import { useEffect, useState } from 'preact/hooks';
import { t } from '../core/i18n';
import type { I18nKey } from '../core/i18n-keys';
import { clearToken, apiFetch } from '../core/api';
import { Icon, type IconName } from './Icons';

const TABS: { path: string; key: I18nKey; icon: IconName }[] = [
  { path: '/aprender', key: 'nav.aprender', icon: 'mapa' },
  { path: '/plan', key: 'nav.plan', icon: 'plan' },
  { path: '/preguntas', key: 'nav.preguntas', icon: 'pregunta' },
  { path: '/perfil', key: 'nav.perfil', icon: 'perfil' },
];

function isActive(tabPath: string): boolean {
  const r = route.value;
  if (r === tabPath || r.startsWith(tabPath + '/')) return true;
  if (tabPath === '/aprender' && (r.startsWith('/inicio') || r.startsWith('/leccion'))) return true;
  if (tabPath === '/plan' && r.startsWith('/plan')) return true;
  return false;
}

/** `bare`: the header only — for the day-1 gate, where the client does one thing at a time. */
export function Shell({ children, bare = false }: { children?: ComponentChildren; bare?: boolean }) {
  async function signOut() {
    await clearToken();
    navigate('/entrar');
  }
  const [nudge, setNudge] = useState<string | null>(null);
  const [stuck, setStuck] = useState(false);
  useEffect(() => {
    let lastRoute = route.value;
    let entered = Date.now();
    const check = () => {
      if (route.value !== lastRoute) { lastRoute = route.value; entered = Date.now(); setStuck(false); }
      else if (Date.now() - entered > 5 * 60 * 1000) { setStuck(true); }
    };
    const ti = window.setInterval(check, 30_000);
    return () => clearInterval(ti);
  }, []);
  useEffect(() => {
    const touch = () => { void apiFetch('/journey/touch', { method: 'POST' }).catch(() => {}); };
    touch();
    const t = window.setInterval(touch, 60_000);
    const poll = async () => {
      try {
        const r = await apiFetch('/journey/guidance');
        if (r.ok) { const d = await r.json(); if (d.lost && d.message) setNudge(`${d.message} ${d.next}`); else setNudge(null); }
      } catch { /* ignore */ }
    };
    void poll();
    const p = window.setInterval(poll, 60_000);
    return () => { clearInterval(t); clearInterval(p); };
  }, []);
  return (
    <div class="shell">
      {(nudge || stuck) ? <div class="nudge-banner" role="status">{nudge || "¿Necesita ayuda? Siga la ruta sugerida."}</div> : null}
      <header class="topbar">
        <span class="topbar-title">{t('top.title')}</span>
        {bare ? (
          <button type="button" class="topbar-signout" onClick={() => void signOut()}>
            {t('top.signout')}
          </button>
        ) : (
          <nav class="topnav" aria-label={t('top.title')}>
            {TABS.map((tab) => (
              <a
                key={tab.path}
                href={'#' + tab.path}
                class="topnav-link"
                aria-current={isActive(tab.path) ? 'page' : undefined}
              >
                <Icon name={tab.icon} />{t(tab.key)}
              </a>
            ))}
          </nav>
        )}
      </header>
      {bare ? <main class="shell-main">{children}</main> : <>
      <div class="shell-body">
        <main class="shell-main">{children}</main>
      </div>
      <nav class="tabs" aria-label={t('top.title')}>
        {TABS.map((tab) => (
          <a
            key={tab.path}
            href={'#' + tab.path}
            class="tab-link"
            aria-current={isActive(tab.path) ? 'page' : undefined}
          >
            <Icon name={tab.icon} />{t(tab.key)}
          </a>
        ))}
      </nav>
      </>}
      <button type="button" class="chat-person-fab" aria-label="Hablar con una persona" onClick={() => void (async () => {
        try { await apiFetch('/journey/contact-person', { method: 'POST', body: JSON.stringify({ message: 'Solicitud desde la app' }) }); } catch { /* ignore */ }
        alert('Un miembro del despacho se pondrá en contacto con usted.');
      })()}>💬</button>
    </div>
  );
}
