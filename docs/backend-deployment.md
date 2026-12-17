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
