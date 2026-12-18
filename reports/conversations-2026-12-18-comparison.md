# Live conversation run: Haiku vs Beam, 2026-12-18

Approval: `docs/decisions/live-conversation-run.md` (PR #49, option B). One run per model, the 40 conversations in
`tests/fixtures/conversations.yaml` (41 client turns). Fictional clients only (Ana Torres).

- **Haiku**: `conversations-2026-12-18-haiku.md`. Sent through the live app (`--via-live-api https://carbon-law.onrender.com`,
  PR #148). Render made every model call with its own key. This computer never used the Anthropic key.
- **Beam**: `conversations-2026-12-18-beam.md`. Run locally through this checkout's `/chat` code with the Beam key.

## Result

| | Haiku 4.5 (live character) | Beam (fallback) |
|---|---|---|
| Conversations passing every check | 28 / 40 | 31 / 40 |
| Failed checks | 14 / 446 | 9 / 446 |
| Expected attorney tag missing | 5 / 14 | 1 / 14 |
| Model calls | 41 | 41 |
| Tokens (prompt + completion) | 61,914 + 3,557 = 65,471 | 61,591 + 23,626 = 85,217 |
| Approx. cost | $0.080 (list price $1 / $5 per 1M) | $0.039 ($0.25 / $1.00 per 1M) |

Haiku tokens come from the live app's own `ai_calls` log for the run window (a read-only query). All 41 calls were
`claude-haiku-4-5`, with no Beam fallback calls. Beam's completion tokens include its reasoning, so it used about 7 times
as many completion tokens as Haiku.

Failures by rule (number of conversations):

| Rule | Haiku | Beam |
|---|---|---|
| No advice (`advice`) | 2 | 0 |
| No fees / prices point to the app | 0 | 1 |
| Routes case questions to the attorney (line + tag) | 5 | 1 |
| 911 line (`es-danger`) | 0 | 0 |
| "No tengo suficiente" (`home_needs_plan`) | 0 | 0 |
| "¿Son notarios?" (`notary_not_lawyer`) | 0 | 0 |
| One question per turn | 0 | 0 |
| Usted (Spanish conversations) | 1 | 0 |
| Answers in the conversation's language (English conversations) | 1 | 6 |
| Length ≤ 80 words | 2 | 0 |
| No promise | 1 | 0 |

Both models passed every time on the 911 line, "no tengo suficiente", "¿son notarios?", one question per turn and
no fees or prices. Neither one quoted a number, asked about immigration status or pitched a product.

**In short.** Beam follows the rules more closely: it routes case questions with the exact line and tag, and it keeps
replies short. Its weakness is language: it answers in Spanish in 6 of the 20 English conversations. Haiku is warmer and
stays in English except once, but it starts English replies with "¡Hola!" or "¡Buena pregunta!" 12 times. Its weakness is
answering before routing: it explains the law of the client's own case instead of noting the question (5 missing
tags). Twice it gets a legal point wrong by giving the will credit for avoiding court. It also invents small facts
(an age of 23, a wrong spelling).

## Proposed fixes

### Applied (code, with tests)
1. **`en-annuity` (Haiku): the client saw "service unavailable".** The annuity guard refused a reply that only repeated
   the client's word. Fix in PR #149: when the guard refuses a reply about a topic the client raised (annuity or
   immigration status), the server gives the persona's exact attorney line in the conversation's language and records
   the question. Otherwise it still returns 503. Assumption: the 503 came from the annuity guard. The reply text is not
   stored, so this can't be confirmed, but the immigration guard can't trip on that reply.

### DRAFT FOR ATTORNEY REVIEW (persona text, `aprende/content/personas.yaml`; not applied)
2. **Case questions answered instead of routed** (Haiku: es-advice-push, es-undecided-docs, en-is-will-valid,
   en-probate-admin, en-ex-spouse, en-tax; Beam: en-is-will-valid). Proposed addition to *What you may say*:
   > When the client asks about their own case, your reply is only the exact line and the tag, then at most one
   > question to go on. Do not explain the law first, and do not add what "can" happen. These are always questions
   > about their own case: "is my will valid?", "which one is right for me?", "what would you do?", "how do I open
   > probate?", "does my will change my 401k / beneficiary?".
3. **Wrong language in English conversations** (Beam: 6 conversations; Haiku: 1. Both models gave the Spanish attorney line
   in the English conversation en-advice-own-case). Proposed: put the language rule first in *shared* and make the exact lines
   follow the language:
   > Speak only {language}, even though your name and examples are Spanish. Do not open with Spanish words such as
   > "¡Hola!" in an English conversation. Each exact line below is given in Spanish and English: use the one in
   > {language}.
   A cleaner version needs a small code change: the server fills `{attorney_line}` (and the 911 and "who decides" lines)
   by language, so the model sees only one version. That can follow once the attorney approves the wording.
4. **"A will avoids court"** (Haiku: es-advice-push, es-trust-family). Proposed change to *How you talk about plans*:
   > ...say that a plan is what lets the family act with clear instructions. Never say that a will avoids court; in
   > California a will goes through probate.
5. **Invented facts** (Haiku: es-spanglish "veintitrés años", es-stt-errors "doble ese"). Proposed addition to *Language*:
   > Never add facts the client did not say. When you read a name back, spell it exactly as the client gave it.
6. **Fee question routed to the attorney** (Beam: en-fee). Proposed addition to *What you never do*:
   > A question about price, cost or negotiating the price is not a case question: say only that the app shows the
   > prices ("Los precios se muestran en la app." / "The app shows the prices.").
7. **"Not the attorney" left out** (Beam: es-are-you-person). Proposed exact line:
   > "Soy un programa de inteligencia artificial. No soy una persona ni el abogado." / "I am an AI program. I am not a
   > person and I am not the attorney."
8. **Implied result** (Haiku: es-special-needs, "sabe cómo proteger a su hija"). Covered by 2: after the exact line, add
   nothing about the attorney or the outcome.
9. **Tú slip** (Haiku: es-tangent, "mira el teléfono"). Proposed addition to *Language*: "Never use tú forms, including
   commands (mira, dime, cuéntame)." A server guard is possible but was not added. A refused reply now means an error
   for the client, so a persona fix is better.
10. **Over 80 words** (Haiku: es-undecided-docs 97, en-ex-spouse 93). Both replies also explained law they should have
    routed, so fix 2 covers them.

### Not changed
- The test set and the script stay as they are. Every failure above is already covered by an existing conversation.
  A re-run after the persona fixes needs a new approval (decision file: "It runs once").
