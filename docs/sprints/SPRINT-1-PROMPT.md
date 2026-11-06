# Sprint 1 prompt — paste into Claude Code

Read CLAUDE.md first. We are starting DisputeIQ from an empty repo. Sprint 1 goal: a member can open the app
and see all their credit card, debit card and UPI transactions in one list, each eligible row with its own
Dispute button (the button only needs to navigate to a placeholder page this sprint).

Plan first, show me the plan, then build in this order. Stop after each numbered step, run its tests, and tell me what changed.

1. **Repo scaffold**
   - Monorepo layout from CLAUDE.md (`apps/web`, `services/{api,rules,payments,agent,mocks}`, `data/seed`, `docs`, `tests`).
   - **No Docker.** I am on Windows (PowerShell) without Docker Desktop. Use **SQLite** (file `data/disputeiq.db`)
     through SQLAlchemy so we can switch to Postgres later by changing only `DATABASE_URL`.
   - One Python virtual environment at the repo root (`.venv`) for all Python services; `npm` for `apps/web`.
   - PowerShell scripts instead of a Makefile: `scripts\setup.ps1` (create venv, pip install, npm install),
     `scripts\up.ps1` (start api, mocks and web in separate windows), `scripts\down.ps1`, `scripts\seed.ps1`,
     `scripts\test.ps1`, `scripts\lint.ps1`.
   - First check what I have installed (`python --version`, `node --version`, `git --version`) and tell me if
     anything is missing before writing code.
   - `.env.example`, `.gitignore`, `README.md` stub, `docs/CHANGELOG.md`.

2. **Data model (services/api)**
   - SQLAlchemy models + Alembic migration for: Member, Instrument (type: CREDIT_CARD | DEBIT_CARD | UPI, masked id, network),
     Transaction (instrument, merchant, amount in paise, txn_date, status, rrn_or_utr, refund_status, refunded_on),
     Merchant (name, mcc, acquirer), Dispute (case_id, txn, reason_code, tier, state, tat_due_date, amounts),
     AuditEvent (append-only).
   - A guard that blocks UPDATE/DELETE on AuditEvent (SQLite triggers + repository rule), with a test.

3. **Synthetic seed data (data/seed)**
   - 3 members; member 1 = "Rahul M." with Credit card ••8812, Debit card ••4417 and UPI.
   - ~500 transactions over 90 days across popular Indian merchants. Include for member 1:
     Swiggy ₹486 UPI (6 Nov), BigBasket ₹2,340 credit (5 Nov), Uber ₹312 UPI (4 Nov),
     Myntra ₹1,899 credit refunded 4 Nov (3 Nov), Amazon.in ₹10,000 debit cancelled with no refund (28 Oct),
     Airtel recharge ₹299 UPI with an open dispute (27 Oct).
   - Seed script is idempotent (running `.\scripts\seed.ps1` twice gives the same data).

4. **Mock bank systems (services/mocks)**
   - card-ledger and cbs mocks exposing `GET /transactions?member_id=` reading from seed data.
   - Keep the response shapes realistic (auth/clearing/settlement timestamps, RRN for cards, UTR for UPI).

5. **Transactions API (services/api)**
   - `GET /members/{id}/transactions?instrument=&q=&cursor=` — merged across instruments, newest first,
     search by merchant or amount, cursor pagination.
   - Each item returns `dispute_eligibility`: `ELIGIBLE` | `REFUNDED` (with date) | `DISPUTE_OPEN` (with case_id) |
     `TOO_OLD` | `NOT_SETTLED`, decided by a pure function in `services/rules/eligibility.py` with config-driven
     windows. Unit-test every outcome.

6. **Transactions screen (apps/web)**
   - Mobile-first page `/app/transactions` matching the "Customer · Transactions" mockup: title, search,
     filter chips (All, Credit card, Debit card, UPI), rows with merchant initial tile, date · instrument,
     amount, and a right-side action: Dispute button (ELIGIBLE), "Refunded <date>" (REFUNDED),
     "Dispute open" link (DISPUTE_OPEN). Bottom nav: Home, Cards, Transactions, Disputes.
   - Dispute button routes to `/app/disputes/new?txn=<id>` (placeholder page this sprint).
   - Accessible: real buttons/links, labels, ≥ 44 px targets.

7. **Tests and docs**
   - pytest for eligibility, API filters/search/pagination, audit-log immutability.
   - One Playwright test: load transactions, filter to UPI, tap Dispute on an eligible row, land on the placeholder.
   - Update README (run instructions + screenshot) and CHANGELOG.

Definition of done: `.\scripts\setup.ps1`, `.\scripts\seed.ps1`, then `.\scripts\up.ps1`, open the web app and see Rahul's list exactly as in
the mockup; `.\scripts\test.ps1` passes; no hard-coded thresholds; card numbers masked everywhere.
