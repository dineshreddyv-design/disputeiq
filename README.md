# DisputeIQ

Agentic transaction dispute management for an Indian retail bank (portfolio project).
Members dispute credit card, debit card and UPI transactions from one list; AI agents investigate and recommend;
deterministic rules decide tiers and are the only thing that moves money. **All bank systems are mocks and all data is synthetic.**

See `docs/PRD.md` for the product, `CLAUDE.md` for the rules of the project and `docs/sprints/` for sprint scope.

## Prerequisites (Windows)
- Python 3.12 (`py -3.12 --version`)
- Node.js LTS, 22 or newer (`node --version`)
- Git

## Run it
Open PowerShell in this folder:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned   # one time only, allows the scripts to run
.\scripts\setup.ps1     # one time: installs everything
.\scripts\seed.ps1      # builds the local database with synthetic data
.\scripts\up.ps1        # starts api, mocks, payments, the case worker, the deadline check and web
.\scripts\down.ps1      # stops them
.\scripts\test.ps1      # runs all tests
.\scripts\lint.ps1      # style checks
```

| Service | URL |
|---|---|
| Web app (demo sign-in) | http://localhost:3000 |
| Customer app | http://localhost:3000/app/transactions |
| Analyst workbench | http://localhost:3000/review |
| Ops dashboard | http://localhost:3000/ops |
| API docs | http://localhost:8000/docs |
| Mock bank systems | http://localhost:8100/docs |
| Payments | http://localhost:8200/docs |

## Layout
```
apps/web            Next.js customer / reviewer / ops UI
services/api        FastAPI + SQLAlchemy + Alembic (SQLite locally)
services/rules      Pure-Python rules, YAML thresholds in services/rules/config
services/payments   The only writer to the mock ledgers
services/scheduler  Hourly check for late cases and compensation
services/agent      Claude tool-use agents (later sprint)
services/mocks      Mock card-ledger, CBS, UDIR, card network, merchant inbox
data/seed           Synthetic seed data
tests               pytest suites
scripts             PowerShell scripts
```

## What works (Sprint 1)
- **Transactions screen** (`/app/transactions`): Rahul M.'s credit card, debit card and UPI transactions in one
  list, newest first, with search (merchant or amount), filter chips and "Show more" paging.
  Each row shows what the member can do: **Dispute** (opens the dispute form), **Refunded <date>**,
  **Dispute open** (links to the case), *Pending* (not settled yet) or *Past window* (too old).
- **API** `GET /members/{id}/transactions?instrument=&q=&cursor=&limit=`, with dispute eligibility decided by
  `services/rules/eligibility.py` using windows from `services/rules/config/eligibility.yaml`
  (cards 120 days, UPI 30 days).
- **Mock bank systems**: card ledger and core banking (UPI) at http://localhost:8100/docs.
- **Database**: SQLite with an append-only audit log; 500 synthetic transactions for 3 members.

![Transactions screen](docs/screenshots/transactions.png)

The demo pins "today" to 6 Nov 2026 (`DEMO_TODAY` in `.env`) so the list looks like the mockup.

## What works (Sprint 2)
### Customer screens
- **File a dispute** (`/app/disputes/new?txn=`, from a row's **Dispute** button): pick a reason in plain words,
  describe what happened, optionally dispute only part of a wrong amount, attach up to 3 receipts or
  screenshots (PDF, PNG or JPEG, 5 MB each), review, submit. A double tap or retry never files twice.
- **Track case** (`/app/disputes/<case id>`): case number, resolve-by date, a plain-words timeline, any
  credit posted, and **Withdraw** while the case is open. The page updates by itself while the case moves.
- **My disputes** (`/app/disputes`): open and closed cases with status chips.

| File a dispute | Track case | My disputes |
|---|---|---|
| ![File a dispute](docs/screenshots/file-dispute-review.png) | ![Track case](docs/screenshots/track-case.png) | ![My disputes](docs/screenshots/my-disputes.png) |

Form limits (description length, file count, size and types) live in `services/rules/config/disputes.yaml`.
The browser tests use their own throwaway database (`data/e2e.db`) with their own API, payments, mock
bank systems and worker (a scripted stand-in replaces Claude, so tests make no model calls). Running
`.\scripts\test.ps1` never adds test cases to the demo data.

### Bank workbench
Open http://localhost:3000 and pick a person (demo sign-in only: Customer, Analyst, Second analyst, Ops).
- **Case queue** (`/review`): Needs decision / Awaiting customer / All open / All, filters for tier, reason,
  instrument and due date; earliest due date first, so past-due cases lead.
- **Analyst case view** (`/review/<case id>`): transaction facts, member history, what the member wrote and
  their files (download, audited), the classifier's label and confidence, the rule decisions, and the full
  audit trail. Actions: **approve** (payments credits, after re-checking the rules), **decline** with a
  reason the customer sees, **ask the customer** (templates only, at most 2 times). Tier 3 cases and
  amounts above ₹50,000 need **two analysts**: one proposes, a different one confirms or sends it back.
- **Ops dashboard** (`/ops`): open, past-due and due-soon cases, the human queue, today's instant-credit
  budget, merchants paused by the merchant guard, cases by tier and status, the auto-resolution switch.
- The customer sees the bank's question on Track case and can reply (with files); a declined case shows why.

| Case queue | Analyst case view |
|---|---|
| ![Case queue](docs/screenshots/review-queue.png) | ![Analyst case view](docs/screenshots/analyst-case.png) |

| Ops dashboard | Customer asked for information |
|---|---|
| ![Ops dashboard](docs/screenshots/ops-dashboard.png) | ![Information request](docs/screenshots/info-request.png) |

Staff names, decline reasons and message templates live in `services/rules/config/review.yaml`.

### Back end
- **Cases**: file, list, view and withdraw a dispute (`/members/{id}/disputes`), one state machine for every
  status change, a due date from `tat.yaml`, every step in the audit log.
- **Tier rules**: `services/rules/tiering.py`, thresholds in `services/rules/config/tiers.yaml`.
- **Payments** (http://localhost:8200/docs): `POST /credits` re-checks the rules and posts to the mock card
  ledger or core banking. One credit per case and type, so retries never pay twice; refused requests
  post nothing. Tier 3 approvals need two different analysts.
- **Automatic resolution**: a background worker picks up each new dispute. Claude labels it, the rules pick
  the tier: ₹100-or-less cases that pass every check are credited instantly; Tier 1 cases are approved by
  the agent only when the bank systems back the member up; everything else goes to the analyst queue.
  Switch it off in `services/rules/config/automation.yaml`. Demo: file Rahul's ₹99 Zepto payment (failed UPI).

### Demo script (about 5 minutes)
1. `.\scripts\up.ps1`, open http://localhost:3000 and pick **Customer**.
2. Dispute **Zepto ₹99** (failed UPI): reason "Payment failed but money was taken". Watch it credit itself.
3. Dispute **Croma ₹30,000** (didn't receive it). It goes to the analyst queue (Tier 2).
4. Back on http://localhost:3000, pick **Analyst**, open the Croma case and approve it. As the customer,
   Track case now shows the ₹30,000 credit.
5. Pick **Ops** to see the numbers move.

Note: the repeat-disputer rule (3 earlier disputes in 90 days) moves later cases to
Tier 3 (two analysts). Rahul reaches it by his 4th dispute in a demo, which shows the maker-checker flow:
propose as **Analyst**, confirm as **Second analyst**.

To start the demo from scratch: `.\scripts\down.ps1`, delete `data\disputeiq.db`, then
`.\scripts\seed.ps1` and `.\scripts\up.ps1`.

## What works (Sprint 3, in progress)
### Step 1: late-case compensation
- When a failed-payment case is approved after its resolve-by date, the customer gets **₹100 for each late day**,
  on top of the refund and without asking. It is paid once, up to the day the refund was posted.
- An hourly check (`services/scheduler/tat_job.py`, started by `up.ps1`) marks late cases in the audit log and asks
  payments for the money. Declined and withdrawn cases get nothing.
- Up to ₹3,000 a case and ₹50,000 a day are automatic. Above ₹3,000, or with automatic resolution off, an analyst
  approves it. Settings: `services/rules/config/compensation.yaml`.
- Where to see it: Track case, the analyst case view, the **Compensation to approve** queue and the ops dashboard.

| Customer: late case | Analyst: compensation to approve |
|---|---|
| ![Late case](docs/screenshots/late-compensation.png) | ![Compensation](docs/screenshots/compensation-approval.png) |

**Try it:** run `.\scripts\seed.ps1` once (it updates the database and adds two late cases), then
`.\scripts\up.ps1`. Pick **Second customer** (Priya) and open **IRCTC**: ₹600 was paid automatically. Then pick
**Analyst**, open **Compensation to approve** and approve ₹3,500 on her Flipkart case. To run the check straight
away instead of waiting for the hour: `.\.venv\Scripts\python -m services.scheduler.tat_job --once`.

### Step 2: better labels
- The AI now recognises "charged after cancelling", and spots complaints, vulnerable customers, legal or media
  threats and Ombudsman mentions. Those cases always go to a person, however small the amount.
- Where to see it: the analyst case view shows "Handle with care" under the classifier's reason.

### Not in Sprint 2
Merchant contact (not-received and recurring-after-cancel cases go to a human), the 60 labelled historical cases for agent evals, real login. All but real login are in
the [Sprint 3 plan](docs/sprints/SPRINT-3-PLAN.md).

See `docs/CHANGELOG.md` for details.
