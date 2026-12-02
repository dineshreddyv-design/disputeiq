# Changelog

## Sprint 2 (in progress)
### Prep: first AI step
- `services/agent/classify.py`: classifies one dispute (FRAUD, DUPLICATE_CHARGE, GOODS_NOT_RECEIVED,
  REFUND_NOT_RECEIVED, FAILED_UPI) with confidence and a one-line reason. Calls Claude through `claude -p`
  with the Claude subscription; any API key in the environment is stripped, so there are no paid API calls.
- Prompt `services/agent/prompts/classify_v1.md`; live eval of 5 synthetic disputes:
  `.\.venv\Scripts\python -m services.agent.evals.run_classify` (5/5).

### Step 1: Case API and state machine
- `services/api/cases/state_machine.py`: the only place that allows or refuses a case state change; each change
  writes a `STATE_CHANGED` audit event. Decisions only from triage (Tier 0) or `DECISION_PENDING`.
- Customer endpoints: `POST /members/{id}/disputes`, `GET /members/{id}/disputes`,
  `GET /members/{id}/disputes/{case_id}`, `POST /members/{id}/disputes/{case_id}/withdraw`.
- Submit checks the transaction belongs to the member and is eligible (same rule as the transactions list),
  masks card numbers in the description, sets `tat_due_date` from `services/rules/config/tat.yaml`
  (FAILED_TXN T+5; other values placeholders) and writes a `CASE_SUBMITTED` audit event.
- One case per submit: an idempotency key from the app; a retry returns the same case. One open case per transaction.
- Migration `0002`: `disputes.customer_description`, `disputes.idempotency_key` (unique).
- Card-number masking moved to `services/masking.py` (shared by the API and the agent).
- Tests: 190 new: state machine (157: every allowed and refused move), TAT config (6), case API (27).

### Step 2: Tiering rules
- `services/rules/tiering.py` (pure, no I/O): `triage_tier` picks the starting tier (checks Tier 3, then 2,
  then 0, else 1); `agent_may_resolve` decides if an agent's Tier 1 approval may stand or goes to a human.
  Every decision returns reason codes for the audit log (e.g. `TIER0_ACCOUNT_TOO_NEW`, `MERCHANT_GUARD_PAUSED`).
- All thresholds in `services/rules/config/tiers.yaml` (amounts in rupees): Tier 0 limits and velocity, daily
  budget, Tier 1 amount and confidence, Tier 2 amount, merchant guard. Repeat-disputer rule is a **placeholder**
  (3 earlier disputes in 90 days).
- Count and total limits include the current credit ("at most 2 in 30 days" = 1 earlier + this one).
  "In the last N days" = 0 to N-1 days ago.
- Agents never decline: a decline recommendation always routes to Tier 2.
- Tests: 49 new, one at each side of every boundary (₹100/₹100.01, ₹25,000/₹25,000.01, ₹50,000/₹50,000.01,
  velocity counts and window edges, ₹500 total, account age 89/90, merchant cooldown 89/90, daily budget,
  merchant guard 20/21, repeat disputer, confidence 0.90/0.8999, signals).

## Sprint 1 (in progress)
### Step 1: Repo scaffold
- Monorepo layout: `apps/web`, `services/{api,rules,payments,agent,mocks}`, `data/seed`, `tests`, `scripts`.
- One Python 3.12 virtual environment at the repo root (`.venv`); all Python code installs as one package.
- PowerShell scripts: `setup`, `seed`, `up`, `down`, `test`, `lint`.
- `.env.example` (SQLite `DATABASE_URL`, `DEMO_TODAY=2026-11-06`), `.gitignore`.
- API and mocks start with `/health` endpoints.

### Step 2: Data model
- SQLAlchemy models in `services/api/models.py`: Member, Instrument, Merchant, Transaction, Dispute, AuditEvent.
  Money is stored as integer paise. Fixed vocabularies (instrument type, case state, reason code...) are text columns
  with CHECK constraints, so the same schema works on SQLite and Postgres.
- Alembic set up (`alembic.ini`, `services/api/migrations`); migration `0001` creates the schema.
  `.\scripts\seed.ps1` applies it to `data/disputeiq.db`.
- Append-only audit log, guarded twice: database triggers reject UPDATE/DELETE (SQLite now, Postgres version ready),
  and a session hook rejects edits/deletes in Python. Write events only through `services/api/audit.record_event`.
- Card numbers: an instrument's `masked_id` may hold at most 4 digits; full or spaced card numbers are rejected.
- Relative SQLite paths in `DATABASE_URL` resolve from the repo root, so scripts work from any folder.
- Tests: 20 new (schema, round trip, constraints, masking, audit immutability via ORM, bulk and raw SQL).

### Step 3: Synthetic seed data
- `data/seed`: 3 synthetic members (Rahul M., Priya S., Arjun K.), 7 instruments, 22 merchants, 500 transactions
  over 90 days (9 Aug – 6 Nov 2026), fixed random seed so every run produces identical data.
- Rahul's six mockup rows are exact: Swiggy ₹486 UPI, BigBasket ₹2,340 credit, Uber ₹312 UPI, Myntra ₹1,899
  credit (refunded 4 Nov), Amazon.in ₹10,000 debit (cancelled, refund pending), Airtel ₹299 UPI with open
  dispute `DSP-2026-001042` (and its audit event).
- Mix: 458 settled, 32 refunded, 5 refund pending, 4 card authorisations not yet settled, 1 failed UPI.
- Arjun's account is under 90 days old, for the account-age rule later.
- `.\scripts\seed.ps1` is idempotent: rows have fixed ids and are upserted; the audit event is inserted only once.
- Open placeholder: the open dispute's TAT due date (28 Nov) until TAT config arrives.
- Not yet: the 60 labelled historical cases (agent evals, later sprint).
- Tests: 10 new (determinism, idempotency, mockup rows, date window, masking, unique 12-digit RRN/UTR).

### Step 4: Mock bank systems
- `GET /card-ledger/transactions?member_id=` (port 8100): credit and debit card transactions as a card system
  reports them: masked card (last 4), network, merchant, amount in paise, 12-digit RRN, auth code, and
  authorised / cleared / settled timestamps (IST). Not-yet-settled card payments have no cleared/settled time.
- `GET /cbs/transactions?member_id=`: UPI debits from core banking: payer and payee UPI IDs, 12-digit UTR,
  SUCCESS / FAILED / PENDING, failure reason, initiated / completed timestamps.
- Times are derived from the transaction id, so responses are identical on every call. Newest first; 404 for
  an unknown member.
- Test fixtures: one seeded database shared by read-only tests (reused by the API in step 5).
- Tests: 12 new (shapes, ordering, timestamp order, masking, failures, 404/422, both systems cover all 500 rows).

### Step 5: Transactions API
- `GET /members/{id}/transactions`: credit card, debit card and UPI merged, newest first. Filter `instrument=`,
  search `q=` (merchant name, case-insensitive, or amount such as `486`, `₹2,340`, `10,000.00`), cursor
  pagination (`cursor=`, `limit=` 1–100, default 20). 404 for unknown members, 400/422 for bad input.
- Every item carries `dispute_eligibility`: `ELIGIBLE`, `REFUNDED` (+ date), `DISPUTE_OPEN` (+ case id),
  `TOO_OLD`, `NOT_SETTLED`, from the pure function `services/rules/eligibility.py`.
- Dispute windows live in `services/rules/config/eligibility.yaml`: **placeholders** (cards 120 days, UPI 30)
  until the PRD values are supplied. Tests read the same file.
- "Today" comes from `DEMO_TODAY` (6 Nov 2026 for the demo).

### Step 6: Transactions screen
- Next.js 16 + TypeScript (strict) + Tailwind 4 in `apps/web`, styled with the CLAUDE.md design tokens
  (Inter / Space Grotesk, navy header, primary blue, ₹ with Indian grouping).
- `/app/transactions`: header with search, filter chips (All, Credit card, Debit card, UPI), rows with merchant
  initial, date · instrument, amount and the right-side action; "Show more" paging; bottom nav
  (Home, Cards, Transactions, Disputes).
- Dispute → `/app/disputes/new?txn=<id>` (placeholder); Dispute open → `/app/disputes/<case id>` (placeholder).
- Accessibility: real links and buttons, labelled search, `aria-pressed` chips, ≥ 44 px targets, skip link.

### Step 7: Tests and docs
- Playwright test (`apps/web/e2e`): loads the list, checks the mockup rows, filters to UPI, taps Dispute and
  lands on the placeholder. Also saves `docs/screenshots/transactions.png`.
- `.\scripts\test.ps1` seeds the database, runs pytest, then Playwright. Scripts find Node even in a
  PowerShell window opened before Node was installed.
- README updated with what works and a screenshot.
