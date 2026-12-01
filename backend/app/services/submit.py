"""
Submission: every gate in order, then one atomic write. Two identical submissions can pass the
reads together, so the unique hash index decides and the loser is answered as a duplicate.
"""

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from app.api.errors import rate_limited, rejected
from app.core.database import Database, IntegrityViolation, Statement
from app.models.common import ErrorCode, GateReason, RateKind, Tier
from app.models.patterns import PatternSubmission, SubmitResponse, SubmitResult
from app.services import notifications as events
from app.services import rate_limits, refusals, similarity, strikes
from app.services.gates import Prepared, static_gates
from app.services.limits import LIMIT_COLUMNS, limits_from_row
from app.services.notifications import Notifier

WRITER_STATE_SQL = (
    "SELECT (EXISTS (SELECT 1 FROM submitters WHERE public_id = ?1 AND shadowbanned = 1) "  # noqa: S608 - interpolates fixed constants only, never input
    "OR EXISTS (SELECT 1 FROM ip_bans WHERE ip_hash = ?2)) AS banned, "
    "EXISTS (SELECT 1 FROM patterns WHERE submitter_id = ?1 AND status <> 'hidden') AS published, "
    + LIMIT_COLUMNS
)
# ?1 canonical hash, ?2 language, ?3 sponsor key, ?4 writer, ?5 writer is banned, ?6 the hash
# under the other stopword mode.
# Taken-down and removed text is refused on the hash alone; a banned writer's own hidden copy
# answers as the published copy would for anyone else.
HASH_SQL = (
    "SELECT 'takedown' AS kind, t.canonical_hash AS id, 'removed' AS status, '' AS created_at "  # noqa: S608 - interpolates fixed constants only, never input
    "FROM takedown_hashes t WHERE "
    + refusals.taken_down("?1", "?6")
    + " UNION ALL SELECT 'removed', r.community_id, r.status, r.created_at FROM patterns r WHERE "
    + refusals.removed("?1", "?6")
    + " UNION ALL SELECT 'duplicate', d.community_id, d.status, d.created_at FROM patterns d WHERE "
    + refusals.duplicate("?1", "?2", "?3")
    + " "
    "UNION ALL SELECT 'own_hidden', community_id, "
    "CASE WHEN removal_reason IS NULL THEN 'hidden' ELSE 'removed' END, created_at FROM patterns "
    "WHERE canonical_hash = ?1 AND source_language = ?2 AND sponsor_key = ?3 "
    "AND status = 'hidden' AND COALESCE(removal_reason, '') <> 'withdrawn' "
    "AND submitter_id = ?4 AND ?5 = 1"
)
# A banned writer's own hidden, never-removed pattern links like the published one an unbanned
# writer would have.
VARIANT_SQL = (
    "SELECT 1 AS found FROM patterns WHERE community_id = ?1 "
    "AND (status = 'active' OR (status = 'hidden' AND removal_reason IS NULL "
    "AND submitter_id = ?4 AND ?5 = 1)) AND sponsor_key = ?2 AND source_language = ?3"
)
SCOPE_SQL = {
    "network": "SELECT 1 AS found FROM ad_scope_networks WHERE id = ?1 AND status = 'published' AND retired = 0",
    "ad_platform": "SELECT 1 AS found FROM ad_scope_platforms WHERE id = ?1 AND status = 'published' AND retired = 0",
}
# Numbered like the columns; ?16 is the canonical hash and ?27 the other-mode hash. The insert
# itself refuses text taken down or removed after the gates read, so no later batch can race it.
_COLUMNS = (
    "community_id, text_template, intro_variants, outro_variants, avg_duration, category, sponsor, "
    "sponsor_key, sponsor_aliases, sponsor_tags, source_language, tier, network_id, ad_platform_id, "
    "show_hash, canonical_hash, variant_of, submitter_id, sponsor_match, submitted_app_version, "
    "status, created_at, last_confirmed_at, hidden_at, ip_hash, canonical_text, other_hash"
)
INSERT_PATTERN = (
    f"INSERT INTO patterns ({_COLUMNS}) SELECT "  # noqa: S608 - interpolates fixed constants only, never input
    + ", ".join(f"?{i}" for i in range(1, 28))
    + " WHERE NOT EXISTS (SELECT 1 FROM takedown_hashes t WHERE "
    + refusals.taken_down("?16", "?27")
    + ") AND NOT EXISTS (SELECT 1 FROM patterns r WHERE "
    + refusals.removed("?16", "?27")
    + ") RETURNING community_id"
)
# One counter per event and hour, kept in rate_counters (the cleanup task clears old windows).
NOTIFY_SQL = (
    "INSERT INTO rate_counters (key, window, count) VALUES (?1, ?2, 1) "
    "ON CONFLICT (key, window) DO UPDATE SET count = count + 1 RETURNING count"
)
LOG_UPSERT = (
    "INSERT OR REPLACE INTO changes (op, community_id, changed_at) "
    "SELECT 'upsert', community_id, ?2 FROM patterns WHERE community_id = ?1"
)
SIMILAR_SQL = (
    "SELECT community_id, text_template, canonical_text FROM patterns WHERE sponsor_key = ?1 "
    "AND source_language = ?2 AND status IN ('active', 'removed') AND community_id <> ?3 "
    "ORDER BY created_at DESC LIMIT ?4"
)


@dataclass(frozen=True)
class Writer:
    public_id: str
    ip_hash: str


@dataclass(frozen=True)
class SubmitOutcome:
    status: int
    response: SubmitResponse


def dump(value: list[str]) -> str:
    return json.dumps(value, ensure_ascii=False)


def _refusal(code: ErrorCode, message: str) -> GateReason:
    return GateReason(code=code, field="text_template", message=message)


def _stamp(now: datetime) -> str:
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def _show_hash(guid: str) -> str:
    return sha256(guid.encode("utf-8")).hexdigest()


async def _db_gates(
    db: Database, sub: PatternSubmission, prepared: Prepared, writer: Writer, banned: bool
) -> tuple[list[GateReason], dict[str, Any] | None]:
    """The gates that read the database. Returns the failures and an exact duplicate."""
    rows = await db.fetch_all(
        HASH_SQL,
        [
            prepared.canonical_hash,
            prepared.language,
            prepared.sponsor_key,
            writer.public_id,
            int(banned),
            prepared.other_hash,
        ],
    )
    kinds = {r["kind"] for r in rows}
    if "takedown" in kinds:
        return [
            _refusal(ErrorCode.taken_down, "this text was taken down and cannot be submitted")
        ], None
    if "removed" in kinds or any(
        r["kind"] == "own_hidden" and r["status"] == "removed" for r in rows
    ):
        return [
            _refusal(
                ErrorCode.previously_removed, "this text was removed and cannot be submitted again"
            )
        ], None
    reasons: list[GateReason] = []
    # The older row is the one an unbanned writer would have owned or duplicated.
    found = [r for r in rows if r["kind"] in ("duplicate", "own_hidden")]  # hidden or published
    if found:
        return [], min(found, key=lambda r: (r["created_at"], r["kind"] != "own_hidden"))
    if sub.variant_of and not await db.fetch_one(
        VARIANT_SQL,
        [sub.variant_of, prepared.sponsor_key, prepared.language, writer.public_id, int(banned)],
    ):
        reasons.append(
            GateReason(
                code=ErrorCode.variant_link,
                field="variant_of",
                message="variant_of must be an active pattern with the same sponsor and language",
            )
        )
    scope = sub.network_id if sub.tier == Tier.network else sub.ad_platform_id
    if scope and not await db.fetch_one(SCOPE_SQL[sub.tier.value], [scope]):
        field = "network_id" if sub.tier == Tier.network else "ad_platform_id"
        reasons.append(
            GateReason(
                code=ErrorCode.tier,
                field=field,
                message="the id is not a published, active entry in the ad scope lists",
            )
        )
    return reasons, None


def _create_statements(
    sub: PatternSubmission,
    prepared: Prepared,
    writer: Writer,
    community_id: str,
    now: str,
    banned: bool,
) -> list[Statement]:
    show = _show_hash(sub.show_guid) if sub.show_guid else None
    statements: list[Statement] = [
        (
            "INSERT OR IGNORE INTO submitters (public_id, first_seen) VALUES (?, ?)",
            [writer.public_id, now],
        )
    ]
    if show:
        statements.append(
            ("INSERT OR IGNORE INTO shows (show_hash, first_seen) VALUES (?, ?)", [show, now])
        )
    statements.append(
        (
            INSERT_PATTERN,
            [
                community_id,
                sub.text_template,
                dump(prepared.intro_variants),
                dump(prepared.outro_variants),
                sub.avg_duration,
                sub.category.value if sub.category else None,
                sub.sponsor,
                prepared.sponsor_key,
                dump(sub.sponsor_aliases),
                dump(prepared.tags),
                prepared.language,
                sub.tier.value,
                sub.network_id,
                sub.ad_platform_id,
                show,
                prepared.canonical_hash,
                sub.variant_of,
                writer.public_id,
                prepared.sponsor_match.value,
                sub.submitted_app_version,
                "hidden" if banned else "active",
                now,
                now,
                now if banned else None,
                writer.ip_hash,
                prepared.canonical_text,
                prepared.other_hash,
            ],
        )
    )
    if not banned and sub.tier != Tier.show:
        statements.append((LOG_UPSERT, [community_id, now]))
    return statements


async def _confirm_existing(
    db: Database, existing_id: str, prepared: Prepared, writer: Writer, now: str, threshold: int
) -> SubmitOutcome:
    """An exact duplicate counts as an upvote on the pattern it duplicates."""
    statements, _, _ = strikes.vote_statements(
        existing_id,
        writer.public_id,
        writer.ip_hash,
        "up",
        None,
        now,
        threshold,
        False,
    )
    await db.batch(statements)
    response = SubmitResponse(
        result=SubmitResult.duplicate,
        community_id=existing_id,
        canonical_hash=prepared.canonical_hash,
        dropped_variants=prepared.dropped,
    )
    return SubmitOutcome(200, response)


async def _similarity_signal(
    db: Database,
    notifier: Notifier,
    sub: PatternSubmission,
    prepared: Prepared,
    community_id: str,
    writer: Writer,
    window: str,
) -> None:
    rows = await db.fetch_all(
        SIMILAR_SQL,
        [prepared.sponsor_key, prepared.language, community_id, similarity.MAX_COMPARED],
    )
    mine = similarity.features_of(prepared.canonical_text, prepared.language)
    best_id, best = None, 0.0
    for row in rows:
        stored = row["canonical_text"]
        theirs = (
            similarity.features_of(stored, prepared.language)
            if stored is not None
            else similarity.features(row["text_template"], prepared.language)
        )
        score = similarity.overlap(mine, theirs)
        if score > best:
            best_id, best = row["community_id"], score
    if best_id and best >= similarity.THRESHOLD:
        await _notify_limited(
            db,
            notifier,
            events.EVENT_POSSIBLE_DUPLICATE,
            {
                "pattern_id": community_id,
                "similar_to": best_id,
                "similarity": round(best, 3),
                "sponsor": sub.sponsor or "",
                "language": prepared.language,
                "submitter": writer.public_id,
            },
            window,
        )


async def submit_pattern(
    db: Database,
    sub: PatternSubmission,
    writer: Writer,
    *,
    now: datetime,
    new_id: str,
    notifier: Notifier,
) -> SubmitOutcome:
    reasons, prepared = static_gates(sub)
    if reasons or prepared is None:
        raise rejected(reasons)
    stamp = _stamp(now)
    state = await db.fetch_one(WRITER_STATE_SQL, [writer.public_id, writer.ip_hash])
    banned = bool(state and state["banned"])
    limits = limits_from_row(state)
    first_time = not (state and state["published"])
    reasons, duplicate = await _db_gates(db, sub, prepared, writer, banned)
    if reasons:
        raise rejected(reasons)
    refusal = await rate_limits.charge(
        db, RateKind.submissions, writer.public_id, writer.ip_hash, now, limits
    )
    if refusal:
        raise rate_limited(refusal)
    if duplicate:
        return await _confirm_existing(
            db, duplicate["id"], prepared, writer, stamp, limits.strike_threshold
        )
    statements = _create_statements(sub, prepared, writer, new_id, stamp, banned)
    try:
        results = await db.batch(statements)
        if not results[[sql for sql, _ in statements].index(INSERT_PATTERN)].rows:
            # A takedown or removal landed after the gates read; refuse as they now do.
            late, _ = await _db_gates(db, sub, prepared, writer, banned)
            raise rejected(
                late
                or [
                    _refusal(
                        ErrorCode.previously_removed,
                        "this text was removed and cannot be submitted again",
                    )
                ]
            )
    except IntegrityViolation:
        # A twin submission committed first; answer as its duplicate.
        rows = await db.fetch_all(
            HASH_SQL,
            [
                prepared.canonical_hash,
                prepared.language,
                prepared.sponsor_key,
                writer.public_id,
                0,
                prepared.other_hash,
            ],
        )
        twin = next((r for r in rows if r["kind"] == "duplicate"), None)
        if twin is None:
            raise
        return await _confirm_existing(
            db, twin["id"], prepared, writer, stamp, limits.strike_threshold
        )
    variant = bool(sub.variant_of)
    result = SubmitResult.variant if variant else SubmitResult.created
    response = SubmitResponse(
        result=result,
        community_id=new_id,
        canonical_hash=prepared.canonical_hash,
        variant_of=sub.variant_of,
        dropped_variants=prepared.dropped,
    )
    if not banned:
        _announce(db, notifier, sub, prepared, new_id, writer, first_time, variant, now)
    return SubmitOutcome(201, response)


async def _notify_limited(
    db: Database, notifier: Notifier, event: str, fields: dict[str, Any], window: str
) -> None:
    """Send an event unless its hourly allowance is spent; the first one over sends one notice."""
    rows = await db.fetch_all(NOTIFY_SQL, [f"notify:{event}", window])
    count = int(rows[0]["count"])
    if count <= events.MAX_PER_EVENT_PER_HOUR:
        notifier.notify(event, fields)
    elif count == events.MAX_PER_EVENT_PER_HOUR + 1:
        notifier.notify(events.EVENT_SUPPRESSED, {"event": event, "per_hour": count - 1})


def _announce(
    db: Database,
    notifier: Notifier,
    sub: PatternSubmission,
    prepared: Prepared,
    community_id: str,
    writer: Writer,
    first_time: bool,
    variant: bool,
    now: datetime,
) -> None:
    if not notifier.enabled:
        return
    window = now.astimezone(UTC).strftime("%Y-%m-%dT%H")
    fields = {
        "pattern_id": community_id,
        "sponsor": sub.sponsor or "",
        "language": prepared.language,
        "submitter": writer.public_id,
    }
    queue = [
        (name, fields)
        for name, due in (
            (events.EVENT_FIRST_PUBLISH, first_time),
            (
                events.EVENT_UNKNOWN_SPONSOR,
                bool(sub.sponsor) and prepared.sponsor_match.value == "unknown",
            ),
        )
        if due
    ]
    for name, payload in queue:
        notifier.schedule(_notify_limited(db, notifier, name, payload, window))
    if not variant:
        notifier.schedule(
            _similarity_signal(db, notifier, sub, prepared, community_id, writer, window)
        )
