import { describe, it, expect } from 'vitest';
import { startAt, clear, retryLater, finished, dropRemaining, without } from '../src/core/lesson/queue';

const steps = [['a', 'b'], ['c', 'd', 'e']];

describe('lesson queue', () => {
  it('plays every item in order and crosses steps', () => {
    let s = startAt(steps);
    const seen: string[] = [];
    while (!finished(s)) { seen.push(s.queue[0]); s = clear(s, steps); }
    expect(seen).toEqual(['a', 'b', 'c', 'd', 'e']);
    expect(s.cleared).toBe(5);
  });
  it('a wrong answer comes back at the end of its step, not in the next step', () => {
    let s = startAt(steps);
    s = retryLater(s);                       // a wrong
    expect(s.queue).toEqual(['b', 'a']);
    s = clear(s, steps);                      // b right
    expect(s.queue).toEqual(['a']);
    s = clear(s, steps);                      // a right on the second try
    expect(s.step).toBe(1);
    expect(s.queue[0]).toBe('c');
  });
  it('resumes at a saved item', () => {
    const s = startAt(steps, 1, 'd');
    expect(s.queue).toEqual(['d', 'e']);
    expect(s.cleared).toBe(3);
  });
  it('a saved position that no longer exists starts the step', () => {
    expect(startAt(steps, 1, 'gone').queue).toEqual(['c', 'd', 'e']);
    expect(startAt(steps, 9).step).toBe(1);
  });
  it('skipping the remaining questions clears them and keeps every explanation in play', () => {
    const lesson = [['e1', 'q1', 'q2'], ['q3'], ['e2', 'q4']];
    const isQ = (id: string) => id.startsWith('q');
    let s = clear(startAt(lesson), lesson);                 // e1 seen
    s = retryLater(s);                                      // q1 wrong: it comes back later
    s = dropRemaining(s, lesson, isQ);                      // skip all: q2, q1, q3, q4
    expect(s.step).toBe(2);                                 // the step with only questions is passed over
    expect(s.queue).toEqual(['e2']);
    expect(s.cleared).toBe(5);
    s = clear(s, without(lesson, isQ));
    expect(finished(s)).toBe(true);
    expect(s.cleared).toBe(6);                              // the progress bar ends full
  });
  it('a lesson whose last steps are all questions finishes when they are skipped', () => {
    const lesson = [['e1', 'q1'], ['q2']];
    const s = dropRemaining(clear(startAt(lesson), lesson), lesson, (id) => id.startsWith('q'));
    expect(finished(s)).toBe(true);
    expect(s.cleared).toBe(3);
  });
});
