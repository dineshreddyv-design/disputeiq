# seed

Synthetic data only: no real people, card numbers or accounts. Merchant names are familiar Indian brands,
used only as labels in this mocked demo.

- `catalog.py`: the fixed cast: 3 members, their instruments (cards masked to last 4), 22 merchants,
  and the demo anchor date (6 Nov 2026).
- `generate.py`: builds ~500 transactions over 90 days with a fixed random seed, plus the six rows the
  Transactions mockup shows for Rahul M. and his one open dispute (Airtel ₹299).
- `load.py`: writes it to the database. Safe to run repeatedly (`.\scripts\seed.ps1`).

| Member | Instruments | Notes |
|---|---|---|
| Rahul M. | Credit ••8812, Debit ••4417, UPI | Demo member, matches the mockup |
| Priya S. | Credit ••3056, UPI | |
| Arjun K. | Debit ••7391, UPI | Account opened 20 Sep 2026 (< 90 days old) |

Not yet: the 60 labelled historical cases (needed for the agent evals in a later sprint).
