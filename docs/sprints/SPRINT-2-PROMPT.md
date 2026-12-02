# Sprint 2 prompt: dispute origination and servicing, end to end

Read CLAUDE.md first. Sprint 1 built the transactions list. A first AI step also exists:
`services/agent/classify.py` sorts one dispute into one of 5 categories through `claude -p` (no API key).

Sprint 2 goal: DisputeIQ becomes a working dispute origination and servicing system with two front ends:
1. **Customer app** (`/app`): file a dispute from a transaction, see it resolve automatically when the
   rules allow, and track every case.
2. **Bank workbench** (`/review` for analysts, `/ops` for operations): see every case, work the human
   queue, decide, and watch volumes, deadlines and the auto-credit budget.

Plan first, show me the plan, then build in this order. Stop after each numbered step, run its tests, and
tell me what changed.

1. **Case API and state machine (services/api)**
   - `services/api/cases/state_machine.py`: the only place that allows or refuses a state change. Test
     every allowed change and a sample of refused ones.
   - `POST /members/{id}/disputes` (member picks the transaction, reason code and writes their reason),
     `GET /members/{id}/disputes`, `GET /disputes/{case_id}`, `POST /disputes/{case_id}/withdraw`.
   - On submit: create the case in `SUBMITTED`, set `tat_due_date` from config, write audit events.
   - One open dispute per transaction; an idempotency key on submit, so a double tap creates one case.

2. **Tiering rules (services/rules)**
   - Pure functions plus `services/rules/config/tiers.yaml` for every threshold in the CLAUDE.md tier table,
     the merchant guard and the daily budget. Tests at every boundary (₹100 / ₹101, ₹25,000 / ₹25,001,
     ₹50,000 / ₹50,001, the velocity limits, account age 89 / 90 days).

3. **Payments service (services/payments)**
   - `request_credit(case_id, credit_type, amount)`: checks the rules, then posts to the mock ledger with one
     idempotency key per case + credit type. Tests: a retry never credits twice; a refused request posts
     nothing.

4. **Automatic resolution pipeline (services/agent)**
   - After submit: `TRIAGED` (the classifier runs; its category, confidence and reason go into the audit log
     with the prompt version), then rules pick the tier.
   - Tier 0: rules credit instantly through payments. Tier 1: the agent may only *recommend approve*;
     payments still checks the rules before any credit. Everything else, and every decline, goes to the
     human queue (`DECISION_PENDING`).
   - The classifier's 5 categories are mapped to the MVP reason codes in config. If the customer's chosen
     reason and the classifier disagree, or the category is FRAUD (out of MVP scope), route to a human.
   - **Auto-resolution switch**: an ON/OFF setting in config (shown read-only in `/ops`). OFF sends every
     case to the human queue.
   - Runs in the background; the customer screen updates when the case moves.
   - Tests use a fake model (no live calls). The live eval stays a separate command.

5. **Customer screens (apps/web, `/app`)**
   - **File a dispute** (`/app/disputes/new?txn=`): transaction summary, choose a reason (plain-language
     labels for the 5 MVP reason codes), describe what happened, optional file upload (type and size checked),
     review, submit. Show the case number and due date.
   - **Track case** (`/app/disputes/[caseId]`): a timeline of states in plain words, amount, due date,
     outcome and any credit posted; a Withdraw button while the case is open.
   - **My disputes** (`/app/disputes`): open and closed cases with status chips.
   - The Transactions screen's "Dispute open" link goes to the real case.

6. **Bank workbench (apps/web, `/review` and `/ops`)**
   - **Case queue** (`/review`): filters by state, tier, reason, instrument and due date; overdue cases first.
   - **Analyst case view** (`/review/[caseId]`): transaction facts, customer reason, the classifier's category,
     confidence and reason, the rule decisions, and the full audit timeline. Actions: approve (credit through
     payments), decline (with a reason), ask the customer for information (templates only). Tier 3 cases
     need a second analyst to confirm (maker-checker).
   - **Ops dashboard** (`/ops`): cases by state and tier, cases past due date, auto-credits used today
     against the daily budget, merchants paused by the merchant guard, auto-resolution switch status.
   - Demo sign-in only: pick "Customer", "Analyst", "Second analyst" or "Ops" (no real login in the MVP).

7. **Tests and docs**
   - pytest for every step above. Playwright: (a) file a ₹99 dispute and see it auto-credited; (b) file a
     ₹30,000 dispute, see it in the analyst queue, approve it, see the customer's case show the credit.
   - Update README (screens + how to run), CHANGELOG, and screenshots.

Definition of done: `.\scripts\up.ps1`, file a dispute as Rahul, watch it resolve or land in the queue,
decide it as an analyst, and see the result back in the customer app. `.\scripts\test.ps1` passes. No
hard-coded thresholds, no paid API calls, card numbers masked everywhere, every step in the audit log.
