# Backend Deployment

Carbon Law backend can run locally or on a free host such as Render.

## Local
cd backend
uvicorn app:app --reload

## Free host
Use render.yaml for a free Render web service.

## Clio Grow integration
Clio Grow can be used as canonical intake and contact source. Parse webhook payloads into matters through POST /matters or a future /integrations/clio-webhook endpoint.

## Chat with a person (Memento Mori app)
Clients write to the firm from the app's "talk to a person" button; staff read and reply in the staff dashboard
(admin.html, Clients, open a client). The chat needs no new settings, but its alerts use these existing variables:

- `APRENDE_STAFF_NTFY_TOPIC`: the firm's private ntfy topic. A new client message sends one phone alert (no names or
  message text, only a link to admin.html?journey=<id>#clients) until staff open the thread. Unset: the alert is only logged.
- `APRENDE_VAPID_PUBLIC_KEY`, `APRENDE_VAPID_PRIVATE_KEY`: Web Push keys. A staff reply sends a push without the reply's
  text to clients who turned reminders on. Unset: no push is sent; the client still sees the reply in the app.

## Sign-in by email code and link (onboarding)

The app's first screen asks for a theme, a language and an email, then sends one email with a 6-digit code and a
one-time sign-in link (`backend/aprende/magic_link.py`). The client types the code on the screen that asked for it
(`POST /auth/code/verify`), or opens the link `{APP_ORIGIN}/#/enlace?t=<token>`. Code and link are one sign-in (one
`magic_links` row): using either uses both; both last 15 minutes. Only the token's SHA-256 and the code's salted scrypt
hash are stored (rows deleted after a day); codes are never logged. Five wrong codes end that sign-in, link included (the
client asks for a new email). Requests are limited to 3 per email and 30 per IP address in 15 minutes; wrong codes to 30
per IP address in 15 minutes (`sign_in_code_failures`). Staff accounts never sign in by link or code.

| Variable | Needed | Meaning |
|---|---|---|
| `APP_ORIGIN` | yes on Render | The app's address without a trailing slash, e.g. `https://mementomori.carbonlg.com/aprende` (also used for Stripe's return page). Without it on Render, a link request answers 503 `email_unavailable`. Locally it defaults to `http://127.0.0.1:5173`. |
| `EMAIL_WEBHOOK_URL`, `EMAIL_WEBHOOK_SECRET` | one email route | The firm's email webhook (the existing `send_email`). On Render this is the only route that sends. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` | or SMTP, off Render | The existing SMTP route (not used on Render). |

With no email route on Render, the app says it cannot send email and points to password sign-in. Off Render (local
development and tests), the link (never the code) is written to the server log instead (`aprende.magic_link` warning). If production
ever moves off Render, set up email there first, or sign-in links would be written to its log. The Playwright backend (`APRENDE_E2E_CLOCK=1`) also keeps the last
link and code per email at `GET /e2e/magic-link?email=`.

Limits: the link opens in the browser the email app hands it to (Gmail's in-app browser, Samsung Internet, Safari, another
computer), which signs in that browser, not the Android app or the Home Screen app. The code exists for that: typed on the
screen already open, it signs in there. The Chrome extension's side panel cannot receive
the link (it opens the web app); in the side panel, sign in with a password.

## Payments (Memento Mori)
The app takes one payment per client after both signatures on the engagement letter. One provider is active at a time.
Without its settings, the Pago screen tells the client that online payment is not available and shows the office phone,
and staff get an ntfy alert (`APRENDE_STAFF_NTFY_TOPIC`). Nothing is charged until an admin approves live mode in the app.

| Variable | Needed for | What it is |
|---|---|---|
| `PAYMENT_PROVIDER` | both | `stripe` (default) or `lawpay` |
| `APP_ORIGIN` | Stripe | The app's full public address, used when the page's own address is not one of the backend's allowed origins, e.g. `https://mementomori.carbonlg.com/aprende/`. Default `http://127.0.0.1:5173` is for local work only. |
| `STRIPE_SECRET_KEY` | Stripe | `sk_test_...` (test) or `sk_live_...` |
| `STRIPE_WEBHOOK_SECRET` | Stripe | `whsec_...` from the Stripe webhook for `POST https://carbon-law.onrender.com/payments/webhook`, event `checkout.session.completed`. Optional: the client's return to `#/pago/listo` also asks Stripe, but the webhook covers a client who closes the tab. |
| `STRIPE_MODE` | Stripe | `test` (default) or `live`; live also needs the admin approval in the app |
| `LAWPAY_SECRET_KEY` | LawPay | The test-mode or live-mode secret key (LawPay → your name → Developers → API credentials). Server only. |
| `LAWPAY_PUBLIC_KEY` | LawPay | The public key (`m_...`). The browser uses it for LawPay's hosted card fields. |
| `LAWPAY_ACCOUNT_ID` | LawPay | The ID of the LawPay deposit account the charge goes into (trust/IOLTA or operating). See the attorney note below. No default on purpose. |
| `LAWPAY_MODE` | LawPay | `test` (default) or `live`; live also needs the admin approval in the app. A test secret key only works with TEST accounts. |
| `LAWPAY_API_BASE` | LawPay | Default `https://api.8am.com` (8am's current API address; `https://api.affinipay.com` still works). Tests point it at the local fake. |

### Stripe: go-live checklist
1. **Payouts go to the firm's operating account** (Kevin, 2026-12-18). In the Stripe Dashboard, in live mode:
   Settings → Business → Bank accounts and currencies (payouts): the payout account is the firm's **operating** account,
   not the client trust (IOLTA) account. This is a Dashboard setting on the live account; the app does not choose it.
   The attorney review note on trust vs operating below still applies to advance fees: the attorney confirms before live.
2. Live keys on Render: `STRIPE_SECRET_KEY=sk_live_...`, a live-mode webhook for
   `POST https://carbon-law.onrender.com/payments/webhook` (`checkout.session.completed`, `invoice.paid`,
   `invoice.payment_failed`: the last two carry the payment plan's 2nd to 4th payments) with its `STRIPE_WEBHOOK_SECRET`,
   and `STRIPE_MODE=live`. In Billing → Revenue recovery, set the retries for a failed plan payment and choose what Stripe
   does after the last retry; the app alerts staff on the first failure and stops nothing (docs/aprende-decisions.md, PP-6).
3. An admin approves live mode in the app (admin → Firma). Until then every charge stays in test mode.
4. Prices: the firm sets the prices of the trust, the powers of attorney, the health care directive and any packages
   (the app shows "ejemplo" until then). Lesson and «Sus datos» discounts lower the will's price only (Kevin, 2026-12-18).

### LawPay: what to get from LawPay (8am)
1. Developer access on the firm's LawPay account (the merchant owner, or a user with the Administrator or Developer role).
2. Under your name → Developers: the **public key**, the **test-mode secret key** and, for going live, the **live-mode secret key**.
3. The **account ID** of the deposit account the app should charge (`GET https://api.8am.com/v1/merchant` with the secret
   key lists `merchant_accounts` with their IDs; a test key lists only TEST accounts, so the test and live IDs differ).
4. Optional, recommended: a **webhook URL** for test and live transaction events, set to
   `https://carbon-law.onrender.com/payments/webhook/lawpay` (Developers → Webhooks). It is a backstop for a charge whose
   answer never reached the app. LawPay events are not signed, so the app reads each charge back from LawPay before
   believing it.
5. If the firm restricts API access by IP address (`api_allowed_ip_address_ranges`), Render's outbound IPs must be allowed.

How it works: the card number and CVV are typed into LawPay's hosted fields (iframes from `cdn.affinipay.com`, script
pinned to version 1.5.3 with its SRI hash). The browser gets a one-time token and sends only the token to
`POST /payments/confirm`, which charges `POST /v1/charges` with the server's own amount into `LAWPAY_ACCOUNT_ID`, with the
checkout session id as the charge `reference`. Refunds from the staff refund route call `POST /v1/charges/{id}/refund`.
Expiration month/year, name and ZIP pass through the page's script to LawPay (never to the backend).

**Attorney review needed (trust vs operating):** a flat fee or advance fee paid before the work is earned may have to go
into the client trust (IOLTA) account, not the operating account (Cal. Rules of Prof. Conduct, rule 1.15, and whether
the fee agreement makes the fee a "true retainer" or earned on receipt, rule 1.5(d)/(e); these rule numbers are from memory and not verified in this change: the attorney confirms them). The app does not decide this:
`LAWPAY_ACCOUNT_ID` names the account, and the attorney chooses it. Card processing fees must not be taken from trust
funds; LawPay's trust accounts are set up for that, which is one reason the firm uses LawPay. Verify both points with
the supervising attorney before going live.

## Staff alerts (Memento Mori app)
- `APRENDE_STAFF_NTFY_TOPIC`: the firm's private ntfy.sh topic for staff phone alerts (a client asks for a person, a late
  firm step, a client sends the intake form). Alerts carry only what happened and the journey id, never client names or
  answers. Unset: the alert is only written to the server log (`aprende.notify`), nothing fails.

## Document templates and AI drafting (staff: Document templates, Clients)

Staff upload the firm's own Word templates per document type (will, pour-over will, trust, financial power of attorney,
advance health care directive) under admin.html#templates; each upload is a new version and generation uses the newest.
Without an upload, the built-in starter template is used (not adopted by the firm). An attorney or admin starts a
generation for a client from the Clients screen; the result is a DRAFT in the review queue, attorney-only.

- `{{question_id}}` (a Tus datos question id, for example `{{nombre}}`) is copied from the client's answer, with no AI.
- `{{ai: instruction}}` is written by the model from the client's answers only; a fact it lacks becomes
  `[ATTORNEY TO COMPLETE: ...]`. Names, numbers, dates and places it writes that appear in neither the answers nor the
  template are highlighted in blue in the .docx and listed for the attorney (the made-up output check).

Environment variables (server and worker):

| Variable | Needed for | When unset |
|---|---|---|
| `REFLECTION_API_KEY` (or `BEAM_API_KEY`) | templates with `{{ai: ...}}` passages | "Generate" answers 503 with a message naming the variable; field-only templates still fill |
| `BEAM_BASE_URL`, `BEAM_MODEL` | optional: another OpenAI-compatible endpoint or model | Reflection's API and Beam-1.0-501B-A23B |
| `APRENDE_INPROCESS_WORKER=1` | running generation jobs inside the web process when no separate worker runs (`python backend/worker.py`) | jobs wait in the `jobs` table for a worker |
| `APRENDE_STAFF_NTFY_TOPIC` | a phone alert when a generation fails on the server | the alert is only logged |

## The guide's pushes and staff alerts (no new settings)
The guide (`backend/aprende/guide.py`) sends the daily phone reminder with the client's next step and alerts staff when a
client has not moved for 5 days. It uses settings that already exist:

| Variable | Needed for | Without it |
|---|---|---|
| `APRENDE_INPROCESS_WORKER=1` | running the quarter-hour `daily_reminders` job | no pushes and no staff alerts are sent |
| `APRENDE_VAPID_PUBLIC_KEY`, `APRENDE_VAPID_PRIVATE_KEY` | web push to the client's phone | the app hides the reminder switch's push; the guide card still shows in the app |
| `APRENDE_STAFF_NTFY_TOPIC` | the "Cliente sin avanzar" staff alert | the alert is only written to the server log |

## Demo autopilot and AI provider (Memento Mori app)

| Variable | Needed | What |
|---|---|---|
| `APRENDE_DEMO_AUTOPILOT` | demo only | `1` allows the demo autopilot; it then runs only while the firm switch "Demo autopilot" (Firm settings) is on. **Remove before real clients** (docs/aprende-decisions.md DR-1, DR-2). |
| `AI_PROVIDER` | optional | `anthropic`: the characters' chat and the nudges use Anthropic first, Beam when that call fails. Unset: Beam alone. |
| `ANTHROPIC_API_KEY` | with `AI_PROVIDER=anthropic` | The firm's Carbon-billed Anthropic key. Server only, never in the app. |
| `ANTHROPIC_MODEL` | optional | Default `claude-haiku-4-5`. |
| `APRENDE_AI_NUDGES` | optional | `0` keeps the guide card and the daily push on their fixed wording. |
