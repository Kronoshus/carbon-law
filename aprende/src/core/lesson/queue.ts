/* The lesson player's order of play: one item at a time, step by step. A wrong answer goes to the back of the step's
   queue and comes back until it is answered right or skipped; there is no penalty. Pure, so it is tested without a browser. */
export interface QueueState {
  step: number;            // index of the current step
  queue: string[];         // item ids still to clear in this step, the current one first
  cleared: number;         // items cleared in the whole lesson
}

/** An empty queue moves on to the next step that has items (after skipping the questions a step may have none). */
function settle(state: QueueState, steps: string[][]): QueueState {
  let s = state;
  while (!s.queue.length && s.step < steps.length - 1) s = { ...s, step: s.step + 1, queue: steps[s.step + 1].slice() };
  return s;
}

export function startAt(steps: string[][], step = 0, itemId?: string): QueueState {
  const s = Math.min(Math.max(step, 0), steps.length - 1);
  const items = steps[s];
  const at = itemId ? items.indexOf(itemId) : -1;
  const cleared = steps.slice(0, s).reduce((n, st) => n + st.length, 0) + Math.max(at, 0);
  return settle({ step: s, queue: at > 0 ? items.slice(at) : items.slice(), cleared }, steps);
}

/** The current item was cleared (explained, answered right, or skipped). */
export function clear(state: QueueState, steps: string[][]): QueueState {
  return settle({ ...state, queue: state.queue.slice(1), cleared: state.cleared + 1 }, steps);
}

/** The current item was answered wrong: it comes back at the end of this step. */
export function retryLater(state: QueueState): QueueState {
  const [head, ...rest] = state.queue;
  return { ...state, queue: [...rest, head] };
}

/** The steps without the items `drop` matches (empty steps stay, so step indexes keep their meaning). */
export function without(steps: string[][], drop: (id: string) => boolean): string[][] {
  return steps.map((s) => s.filter((id) => !drop(id)));
}

/** Every remaining item `drop` matches is cleared at once (the client skipped the rest of the questions). Play then goes
    on with `without(steps, drop)`. */
export function dropRemaining(state: QueueState, steps: string[][], drop: (id: string) => boolean): QueueState {
  const dropped = [...state.queue, ...steps.slice(state.step + 1).flat()].filter(drop).length;
  return settle({ ...state, queue: state.queue.filter((id) => !drop(id)), cleared: state.cleared + dropped }, without(steps, drop));
}

export function finished(state: QueueState): boolean {
  return state.queue.length === 0;
}
