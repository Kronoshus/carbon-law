import { describe, it, expect } from 'vitest';
import { problems, changed, type IntakeQuestion } from '../src/core/intake';

const q = (id: string, required = false, answer: string | null = null): IntakeQuestion =>
  ({ id, section: 'cliente', docs: [], required, text: id, status: answer ? 'answered' : 'open', answer });

describe('intake form rules (the same as the server\'s datos.problems)', () => {
  it('needs the required basics and accepts the rest empty', () => {
    expect(problems([q('nombre', true), q('legados')], { nombre: '  ', legados: '' })).toEqual({ nombre: 'required' });
  });
  it('checks a birth date has numbers and a contact is an email or a 10-digit phone', () => {
    const qs = [q('nacimiento', true), q('contacto', true)];
    expect(problems(qs, { nacimiento: 'mayo', contacto: '555-0134' })).toEqual({ nacimiento: 'format', contacto: 'format' });
    expect(problems(qs, { nacimiento: '5/5/1960', contacto: '(559) 555-0134' })).toEqual({});
    expect(problems(qs, { nacimiento: '5 de mayo de 1960', contacto: 'ana@example.com' })).toEqual({});
  });
  it('sends only the fields that differ from what is saved, including an emptied one', () => {
    const qs = [q('nombre', true, 'Ana'), q('domicilio', true, 'Fresno'), q('legados')];
    expect(changed(qs, { nombre: 'Ana ', domicilio: '', legados: 'El reloj' })).toEqual({ domicilio: '', legados: 'El reloj' });
  });
});
