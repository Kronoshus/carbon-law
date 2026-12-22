/* eslint-disable @typescript-eslint/no-explicit-any */
import { signal } from '@preact/signals';

export const installPrompt = signal<unknown>(null);

/** iPhone, iPod or iPad (iPadOS reports a Mac, with touch). Their browsers are all Safari's engine. */
export function isIos(): boolean {
  if (typeof navigator === 'undefined') return false;
  const ua = navigator.userAgent;
  return /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
}

/** Opened from the home screen (or another app window, or the ios/ test shell), not in a browser tab. */
export function isStandalone(): boolean {
  if (typeof window === 'undefined') return false;
  return window.matchMedia?.('(display-mode: standalone)').matches || (navigator as any).standalone === true
    || navigator.userAgent.includes('MementoMori-iOS');
}
