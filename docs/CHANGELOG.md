# Changelog

## Sprint 3 (in progress)
### Step 1: Late-case compensation
- `services/rules/compensation.py` (pure) and `services/rules/config/compensation.yaml`: ₹100 a late day for
  `FAILED_TXN`; automatic up to ₹3,000 a case and ₹50,000 a day.
- Payments: `TAT_COMPENSATION` is on. Payments works out the amount itself and refuses any other. Only the deadline
  job, or an analyst, may ask. It has its own daily total, is paid once per payment, and is kept out of the refund cap
  and out of `credited_amount_paise`.
- `services/scheduler/tat_job.py`: hourly; `--once` for one round. Retries after a minute if payments is unreachable.
  Audit events: `TAT_BREACHED`, `COMPENSATION_NEEDS_APPROVAL` (each once per case).
- Workbench: `POST /review/cases/{id}/approve-compensation`, a "Compensation to approve" queue, ops figures.
- Customer: Track case says when a case is late and what compensation is due or paid. New demo sign-in: Priya S.
- Migration `0007`: `credits.posted_on` (late days are counted to it), `auto_credit_budget_days.compensation_used_paise`.
- Fix: approvals were slow because each one reloaded the computer's certificates (4-5 s each time on the dev machine).
  `services/http.py` skips that for plain `http://` addresses; `https://` is still fully checked.
- `data/seed/demo_late_cases.py`: two late cases for Priya, only ever added, never overwritten.

### Step 2: Better labels (classifier version 2)
- `services/agent/prompts/classify_v2.md` (v1 is kept): new category `CHARGED_AFTER_CANCEL`, which agrees with
  `RECURRING_AFTER_CANCEL`. Those cases no longer count as "classifier disagrees"; above the Tier 0 limit they
  still go to a person until the merchant can be asked (step 4).
- Effect on Tier 0: a "charged after cancelling" case of ₹100 or less can now get an instant credit, like every
  other reason, if all Tier 0 checks pass.
- The classifier also lists sensitive mentions: `COMPLAINT` and `VULNERABILITY` (Tier 2), `LEGAL_OR_MEDIA` and
  `OMBUDSMAN` (Tier 3). They can only send a case to a person. A missing or unknown value counts as a failed
  classification, so the case also goes to a person.
- Payments reads the mentions from the audit log and refuses an automatic credit on such a case, whatever its tier.
- Only the member's first description is read for mentions, not later replies to an analyst.
- Analyst case view: "Handle with care" line under the classifier's reason.
- Live check on 12 synthetic disputes (2026-12-30): 12/12 categories, 11/12 fully correct. The miss added
  `COMPLAINT` next to `OMBUDSMAN`; the case goes to two analysts either way. The check runs 4 calls at a time.

## After Sprint 2
- Dispute windows confirmed by the product owner (2026-12-29): cards 120 days, UPI 30 days. Values unchanged;
  no longer placeholders.
- Resolve-by dates confirmed (2026-12-29): 30 days for every reason except failed payments (5 days). Values unchanged.
- Added `docs/PRD.md` and the Sprint 3 plan, `docs/sprints/SPRINT-3-PLAN.md`.

## Sprint 2 (complete)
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

### Step 3: Payments service
- `services/payments`: `request_credit` is the only way money reaches a member; `POST /credits` on port 8200
  (always 200 with `outcome` POSTED / PENDING / REFUSED). `up.ps1` starts it.
- Checks are pure functions in `services/rules/credits.py`, thresholds from `tiers.yaml`:
  - `INSTANT`: rules only, Tier 0 case in `TRIAGED`; every Tier 0 rule re-run on today's numbers.
  - `DISPUTE_APPROVED` by the agent: Tier 1 case in `DECISION_PENDING`, and `agent_may_resolve` must still
    say Tier 1 (approve, confidence, evidence, amount, merchant guard, signals).
  - `DISPUTE_APPROVED` by humans: `DECISION_PENDING`; two different analysts for Tier 3 or above the Tier 2
    limit (maker-checker), otherwise one.
  - `TAT_COMPENSATION`: defined, refused until the TAT job is built.
  - Never more in total than the disputed amount.
- Idempotency: key `<case_id>:<credit_type>`, unique in `credits` and again in the mock ledger. A lost ledger
  answer leaves the credit `PENDING`; the retry finishes it without a second posting. Refusals are only
  audited, so they never block a later valid credit.
- Daily budget: `auto_credit_budget_days`, taken by one conditional UPDATE, so it can't be overspent.
- Mock ledgers: `POST /card-ledger/credits` (cards) and `POST /cbs/credits` (UPI); a repeated key returns the
  original posting (200), a reused key for another credit is 409.
- `services/api/cases/facts.py`: gathers the tier rules' inputs from the database (shared with triage in step 4).
- Migration `0003`: `credits`, `auto_credit_budget_days`, `mock_ledger_postings`, `disputes.submitted_on`
  (the business date a case was filed, used for daily counts; existing cases backfilled).
- Audit events: `CREDIT_REQUESTED`, `CREDIT_POSTED`, `CREDIT_REFUSED`, `CREDIT_POST_FAILED`,
  `CREDIT_REQUEST_REPEATED`.
- Tests: 89 new: credit rules (52), payments end to end (29) (retries, lost ledger answers, racing duplicates,
  every refusal posts nothing, daily budget, velocity, repeat disputer, maker-checker, HTTP), mock ledgers (8).

### Step 4: Automatic resolution
- `services/agent/pipeline.py`: after a member files, the case is classified (prompt `classify_v1`), the
  rules pick the tier, and then:
  - Tier 0: payments credits instantly -> `APPROVED`.
  - Tier 1: `INVESTIGATING` -> evidence check -> `DECISION_PENDING` -> if the agent may resolve, payments
    credits (and re-checks every rule) -> `APPROVED`; otherwise the case waits for a human.
  - Tier 2 / 3, classifier failure, switch OFF: `DECISION_PENDING` (human queue). Nothing is ever declined.
- The classifier's label can only send a case *to* a human: FRAUD -> Tier 3 (suspected fraud); a label
  that disagrees with the member's chosen reason -> Tier 2 (conflicting evidence). The model does not see
  the member's chosen reason. Rules in `services/rules/routing.py`.
- `services/agent/evidence.py`: Tier 1 evidence from the mock ledgers only: failed payment, duplicate
  charge (and the twin not disputed too), refund pending at the merchant. Not-received and
  recurring-after-cancel need the merchant (later sprint), so they go to a human.
- `services/rules/config/automation.yaml`: the auto-resolution ON/OFF switch, which classifier category
  agrees with which reason code, worker timing.
- `services/agent/worker.py`: background worker (`up.ps1` starts it; `--once` for one round). Picks up new
  cases and finishes any it left half way; pauses when the Claude plan limit is reached; leaves a case
  for the next round if payments or the bank systems are unreachable.
- Seed: 4 demo rows for Rahul (dated before the mockup rows): Zepto ₹99 failed UPI (Tier 0), two identical
  Netflix ₹649 charges (Tier 1), Croma ₹30,000 (Tier 2). 504 transactions in total.
- Fix: the repeat-disputer rule now counts only disputes filed *before* the case being checked.
- Audit events: `CASE_CLASSIFIED` (with prompt version), `CLASSIFICATION_FAILED`, `TIER_DECIDED`,
  `EVIDENCE_CHECKED`, `AGENT_RECOMMENDED_APPROVE`, `ROUTED_TO_HUMAN`, plus the payments events.
- Live check (real Claude, scratch database): Rahul's ₹99 Zepto dispute went SUBMITTED -> APPROVED with
  ₹99 credited, in about 12 seconds.
- Tests: 21 new pipeline tests with a fake classifier (each tier, duplicate pair, low confidence, no evidence,
  disagreement, fraud, model failure, usage limit, switch off, ledger/payments/mocks down then the worker
  finishes, never credits twice, card numbers masked for the model, nothing ever declined).

### Step 5: Customer screens
- **File a dispute** (`/app/disputes/new?txn=`): transaction summary, then 3 steps: reason (plain-language
  labels for the 5 MVP codes), details (description, optional part amount for "charged twice or the wrong
  amount", up to 3 files), review and submit. Errors are shown next to the field; one idempotency key per
  filing, so a retry after a network error returns the same case. A payment that can't be disputed says why
  (and links to its open case).
- **Track case** (`/app/disputes/[caseId]`): case number, "resolve by" date, a timeline in plain words
  (states and posted credits, India time), outcome, what the member told us, and Withdraw with an in-page
  confirm. Re-checks every 2 s while the case is being processed automatically, every 15 s while a person
  works on it, and stops once it is closed.
- **My disputes** (`/app/disputes`): Open and Closed groups with status chips (In progress, Action needed,
  Approved, Declined, Withdrawn, Closed).
- API: `GET /members/{id}/transactions/{txn_id}` (one transaction with its eligibility); `GET /dispute-form`
  (form limits from config); submit takes optional `attachments` (base64); case details now include
  `credits` and `attachments`. Times are always returned in UTC (SQLite had dropped the zone).
- Attachments (`services/api/cases/attachments.py`): the type is detected from the file's first bytes (PDF,
  PNG, JPEG), not the name; names are stripped of folder paths and card numbers; size and count limits from
  `services/rules/config/disputes.yaml`; a refused file files nothing. The audit log records name, type,
  size and SHA-256, never the file. Description length limits moved from code into the same config.
- Migration `0004`: `attachments` table.
- Browser tests now run against their own API (port 8001) and a fresh throwaway database (`data/e2e.db`,
  `tests/e2e_server.py`), so filing disputes in tests never touches the demo data.
- Tests: 19 new pytest (attachments: types, size and count limits at the edge, bad and empty files, masking;
  description limits; form settings; single transaction; credits on a case). Playwright: file a dispute with
  a receipt and a refused file, track it, see it in My disputes and from the transactions list, withdraw it;
  an already-disputed payment links to its case.

### Step 6: Bank workbench
- **Demo sign-in** (`/`): Customer, Analyst, Second analyst or Ops. Staff come from
  `services/rules/config/review.yaml`; the app sends the chosen person in `X-Demo-Staff` and the API checks
  it (401 unknown, 403 wrong role). No real login in the MVP.
- **Case queue** (`/review`, `GET /review/cases`): views and filters (state, open only, tier, reason,
  instrument, past due / due in 2 days), earliest due date first, "awaiting 2nd analyst" marker.
- **Analyst case view** (`/review/[caseId]`, `GET /review/cases/{id}`): transaction (RRN/UTR, status,
  refund), member (account age, disputes in 90 days, fraud flag), description and attachments, classifier
  label/confidence/prompt version, bank-records check, rule decisions with plain-word reasons, full audit
  trail, credits, and what this analyst may do now (and why not).
- **Decisions** (`services/api/review/service.py`): `POST .../decide` (approve or decline with a reason),
  `.../confirm` and `.../send-back` (maker-checker), `.../request-info` (templates only, max 2 per case).
  - Only cases in `DECISION_PENDING` with no automatic credit in flight can be decided.
  - Approve calls payments over HTTP (`services/payments/client.py`, now shared with the pipeline); the
    case becomes `APPROVED` only after payments posts. Refused: case unchanged (409). Ledger not
    confirmed: approve again to finish, never paid twice. Payments down: 503, nothing changes.
  - Maker-checker for Tier 3 or above the Tier 2 limit, approve and decline alike: the first analyst's
    decision is stored as a proposal (migration `0005`, `decision_proposals`); a different analyst confirms
    or sends it back. Payments itself still refuses a lone Tier 3 approval.
  - Analyst notes are masked. Audit events: `APPROVAL_PROPOSED`, `DECLINE_PROPOSED`,
    `PROPOSAL_SENT_BACK`, `CASE_DECIDED` (with every approver), `INFO_REQUESTED`, `ATTACHMENT_VIEWED`.
- **Attachments for staff**: `GET /review/cases/{id}/attachments/{n}` downloads the file (never inline,
  `nosniff`) and audits who looked.
- **Customer side**: Track case shows the bank's question with a reply box (text and files,
  `POST /members/{id}/disputes/{case}/reply` -> back to `DECISION_PENDING`, `CUSTOMER_REPLIED` audited and
  masked; the reply is data only) and, when declined, the reason in plain words.
- **Ops dashboard** (`/ops`, `GET /ops/summary`): open, past due, due in 2 days, needing a decision,
  awaiting 2nd analyst, awaiting customer; instant-credit budget used today (meter); merchants paused by the
  merchant guard; open cases by tier and all cases by status (labelled single-hue bars); auto-resolution
  switch (read-only). Refreshes every 15 s.
- API errors from `CaseError` now return `{code, message}` everywhere (one exception handler).
- Browser tests: the test server now also runs payments (8201), the mock bank systems (8101) and the worker
  with a scripted classifier, on the throwaway database. A test-only copy of the rules raises the
  repeat-disputer limit, because every test files as the same member (`RULES_CONFIG_DIR`, tests only).
  The workbench is tested at laptop size.
- Tests: 29 new pytest (sign-in and roles, queue filters and order, case view, approve, approve twice,
  decline reasons, refused / pending / unreachable payments, maker-checker approve and decline, send back,
  one proposal at a time, payments refusing a lone Tier 3 approval, info requests and limits, customer
  reply with an injection attempt, automatic credit in flight, attachment download, ops summary and
  merchant guard). Playwright: ₹99 auto-credit; ₹30,000 case approved by an analyst and seen by the
  customer; Tier 3 maker-checker; ask the customer, reply, decline with reason; ops dashboard and sign-in.

### Step 7: Tests and docs
- The two end-to-end browser flows from the sprint plan pass on the throwaway test stack: a ₹99 dispute
  credited automatically, and a ₹30,000 dispute decided by an analyst with the credit shown back to the
  customer. Plus maker-checker, ask-the-customer and ops dashboard flows (8 Playwright tests in all).
- `.\scripts\test.ps1`: 504 pytest + 8 Playwright, all passing.
- README: Sprint 2 screens, a 5-minute demo script, the remaining placeholders and what is not in Sprint 2.
- `up.ps1` now points to the demo sign-in page (http://localhost:3000).
- Decision recorded: the placeholder repeat-disputer rule stays as it is until the PRD value arrives.

### Code review fixes
Eight issues from a code review, each with a test (518 pytest + 8 Playwright, all passing).
- **One active dispute per payment, enforced by the database** (migration `0006`,
  `disputes.active_transaction_id`, unique; NULL once a case is closed or withdrawn). Two tabs filing
  at once: the second gets the normal "already disputed" answer.
- **Case numbers**: if two submits take the same number, the loser retries with the next one (no 500).
- **One money decision per member at a time** (`services/api/locks.py`): payments, withdrawals and
  analyst declines take the same member lock, so velocity limits hold under concurrent requests and a
  withdrawal can't slip in while a credit starts.
- **No withdrawing once money is moving** on a case (`CREDIT_IN_PROGRESS`), and credits are capped per
  payment across every dispute about it, so withdraw-and-refile can never pay twice.
- **The automatic process keeps its case**: analysts can't decide a case while the agent is asking
  payments (Tier 1 in `DECISION_PENDING`) or once a rules/agent credit exists; the worker retries the
  agent's request if payments was down.
- **No decline over an approval still being credited**: while an analyst's credit is `PENDING`,
  decline, confirm-decline and ask-the-customer are refused; approving again finishes it.
- **Model confidence can't approve on its own**: Tier 1 confidence is the classifier's confidence
  capped by the bank records (0 without them), and payments rebuilds the agent's recommendation from
  the audit log, ignoring what the caller sends.
- **Two analysts proposing at once**: the second gets "a decision is already waiting" (409), not a 500.

## Sprint 1 (complete)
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
