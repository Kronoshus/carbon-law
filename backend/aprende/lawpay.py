"""LawPay (8am, formerly AffiniPay) Payment Gateway over its HTTP API, behind the same calls as payments.StripeClient.

Sources (read 2026-12-17): developers.8am.com/reference/api.html (Payment Gateway: HTTP Basic with the secret key,
POST /v1/charges, GET /v1/transactions/{id}, POST /v1/charges/{id}/refund, test-mode keys only reach TEST accounts) and
developers.8am.com/collect/create-payment-form-hosted-fields.html (the browser turns the card into a one-time token
with the public key; the card number and CVV are typed into 8am's own iframes and never reach this server)."""
import os

import httpx


class Declined(Exception):
    """LawPay answered and did not charge (a 4xx): safe to try again with another card."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class LawPayClient:
    def __init__(self):
        self.secret_key = os.environ.get("LAWPAY_SECRET_KEY", "")
        self.base = os.environ.get("LAWPAY_API_BASE", "https://api.8am.com")

    def _call(self, method, path, json=None):
        # HTTP Basic: the secret key is the user name and the password is empty
        r = httpx.request(method, self.base + path, json=json, auth=(self.secret_key, ""), timeout=30)
        if 400 <= r.status_code < 500 and r.status_code != 401:
            try:
                code = (r.json().get("messages") or [{}])[0].get("code") or str(r.status_code)
            except ValueError:
                code = str(r.status_code)
            raise Declined(code)
        r.raise_for_status()
        return r.json()

    def charge(self, *, amount_cents, token, account_id, reference):
        return self._call("POST", "/v1/charges", {"amount": int(amount_cents), "method": token, "account_id": account_id,
                                                   "reference": reference})

    def transaction(self, transaction_id):
        return self._call("GET", f"/v1/transactions/{transaction_id}")

    def refund(self, charge_id, amount_cents):
        return self._call("POST", f"/v1/charges/{charge_id}/refund", {"amount": int(amount_cents)})

