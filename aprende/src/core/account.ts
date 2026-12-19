import { apiFetch, getToken } from './api';
import { lang, setLang, type Lang } from './i18n';
import { THEMES, theme, setTheme, type Theme } from './theme';

/** The account's language and theme (chosen at onboarding or in Perfil), applied on this device after sign-in. */
export function applyAccountPrefs(user: { lang?: string; theme?: string }): void {
  if (user.lang === 'es' || user.lang === 'en') setLang(user.lang as Lang);
  if ((THEMES as readonly string[]).includes(user.theme ?? '')) setTheme(user.theme as Theme);
}

/** Keep this device's choices on the account, so another device opens the same way. Signed out: only this device. */
export async function savePrefs(): Promise<void> {
  if (!(await getToken())) return;
  await apiFetch('/auth/prefs', { method: 'PUT', json: { lang: lang.value, theme: theme.value } }).catch(() => undefined);
}

/** Where a signed-in client lands: the first day-1 gate still open, else the lessons. */
export async function landingRoute(): Promise<string> {
  try {
    const res = await apiFetch('/journey');
    if (!res.ok) return '/inicio/ia';
    const j = await res.json();
    const facts = j.facts || {};
    if (!facts.ai_disclosed) return '/inicio/ia';
    if (facts.consent_answer === 'no') return facts.office_intake ? '/aprender' : '/inicio/no-acepto';   // the no-AI path: staff do the intake
    if (!facts.consent) return '/inicio/consentimiento';
    if (!facts.names_submitted) return '/inicio/nombres';
    if (j.conflict !== 'clear') return '/inicio/espera';
    return '/aprender';
  } catch {
    return '/inicio/ia';
  }
}
