# Backend Deployment

Carbon Law backend can run locally or on a free host such as Render.

## Local
cd backend
uvicorn app:app --reload

## Free host
Use render.yaml for a free Render web service.

## Clio Grow integration
Clio Grow can be used as canonical intake and contact source. Parse webhook payloads into matters through POST /matters or a future /integrations/clio-webhook endpoint.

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
