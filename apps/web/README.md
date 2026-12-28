# web

Next.js (App Router) + TypeScript + Tailwind. Customer pages under `/app`.

- `app/app/transactions`: the Transactions screen (`components/TransactionsScreen.tsx`).
- `app/app/disputes/new`, `app/app/disputes/[caseId]`: placeholders until Sprint 2.
- `lib/api.ts`: API client (`NEXT_PUBLIC_API_URL`, default http://localhost:8000; demo member 1).
- `e2e/`: Playwright test. Run all tests with `.\scripts\test.ps1` from the repo root.

Start everything with `.\scripts\up.ps1` from the repo root, then open http://localhost:3000/app/transactions.
