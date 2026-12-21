import { h } from 'preact';
import { t } from '../../core/i18n';
import { Icon } from '../Icons';

/** A graded answer, option, tile or step: right or wrong, shown by colour (the row's class), an icon and words. */
export type Grade = 'correct' | 'wrong';

/** Once checked, the chosen option is marked right or wrong, and a wrong choice also shows the right option. */
export const grade = (locked: boolean, value: unknown, picked: boolean, right: unknown): Grade | null =>
  !locked ? null : value === right ? 'correct' : picked ? 'wrong' : null;

export function Mark({ grade }: { grade: Grade | null }) {
  if (!grade) return null;
  return h('span', { class: 'mark' }, h(Icon, { name: grade === 'correct' ? 'check' : 'cruz' }),
    h('span', { class: 'visually-hidden' }, t(grade === 'correct' ? 'leccion.correctMark' : 'leccion.wrongMark')));
}
