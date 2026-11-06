"""Mock bank systems: card-ledger, cbs (later udir, card-network, merchant-inbox)."""

from fastapi import FastAPI

app = FastAPI(title="DisputeIQ mock bank systems", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "mocks"}
