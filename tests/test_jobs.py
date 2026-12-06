import ast
import csv
import hashlib
import json
import os
import sqlite3
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from jobs import dedupe, mirror, refresh_scopes
from jobs.backup import validate_bucket
from jobs.vendor import minuspod_similarity

from app.core.database import SqliteDatabase
from app.services.moderation import admin_pattern
from app.version import __version__
from tests.test_admin_routes import admin
from tests.test_minor_fixes import GUID, show
from tests.test_submit_route import TEXT, body, post

REPO_URL = "https://github.com/ttlequals0/AdSieve"


async def test_dedupe_uses_the_client_comparison_and_removes_atomically(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    first = (await post(migrated_client, body())).json()["community_id"]
    second = (await post(migrated_client, body(text_template=TEXT + " Bonus."))).json()[
        "community_id"
    ]
    rows = [admin_pattern(row) for row in await migrated_db.fetch_all("SELECT * FROM patterns")]
    actions = dedupe.plan(rows)
    assert len(actions) == 1 and actions[0]["kind"] == "duplicate"
    assert actions[0]["target"] == first and actions[0]["community_id"] == second
    response = await admin(
        migrated_client,
        "POST",
        f"/admin/patterns/{second}/link",
        {"kind": "duplicate", "target": first, "remove_duplicate": True},
    )
    assert response.status_code == 200
    assert response.json()["pattern"]["removal_reason"] == "duplicate"
    assert (
        await migrated_db.fetch_one("SELECT op FROM changes WHERE community_id = ?", [second])
    ) == {"op": "remove"}


async def test_dedupe_preserves_locks_and_requires_a_published_target(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    first = (await post(migrated_client, body())).json()["community_id"]
    second = (await post(migrated_client, body(text_template=TEXT + " Bonus."))).json()[
        "community_id"
    ]
    await admin(migrated_client, "POST", f"/admin/patterns/{second}/lock")
    rows = [admin_pattern(row) for row in await migrated_db.fetch_all("SELECT * FROM patterns")]
    assert dedupe.plan(rows) == []
    request = {"kind": "duplicate", "target": first, "remove_duplicate": True}
    assert (
        await admin(migrated_client, "POST", f"/admin/patterns/{second}/link", request)
    ).status_code == 409
    await admin(migrated_client, "DELETE", f"/admin/patterns/{second}/lock")
    await admin(migrated_client, "POST", f"/admin/patterns/{first}/remove", {"reason": "other"})
    assert (
        await admin(migrated_client, "POST", f"/admin/patterns/{second}/link", request)
    ).status_code == 409
    assert (
        await migrated_db.fetch_one("SELECT status FROM patterns WHERE community_id = ?", [second])
    ) == {"status": "active"}


def test_similarity_is_the_upstream_function() -> None:
    source = (
        Path(os.environ.get("MINUSPOD_DIR", "/nonexistent-set-MINUSPOD_DIR"))
        / "src/utils/pattern_similarity.py"
    )
    if not source.exists():
        pytest.skip("needs MINUSPOD_DIR to compare the vendored function")
    upstream = next(
        node
        for node in ast.parse(source.read_text()).body
        if isinstance(node, ast.FunctionDef) and node.name == "similarity"
    )
    vendored = next(
        node
        for node in ast.parse(Path(minuspod_similarity.__file__).read_text()).body
        if isinstance(node, ast.FunctionDef) and node.name == "similarity"
    )
    assert ast.dump(vendored) == ast.dump(upstream)


async def test_mirror_excludes_private_fields_and_replaces_history(
    migrated_client: AsyncClient,
    migrated_db: SqliteDatabase,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cid = (await post(migrated_client, body())).json()["community_id"]
    rows = [admin_pattern(row) for row in await migrated_db.fetch_all("SELECT * FROM patterns")]
    destination = tmp_path / "catalog"
    mirror.write_catalog(rows, destination)
    public = json.loads((destination / "catalog.json").read_text())["patterns"]
    assert len(public) == 1
    assert (
        not {"submitter", "canonical_hash", "ip_hash", "status", "counted_strikes"}
        & public[0].keys()
    )
    remote, repo = tmp_path / "remote.git", tmp_path / "repo"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, capture_output=True)
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", str(remote)], check=True)
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.com")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.com")
    mirror.publish(repo, destination)
    await admin(migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"})
    rows = [admin_pattern(row) for row in await migrated_db.fetch_all("SELECT * FROM patterns")]
    mirror.write_catalog(rows, destination)
    mirror.publish(repo, destination)
    count = subprocess.check_output(
        ["git", "--git-dir", str(remote), "rev-list", "--count", "data"], text=True
    ).strip()
    assert count == "1"
    current = subprocess.check_output(
        ["git", "--git-dir", str(remote), "show", "data:catalog.json"], text=True
    )
    assert json.loads(current)["patterns"] == [] and TEXT not in current


async def test_show_archive_restores_only_eligible_text(
    migrated_client: AsyncClient, migrated_db: SqliteDatabase
) -> None:
    cid = (await post(migrated_client, show())).json()["community_id"]
    hashed = hashlib.sha256(GUID.encode()).hexdigest()
    url = f"/admin/shows/{hashed}/archive"
    assert (await admin(migrated_client, "POST", url, {"archived": True})).json()["changed"] == 1
    assert (await migrated_client.get(f"/v1/shows/{hashed[:4]}")).json()["shows"] == []
    assert (await admin(migrated_client, "POST", url, {"archived": False})).json()["changed"] == 1
    await admin(migrated_client, "POST", url, {"archived": True})
    await admin(migrated_client, "POST", f"/admin/patterns/{cid}/remove", {"reason": "takedown"})
    assert (await admin(migrated_client, "POST", url, {"archived": False})).json()["changed"] == 0
    assert (await migrated_db.fetch_one("SELECT text_template FROM patterns")) == {
        "text_template": ""
    }


async def test_scope_refresh_counts_do_not_bump_public_version(
    migrated_client: AsyncClient,
) -> None:
    request = {
        "action": "refresh",
        "kind": "ad_platform",
        "id": "megaphone",
        "active_show_count": 30,
    }
    unchanged = await admin(migrated_client, "POST", "/admin/ad-scopes", request)
    assert unchanged.json()["ad_scopes_version"] == 1
    retired = await admin(migrated_client, "POST", "/admin/ad-scopes", {**request, "retired": True})
    assert retired.json()["ad_scopes_version"] == 2 and retired.json()["state"] == "retired"
    restored = await admin(
        migrated_client, "POST", "/admin/ad-scopes", {**request, "retired": False}
    )
    assert restored.json()["ad_scopes_version"] == 3 and restored.json()["state"] == "published"


def test_refresh_reads_the_podcast_index_sample(tmp_path: Path) -> None:
    with (Path(__file__).parent / "data/podcastindex.csv").open() as source:
        rows = list(csv.DictReader(source))
    database = tmp_path / "podcastindex.db"
    with sqlite3.connect(database) as db:
        names = list(rows[0])
        columns = ", ".join('"' + name + '" TEXT' for name in names)
        db.execute(f"CREATE TABLE podcasts ({columns})")
        placeholders = ", ".join("?" for _ in names)
        insert = f"INSERT INTO podcasts VALUES ({placeholders})"  # noqa: S608 - only placeholder punctuation is interpolated
        db.executemany(insert, [list(row.values()) for row in rows])
    now = datetime.fromtimestamp(max(int(row["newest_item_pubdate"]) for row in rows) + 100, UTC)
    scopes = {"networks": [], "ad_platforms": [], "candidates": []}
    report = refresh_scopes.analyze(database, scopes, set(), now)
    assert report["feeds"] == len(rows) and report["active_feeds"] > 0
    assert report["source_columns"]["owner_email"] == "itunes_owner_email"
    assert "publisher" in report["unavailable_fields"]
    assert report["groups"]["feed_domain"]
    assert refresh_scopes.scope_actions(report, scopes, len(rows) + 1, "author", []) == []


@pytest.mark.parametrize(
    "private,hide,delete,valid",
    [(True, 29, 1, True), (False, 29, 1, False), (True, None, 30, False), (True, 30, 1, False)],
)
def test_backup_requires_private_storage_and_upload_age_expiry(
    private: bool, hide: int | None, delete: int, valid: bool
) -> None:
    bucket = {
        "bucketType": "allPrivate" if private else "allPublic",
        "fileLockConfiguration": {
            "isClientAuthorizedToRead": True,
            "value": {"defaultRetention": {"mode": None}},
        },
        "lifecycleRules": [
            {
                "fileNamePrefix": "adsieve/",
                "daysFromUploadingToHiding": hide,
                "daysFromHidingToDeleting": delete,
            }
        ],
    }
    if valid:
        validate_bucket(bucket)
    else:
        with pytest.raises(ValueError):
            validate_bucket(bucket)


def locked_bucket(lock: dict[str, object]) -> dict[str, object]:
    rule = {
        "fileNamePrefix": "adsieve/",
        "daysFromUploadingToHiding": 29,
        "daysFromHidingToDeleting": 1,
    }
    return {"bucketType": "allPrivate", "lifecycleRules": [rule], "fileLockConfiguration": lock}


@pytest.mark.parametrize("mode", ["governance", "compliance"])
def test_backup_refuses_default_retention(mode: str) -> None:
    lock = {"isClientAuthorizedToRead": True, "value": {"defaultRetention": {"mode": mode}}}
    with pytest.raises(ValueError, match="Default object retention"):
        validate_bucket(locked_bucket(lock))


def test_backup_warns_when_object_lock_is_unreadable(caplog: pytest.LogCaptureFixture) -> None:
    validate_bucket(locked_bucket({"isClientAuthorizedToRead": False, "value": None}))
    assert "cannot read the bucket's object-lock setting" in caplog.text


def test_dump_request_identifies_the_application(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(403, text="You must set a proper User-Agent string")

    def stream(*args: Any, **kwargs: Any) -> Any:
        return httpx.Client(transport=httpx.MockTransport(handler)).stream(*args, **kwargs)

    monkeypatch.setattr(refresh_scopes.httpx, "stream", stream)
    with pytest.raises(RuntimeError, match="403: You must set a proper User-Agent"):
        refresh_scopes.download_database(tmp_path / "feeds.db")
    assert seen[0].headers["User-Agent"] == f"AdSieve/{__version__} (+{REPO_URL})"
