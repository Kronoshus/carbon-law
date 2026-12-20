import { lang, type Lang } from '../core/i18n';
import { pickLang } from '../core/account';
import './lang-toggle.css';

const LANGS: [Lang, string][] = [['es', 'Español'], ['en', 'English']];

/** Español | English on the sign-in pages: the whole app switches at once and keeps the choice. */
export function LangToggle() {
  return (
    <div class="lang-toggle" role="group" aria-label="Idioma · Language">
      {LANGS.map(([l, label]) => (
        <button key={l} type="button" lang={l} class={`btn${lang.value === l ? '' : ' secondary'}`} aria-pressed={lang.value === l}
                onClick={() => pickLang(l)}>{label}</button>
      ))}
    </div>
  );
}
