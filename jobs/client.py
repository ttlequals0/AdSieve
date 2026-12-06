import os
from collections.abc import Iterator
from typing import Any

import httpx

from app.version import __version__

USER_AGENT = f"AdSieve/{__version__} (+https://github.com/ttlequals0/AdSieve)"


def api_client() -> httpx.Client:
    url = os.environ["ADSIEVE_URL"].rstrip("/")
    if not url.startswith("https://"):
        raise ValueError("ADSIEVE_URL must use HTTPS")
    return httpx.Client(
        base_url=url,
        headers={
            "Authorization": "Bearer " + os.environ["ADSIEVE_ADMIN_TOKEN"],
            "User-Agent": USER_AGENT,
        },
        timeout=60,
    )


def patterns(client: httpx.Client, status: str) -> Iterator[dict[str, Any]]:
    after = ""
    while True:
        params = {"status": status, "limit": "200"}
        if after:
            params["after"] = after
        response = client.get("/admin/patterns", params=params)
        response.raise_for_status()
        page = response.json()
        yield from page["patterns"]
        following = page["next_after"]
        if following is None:
            return
        if following <= after:
            raise ValueError("admin pagination did not advance")
        after = following


def post(client: httpx.Client, path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(path, json=body)
    response.raise_for_status()
    result: dict[str, Any] = response.json()
    return result
