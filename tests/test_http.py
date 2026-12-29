"""Service-to-service HTTP clients: certificates are skipped only where there are none to check."""

import httpx
import pytest

from services.http import service_client


@pytest.mark.parametrize(
    ("url", "verify"),
    [("http://localhost:8200", False), ("https://payments.example", True), ("HTTP://x", False)],
)
def test_certificates_are_checked_for_https(monkeypatch, url: str, verify: bool) -> None:
    seen: dict[str, object] = {}
    monkeypatch.setattr(httpx, "Client", lambda **kw: seen.update(kw))
    service_client(url, 5.0)
    assert seen["verify"] is verify and seen["follow_redirects"] is False
