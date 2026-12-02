from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from services.api import transactions
from services.api.cases import router as cases
from services.settings import get_settings

app = FastAPI(title="DisputeIQ API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().web_origin],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.include_router(transactions.router)
app.include_router(cases.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "api"}
