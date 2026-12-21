import { h, type ComponentChildren } from 'preact';
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'preact/hooks';
import { t, lang } from '../../core/i18n';
import { apiFetch } from '../../core/api';
import { platform } from '../../platform';
import { navigate } from '../../core/router';
import { plan, startAt, next, back, retryLater, dropQuestions, progress, finished, type Path } from '../../core/lesson/queue';
import type { CharacterEngine } from '../../core/character/engine';
import { cast, type CharacterId } from '../../core/character/cast';
import type { CharacterState } from '../../core/character/states';
import { CharacterStage } from '../CharacterStage';
import { MatchExercise } from '../exercises/Match';
import { OrderExercise } from '../exercises/Order';
import { ListenExercise } from '../exercises/Listen';
import { Mark, grade } from '../exercises/Mark';
import { Icon } from '../Icons';
import type { I18nKey } from '../../core/i18n-keys';
import './lesson.css';

type Character = CharacterId;
interface Item {
  id: string; kind: string; character?: Character; sensitive?: boolean;
  text?: string; story?: string; prompt?: string; statement?: string; options?: string[];
  say?: string; left?: { key: string; text: string }[]; right?: { key: string; text: string }[];
  steps?: { key: string; text: string }[];
}
interface Lesson { id: string; title: string; character: Character; sensitive: boolean; done: boolean; steps: { id: string; title: string; items: Item[] }[] }
/** An answer as the server grades it: option index, true/false, match pairs, or step keys in order. */
type Answer = number | boolean | Record<string, string> | string[];
/** `answer` is the right option of a choice, scenario, listen or true/false question (match and order keys already carry it). */
interface Feedback { correct: boolean; answer?: number | boolean; explain: string | null; source: { kind: string; cite: string; url: string } | null; petals: number }
/** A question answered during this visit: shown as answered when the client comes back to it. `cheer` picks the title of a right answer. */
interface Answered { choice: Answer; feedback: Feedback; cheer: number }
const CHEERS = 5;                                    // feedback.cheer.0 … 4: the titles of a right answer, in turn

/** Questions are optional (the client may skip them); explanations are the lesson and must be seen (the server checks). */
const QUIZ = new Set(['choice', 'scenario', 'truefalse', 'match', 'order', 'listen']);
const SUPPORTED = new Set(['explain', ...QUIZ]);
interface Result { completed: boolean }
const posKey = (id: string) => `aprende.lesson.${id}`;

/** What the character says for an item: the explanation, or the question. */
const spoken = (it: Item) => it.text ?? it.statement ?? it.prompt ?? '';

export function Leccion({ id }: { id: string }) {
  const [lesson, setLesson] = useState<Lesson | null>(null);
  const [failure, setFailure] = useState<'locked' | 'error' | null>(null);
  const [path, setPath] = useState<Path | null>(null);
  const [answered, setAnswered] = useState<Record<number, Answered>>({});   // by screen index
  const [choice, setChoice] = useState<Answer | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [skipAll, setSkipAll] = useState(false);       // the client skipped the rest of this lesson's questions: the character stays quiet
  const [askSkipAll, setAskSkipAll] = useState(false);
  const seen = useRef<Promise<unknown>[]>([]);        // "seen" reports still on their way
  const [streak, setStreak] = useState(0);
  const engine = useRef<CharacterEngine | null>(null);
  const [engineTick, setEngineTick] = useState(0);      // a (new) character engine is ready to speak
  const said = useRef<unknown>(null);                  // the screen the character last said aloud
  const talk = useRef(0);                               // bumps to stop a run of lines the character is saying
  const confirmSkip = useRef<HTMLDialogElement>(null);
  const l = lang.value;

  const steps = useMemo(() => lesson?.steps.map((s) => s.items.map((it) => it.id)) ?? [], [lesson]);
  const byId = useMemo(() => new Map(lesson?.steps.flatMap((s) => s.items).map((it) => [it.id, it]) ?? []), [lesson]);
  const isQuiz = (itemId: string) => QUIZ.has(byId.get(itemId)?.kind ?? '');
  const total = steps.reduce((n, s) => n + s.length, 0);
  const screen = path && !finished(path) ? path.screens[path.at] : null;
  const items = screen ? screen.items.map((i) => byId.get(i)).filter((it): it is Item => !!it) : [];
  const item = items[0] ?? null;
  const fresh = !!path && path.at === path.reached;    // the furthest screen, not one the client went back to
  const done = path ? answered[path.at] ?? null : null;
  const feedback = done?.feedback ?? null;

  useEffect(() => {
    setLesson(null); setFailure(null); setPath(null); setAnswered({}); setChoice(null); setResult(null);
    setSkipAll(false); setAskSkipAll(false); seen.current = [];
    let cancelled = false;
    (async () => {
      const res = await apiFetch(`/learn/lessons/${encodeURIComponent(id)}?lang=${l}`);
      if (cancelled) return;
      if (!res.ok) { setFailure(res.status === 409 ? 'locked' : 'error'); return; }
      const data = (await res.json()) as Lesson;
      const saved = await platform.storage.get(posKey(id));
      const pos: { step: number; item?: string; skipAll?: boolean } = saved ? JSON.parse(saved) : { step: 0 };
      if (cancelled) return;
      const all = new Map(data.steps.flatMap((s) => s.items).map((it) => [it.id, it]));
      const text = (i: string) => { const it = all.get(i); return it?.kind === 'explain' ? spoken(it) : null; };
      const at = startAt(plan(data.steps.map((s) => s.items.map((it) => it.id)), text), pos.step, pos.item);
      setLesson(data);
      setSkipAll(!!pos.skipAll);
      setPath(pos.skipAll ? dropQuestions(at, (i) => QUIZ.has(all.get(i)?.kind ?? '')) : at);
      const p = await apiFetch('/progress');
      if (p.ok && !cancelled) setStreak(((await p.json()) as { streak: { count: number } }).streak.count);
    })();
    return () => { cancelled = true; };
  }, [id, l]);

  const furthest = path && !finished(path) ? path.screens[path.reached] ?? null : null;
  useLayoutEffect(() => {                         // remember the furthest screen, before the screen paints (a reload right after keeps it)
    if (furthest) void platform.storage.set(posKey(id), JSON.stringify({ step: furthest.step, item: furthest.items[0], skipAll }));
  }, [furthest, skipAll]);

  /** Say these lines one after another; a new call, or `hush`, stops the rest. */
  const say = (lines: string[]) => {
    const eng = engine.current, run = ++talk.current;
    eng?.cancel();
    if (!eng) return;
    void (async () => { for (const line of lines) { if (talk.current !== run) return; await eng.speak(line, l); } })();
  };
  const hush = () => { talk.current++; engine.current?.cancel(); };

  useEffect(() => {                               // say each screen once, in the voice of the character on it; never after a skip-all
    if (!screen || skipAll) { said.current = null; hush(); return; }
    const host = cast(item?.character ?? lesson?.character ?? 'calavera');
    if (said.current === screen || engine.current?.characterId !== host) return;   // wait for the new character's engine
    said.current = screen;
    say(items.map(spoken));
  }, [screen, engineTick]);

  useEffect(() => { if (askSkipAll) confirmSkip.current?.showModal(); }, [askSkipAll]);

  useEffect(() => {
    if (!path || !finished(path) || result) return;
    (async () => {
      await Promise.all(seen.current);
      const res = await apiFetch(`/learn/lessons/${encodeURIComponent(id)}/complete`, { method: 'POST' });
      const r = (await res.json()) as Result;
      if (r.completed) await platform.storage.remove(posKey(id));
      setResult(r);
    })();
  }, [path && finished(path)]);

  const go = (p: Path) => { setPath(p); setChoice(null); };

  const proceed = () => {                          // Continuar: a wrong answer on the furthest screen comes back later
    if (!path) return;
    go(fresh && feedback && !feedback.correct ? retryLater(path) : next(path));
  };

  const seeAndNext = () => {                       // explanations are done: tell the server (completion checks it), move on
    if (fresh) for (const it of items) seen.current.push(apiFetch(`/learn/items/${encodeURIComponent(it.id)}/seen`, { method: 'POST' }).catch(() => null));
    proceed();
  };

  const skip = async () => {
    if (!path || !item) return;
    hush();
    const res = await apiFetch(`/learn/items/${encodeURIComponent(item.id)}/skip`, { method: 'POST' });
    if (res.ok) go(next(path));
  };

  const skipRest = async () => {
    confirmSkip.current?.close();
    if (!path) return;
    hush();
    const res = await apiFetch(`/learn/lessons/${encodeURIComponent(id)}/skip-quizzes`, { method: 'POST' });
    if (!res.ok) return;
    setSkipAll(true);
    go(dropQuestions(path, isQuiz));
  };

  const check = async () => {
    if (!path || !item || choice === null) return;
    const at = path.at, answer = choice;
    const res = await apiFetch('/learn/attempts', { method: 'POST', json: { item_id: item.id, answer, lang: l } });
    if (res.ok) {
      const fb = (await res.json()) as Feedback;
      setAnswered((a) => ({ ...a, [at]: { choice: answer, feedback: fb, cheer: Object.values(a).filter((x) => x.feedback.correct).length % CHEERS } }));
    }
  };

  if (failure) return h(Frame, { title: t(failure === 'locked' ? 'leccion.locked' : 'leccion.error') }, h('p', { class: 'lesson-note', role: 'alert' }, t(failure === 'locked' ? 'leccion.locked' : 'leccion.error')),
    h('button', { class: 'btn', type: 'button', onClick: () => navigate('/aprender') }, t('celebration.back')));
  if (!lesson || !path) return h(Frame, { title: '' }, h('p', { class: 'lesson-note', role: 'status' }, t('leccion.loading')));

  const calm = lesson.sensitive || !!item?.sensitive;
  const character = item?.character ?? lesson.character;
  const charState: CharacterState = result ? (result.completed ? (calm ? 'comforting' : 'celebrating') : 'idle')
    : feedback ? (feedback.correct && !calm ? 'celebrating' : 'idle') : 'talking';

  const bar = h('header', { class: 'lessonbar' },
    h('button', { class: 'icon-btn', type: 'button', 'aria-label': t('leccion.exit'), onClick: () => navigate('/aprender') }, h(Icon, { name: 'cerrar' })),
    h('progress', { class: 'lesson', max: total, value: progress(path, total), 'aria-label': t('leccion.progress') }),
    h('span', { class: 'chip' }, h(Icon, { name: 'vela' }), String(streak)));

  if (result) {
    return h('div', { class: 'lesson-player' }, bar, h('main', null,
      h(CharacterStage, { character: lesson.character, state: charState }),
      h('section', { class: `celebration card${calm ? ' calm' : ''}`, role: 'status' },
        result.completed
          ? [h('h1', null, t(calm ? 'celebration.calm' : 'celebration.title')),
             h('button', { class: 'btn', type: 'button', onClick: () => navigate('/aprender') }, t('celebration.back'))]
          : [h('p', null, t('result.unseen')),
             h('button', { class: 'btn', type: 'button', onClick: () => {
               const top = startAt(path.screens);
               setResult(null); setAnswered({}); go(skipAll ? dropQuestions(top, isQuiz) : top); } }, t('result.review'))])));
  }
  if (!item) return null;

  const shown = done?.choice ?? choice;
  const key = String(path.at);                    // a question met again (a retry, or after going back) starts from its own state
  return h('div', { class: 'lesson-player' }, bar, h('main', null,
    item.kind === 'explain' ? h('h1', { class: 'visually-hidden' }, lesson.title) : null,
    lesson.done ? h('p', { class: 'lesson-note redo-note' }, h(Icon, { name: 'repetir' }), t('leccion.redoNote')) : null,
    h('div', { class: 'stage-wrap' }, h(CharacterStage, { character, state: charState, onEngine: (e) => { engine.current = e; setEngineTick((n) => n + 1); } })),
    h('div', { class: 'lesson-side' },
    h('nav', { class: 'lesson-nav', 'aria-label': t('leccion.nav') },
      h('button', { class: 'btn quiet', type: 'button', disabled: path.at === 0, onClick: () => go(back(path)) },
        h('span', { 'aria-hidden': 'true' }, '‹ '), t('leccion.back')),
      h('button', { class: 'btn quiet', type: 'button', disabled: fresh, onClick: () => go(next(path)) },
        t('leccion.forward'), h('span', { 'aria-hidden': 'true' }, ' ›'))),
    item.kind === 'explain'           // a question is on screen as its heading; only explanations need the bubble
      ? h('div', { class: 'talk' }, h('div', { class: 'bubble', 'aria-live': 'polite' },
          h('button', { class: 'icon-btn listen', type: 'button', 'aria-label': t('leccion.replay'), onClick: () => say(items.map(spoken)) }, h(Icon, { name: 'volumen' })),
          h('div', { class: 'lines' }, items.map((it) => h('p', { key: it.id }, spoken(it))))))
      : null,
    !SUPPORTED.has(item.kind)
      ? h('section', { class: 'q' }, h('p', { class: 'lesson-note' }, t('leccion.soon')), h('button', { class: 'btn secondary', type: 'button', onClick: proceed }, t('leccion.skip')))
      : item.kind === 'explain'
        ? h('section', { class: 'q' }, h('button', { class: 'btn', type: 'button', onClick: seeAndNext }, t('leccion.continue')))
        : item.kind === 'match'
          ? h(MatchExercise, { key, item, initial: done?.choice as Record<string, string> | undefined, onAnswer: setChoice, locked: !!feedback, onCheck: check })
          : item.kind === 'order'
            ? h(OrderExercise, { key, item, initial: done?.choice as string[] | undefined, onAnswer: setChoice, locked: !!feedback, onCheck: check })
            : item.kind === 'listen'
              ? h(ListenExercise, { key, item, answer: typeof shown === 'number' ? shown : null, onAnswer: setChoice, locked: !!feedback,
                  right: feedback?.answer ?? null, onCheck: check, onPlay: () => say([item.say ?? '']) })
              : h(Question, { key, item, choice: typeof shown === 'number' || typeof shown === 'boolean' ? shown : null, setChoice, locked: !!feedback, right: feedback?.answer ?? null, onCheck: check }),
    QUIZ.has(item.kind) && fresh && !feedback
      ? h('div', { class: 'skip-row' },
          h('button', { class: 'btn quiet', type: 'button', onClick: skip }, t('leccion.skipQuestion')),
          h('button', { class: 'btn quiet', type: 'button', onClick: () => setAskSkipAll(true) }, t('leccion.skipAll')))
      : null,
    askSkipAll
      ? h('dialog', { ref: confirmSkip, class: 'confirm', 'aria-labelledby': 'skip-all-title', onClose: () => setAskSkipAll(false) },
          h('h2', { id: 'skip-all-title' }, t('leccion.skipAllAsk')),
          h('p', null, t('leccion.skipAllLater')),
          h('div', { class: 'composer-actions' },
            h('button', { class: 'btn secondary', type: 'button', onClick: () => confirmSkip.current?.close() }, t('leccion.skipAllNo')),
            h('button', { class: 'btn', type: 'button', onClick: () => void skipRest() }, t('leccion.skipAllYes'))))
      : null,
    done && h(FeedbackSheet, { feedback: fresh ? done.feedback : { ...done.feedback, petals: 0 }, cheer: done.cheer, onNext: proceed }))));
}

function Frame({ title, children }: { title: string; children?: ComponentChildren }) {
  return h('div', { class: 'lesson-player' }, h('main', { class: 'screen' }, title ? h('h1', null, title) : null, children));
}

function Question({ item, choice, setChoice, locked, right, onCheck }: {
  item: Item; choice: number | boolean | null; setChoice: (v: number | boolean) => void; locked: boolean; right: number | boolean | null; onCheck: () => void;
}) {
  const options: [string, number | boolean][] = item.kind === 'truefalse'
    ? [[t('leccion.true'), true], [t('leccion.false'), false]]
    : (item.options ?? []).map((o, i) => [o, i]);
  const heading = item.kind === 'truefalse' ? 'leccion.kind.truefalse' : item.kind === 'scenario' ? 'leccion.kind.scenario' : 'leccion.kind.choice';
  return h('form', { class: 'q', 'aria-labelledby': `q-${item.id}`, onSubmit: (e: Event) => { e.preventDefault(); onCheck(); } },
    h('span', { class: 'kind' }, t(heading)),
    item.story ? h('p', { class: 'story' }, item.story) : null,
    h('h1', { id: `q-${item.id}` }, item.prompt ?? item.statement),
    h('fieldset', { disabled: locked },
      h('legend', { class: 'visually-hidden' }, t(heading)),
      options.map(([text, value], i) => {
        const picked = choice === value, g = grade(locked, value, picked, right);
        return h('label', { class: `option${g ? ' ' + g : ''}`, key: String(value) },
          h('input', { type: 'radio', name: `r-${item.id}`, checked: picked, onChange: () => setChoice(value) }),
          h('span', { class: 'key', 'aria-hidden': 'true' }, String.fromCharCode(65 + i)), h('span', { class: 'option-text' }, text), h(Mark, { grade: g }));
      })),
    locked ? null : h('button', { class: 'btn', type: 'submit', disabled: choice === null }, t('leccion.check')));
}

function FeedbackSheet({ feedback, cheer, onNext }: { feedback: Feedback; cheer: number; onNext: () => void }) {
  const s = feedback.source;
  const ref = useRef<HTMLElement>(null);
  // on a phone the sheet is fixed over the page's foot: scroll the marked answer up into view above it
  useLayoutEffect(() => {
    const sheet = ref.current;
    const answer = sheet?.parentElement?.querySelector('.q fieldset, .q .match, .q .order');
    if (!sheet || !answer || getComputedStyle(sheet).position !== 'fixed') return;
    const hidden = answer.getBoundingClientRect().bottom - (window.innerHeight - sheet.offsetHeight) + 12;
    if (hidden > 0) window.scrollBy(0, hidden);
  }, []);
  return h('section', { ref, class: `feedback ${feedback.correct ? 'correct' : 'wrong'}`, role: 'status' },
    h('h2', null, h(Icon, { name: feedback.correct ? 'check' : 'pendiente' }), t(feedback.correct ? `feedback.cheer.${cheer}` as I18nKey : 'feedback.wrong')),
    feedback.explain ? h('p', null, feedback.explain) : null,
    h('p', { class: 'source' },
      s ? [t('feedback.sourceLabel'), ' ', h('a', { href: s.url, target: '_blank', rel: 'noopener' },
        s.kind === 'probate_code' ? t('feedback.probateCode', { cite: s.cite }) : t('feedback.courts')), '. '] : null,
      t('feedback.disclaimer')),
    h('div', { class: 'feedback-actions' },
      feedback.petals ? h('p', { class: 'gain' }, h(Icon, { name: 'petalo' }), t('feedback.petals', { n: feedback.petals })) : null,
      h('button', { class: 'btn', type: 'button', autofocus: true, onClick: onNext }, t('leccion.continue'))));
}
