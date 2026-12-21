import { signal } from '@preact/signals';

function normalize(hash: string): string {
  const h = (hash || '').replace(/^#/, '').split('?')[0];          // a screen reads its own ?query from location.hash
  return h === '' ? '/bienvenida' : h;
}

export const route = signal<string>(typeof window !== 'undefined' ? normalize(window.location.hash) : '/bienvenida');

if (typeof window !== 'undefined') {
  const hush = () => window.speechSynthesis?.cancel();          // a voice never outlives its screen, or plays in a hidden tab
  window.addEventListener('hashchange', () => {
    hush();
    route.value = normalize(window.location.hash);
  });
  document.addEventListener('visibilitychange', () => { if (document.hidden) hush(); });
}

export function navigate(to: string): void {
  if (typeof window !== 'undefined') {
    window.location.hash = '#' + to;
  } else {
    route.value = to;
  }
}
