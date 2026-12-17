import { t } from '../core/i18n';
import type { I18nKey } from '../core/i18n-keys';
import { THEMES, theme, setTheme, type Theme } from '../core/theme';
import './theme-picker.css';

/** The five looks as radio cards, each with a swatch of its paper, ink and accent. Choosing one re-themes the app at once. */
export function ThemePicker({ legend, onPick }: { legend: I18nKey; onPick?: (t: Theme) => void }) {
  return (
    <fieldset class="theme-choice">
      <legend>{t(legend)}</legend>
      {THEMES.map((k) => (
        <label class="option theme-option" key={k}>
          <input type="radio" name="theme" value={k} checked={theme.value === k} onChange={() => { setTheme(k); onPick?.(k); }} />
          <span class="theme-swatch" data-swatch={k} aria-hidden="true"><i /><i /><i /></span>
          <span>{t(`theme.${k}` as I18nKey)}<small>{t(`theme.${k}.note` as I18nKey)}</small></span>
        </label>
      ))}
    </fieldset>
  );
}
