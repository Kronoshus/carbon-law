import { describe, expect, it, vi } from 'vitest';
import { pickVoice, utterance, PACE } from '../src/core/character/voice';

const v = (name: string, lang: string) => ({ name, lang }) as SpeechSynthesisVoice;
const MAC = [v('Mónica', 'es-ES'), v('Jorge', 'es-ES'), v('Paulina', 'es-MX'), v('Juan', 'es-MX'), v('Samantha', 'en-US'), v('Daniel', 'en-GB')];
const EDGE = [v('Microsoft Raul - Spanish (Mexico)', 'es-MX'), v('Microsoft Dalia Online (Natural) - Spanish (Mexico)', 'es-MX'),
  v('Microsoft Alonso Online (Natural) - Spanish (United States)', 'es-US'), v('Microsoft Paloma Online (Natural) - Spanish (United States)', 'es-US')];
const ANDROID = [v('español Estados Unidos', 'es_US'), v('español España', 'es_ES'), v('English United States', 'en_US')];

describe('each theme host has its own device voice', () => {
  it('picks the named voice for the persona', () => {
    expect(pickVoice(EDGE, 'girasol', 'es')?.name).toContain('Dalia');
    expect(pickVoice(EDGE, 'velita', 'es')?.name).toContain('Paloma');
    expect(pickVoice(EDGE, 'colibri', 'es')?.name).toContain('Alonso');
    expect(pickVoice(MAC, 'colibri', 'es')?.name).toBe('Juan');           // the Mexican Juan, not the Spanish Jorge after it
    expect(pickVoice(MAC, 'tortuga', 'en')?.name).toBe('Samantha');
  });

  it('without a named voice, takes the best one for the language: es-US, then es-MX', () => {
    expect(pickVoice(ANDROID, 'tortuga', 'es')?.name).toBe('español Estados Unidos');
    expect(pickVoice(ANDROID, 'girasol', 'en')?.name).toBe('English United States');
    expect(pickVoice([], 'velita', 'es')).toBeNull();
  });

  it('leaves the other characters on the device default', () => {
    expect(pickVoice(MAC, 'calavera', 'es')).toBeNull();
    expect(pickVoice(MAC, 'oso', 'es')).toBeNull();
  });
});

describe('the voices are slower than the device default (Kevin, 2026-12-20)', () => {
  it('every character speaks at PACE times its own rate', () => {
    vi.stubGlobal('SpeechSynthesisUtterance', class { rate = 1; pitch = 1; lang = ''; voice = null; constructor(public text: string) {} });
    vi.stubGlobal('speechSynthesis', { getVoices: () => [] });
    expect(PACE).toBeLessThan(0.9);
    expect(utterance('hola', 'calavera', 'es').rate).toBeCloseTo(PACE);
    expect(utterance('hola', 'tortuga', 'es').rate).toBeCloseTo(0.84 * PACE);
    vi.unstubAllGlobals();
  });
});

describe('iPhone and iPad: Spanish in a Spanish voice (IOS-3)', () => {
  const IPHONE = [v('Eddy (Spanish (Mexico))', 'es-MX'), v('Flo (Spanish (Mexico))', 'es-MX'), v('Paulina', 'es-MX'), v('Mónica', 'es-ES'), v('Samantha', 'en-US')];
  const stub = (voices: SpeechSynthesisVoice[]) => {
    vi.stubGlobal('SpeechSynthesisUtterance', class { rate = 1; pitch = 1; lang = ''; voice: SpeechSynthesisVoice | null = null; constructor(public text: string) {} });
    vi.stubGlobal('speechSynthesis', { getVoices: () => voices });
  };

  it('a character on the device default gets es-MX when the device has no es-US voice, never a novelty voice', () => {
    stub(IPHONE);
    const u = utterance('hola', 'calavera', 'es');
    expect(u.voice?.name).toBe('Paulina');
    expect(u.lang).toBe('es-MX');
    vi.unstubAllGlobals();
  });

  it('where an es-US voice exists, the browser still picks it by language', () => {
    stub(ANDROID);
    const u = utterance('hola', 'calavera', 'es');
    expect(u.voice).toBeNull();
    expect(u.lang).toBe('es-US');
    vi.unstubAllGlobals();
  });

  it('a named host voice skips the novelty voices too', () => {
    expect(pickVoice([v('Eddy (Spanish (Mexico))', 'es-MX'), v('Juan', 'es-MX')], 'girasol', 'es')?.name).toBe('Juan');
  });
});
