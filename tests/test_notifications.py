"""
Webhook payloads, the MinusPod-compatible signature, retries and the runtime seam.
"""

import asyncio
import hashlib
import hmac
import json
import os
import subprocess
import sys
from collections.abc import Awaitable
from datetime import UTC, datetime
from pathlib import Path

from pydantic import SecretStr

from app.config import Settings
from app.core.database import SqliteDatabase
from app.core.runtime import LoopBackground, install, runtime
from app.services.notifications import (
    EVENT_REMOVED,
    EVENT_SUPPRESSED,
    SIGNATURE_HEADER,
    NullNotifier,
    WebhookNotifier,
    escape_text,
    notify_limited,
)

ROOT = Path(__file__).resolve().parent.parent
MINUSPOD = Path(os.environ.get("MINUSPOD_DIR", "/nonexistent-set-MINUSPOD_DIR"))
CLOCK = datetime(2026, 11, 30, 12, 0, 5, tzinfo=UTC)


class FakeSender:
    def __init__(self, statuses: list[int | Exception]) -> None:
        self.statuses = statuses
        self.calls: list[tuple[str, bytes, dict[str, str]]] = []

    async def post(self, url: str, body: bytes, headers: dict[str, str]) -> int:
        self.calls.append((url, body, headers))
        outcome = self.statuses.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class InlineBackground:
    def __init__(self) -> None:
        self.work: list[Awaitable[None]] = []

    def schedule(self, work: Awaitable[None]) -> None:
        self.work.append(work)

    async def run(self) -> None:
        await asyncio.gather(*self.work)


def make(
    statuses: list[int | Exception], secret: str | None = "k" * 32
) -> tuple[WebhookNotifier, FakeSender, InlineBackground]:
    sender, background = FakeSender(statuses), InlineBackground()
    notifier = WebhookNotifier(
        "https://hooks.example.com/x",
        SecretStr(secret) if secret else None,
        sender,
        background,
        lambda: CLOCK,
    )
    return notifier, sender, background


async def test_payload_shape_and_signature_match_minuspod() -> None:
    notifier, sender, background = make([200])
    notifier.notify(EVENT_REMOVED, {"pattern_id": "p", "sponsor": "Acme", "strikes": 3})
    assert sender.calls == []  # nothing is sent until the background work runs
    await background.run()
    url, body, headers = sender.calls[0]
    assert url == "https://hooks.example.com/x"
    assert json.loads(body) == {
        "event": "Pattern Removed",
        "timestamp": "2026-11-30T12:00:05Z",
        "pattern_id": "p",
        "sponsor": "Acme",
        "strikes": 3,
    }
    assert body == json.dumps(json.loads(body)).encode()  # json.dumps defaults, as MinusPod sends
    expected = hmac.new(b"k" * 32, body, hashlib.sha256).hexdigest()
    assert headers[SIGNATURE_HEADER] == f"sha256={expected}"
    assert headers["Content-Type"] == "application/json"


async def test_no_secret_means_no_signature_header() -> None:
    notifier, sender, background = make([200], secret=None)
    notifier.notify(EVENT_REMOVED, {})
    await background.run()
    assert SIGNATURE_HEADER not in sender.calls[0][2]


async def test_suppression_notice_keeps_its_event_name(migrated_db: SqliteDatabase) -> None:
    notifier, sender, background = make([200] * 6)
    for _ in range(7):
        await notify_limited(migrated_db, notifier, EVENT_REMOVED, {}, "2026-11-30T12")
    await background.run()
    payloads = [json.loads(call[1]) for call in sender.calls]
    assert [p["event"] for p in payloads] == [EVENT_REMOVED] * 5 + [EVENT_SUPPRESSED]
    assert payloads[-1]["suppressed_event"] == EVENT_REMOVED


async def test_retries_once_on_server_error_and_swallows_failures() -> None:
    notifier, sender, background = make([503, 200])
    notifier.notify(EVENT_REMOVED, {})
    await background.run()
    assert len(sender.calls) == 2
    broken, sender2, background2 = make([RuntimeError("down"), RuntimeError("down")])
    broken.notify(EVENT_REMOVED, {})
    await background2.run()
    assert len(sender2.calls) == 2


async def test_client_error_is_not_retried() -> None:
    notifier, sender, background = make([400, 200])
    notifier.notify(EVENT_REMOVED, {})
    await background.run()
    assert len(sender.calls) == 1


def test_free_text_is_escaped_for_markdown_and_mentions() -> None:
    assert escape_text("*bold* [x](y) `c`") == r"\*bold\* \[x\]\(y\) \`c\`"
    assert "@everyone" not in escape_text("@everyone")
    notifier, _, _ = make([])
    body, _ = notifier.build(EVENT_REMOVED, {"sponsor": "**Acme**"})
    assert json.loads(body)["sponsor"] == r"\*\*Acme\*\*"


async def test_null_notifier_does_nothing() -> None:
    null = NullNotifier()
    null.notify(EVENT_REMOVED, {})

    async def work() -> None:
        raise AssertionError("must not run")

    null.schedule(work())
    assert null.enabled is False


async def test_loop_background_runs_work_and_hides_failures() -> None:
    background = LoopBackground()
    ran: list[int] = []

    async def good() -> None:
        ran.append(1)

    async def bad() -> None:
        raise RuntimeError("x")

    background.schedule(good())
    background.schedule(bad())
    await asyncio.sleep(0.01)
    assert ran == [1]


async def test_install_replaces_the_runtime_adapters() -> None:
    scheduled: list[Awaitable[None]] = []
    posted: list[tuple[str, bytes, dict[str, str]]] = []

    async def post(url: str, body: bytes, headers: dict[str, str]) -> int:
        posted.append((url, body, headers))
        return 204

    before = (runtime.background, runtime.sender)
    try:
        install(schedule=scheduled.append, post=post)

        async def work() -> None:
            return None

        runtime.background.schedule(work())
        assert len(scheduled) == 1
        await scheduled[0]
        assert await runtime.sender.post("u", b"b", {}) == 204 and posted == [("u", b"b", {})]
    finally:
        runtime.background, runtime.sender = before


def test_settings_read_a_worker_style_env_object() -> None:
    class Env:
        ADMIN_TOKEN = "t" * 40
        WEBHOOK_URL = ""
        ENVIRONMENT = "production"

    loaded = Settings.from_env(Env())
    assert loaded.production and loaded.WEBHOOK_URL is None
    assert loaded.ADMIN_TOKEN is not None and loaded.ADMIN_TOKEN.get_secret_value() == "t" * 40
    assert Settings.from_env({"ENVIRONMENT": "production"}).production


def test_vendored_seed_data_matches_minuspod() -> None:
    if not (MINUSPOD / "src" / "seed_data").is_dir():
        return
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "vendor_seed_data.py"), str(MINUSPOD), "--check"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout


def test_vendored_seed_data_counts() -> None:
    from app import seed_data

    assert (len(seed_data.TAGS), len(seed_data.SPONSORS)) == (48, 254)
    assert "business" in seed_data.TAGS and "office" not in seed_data.TAGS
