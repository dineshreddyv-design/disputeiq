"""HTTP clients for calls between our own services."""

import httpx


def service_client(base_url: str, timeout: float) -> httpx.Client:
    """An HTTP client for one of our services.

    Creating a client normally loads the computer's trusted certificates, which can take seconds on
    Windows and is useless for a plain http:// address. Certificates are always checked for
    https://, and redirects are never followed, so an http:// client can't end up on https://.
    """
    return httpx.Client(
        base_url=base_url,
        timeout=timeout,
        verify=not base_url.lower().startswith("http://"),
        follow_redirects=False,
    )
