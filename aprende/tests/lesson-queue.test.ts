import { describe, it, expect } from 'vitest';
import { plan, startAt, next, back, retryLater, dropQuestions, progress, finished, type Path } from '../src/core/lesson/queue';

const text = (id: string) => (id.startsWith('e') ? 'x'.repeat(100) : null);
const isQ = (id: string) => id.startsWith('q');
const lesson = [['e1', 'e2', 'q1', 'e3', 'q2'], ['e4', 'e5', 'e6'], ['q3', 'e7']];
const ids = (p: Path) => p.screens.map((s) => s.items.join('+'));
const total = 10;

describe('lesson path', () => {
  it('explanations in a row share one screen, within a step; each question is its own', () => {
    expect(ids(startAt(plan(lesson, text)))).toEqual(['e1+e2', 'q1', 'e3', 'q2', 'e4+e5+e6', 'q3', 'e7']);
  });
  it('a long run of explanations is split so each screen still fits on a phone', () => {
    const long = (id: string) => (id.startsWith('e') ? 'x'.repeat(200) : null);
    expect(ids(startAt(plan([['e1', 'e2', 'e3', 'e4', 'e5']], long)))).toEqual(['e1+e2', 'e3+e4', 'e5']);
  });
  it('plays every screen in order, and the progress bar ends full', () => {
    let p = startAt(plan(lesson, text));
    let n = 0;
    while (!finished(p)) { p = next(p); n++; }
    expect(n).toBe(7);
    expect(progress(p, total)).toBe(total);
  });
  it('goes back to an earlier screen and forward again, without losing the furthest one reached', () => {
    let p = next(next(startAt(plan(lesson, text))));            // at e3
    p = back(back(p));
    expect([p.at, p.reached]).toEqual([0, 2]);
    expect(progress(p, total)).toBe(3);                      // going back undoes nothing
    p = next(p);
    expect([p.at, p.reached]).toEqual([1, 2]);
    expect(back(back(back(p))).at).toBe(0);
  });
  it('a wrong answer comes back at the end of its step, not in the next step', () => {
    let p = next(startAt(plan(lesson, text)));                 // at q1
    p = retryLater(p);
    expect(ids(p).slice(2, 6)).toEqual(['e3', 'q2', 'q1', 'e4+e5+e6']);
    expect(p.screens[p.at].items).toEqual(['e3']);
    expect(progress(p, total)).toBe(2);                      // q1 is not done yet
  });
  it('resumes at a saved item, or at the start of its step when the item is gone', () => {
    const screens = plan(lesson, text);
    expect(startAt(screens, 1, 'e5').screens[startAt(screens, 1, 'e5').at].items).toEqual(['e4', 'e5', 'e6']);
    expect(startAt(screens, 2, 'gone').at).toBe(5);
    expect(startAt(screens, 9).at).toBe(0);
  });
  it('skipping the rest of the questions removes every one still ahead, a wrong one waiting to come back too', () => {
    let p = next(startAt(plan(lesson, text)));                 // at q1
    p = retryLater(p);                                       // q1 wrong: it waits at the end of step 1
    p = next(p);                                             // at q2
    p = dropQuestions(p, isQ);
    expect(ids(p).slice(p.at)).toEqual(['e4+e5+e6', 'e7']);
    expect(p.screens.slice(p.at).some((s) => s.items.some(isQ))).toBe(false);
    expect(progress(p, total)).toBe(6);                      // only e4, e5, e6 and e7 are left
    while (!finished(p)) p = next(p);
    expect(progress(p, total)).toBe(total);
  });
  it('a lesson that ends with questions finishes when they are skipped', () => {
    const p = dropQuestions(next(startAt(plan([['e1', 'q1'], ['q2']], text))), isQ);
    expect(finished(p)).toBe(true);
    expect(progress(p, 3)).toBe(3);
  });
});
