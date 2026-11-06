# Changelog

## Sprint 1 (in progress)
### Step 1: Repo scaffold
- Monorepo layout: `apps/web`, `services/{api,rules,payments,agent,mocks}`, `data/seed`, `tests`, `scripts`.
- One Python 3.12 virtual environment at the repo root (`.venv`); all Python code installs as one package.
- PowerShell scripts: `setup`, `seed`, `up`, `down`, `test`, `lint`.
- `.env.example` (SQLite `DATABASE_URL`, `DEMO_TODAY=2026-11-06`), `.gitignore`.
- API and mocks start with `/health` endpoints.
