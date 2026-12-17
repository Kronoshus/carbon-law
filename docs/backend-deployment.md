# Backend Deployment

Carbon Law backend can run locally or on a free host such as Render.

## Local
cd backend
uvicorn app:app --reload

## Free host
Use render.yaml for a free Render web service.

## Clio Grow integration
Clio Grow can be used as canonical intake and contact source. Parse webhook payloads into matters through POST /matters or a future /integrations/clio-webhook endpoint.

## The guide's pushes and staff alerts (no new settings)
The guide (`backend/aprende/guide.py`) sends the daily phone reminder with the client's next step and alerts staff when a
client has not moved for 5 days. It uses settings that already exist:

| Variable | Needed for | Without it |
|---|---|---|
| `APRENDE_INPROCESS_WORKER=1` | running the quarter-hour `daily_reminders` job | no pushes and no staff alerts are sent |
| `APRENDE_VAPID_PUBLIC_KEY`, `APRENDE_VAPID_PRIVATE_KEY` | web push to the client's phone | the app hides the reminder switch's push; the guide card still shows in the app |
| `APRENDE_STAFF_NTFY_TOPIC` | the "Cliente sin avanzar" staff alert | the alert is only written to the server log |
