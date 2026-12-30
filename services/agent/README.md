# agent
AI steps and automatic resolution. Prompts in `prompts/*.md` (versioned), evals in `evals/`.

- `classify.py`: labels a dispute (6 categories) with a confidence and sensitive mentions, via `claude -p` on the Claude
  subscription (no API key). Live eval: `.\.venv\Scripts\python -m services.agent.evals.run_classify`.
- `pipeline.py`: what happens after a member files a dispute: classify, the rules pick the tier, then
  Tier 0 instant credit, Tier 1 evidence check + agent approval, or the human queue. Money only moves
  through the payments service, which re-checks every rule.
- `evidence.py`: Tier 1 evidence from the mock card ledger / core banking (failed payment, duplicate
  charge, refund pending at merchant). Not-received and recurring-after-cancel need the merchant
  (later sprint), so they go to a human.
- `worker.py`: background loop (`up.ps1` starts it); `--once` runs one round.

Settings: `services/rules/config/automation.yaml` (the auto-resolution ON/OFF switch, which classifier
category agrees with which reason code, worker timing).
