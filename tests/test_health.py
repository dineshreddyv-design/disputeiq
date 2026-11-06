from fastapi.testclient import TestClient

from services.api.main import app as api_app
from services.mocks.main import app as mocks_app


def test_api_health() -> None:
    assert TestClient(api_app).get("/health").json()["status"] == "ok"


def test_mocks_health() -> None:
    assert TestClient(mocks_app).get("/health").json()["status"] == "ok"
