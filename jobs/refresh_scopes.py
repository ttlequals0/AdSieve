import argparse
import calendar
import hashlib
import json
import re
import shutil
import sqlite3
import tarfile
import tempfile
import uuid
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.models.admin import AdScopeActionRequest
from jobs.client import USER_AGENT, api_client, patterns, post

DUMP_URL = "https://public.podcastindex.org/podcastindex_feeds.db.tgz"
GUID_NAMESPACE = uuid.UUID("ead4c236-bf58-58c6-a2c6-a6b28d128cb6")
FIELDS = {
    "url": ("url", "feedurl"),
    "newest": ("newestitempubdate",),
    "guid": ("podcastguid", "guid"),
    "publisher": ("publisher",),
    "owner_email": ("itunesowneremail", "owneremail"),
    "owner_name": ("itunesownername", "ownername"),
    "author": ("itunesauthor", "author"),
}
GROUPS = ("publisher", "owner_email_domain", "feed_domain", "author")


def download_database(destination: Path) -> None:
    headers = {"User-Agent": USER_AGENT}
    with httpx.stream(
        "GET", DUMP_URL, headers=headers, timeout=120, follow_redirects=True
    ) as response:
        if response.is_error:
            response.read()
            raise RuntimeError(
                f"Podcast Index dump returned {response.status_code}: {response.text}"
            )
        with tempfile.TemporaryFile() as compressed:
            for chunk in response.iter_bytes():
                compressed.write(chunk)
            compressed.seek(0)
            with tarfile.open(fileobj=compressed, mode="r|gz") as archive:
                for member in archive:
                    if member.isfile() and member.name.endswith(".db"):
                        content = archive.extractfile(member)
                        assert content is not None
                        with destination.open("wb") as output:
                            shutil.copyfileobj(content, output)
                        return
    raise ValueError("Podcast Index archive contains no SQLite database")


def source_columns(db: sqlite3.Connection) -> tuple[str, dict[str, str]]:
    for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        quoted = '"' + table.replace('"', '""') + '"'
        columns = {
            re.sub("_", "", row[1]).lower(): row[1]
            for row in db.execute(f"PRAGMA table_info({quoted})")
        }
        found = {
            key: columns[name] for key, names in FIELDS.items() for name in names if name in columns
        }
        if {"url", "newest"} <= found.keys():
            return quoted, found
    raise ValueError("Podcast Index schema has no feed URL and newest item timestamp table")


def show_hashes(url: str, guid: str) -> set[str]:
    name = url.strip().removeprefix("https://").removeprefix("http://").removesuffix("/")
    guids = {str(uuid.uuid5(GUID_NAMESPACE, name))} if name else set()
    if guid:
        try:
            guids.add(str(uuid.UUID(guid)))
        except ValueError:
            pass
    return {hashlib.sha256(value.encode()).hexdigest() for value in guids}


def analyze(
    database: Path, scopes: dict[str, Any], wanted: set[str], now: datetime
) -> dict[str, Any]:
    day = min(now.day, calendar.monthrange(now.year - 1, now.month)[1])
    cutoff = int(now.replace(year=now.year - 1, day=day).timestamp())
    groups: dict[str, Counter[str]] = {key: Counter() for key in GROUPS}
    counts: dict[str, Counter[str]] = {"network": Counter(), "ad_platform": Counter()}
    shows: dict[str, bool] = {}
    total = active = 0
    entries = [
        (kind, entry)
        for kind, key in (("network", "networks"), ("ad_platform", "ad_platforms"))
        for entry in scopes[key]
    ]
    entries += [(entry["kind"], entry) for entry in scopes["candidates"]]
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as db:
        table, columns = source_columns(db)
        selected = ", ".join('"' + value.replace('"', '""') + '"' for value in columns.values())
        for record in db.execute(
            f"SELECT {selected} FROM {table}"  # noqa: S608 - quoted identifiers come from the local database schema
        ):
            row = dict(zip(columns, record, strict=True))
            total += 1
            newest = int(row.get("newest") or 0)
            alive = newest >= cutoff
            url = str(row["url"] or "")
            for hashed in show_hashes(url, str(row.get("guid") or "")) & wanted:
                shows[hashed] = shows.get(hashed, False) or alive
            if not alive:
                continue
            active += 1
            try:
                host = (urlsplit(url).hostname or "").lower()
            except ValueError:
                host = ""
            email = str(row.get("owner_email") or "")
            values = {
                "publisher": str(row.get("publisher") or "").strip(),
                "owner_email_domain": (
                    email.rsplit("@", 1)[1].lower().strip() if "@" in email else ""
                ),
                "feed_domain": host,
                "author": str(row.get("author") or "").strip(),
            }
            searchable = " ".join(
                [url, *values.values(), str(row.get("owner_name") or "")]
            ).casefold()
            for kind, entry in entries:
                if any(signature.casefold() in searchable for signature in entry["signatures"]):
                    counts[kind][entry["id"]] += 1
            for key, value in values.items():
                if value:
                    groups[key][value] += 1
    if not total or not active:
        raise ValueError("Podcast Index has no active feeds; refusing to prune from this input")
    return {
        "source_columns": columns,
        "unavailable_fields": sorted(set(FIELDS) - columns.keys()),
        "feeds": total,
        "active_feeds": active,
        "cutoff": cutoff,
        "groups": {
            key: dict(sorted(counter.items(), key=lambda item: (-item[1], item[0])))
            for key, counter in groups.items()
        },
        "counts": counts,
        "shows": shows,
        "unmatched_shows": len(wanted - shows.keys()),
    }


def scope_actions(
    report: dict[str, Any],
    scopes: dict[str, Any],
    minimum: int,
    grouping: str | None,
    platforms: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if minimum < 1:
        raise ValueError("minimum active shows must be positive")
    if grouping:
        field = {
            "publisher": "publisher",
            "owner_email_domain": "owner_email",
            "feed_domain": "url",
            "author": "author",
        }.get(grouping)
        if field not in report["source_columns"]:
            raise ValueError("the selected network grouping is unavailable in this dump")
    actions: list[dict[str, Any]] = []
    for kind, key in (("network", "networks"), ("ad_platform", "ad_platforms")):
        for entry in scopes[key]:
            count = report["counts"][kind].get(entry["id"], 0)
            action = {
                "action": "refresh",
                "kind": kind,
                "id": entry["id"],
                "active_show_count": count,
            }
            if kind == "ad_platform" or grouping:
                action["retired"] = count < minimum
            actions.append(action)
    known_platforms = {entry["id"] for entry in scopes["ad_platforms"]}
    for entry in scopes["candidates"]:
        actions.append(
            {
                "action": "refresh",
                "kind": entry["kind"],
                "id": entry["id"],
                "active_show_count": report["counts"][entry["kind"]].get(entry["id"], 0),
            }
        )
    for entry in platforms:
        count = report["counts"]["ad_platform"].get(entry["id"], 0)
        if count >= minimum and entry["id"] not in known_platforms:
            actions.append(
                {"action": "add", "kind": "ad_platform", **entry, "active_show_count": count}
            )
    if grouping:
        if grouping not in GROUPS:
            raise ValueError("unknown network grouping")
        existing = {entry["id"] for entry in scopes["networks"] + scopes["candidates"]}
        signatures = [
            signature.casefold()
            for entry in scopes["networks"]
            for signature in entry["signatures"]
        ]
        for value, count in report["groups"][grouping].items():
            if (
                count < minimum
                or len(value) > 80
                or any(signature in value.casefold() for signature in signatures)
            ):
                continue
            identifier = (
                "network_"
                + hashlib.sha256((grouping + ":" + value.casefold()).encode()).hexdigest()[:24]
            )
            if identifier not in existing:
                actions.append(
                    {
                        "action": "add",
                        "kind": "network",
                        "id": identifier,
                        "name": value,
                        "signatures": [value.lower()],
                        "active_show_count": count,
                    }
                )
    for action in actions:
        AdScopeActionRequest.model_validate(action)
    return actions


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--minimum", type=int)
    parser.add_argument("--network-grouping", choices=GROUPS)
    parser.add_argument("--platforms", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply and args.minimum is None:
        parser.error("--apply needs a reviewed --minimum")
    with tempfile.TemporaryDirectory() as scratch, api_client() as client:
        database = args.database or Path(scratch) / "podcastindex.db"
        if args.database is None:
            download_database(database)
        response = client.get("/admin/ad-scopes")
        response.raise_for_status()
        scopes = response.json()
        platforms = json.loads(args.platforms.read_text()) if args.platforms else []
        for entry in platforms:
            AdScopeActionRequest.model_validate({"action": "add", "kind": "ad_platform", **entry})
        all_scopes = {
            **scopes,
            "ad_platforms": scopes["ad_platforms"]
            + [p for p in platforms if p["id"] not in {s["id"] for s in scopes["ad_platforms"]}],
        }
        wanted = {
            p["show_hash"]
            for status in ("active", "archived")
            for p in patterns(client, status)
            if p["tier"] == "show"
        }
        report = analyze(database, all_scopes, wanted, datetime.now(UTC))
        actions = (
            scope_actions(report, scopes, args.minimum, args.network_grouping, platforms)
            if args.minimum is not None
            else []
        )
        report["actions"] = actions
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=True) + "\n")
        if args.apply:
            for action in actions:
                post(client, "/admin/ad-scopes", action)
            for hashed, alive in report["shows"].items():
                post(client, f"/admin/shows/{hashed}/archive", {"archived": not alive})


if __name__ == "__main__":
    main()
