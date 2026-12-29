# Sprint 3 plan: late cases, merchant contact and AI accuracy

Status: **approved by the product owner on 29 Dec 2026.** Progress is recorded in `docs/CHANGELOG.md`.
Read `CLAUDE.md` and `docs/PRD.md` first.

## Goal
1. A customer whose failed payment is resolved late is paid compensation without asking.
2. "Not received" and "charged after cancelling" cases can be settled when the merchant confirms the problem.
3. We know how often the AI is right, measured on 60 labelled cases.

## Decisions (agreed 29 Dec 2026)

| # | Question | Decision |
|---|---|---|
| 1 | When is late compensation paid? | Once, in full, when the late case is approved. This keeps "one credit per case and type" |
| 2 | What if the late case is declined or withdrawn? | No compensation |
| 3 | How much can be paid without a person? | Up to ₹3,000 a case (30 late days) and ₹50,000 a day in total. Above ₹3,000, one analyst approves it; if the daily total is used up, it is paid the next day |
| 4 | How long do we wait for a merchant? | 3 days, then a follow-up, at most 2 follow-ups. After that an analyst decides |
| 5 | What if the merchant says it will refund the customer itself? | An analyst decides, so the customer isn't paid twice |

## Steps
Build in this order. After each step, run its tests and report what changed.

### Step 1: Late-case compensation
- Settings: a new `compensation.yaml` with ₹100 a day, the reason it applies to (`FAILED_TXN`) and the limits above.
- Rule: a pure function works out late days (approval date minus resolve-by date) and the amount.
- Payments: turn on `TAT_COMPENSATION`. It needs its own limit, because today's rule caps all credits at the disputed
  amount. The refund itself keeps that cap, and compensation must not use it up.
- Hourly job: marks newly late cases once in the audit log, and requests compensation for late cases that were
  approved. Running it twice, or after a crash, pays once.
- Screens: "late" and compensation on Track case, the analyst view and the ops dashboard.
- Demo: one seeded failed payment that is already late, because the demo date is fixed.
- Tests: 0, 1, 30 and 31 late days; daily total at and over the limit; declined and withdrawn; retry; two jobs at
  once; refund plus compensation; other reasons get nothing.

### Step 2: Better labels (classifier version 2)
- Add the missing "charged after cancelling" category. Without it, those cases always go to a person.
- Detect complaint, vulnerability, legal or media, and Ombudsman mentions. The tier rules already handle them.
- These labels can only send a case to a person, never towards an automatic credit.
- Keep `classify_v1.md`; add `classify_v2.md`.

### Step 3: Mock merchant inbox
- New mock service with scripted replies: confirms, denies with proof, will refund directly, unclear, no reply, and
  one that tries to instruct the AI.
- A table for messages, linked to the case, so a reply can't be attached to another case.

### Step 4: Merchant contact
- Applies to `NOT_RECEIVED` and `RECURRING_AFTER_CANCEL` in Tier 1. The case moves to `AWAITING_MERCHANT`.
- Messages come from templates and carry no customer free text or personal details.
- Claude only sorts the reply into a fixed list. Rules decide what happens next:

| Merchant reply | Next step |
|---|---|
| Confirms the problem and accepts the charge back | Evidence complete; the agent may approve within Tier 1 limits |
| Denies it, or sends proof | Analyst |
| Will refund the customer directly | Analyst |
| Unclear, or the AI is unsure | One follow-up if any remain, otherwise analyst |
| No reply after the follow-ups | Analyst |

- Payments rebuilds the evidence from the audit log, as it does today, and re-checks every rule.
- Count each case's outside calls and stop at 25; the case then goes to an analyst.
- Screens: "waiting for the merchant" on Track case; the message thread on the analyst view.
- Tests: every row above, follow-up limit, call limit, a manipulative reply, a late reply after a decision, a
  withdrawal while waiting, and the inbox being down.

### Step 5: AI accuracy test
- 60 synthetic labelled cases in `data/seed`: all five reasons, fraud-like, unclear, sensitive and manipulative
  text. Each has the right label and whether automatic approval is acceptable.
- Split: 40 for improving the prompts, 20 kept aside for the final score.
- The report shows label accuracy by reason, wrong automatic approvals, cases sent to people, and how accuracy
  changes with confidence.
- It runs as a separate command on a throwaway database with a few calls at a time, stops cleanly at the Claude plan
  limit and can resume. It is not part of `test.ps1`.
- If a target is missed, report it. Do not relabel cases or lower the target to pass.

### Step 6: Full test and documents
- Browser tests: a late case shows compensation; a merchant-confirmed case is credited; a merchant denial reaches
  the analyst queue.
- Update README, screenshots, the demo script, `docs/PRD.md` status and `docs/CHANGELOG.md`.

## Done when
- The demo shows one late case compensated and one merchant-confirmed case credited, with no one stepping in.
- `.\scripts\test.ps1` passes.
- The accuracy report is saved, with 0 wrong automatic approvals and at least 90% correct labels on the 20 held-back
  cases, or the shortfall is explained.
- No new packages, paid API calls or changes to the non-negotiable rules.

## Not in Sprint 3
Real login, card network and NPCI contact, reopening cases, moving to Postgres, and starting the clock from the
payment date.

## Main risks
| Risk | Protection |
|---|---|
| Compensation paid twice | One key per case, checked in payments and again in the ledger |
| Bank and merchant both refund | "Will refund directly" always goes to an analyst |
| A merchant reply manipulates the AI | Fixed answer list; rules and payments decide |
| Demo date is fixed, so nothing becomes late | A seeded late case; tests supply their own dates |
