# Backend Deployment

Carbon Law backend can run locally or on a free host such as Render.

## Local
cd backend
uvicorn app:app --reload

## Free host
Use render.yaml for a free Render web service.

## Clio Grow integration
Clio Grow can be used as canonical intake and contact source. Parse webhook payloads into matters through POST /matters or a future /integrations/clio-webhook endpoint.

## Sign-in by email link (onboarding)

The app's first screen asks for a language, a theme and an email, then emails a one-time sign-in link
(`backend/aprende/magic_link.py`). The link is `{APP_ORIGIN}/#/enlace?t=<token>`; it works once, for 15 minutes, and only
its SHA-256 is stored (`magic_links`, deleted after a day). Requests are limited to 3 per email and 30 per IP address in 15
minutes. Staff accounts never sign in by link.

| Variable | Needed | Meaning |
|---|---|---|
| `APP_ORIGIN` | yes on Render | The app's address without a trailing slash, e.g. `https://carbon.bailment.tech/aprende` (also used for Stripe's return page). Without it on Render, a link request answers 503 `email_unavailable`. Locally it defaults to `http://127.0.0.1:5173`. |
| `EMAIL_WEBHOOK_URL`, `EMAIL_WEBHOOK_SECRET` | one email route | The firm's email webhook (the existing `send_email`). On Render this is the only route that sends. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM` | or SMTP, off Render | The existing SMTP route (not used on Render). |

With no email route on Render, the app says it cannot send email and points to password sign-in. Off Render (local
development and tests), the link is written to the server log instead (`aprende.magic_link` warning). If production
ever moves off Render, set up email there first, or sign-in links would be written to its log. The Playwright backend (`APRENDE_E2E_CLOCK=1`) also keeps the last
link per email at `GET /e2e/magic-link?email=`.

Limits: the link opens in the browser the email app hands it to. On Android an installed app (PWA) usually opens it; on
iPhone it opens in Safari, which signs in Safari, not the Home Screen app. The Chrome extension's side panel cannot receive
the link (it opens the web app); in the side panel, sign in with a password.
