import type { CharacterId } from './cast';
import { isIos } from '../pwa';
import hostVoices from '../../../../web/voices.json';

/** How a host sounds through the device's own speech (speechSynthesis): the device voices to look for, best first, and
 *  the pitch and rate that give the persona its character. A name matches any device voice whose name contains it
 *  (Apple "Paulina", Microsoft Edge "Microsoft Dalia Online (Natural) - Spanish (Mexico)", and so on). When none of the
 *  named voices is on the device, the best voice for the language is used, with the same pitch and rate.
 *  Characters without an entry keep the device's default voice. The table is web/voices.json, which the staff
 *  Personajes page (web/characters.js) also loads for its "Escuchar voz" preview, so the two always sound the same. */
export interface Voice { es: string[]; en: string[]; pitch: number; rate: number }

export const VOICES: Partial<Record<CharacterId, Voice>> = hostVoices;

/** Every character speaks this much slower than its own rate (the device default for characters without an entry):
 *  clients found the voices too fast (Kevin, 2026-12-20). The staff preview (web/characters.js) uses the same factor. */
export const PACE = 0.85;

/** es-US first, then es-MX, then any other Spanish (en-US, then any English). */
const LOCALES = { es: ['es-US', 'es-MX'], en: ['en-US'] };

/** Apple's novelty voices (iPhone, iPad, Mac): never a host's voice unless nothing else speaks the language. */
const NOVELTY = /^(Albert|Bad News|Bahh|Bells|Boing|Bubbles|Cellos|Eddy|Flo|Fred|Good News|Grandma|Grandpa|Jester|Junior|Kathy|Organ|Ralph|Reed|Rocko|Sandy|Shelley|Superstar|Trinoids|Whisper|Wobble|Zarvox)\b/;

function rank(v: SpeechSynthesisVoice, lang: 'es' | 'en'): number {
  const i = LOCALES[lang].indexOf(v.lang.replace('_', '-'));
  return (i < 0 ? LOCALES[lang].length : i) + (NOVELTY.test(v.name) ? 10 : 0);
}

/** For a character without an entry: null where the device has a voice for the first locale (the browser picks it by
 *  `lang`, as before); otherwise the best voice of the language. An iPhone has no es-US voice: without this it may read
 *  the Spanish in its English voice. */
function fallbackVoice(voices: SpeechSynthesisVoice[], lang: 'es' | 'en'): SpeechSynthesisVoice | null {
  if (voices.some((v) => v.lang.replace('_', '-') === LOCALES[lang][0])) return null;
  return voices.filter((v) => v.lang.toLowerCase().startsWith(lang)).sort((a, b) => rank(a, lang) - rank(b, lang))[0] ?? null;
}

/** The device voice for this character and language, or null to let the browser choose by `lang`. */
export function pickVoice(voices: SpeechSynthesisVoice[], id: CharacterId, lang: 'es' | 'en'): SpeechSynthesisVoice | null {
  const want = VOICES[id];
  if (!want) return null;
  const ours = voices.filter((v) => v.lang.toLowerCase().startsWith(lang)).sort((a, b) => rank(a, lang) - rank(b, lang));
  for (const name of want[lang]) {
    const v = ours.find((o) => o.name.includes(name));
    if (v) return v;
  }
  return ours[0] ?? null;
}

/** An utterance in this character's voice. */
export function utterance(text: string, id: CharacterId, lang: 'es' | 'en'): SpeechSynthesisUtterance {
  const u = new SpeechSynthesisUtterance(text);
  u.lang = LOCALES[lang][0];
  const voices = window.speechSynthesis.getVoices();
  const voice = pickVoice(voices, id, lang) ?? fallbackVoice(voices, lang);
  if (voice) { u.voice = voice; u.lang = voice.lang.replace('_', '-'); }
  const want = VOICES[id];
  if (want) u.pitch = want.pitch;
  u.rate = (want?.rate ?? 1) * PACE;
  return u;
}

/** iPhone and iPad Safari speak only after speech has started inside a tap; a lesson's first line comes after its data
 *  loads, outside the tap, and would be silent. The first tap anywhere says an empty line, which lets every later line
 *  through. Voices also load late there, so the list is asked for now. Once per page. */
export function unlockSpeech(): void {
  const synth = typeof window !== 'undefined' ? window.speechSynthesis : undefined;
  if (!synth || !isIos()) return;
  synth.getVoices();
  const unlock = () => {
    const u = new SpeechSynthesisUtterance('');
    u.volume = 0;
    synth.speak(u);
    for (const ev of ['pointerup', 'keydown'] as const) window.removeEventListener(ev, unlock, true);
  };
  for (const ev of ['pointerup', 'keydown'] as const) window.addEventListener(ev, unlock, true);
}
