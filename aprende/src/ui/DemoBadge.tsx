import { signal } from '@preact/signals';
import { apiFetch } from '../core/api';
import { t } from '../core/i18n';

const demo = signal(false);
let asked = false;

/** "DEMO" in the top bar while the firm's demo autopilot is on (`GET /settings/public`), so nobody mistakes the demo for
 *  the real service. */
export function DemoBadge() {
  if (!asked) {
    asked = true;
    void apiFetch('/settings/public').then(async (r) => { demo.value = r.ok && (await r.json()).demo === true; }).catch(() => {});
  }
  return demo.value ? <span class="demo-badge" title={t('demo.badge.note')}>{t('demo.badge')}<span class="visually-hidden">{t('demo.badge.note')}</span></span> : null;
}
