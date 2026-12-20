import { apiFetch, getToken } from './api';
import { lang, setLang, type Lang } from './i18n';
import { THEMES, theme, setTheme, type Theme } from './theme';

// The language tapped on a sign-in page this visit: it wins over the account's saved one and is saved to the account.
let picked: Lang | null = null;
export function pickLang(l: Lang): void {
  picked = l;
  setLang(l);
}

/** The account's language and theme (chosen at onboarding or in Perfil), applied on this device after sign-in. */
export function applyAccountPrefs(user: { lang?: string; theme?: string }): void {
  const l = picked ?? user.lang;
  if (l === 'es' || l === 'en') setLang(l);
  if ((THEMES as readonly string[]).includes(user.theme ?? '')) setTheme(user.theme as Theme);
  if (picked && picked !== user.lang) void savePrefs();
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
    if (!facts.ai_disclosed) return '/inicio/tema';                   // a new client picks the look first, then the gates
    if (facts.consent_answer === 'no') return facts.office_intake ? '/aprender' : '/inicio/no-acepto';   // the no-AI path: staff do the intake
    if (!facts.consent) return '/inicio/consentimiento';
    if (!facts.names_submitted) return '/inicio/nombres';
    if (j.conflict !== 'clear') return '/inicio/espera';
    return '/aprender';
  } catch {
    return '/inicio/ia';
  }
}
