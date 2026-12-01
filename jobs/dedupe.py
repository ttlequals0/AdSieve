import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.utils.shared_rules import canonicalize_for_dedupe
from jobs.client import api_client, patterns, post
from jobs.vendor.minuspod_similarity import DUPLICATE_THRESHOLD, VARIANT_THRESHOLD, similarity


def plan(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, str, str | None], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        language = row["source_language"]
        sponsor = canonicalize_for_dedupe(row["sponsor"] or "", language)
        scope = row.get("show_hash") or row.get("network_id") or row.get("ad_platform_id")
        groups[(sponsor, language, row["tier"], scope)].append(row)
    actions = []
    for group in groups.values():
        survivors: list[tuple[dict[str, Any], str]] = []
        for row in sorted(group, key=lambda r: (r["created_at"], r["community_id"])):
            text = canonicalize_for_dedupe(row["text_template"], row["source_language"])
            best, target = 0.0, None
            for parent, other in survivors:
                upper = 2 * min(len(text), len(other)) / max(1, len(text) + len(other))
                if upper < max(VARIANT_THRESHOLD, best):
                    continue
                score = similarity(text, other)
                if score > best:
                    best, target = score, parent["community_id"]
            duplicate = best >= DUPLICATE_THRESHOLD
            if target and best >= VARIANT_THRESHOLD and not row["locked"]:
                kind = "duplicate" if duplicate else "variant"
                if duplicate or row["variant_of"] != target:
                    actions.append(
                        {
                            "community_id": row["community_id"],
                            "target": target,
                            "kind": kind,
                            "similarity": best,
                        }
                    )
            if not duplicate or row["locked"]:
                survivors.append((row, text))
    return actions


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with api_client() as client:
        actions = plan(list(patterns(client, "active")))
        args.report.write_text(json.dumps(actions, indent=2) + "\n")
        if args.apply:
            for action in actions:
                post(
                    client,
                    f"/admin/patterns/{action['community_id']}/link",
                    {
                        "kind": action["kind"],
                        "target": action["target"],
                        "remove_duplicate": action["kind"] == "duplicate",
                    },
                )


if __name__ == "__main__":
    main()
