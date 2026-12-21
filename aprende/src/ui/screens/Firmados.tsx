import { h } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { t } from '../../core/i18n';
import { apiFetch } from '../../core/api';
import { documentName } from '../../core/documents';
import { Milestone } from '../Milestone';
import './datos.css';

type Doc = { id: string; name: string; filename: string; url: string };

async function downloadUrl(url: string, filename: string) {
  const res = await apiFetch(url);
  const blob = await res.blob();
  const obj = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = obj;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(obj);
}

export function Firmados() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [hasChecklist, setHasChecklist] = useState(false);
  const [mayTakeFinal, setMayTakeFinal] = useState(false);
  useEffect(() => {
    (async () => {
      const r = await apiFetch('/signed-documents');
      if (r.ok) setDocs(await r.json());
      const c = await apiFetch('/funding-checklist');
      setHasChecklist(c.ok);
      const j = await apiFetch('/journey');
      if (j.ok) { const data = await j.json(); setMayTakeFinal(!!data?.gates?.may_take_final_lesson); }
    })();
  }, []);
  const final = mayTakeFinal ? h('a', { key: 'f', class: 'btn', href: '#/leccion/final' }, t('firmados.final')) : null;
  return h('section', { class: 'screen datos-page' },
    h('h1', null, t('firmados.title')),
    docs.length ? h(Milestone, { title: t('firmados.done.title'), action: final }, h('p', null, t('firmados.body')))
      : [h('p', { key: 'b' }, t('firmados.body')), h('p', { key: 'n', class: 'status locked' }, t('firmados.none')),
        final ?? h('a', { key: 'a', class: 'btn', href: '#/aprender' }, t('empty.today'))],
    docs.length ? h('ul', { class: 'card signed-list' }, docs.map((d) => h('li', { key: d.id },
      h('span', null, documentName(d.name)),
      h('button', { class: 'btn secondary', type: 'button', 'aria-label': t('firmados.download', { name: documentName(d.name) }),
        onClick: () => void downloadUrl(d.url, d.filename) }, t('firmados.download.short'))))) : null,
    hasChecklist ? h('div', { class: 'card funding' },
      h('h2', null, t('firmados.funding.title')),
      h('p', null, t('firmados.funding.body')),
      h('button', { class: 'btn secondary', type: 'button', onClick: () => void downloadUrl('/funding-checklist', 'funding-checklist.md') }, t('firmados.funding.download'))) : null);
}
