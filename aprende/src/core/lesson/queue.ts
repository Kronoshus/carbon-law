/* The lesson player's order of play, one screen at a time. The explanations that follow one another in a step share a
   screen (one Continuar for all of them) as long as they fit on a phone; each question is a screen of its own. A wrong answer comes back at the end of
   its step until it is answered right or skipped; there is no penalty. The client may go back to any earlier screen and
   forward again up to the furthest one reached. Pure, so it is tested without a browser. */
export interface Screen {
  step: number;            // index of the step the screen belongs to
  items: string[];         // one question, or a run of explanations
}
export interface Path {
  screens: Screen[];       // the screens in order of play
  at: number;              // the screen on view; screens.length when the lesson is finished
  reached: number;         // the furthest screen reached: the screens before it are done
}

/** About this much text fits on one phone screen under the character, with the Continuar button still in view. */
const SCREEN_CHARS = 420;

/** `text` is an explanation's text, or null for a question (or an item the player cannot show yet). */
export function plan(steps: string[][], text: (id: string) => string | null): Screen[] {
  const screens: Screen[] = [];
  let chars = 0;                                       // text on the last screen, when it is an explanations screen
  steps.forEach((items, step) => items.forEach((id) => {
    const last = screens[screens.length - 1], words = text(id);
    if (words !== null && last?.step === step && text(last.items[0]) !== null && chars + words.length <= SCREEN_CHARS) {
      last.items.push(id);
      chars += words.length;
    } else {
      screens.push({ step, items: [id] });
      chars = words?.length ?? 0;
    }
  }));
  return screens;
}

/** Resume at the screen with the saved item, or else at the start of the saved step. */
export function startAt(screens: Screen[], step = 0, itemId?: string): Path {
  let at = itemId ? screens.findIndex((s) => s.items.includes(itemId)) : -1;
  if (at < 0) at = Math.max(screens.findIndex((s) => s.step >= step), 0);
  return { screens, at, reached: at };
}

/** On to the next screen (Continuar, or the forward button). */
export function next(p: Path): Path {
  return { ...p, at: p.at + 1, reached: Math.max(p.reached, p.at + 1) };
}

export function back(p: Path): Path {
  return { ...p, at: Math.max(p.at - 1, 0) };
}

/** The question on view was answered wrong: it comes back at the end of its step, then play moves on. */
export function retryLater(p: Path): Path {
  const here = p.screens[p.at];
  let end = p.at + 1;
  while (end < p.screens.length && p.screens[end].step === here.step) end++;
  return next({ ...p, screens: [...p.screens.slice(0, end), { ...here }, ...p.screens.slice(end)] });
}

/** Skip the rest of the questions: every question from the screen on view on leaves the path; the explanations stay. */
export function dropQuestions(p: Path, question: (id: string) => boolean): Path {
  const screens = [...p.screens.slice(0, p.at), ...p.screens.slice(p.at).filter((s) => !question(s.items[0]))];
  return { screens, at: p.at, reached: p.at };
}

/** Items done, for the progress bar: everything except what is still ahead (skipped questions count as done). */
export function progress(p: Path, total: number): number {
  return total - new Set(p.screens.slice(p.reached).flatMap((s) => s.items)).size;
}

export function finished(p: Path): boolean {
  return p.at >= p.screens.length;
}
