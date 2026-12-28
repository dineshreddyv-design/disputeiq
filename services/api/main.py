from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from services.api import transactions
from services.api.cases import router as cases
from services.api.cases.service import CaseError
from services.api.review import router as review
from services.settings import get_settings

app = FastAPI(title="DisputeIQ API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().web_origin],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.exception_handler(CaseError)
def case_error(_request: Request, exc: CaseError) -> JSONResponse:
    """Refusals the app can act on: {"code": ..., "message": ...} with the right status."""
    return JSONResponse(status_code=exc.status, content={"code": exc.code, "message": exc.message})


app.include_router(transactions.router)
app.include_router(cases.router)
app.include_router(review.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "api"}
