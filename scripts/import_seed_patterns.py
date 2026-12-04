"""
Turn MinusPod's bundled patterns into SQL: `import_seed_patterns.py /path/to/MinusPod --fill-language en`.
The language flag is explicit, a pattern failing a shared rule is skipped and reported, and nothing contacts Cloudflare.
"""

import argparse
import csv
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.utils import shared_rules as rules
from app.utils.clock import iso
from app.utils.variant_rules import capped

SEED_SUBMITTER = "0" * 64
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
CATEGORIES = {"sponsor", "cross_promo", "self_promo", "interaction", "intro", "outro", "recap"}
MATCHES = {"exact", "alias", "fuzzy", "unknown"}
TEXT_MIN, TEXT_MAX, DURATION_MAX = 50, 3500, 300

COLUMNS = (
    "community_id, text_template, intro_variants, outro_variants, avg_duration, category, "
    "sponsor, sponsor_key, sponsor_aliases, sponsor_tags, source_language, tier, canonical_hash, "
    "submitter_id, sponsor_match, status, created_at, last_confirmed_at, canonical_text, other_hash"
)


def quote(value: Any) -> str:
    """A SQL literal. Text is single-quoted with quotes doubled; NUL is refused."""
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return repr(value)
    text = str(value)
    if "\x00" in text:
        raise ValueError("NUL in text")
    return "'" + text.replace("'", "''") + "'"


def load_vocabulary(minuspod: Path) -> set[str]:
    path = minuspod / "src" / "seed_data" / "tag_vocabulary.csv"
    with path.open(encoding="utf-8", newline="") as fh:
        return {row["tag"].strip() for row in csv.DictReader(fh)} | {"universal"}


def timestamp(value: str | None) -> str:
    return iso(datetime.fromisoformat(value) if value else datetime(1970, 1, 1, tzinfo=UTC))


def problems_for(data: dict[str, Any], vocabulary: set[str]) -> list[str]:
    """Reasons the pattern cannot be imported as it is. Tag findings are reported separately."""
    out: list[str] = []
    cid = data.get("community_id")
    if not isinstance(cid, str) or not UUID_RE.fullmatch(cid):
        out.append("community_id is not a lowercase UUID")
    text = data.get("text_template")
    if not isinstance(text, str) or not TEXT_MIN <= len(text) <= TEXT_MAX:
        out.append(f"text_template is not {TEXT_MIN} to {TEXT_MAX} characters")
    fields = {"text_template": text}
    lists = {k: data.get(k) or [] for k in ("intro_variants", "outro_variants")}
    out += rules.validate_text_fields(fields, lists)
    duration = data.get("avg_duration")
    if duration is not None and not 0 < duration <= DURATION_MAX:
        out.append("avg_duration is outside 0 to 300 seconds")
    if data.get("category") is not None and data["category"] not in CATEGORIES:
        out.append("category is not one of the seven")
    sponsor = data.get("sponsor")
    if sponsor is None:
        if data.get("category") in ("sponsor", "cross_promo", "self_promo"):
            out.append("sponsor is required for this category")
    else:
        reason = rules.validate_sponsor_name(sponsor)
        if reason:
            out.append(reason)
    aliases = data.get("sponsor_aliases") or []
    if len(aliases) > rules.MAX_ALIASES:
        out.append(f"more than {rules.MAX_ALIASES} sponsor_aliases")
    for alias in aliases:
        reason = rules.validate_sponsor_name(alias, "sponsor alias")
        if reason:
            out.append(reason)
    return out


def build_rows(
    minuspod: Path, fill_language: str | None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    vocabulary = load_vocabulary(minuspod)
    report: dict[str, Any] = {
        "read": 0,
        "no_language": [],
        "no_tags": [],
        "unknown_tags": {},
        "rule_failures": {},
        "duplicates": [],
        "variants_dropped": {},
        "skipped": [],
    }
    rows: list[dict[str, Any]] = []
    seen: dict[tuple[str, str, str], str] = {}
    files = sorted(
        p for p in (minuspod / "patterns" / "community").glob("*.json") if p.name != "index.json"
    )
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        cid = data.get("community_id") or path.stem
        report["read"] += 1
        language = (data.get("source_language") or "").strip()
        if not language:
            report["no_language"].append(cid)
        tags = data.get("sponsor_tags") or []
        if not tags:
            report["no_tags"].append(cid)
        unknown = [t for t in tags if t not in vocabulary]
        if unknown:
            report["unknown_tags"][cid] = unknown
        problems = problems_for(data, vocabulary)
        if problems:
            report["rule_failures"][cid] = problems
        if problems or (not language and not fill_language):
            report["skipped"].append(cid)
            continue
        primary = (language or fill_language or "").lower().split("-")[0]
        canonical_text, other_text = rules.canonical_forms(data["text_template"], primary)
        canonical = rules.hash_canonical(canonical_text)
        sponsor = data.get("sponsor")
        key = (canonical, primary, rules.canonicalize_for_dedupe(sponsor or "", primary))
        if key in seen:
            report["duplicates"].append([cid, seen[key]])
            report["skipped"].append(cid)
            continue
        seen[key] = cid
        sides: dict[str, list[str]] = {}
        lost: dict[str, dict[str, int]] = {}
        for side in ("intro", "outro"):
            kept, copies, cut = capped(data.get(f"{side}_variants") or [], primary)
            sides[side] = kept
            if copies or cut:
                lost[side] = {"duplicates": copies, "cut_by_cap": cut}
        if lost:
            report["variants_dropped"][cid] = lost
        created = timestamp(data.get("submitted_at"))
        rows.append(
            {
                "community_id": cid,
                "text_template": data["text_template"],
                "intro_variants": json.dumps(sides["intro"], ensure_ascii=False),
                "outro_variants": json.dumps(sides["outro"], ensure_ascii=False),
                "avg_duration": data.get("avg_duration"),
                "category": data.get("category"),
                "sponsor": sponsor,
                "sponsor_key": key[2],
                "sponsor_aliases": json.dumps(
                    data.get("sponsor_aliases") or [], ensure_ascii=False
                ),
                "sponsor_tags": json.dumps(tags, ensure_ascii=False),
                "source_language": primary,
                "tier": "all",
                "canonical_hash": canonical,
                "canonical_text": canonical_text,
                "other_hash": rules.hash_canonical(other_text),
                "submitter_id": SEED_SUBMITTER,
                "sponsor_match": (
                    data.get("sponsor_match") if data.get("sponsor_match") in MATCHES else "unknown"
                ),
                "status": "active",
                "created_at": created,
                "last_confirmed_at": created,
            }
        )
    rows.sort(key=lambda r: r["community_id"])
    report["imported"] = len(rows)
    return rows, report


# A row already there keeps everything it has; only a missing canonical text or other-mode hash is
# filled in, and never on a taken-down row, whose text is gone.
FILL_EXISTING = (
    " ON CONFLICT (community_id) DO UPDATE SET "
    "canonical_text = COALESCE(patterns.canonical_text, excluded.canonical_text), "
    "other_hash = COALESCE(patterns.other_hash, excluded.other_hash) "
    "WHERE patterns.text_template <> '' "
    "AND (patterns.canonical_text IS NULL OR patterns.other_hash IS NULL)"
)


def render_sql(rows: list[dict[str, Any]]) -> str:
    """The import as SQL that is safe to run again: new rows are inserted, old ones are filled."""
    columns = [c.strip() for c in COLUMNS.split(",")]
    lines = ["-- Generated by scripts/import_seed_patterns.py. One statement per line group."]
    for row in rows:
        values = ", ".join(quote(row[c]) for c in columns)
        lines.append(
            f"INSERT INTO patterns ({COLUMNS}) VALUES ({values}){FILL_EXISTING};"  # noqa: S608 - every value goes through quote(), which doubles quotes and refuses NUL
        )
    # The change log is written in the same order, so seq follows community_id.
    for row in rows:
        lines.append(
            "INSERT OR IGNORE INTO changes (op, community_id, changed_at) VALUES "  # noqa: S608 - values go through quote()
            f"('upsert', {quote(row['community_id'])}, {quote(row['created_at'])});"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("minuspod", type=Path)
    parser.add_argument("--out", type=Path, default=Path("seed.sql"))
    parser.add_argument(
        "--fill-language",
        default=None,
        help="language for patterns that have none; the bundled 197 are English, so pass en",
    )
    args = parser.parse_args()
    rows, report = build_rows(args.minuspod, args.fill_language)
    args.out.write_text(render_sql(rows), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=True))
    if report["no_language"] and not args.fill_language:
        print("patterns with no language were skipped; pass --fill-language en", file=sys.stderr)
    return 0 if len(rows) == report["read"] else 2


if __name__ == "__main__":
    sys.exit(main())
