"""Mock bank systems: card-ledger, cbs (later udir, card-network, merchant-inbox)."""

from fastapi import FastAPI

from services.mocks import card_ledger, cbs

app = FastAPI(title="DisputeIQ mock bank systems", version="0.1.0")
app.include_router(card_ledger.router)
app.include_router(cbs.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "mocks"}
