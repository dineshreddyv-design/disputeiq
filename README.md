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
.\scripts\up.ps1        # starts api, mocks and web in separate windows
.\scripts\down.ps1      # stops them
.\scripts\test.ps1      # runs all tests
.\scripts\lint.ps1      # style checks
```

| Service | URL |
|---|---|
| Web app | http://localhost:3000/app/transactions |
| API docs | http://localhost:8000/docs |
| Mock bank systems | http://localhost:8100/docs |

## Layout
```
apps/web            Next.js customer / reviewer / ops UI
services/api        FastAPI + SQLAlchemy + Alembic (SQLite locally)
services/rules      Pure-Python rules, YAML thresholds in services/rules/config
services/payments   The only writer to the mock ledgers (later sprint)
services/agent      Claude tool-use agents (later sprint)
services/mocks      Mock card-ledger, CBS, UDIR, card network, merchant inbox
data/seed           Synthetic seed data
tests               pytest suites
scripts             PowerShell scripts
```

## Status
Sprint 1 in progress: see `docs/CHANGELOG.md`.
