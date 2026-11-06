# Changelog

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
