# DisputeIQ: product requirements

Status: written 29 Dec 2026 from what is built, the rules in `CLAUDE.md` and the product owner's decisions.
There was no earlier PRD. Thresholds are shown here for reading; the app uses `services/rules/config/*.yaml`.

## 1. The problem
When a payment goes wrong, a bank customer often has to explain it more than once, wait weeks and chase the bank
for updates. Bank analysts spend time on small, clear cases that the bank's own records already settle.

DisputeIQ lets a customer dispute credit card, debit card and UPI payments from one list. Clear cases are settled
quickly within fixed limits. Unclear, large or sensitive cases go to people, with the facts already gathered.

This is a portfolio project. All bank systems are mocks and all data is synthetic.

## 2. Who it is for
| Person | Needs |
|---|---|
| Customer | File in a few minutes, know the resolve-by date, see progress, get a clear reason if declined |
| Analyst | A queue ordered by due date, all the facts on one page, a safe way to approve or decline |
| Second analyst | Confirm or send back the riskiest decisions |
| Operations | See volumes, late cases, credits used today and whether automatic resolution is on |

## 3. Scope
**In:** five dispute reasons on credit card, debit card and UPI merchant payments.

| Reason code | In the customer's words |
|---|---|
| `FAILED_TXN` | Payment failed but money was taken |
| `CREDIT_NOT_PROCESSED` | The refund never arrived |
| `NOT_RECEIVED` | I paid but didn't get the item or service |
| `DUPLICATE_OR_WRONG_AMOUNT` | I was charged twice or the wrong amount |
| `RECURRING_AFTER_CANCEL` | I was charged after cancelling |

**Out:** fraud or unauthorised payments, not-as-described, cross-border, ATM, wallets, real login, real bank
connections. A dispute that looks like fraud goes to two analysts.

## 4. Rules that never change
1. Agents never post money. Only the payments service does, after checking the rules.
2. A credit is never paid twice: one key per case and credit type.
3. Agents never decline. Only people can.
4. Only the customer can start a dispute.
5. Every step is written to an audit log that cannot be edited.
6. Limits live in settings files, not in code.
7. Text from customers, files and merchants is data, never instructions.
8. No real personal data; card numbers show the last 4 digits only.

## 5. How a dispute works
1. The customer picks a payment and a reason, describes what happened and can add files.
2. Claude labels the dispute without seeing the reason the customer chose. A mismatch goes to a person.
3. Fixed rules choose the tier.
4. The case is credited, investigated or sent to an analyst.
5. The customer follows it in the app and can reply to questions or withdraw before a decision.

### Who decides
| Tier | Who | When |
|---|---|---|
| 0 | Rules only | ₹100 or less and every safety check passes |
| 1 | Agent, within limits | ₹25,000 or less, confidence 0.90 or more, complete evidence, and the outcome is approve |
| 2 | One analyst | ₹25,001 to ₹50,000, any decline, low confidence, conflicting evidence, complaint or vulnerability |
| 3 | Two analysts | Above ₹50,000, suspected fraud, repeat disputer, legal or media threat, Ombudsman |

**Tier 0 safety checks:** at most 2 instant credits in 30 days and 6 in 12 months; at most ₹500 in 12 months;
account at least 90 days old; no fraud flag; no instant credit for the same merchant in 90 days; the bank's
₹2,00,000 daily budget is not used up.

**Merchant guard:** more than 20 disputes for one merchant in a day pauses automatic credits for that merchant.

**Agent limits:** 25 tool calls per case, 2 merchant follow-ups, 2 information requests to the customer. Messages
use templates only.

### What counts as evidence for automatic approval
The customer's own words are never enough.
| Reason | Evidence | Status |
|---|---|---|
| Payment failed | The bank's record shows it failed | Built |
| Charged twice | A matching second charge that isn't also disputed | Built |
| Refund missing | A refund was started and never arrived | Built |
| Not received | The merchant confirms it | Sprint 3 |
| Charged after cancelling | The merchant confirms the cancellation date | Sprint 3 |

## 6. Numbers decided by the product owner
| Rule | Value | Decided |
|---|---|---|
| Time limit to file | Cards 120 days, UPI 30 days | 29 Dec 2026 |
| Resolve-by date, failed payments | 5 days after filing | From `CLAUDE.md` |
| Resolve-by date, all other reasons | 30 days after filing | 29 Dec 2026 |
| Repeat disputer | 3 earlier disputes in 90 days | 28 Dec 2026 |

**Late failed payments:** ₹100 for each day past the resolve-by date, paid without the customer asking, once the case
is approved. Automatic up to ₹3,000 a case and ₹50,000 a day; above ₹3,000 an analyst approves it.

These are demo values. They have not been checked against current RBI, NPCI or card network rules; a real bank
would have to do that. One known simplification: the clock starts when the customer files, not on the payment date.

## 7. Status
| Area | Status |
|---|---|
| Transactions list, filing, tracking, withdrawing, replying | Built |
| Tier rules, payments, automatic resolution | Built |
| Analyst queue, case view, two-analyst approval, ops dashboard | Built |
| Late-case compensation | Built |
| Merchant contact | Sprint 3 |
| Detecting complaints, vulnerability, legal or Ombudsman mentions | Sprint 3. The rules exist, but nothing detects these yet |
| AI accuracy test on 60 labelled cases | Sprint 3. Only 5 examples have been tested so far |
| Card network contact, reopening a case, real login | Not planned yet |

Claude is called through the Claude Code command line on a subscription, so there are no paid API calls. `CLAUDE.md`
describes the Claude API with tool use; moving to that is a later choice.

## 8. How we will judge it
Proposed targets. None has been measured yet.
| Measure | Target |
|---|---|
| Automatic approvals that should not have happened, on the 60 test cases | 0 |
| Disputes labelled correctly, on the 60 test cases | At least 90% |
| Credits paid twice | 0 |
| Cases with a complete audit trail | 100% |

Sixty synthetic cases can reveal problems but cannot prove the AI is safe for a real bank.
