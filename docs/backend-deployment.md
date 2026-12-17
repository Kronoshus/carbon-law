# Backend Deployment

Carbon Law backend can run locally or on a free host such as Render.

## Local
cd backend
uvicorn app:app --reload

## Free host
Use render.yaml for a free Render web service.

## Clio Grow integration
Clio Grow can be used as canonical intake and contact source. Parse webhook payloads into matters through POST /matters or a future /integrations/clio-webhook endpoint.

## Payments (Memento Mori)
The app takes one payment per client after both signatures on the engagement letter. One provider is active at a time.
Without its settings, the Pago screen tells the client that online payment is not available and shows the office phone,
and staff get an ntfy alert (`APRENDE_STAFF_NTFY_TOPIC`). Nothing is charged until an admin approves live mode in the app.

| Variable | Needed for | What it is |
|---|---|---|
| `PAYMENT_PROVIDER` | both | `stripe` (default) or `lawpay` |
| `APP_ORIGIN` | Stripe | The app's full public address, used when the page's own address is not one of the backend's allowed origins, e.g. `https://carbon.bailment.tech/aprende/`. Default `http://127.0.0.1:5173` is for local work only. |
| `STRIPE_SECRET_KEY` | Stripe | `sk_test_...` (test) or `sk_live_...` |
| `STRIPE_WEBHOOK_SECRET` | Stripe | `whsec_...` from the Stripe webhook for `POST https://carbon-law.onrender.com/payments/webhook`, event `checkout.session.completed`. Optional: the client's return to `#/pago/listo` also asks Stripe, but the webhook covers a client who closes the tab. |
| `STRIPE_MODE` | Stripe | `test` (default) or `live`; live also needs the admin approval in the app |
| `LAWPAY_SECRET_KEY` | LawPay | The test-mode or live-mode secret key (LawPay → your name → Developers → API credentials). Server only. |
| `LAWPAY_PUBLIC_KEY` | LawPay | The public key (`m_...`). The browser uses it for LawPay's hosted card fields. |
| `LAWPAY_ACCOUNT_ID` | LawPay | The ID of the LawPay deposit account the charge goes into (trust/IOLTA or operating). See the attorney note below. No default on purpose. |
| `LAWPAY_MODE` | LawPay | `test` (default) or `live`; live also needs the admin approval in the app. A test secret key only works with TEST accounts. |
| `LAWPAY_API_BASE` | LawPay | Default `https://api.8am.com` (8am's current API address; `https://api.affinipay.com` still works). Tests point it at the local fake. |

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
