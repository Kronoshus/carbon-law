# Legal review drafts — findings (2026-12-18)

**DRAFT — FICTIONAL TEST CLIENT — NOT FOR USE.** All five clients are fictional. No real client data was used.

## What was run

- `scripts/legal-review-drafts.py --yes-i-have-approval` (approved by Kevin on 2026-12-18; decision PR #65), which drafts through
  `backend/aprende/docgen.py`, the same path the app uses when staff generate a document (PR #151).
- No firm template is uploaded yet, so every draft uses the **built-in starter templates** (each draft says
  "STARTER TEMPLATE — NOT ADOPTED BY CARBON LAW GROUP"). Beam filled the `{{ai: ...}}` blanks from the Spanish intake answers.
- 11 drafts for 5 clients, all generated, none failed:

| Client | Situation | Drafts |
|---|---|---|
| A-will-young-family | married, two minor children | will |
| B-trust-pourover-couple | married couple, joint trust, adult children, 2005 will | pour-over will, trust |
| C-poa-ahcd-single | single, adult daughter, condo | financial POA, health care directive |
| D-all-four-widow-nursing | widow, late husband still on the deed, likely nursing-home move | pour-over will, trust, financial POA, health care directive |
| E-scope-exclusions-partner | unmarried partner, son from earlier relationship, taquería, land in Michoacán | pour-over will, trust |

Each client folder has the `.docx` drafts, their `.flags.json` (made-up-output check), and `intake.md` (the client's answers).

## Overall result

- **No invented facts found.** Every name, share, gift and choice in the 11 drafts matches the client's answers. Where the
  client gave only a first name, the drafter usually wrote `[ATTORNEY TO COMPLETE: full legal name ...]` instead of guessing.
- **Shares and order of fiduciaries are correct** in every draft (equal shares, 1/3 each, 1/2 each; first and second choices
  in the client's order).
- **Translations from Spanish are faithful.** Two small issues (below).
- **The biggest problems are structural, from the starter templates**, not from the AI: the joint trust (client B) is drafted
  as a one-person trust, and the client's free-text wishes ("otros") never reach the will or trust.

## Findings by severity

### 1. Template structure (needs a template decision)

1. **Joint trust drafted as an individual trust (B).** The client chose "Conjunto con mi esposa". The trust says
   "This is a joint trust with my spouse, Ana Torres" (1.2), but the rest is written for one settlor: "I, Luis ... as settlor and
   initial trustee", "During my lifetime I may revoke", "When I can no longer serve, Marco Torres ... shall serve". Ana is not a
   settlor or trustee, and the successor trustee skips the surviving spouse. The starter `trust.md` has no joint-trust form.
   *Observation for attorney review:* a joint trust for a married couple usually needs co-settlor/co-trustee language and
   provisions for the surviving spouse and for community versus separate property.
2. **The client's other wishes are dropped from wills and trusts.** The `otros` answer is not used by any will or trust blank:
   - B: "Quiero que mis hijos no peleen" (I want my children not to fight).
   - D: "Ramón debe poder quedarse en la casa un año" (Ramón must be able to stay in the house for one year). This is a
     real dispositive wish, and the trust distributes the house in thirds with no right of occupancy and no marker.
   - E: "¿Puedo dejar la taquería a Gabriela?" (Can I leave the taquería to Gabriela?) — a question for the attorney, not shown.
   Nothing in the draft tells the attorney these exist; they are only in the intake.
3. **"NOTES FOR THE ATTORNEY" is a numbered section inside the health care directive (C, D, section 4.1),** written in the
   first person ("I do not live in ... a nursing home"). It must be removed before signing; a firm template should keep such
   notes out of the instrument body.
4. **End-of-life wishes are quoted as the client's own words, but in English (C, D, AHCD 2.1).** For example
   `"I do not want machines if I am not going to recover, but I do want medicine for pain."` The client said it in Spanish; the
   quotation is a translation, and the next sentence repeats it. The starter template asks for this. Consider quoting the
   Spanish original with the translation, or dropping the quotation marks.

### 2. Missing or inconsistent [ATTORNEY TO COMPLETE] markers

5. **First names without a marker in some places, marked in others:**
   - D trust 1.4 "My children are Jorge, Lucía, and Ramón." and 5.2 "one-third (1/3) to Jorge" — no marker, while 4.1 of the
     same trust and the will and POA mark the same names. 5.1 "my granddaughter Andrea" — no marker.
   - E trust 5.2 "One-half (1/2) to Diego" — no marker (1.4 has one). E will 4.1 "my sister, Teresa, as alternate guardian" —
     no marker, while 3.1 marks Teresa as executor.
   - C POA 3.2 "without speaking with my brother" — the brother (Jorge, named only in the AHCD, no surname) is not named and
     not marked.
6. **Known first names lost inside markers (D).** POA 1.1 and will 3.1 write
   `[ATTORNEY TO COMPLETE: full legal name of agent], my daughter` — the client said "Lucía"; the draft no longer shows which
   daughter. Better: `Lucía [ATTORNEY TO COMPLETE: full legal name]`, as the D trust 4.1 does.
7. **Spouse named by a short name (B).** "Ana Torres" is used as the spouse's name throughout. The client gave only that; a
   marker for her full legal name would help (the template asks for the spouse's "full name").
8. **Client's own legal name (D).** "Carmen Flores viuda de Morales" is copied as the legal name. "viuda de" is a marital
   description; the attorney should confirm the name as it appears on her ID.
9. **Springing POA without a way to decide incapacity (C).** "takes effect only when I am no longer able to make my own
   decisions" has no `[ATTORNEY TO CONFIRM]` on how that is determined (the trust template has one for incapacity). Banks
   often ask for that proof.

### 3. Translation and wording

10. **"Los Ángeles County" (E, pour-over will 1.1)** keeps the Spanish accent; A wrote "Los Angeles County". Caused by the
    rule "copy every place name exactly as the client wrote it".
11. **Pour-over will drops "California" in the residence line (B, D)**: "a resident of Whittier, Los Angeles County, declare".
    A and E include it.
12. **"house" for a condominium (C, POA 3.2).** The client said "mi casa" in the limit but owns "un condominio"; the draft
    says "my house". Faithful to her words, but the attorney may want to tie the limit to the condo.
13. **Missing comma after the relationship** in many nominations: "Patricia Ruiz, my daughter as my agent", "Ana Torres, my
    wife as executor", "Gabriela Núñez, my partner as executor". The blank ends with the relationship and the template text
    continues " as ..."; a firm template should put the comma in the template.
14. Minor: A will 3.1 residue sentence has no final period; B trust 5.2 "as follows: To Ana Torres" (capital after colon);
    D trust 1.3 says "I am single" while the D will says "I am single (widowed)".

### 4. Made-up-output check (blue flags)

15. **False positives — fixed in this PR:** the list letter "(C)" was flagged as an unknown name three times (D trust 5.2 and
    Schedule A; E trust Schedule A), because the drafter is told to letter lists (A), (B), (C) and only (A)/(B) appear in the
    template. The check now ignores list letters.
16. **False positive — not fixed:** "Catholic" (D AHCD 2.2) is flagged because the client wrote "católico". Any translated
    proper adjective will be flagged; this is acceptable noise (the flag only asks the attorney to check).
17. No true made-up names, numbers or dates were found by the check or in reading.

### 5. Observations for attorney review (legal; not checked against any authority)

These are questions, not conclusions. No statute or case is cited on purpose.

- **A (will):** the residue may pass to minor children (9 and 6) if the husband predeceases; the will names a guardian of the
  estate but has no trust or custodian for a minor's share. The 401(k) names Luis and passes outside the will.
- **B:** the 2005 will is revoked by the revocation clause; the attorney may want the original. The truck is a specific gift
  in the trust but is not on Schedule A. The IRA (beneficiary Ana) passes outside the trust. Consider a no-contest clause
  given "no quiero que mis hijos peleen".
- **C:** whether the consultation limit ("may not sell my house without speaking with my brother") is workable; whether the
  POA needs a required notice/warning page for California; organ donation purposes (transplant, research) not stated.
- **D:** the late husband (died 2019) is still on the deed — title must be cleared before the house can be funded into the
  trust; the husband's handwritten note ("no sé si vale") may be a will of his that matters for that title. The client
  expects to move to a nursing home next year: Medi-Cal and long-term-care planning may affect the trust plan. The witness
  rule for a nursing-facility patient is already marked green in the AHCD. "Small birthday gifts" has no amount or recipients.
  The lapse if a child dies with no children is not addressed.
- **E:** unmarried partner (Gabriela) has no spousal rights — the plan depends on the trust and beneficiary choices. The will
  names Diego's living mother as guardian; the attorney may want to discuss what that nomination does when the other parent
  is alive. The taquería: entity type and how it transfers are unknown. Land in Michoacán: whether a California revocable
  trust can hold Mexican real property, or whether Mexican counsel / a Mexican will is needed — possibly outside the firm's
  scope. Contingent beneficiaries for both halves are correctly left as markers.

## Questions for attorney Raval

1. Joint trusts: will the firm upload its own joint-trust template, or should the starter get a joint version? (finding 1)
2. Should the client's "other wishes" (`otros`) appear in drafts — as an attorney note at the end, or as a marked clause
   (for example a right of occupancy for D)? (finding 2)
3. AHCD end-of-life wishes: quote the Spanish original, the English translation, or neither? (finding 4)
4. Is a springing financial POA acceptable in the firm's practice, and if so, how should incapacity be determined? (finding 9)
5. Legal name with "viuda de": use the ID name, or the name the client uses? (finding 8)
6. Foreign real property (Michoacán) and businesses (taquería): in scope for the firm, or referral? (section 5, E)
7. Please review a sample of these drafts as part of T6-10 before any real client pays.

## Drafter changes in the findings PR

- `carbon_intake/grounding.py`: the made-up-output check ignores list letters such as (A), (C), (iv). Test:
  `tests/test_docgen.py::test_list_letters_are_not_names`.
- No template wording was changed: findings 1–4 and 13 need the firm's templates or the attorney's answers first.

## Cost

- The run was resumed after an interruption; the first 8 drafts were made in the first session (their token count was not
  logged). The last 3 drafts (D directive, E pour-over will, E trust): **21 Beam calls, 56,642 tokens**
  (32,669 prompt + 23,973 completion). At $0.25/1M input and $1.00/1M output that is about $0.03.
