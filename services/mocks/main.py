"""Mock bank systems: card-ledger, cbs (later udir, card-network, merchant-inbox)."""

from fastapi import FastAPI

from services.mocks import card_ledger, cbs
from services.mocks.ledger_credits import card_ledger_credits, cbs_credits

app = FastAPI(title="DisputeIQ mock bank systems", version="0.1.0")
app.include_router(card_ledger.router)
app.include_router(cbs.router)
app.include_router(card_ledger_credits)
app.include_router(cbs_credits)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "mocks"}
