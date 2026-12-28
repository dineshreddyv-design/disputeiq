# DisputeIQ

Agentic transaction dispute management for an Indian retail bank (portfolio project).
Members dispute credit card, debit card and UPI transactions from one list; AI agents investigate and recommend;
deterministic rules decide tiers and are the only thing that moves money. **All bank systems are mocks and all data is synthetic.**

See `CLAUDE.md` for the rules of the project and `docs/sprints/` for sprint scope.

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
.\scripts\up.ps1        # starts api, mocks, payments, the case worker and web
.\scripts\down.ps1      # stops them
.\scripts\test.ps1      # runs all tests
.\scripts\lint.ps1      # style checks
```

| Service | URL |
|---|---|
| Web app | http://localhost:3000/app/transactions |
| API docs | http://localhost:8000/docs |
| Mock bank systems | http://localhost:8100/docs |
| Payments | http://localhost:8200/docs |

## Layout
```
apps/web            Next.js customer / reviewer / ops UI
services/api        FastAPI + SQLAlchemy + Alembic (SQLite locally)
services/rules      Pure-Python rules, YAML thresholds in services/rules/config
services/payments   The only writer to the mock ledgers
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
  (**placeholder values** until the PRD numbers arrive).
- **Mock bank systems**: card ledger and core banking (UPI) at http://localhost:8100/docs.
- **Database**: SQLite with an append-only audit log; 500 synthetic transactions for 3 members.

![Transactions screen](docs/screenshots/transactions.png)

The demo pins "today" to 6 Nov 2026 (`DEMO_TODAY` in `.env`) so the list looks like the mockup.

## Sprint 2 so far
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
The browser tests use their own throwaway database (`data/e2e.db`), so `.\scripts\test.ps1` never adds
test cases to the demo data.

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

See `docs/CHANGELOG.md` for details.
