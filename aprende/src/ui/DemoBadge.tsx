import { signal } from '@preact/signals';
import { apiFetch } from '../core/api';
import { t } from '../core/i18n';

/** The firm's demo autopilot is on (`GET /settings/public`). */
export const demo = signal(false);
let asked = false;

export function askDemo() {
  if (asked) return;
  asked = true;
  void apiFetch('/settings/public').then(async (r) => { demo.value = r.ok && (await r.json()).demo === true; }).catch(() => {});
}

/** "DEMO" in the top bar while the firm's demo autopilot is on (`GET /settings/public`), so nobody mistakes the demo for
 *  the real service. */
export function DemoBadge() {
  askDemo();
  return demo.value ? <span class="demo-badge" title={t('demo.badge.note')}>{t('demo.badge')}<span class="visually-hidden">{t('demo.badge.note')}</span></span> : null;
}
