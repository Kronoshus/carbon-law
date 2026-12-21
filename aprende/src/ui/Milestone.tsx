import { h, type ComponentChildren } from 'preact';
import { host } from '../core/character/cast';
import { CharacterStage } from './CharacterStage';
import './milestone.css';

/** A step of the journey done (paid, booked, approved, signed): the theme's host, a headline, what happens next and the next action.
 *  The end of a lesson is the same moment (`.celebration`, design doc §7.2). */
export function Milestone({ title, children, action }: { title: string; children?: ComponentChildren; action?: ComponentChildren }) {
  return h('section', { class: 'milestone card', role: 'status' },
    h(CharacterStage, { character: host(), state: 'celebrating' }),
    h('h2', null, title),
    children,
    action ? h('div', { class: 'milestone-actions' }, action) : null);
}
