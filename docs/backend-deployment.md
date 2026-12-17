# Backend Deployment

Carbon Law backend can run locally or on a free host such as Render.

## Local
cd backend
uvicorn app:app --reload

## Free host
Use render.yaml for a free Render web service.

## Clio Grow integration
Clio Grow can be used as canonical intake and contact source. Parse webhook payloads into matters through POST /matters or a future /integrations/clio-webhook endpoint.

## Staff alerts (Memento Mori app)
- `APRENDE_STAFF_NTFY_TOPIC`: the firm's private ntfy.sh topic for staff phone alerts (a client asks for a person, a late
  firm step, a client sends the intake form). Alerts carry only what happened and the journey id, never client names or
  answers. Unset: the alert is only written to the server log (`aprende.notify`), nothing fails.
