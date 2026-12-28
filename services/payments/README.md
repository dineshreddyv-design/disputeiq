# payments
The ONLY service allowed to post credits to the mock ledgers (CLAUDE.md rules 1 and 2).

- `service.py`: `request_credit(session, CreditRequest, today=, config=, ledger=)`; the logic, no HTTP.
- `main.py`: `POST /credits` on port 8200 (always 200 with `outcome`: POSTED, PENDING or REFUSED; bad input 422).
- `ledger_client.py`: posts to the mock card ledger (cards) or core banking (UPI) over HTTP.
- The checks themselves are pure functions in `services/rules/credits.py`, with thresholds from
  `services/rules/config/tiers.yaml`.

Idempotency: key = `<case_id>:<credit_type>`, unique in the `credits` table and again in the mock
ledger. A retry returns the original credit; a lost ledger answer leaves the credit PENDING and the
next retry finishes it without a second posting. Refusals are only in the audit log, so they never
block a later valid request.

Credit types: `INSTANT` (rules, Tier 0), `DISPUTE_APPROVED` (agent Tier 1, or humans; two different
humans for Tier 3 or above the Tier 2 limit), `TAT_COMPENSATION` (defined, refused until the TAT job exists).

MVP limits: no service-to-service authentication (callers state who they are); the TAT compensation
credit is not enabled yet.
