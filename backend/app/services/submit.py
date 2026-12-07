"""
Submission: every gate in order, then one atomic write. Two identical submissions can pass the
reads together, so the unique hash index decides and the loser is answered as a duplicate.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256

from app.api.errors import rate_limited, rejected
from app.core.database import Database, IntegrityViolation, Result, Row, Statement
from app.models.common import ErrorCode, GateReason, RateKind, Tier
from app.models.patterns import PatternSubmission, SubmitResponse, SubmitResult
from app.services import notifications as events
from app.services import rate_limits, refusals, similarity, strikes
from app.services.catalog import ACCEPTED_PATTERN_SQL
from app.services.gates import Prepared, reason, static_gates
from app.services.limits import LIMIT_COLUMNS, limits_from_row
from app.services.notifications import Notifier
from app.utils.clock import day_window, hour_window, iso

# ?1 writer, ?2 IP hash, ?3 submitter counter key, ?4 IP counter key, ?5 window. One read: the
# ban, whether the writer has published, the settings and today's counts, so a writer over a
# daily cap is refused before any gate runs.
WRITER_STATE_SQL = (
    "SELECT "  # noqa: S608 - interpolates fixed constants only, never input
    f"EXISTS (SELECT 1 FROM patterns p WHERE p.submitter_id = ?1 AND {ACCEPTED_PATTERN_SQL}) AS published, "
    "(SELECT count FROM rate_counters WHERE key = ?3 AND window = ?5) AS submitter_count, "
    "(SELECT count FROM rate_counters WHERE key = ?4 AND window = ?5) AS ip_count, " + LIMIT_COLUMNS
)
# ?1 canonical hash, ?2 language, ?3 sponsor key, ?4 writer, ?5 IP hash, ?6 the hash under the
# other stopword mode. Taken-down and removed text is refused on the hash alone; a banned writer's
# own hidden copy answers as the published copy would for anyone else.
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
    "AND submitter_id = ?4 AND " + refusals.banned("?4", "?5")
)
# ?1 target, ?2 sponsor key, ?3 language, ?4 writer, ?5 IP hash. A banned writer's own hidden,
# never-removed pattern links like the published one an unbanned writer would have.
VARIANT_SQL = (
    "SELECT 1 AS found FROM patterns WHERE community_id = ?1 "  # noqa: S608 - interpolates fixed constants only, never input
    "AND (status = 'active' OR (status = 'hidden' AND removal_reason IS NULL "
    "AND submitter_id = ?4 AND " + refusals.banned("?4", "?5") + ")) "
    "AND sponsor_key = ?2 AND source_language = ?3"
)
SCOPE_SQL = {
    "network": "SELECT 1 AS found FROM ad_scope_networks WHERE id = ?1 AND status = 'published' AND retired = 0",
    "ad_platform": "SELECT 1 AS found FROM ad_scope_platforms WHERE id = ?1 AND status = 'published' AND retired = 0",
}
# The ban is read inside the statement, so a ban that lands after the gates still stores the row
# hidden. ?15 is the canonical hash, ?23 the other-mode hash; the insert itself refuses text
# taken down or removed after the gates read.
_COLUMNS = (
    "community_id, text_template, intro_variants, outro_variants, avg_duration, category, sponsor, "
    "sponsor_key, sponsor_aliases, source_language, tier, network_id, ad_platform_id, "
    "show_hash, canonical_hash, variant_of, submitter_id, sponsor_match, submitted_app_version, "
    "status, created_at, last_confirmed_at, hidden_at, ip_hash, canonical_text, other_hash"
)
_BANNED = refusals.banned("?17", "?21")
INSERT_PATTERN = (
    f"INSERT INTO patterns ({_COLUMNS}) SELECT "  # noqa: S608 - interpolates fixed constants only, never input
    + ", ".join(f"?{i}" for i in range(1, 20))
    + f", CASE WHEN {_BANNED} THEN 'hidden' ELSE 'active' END, ?20, ?20, "  # noqa: S608 - interpolates fixed constants only, never input
    f"CASE WHEN {_BANNED} THEN ?20 END, ?21, ?22, ?23"
    " WHERE NOT EXISTS (SELECT 1 FROM takedown_hashes t WHERE "
    + refusals.taken_down("?15", "?23")
    + ") AND NOT EXISTS (SELECT 1 FROM patterns r WHERE "
    + refusals.removed("?15", "?23")
    + ") AND (?16 IS NULL OR EXISTS (SELECT 1 FROM patterns v WHERE v.community_id = ?16 "
    "AND v.sponsor_key = ?8 AND v.source_language = ?10 AND (v.status = 'active' OR "
    "(v.status = 'hidden' AND v.removal_reason IS NULL AND v.submitter_id = ?17 AND "
    + _BANNED
    + ")))) AND (?12 IS NULL OR EXISTS (SELECT 1 FROM ad_scope_networks "
    "WHERE id = ?12 AND status = 'published' AND retired = 0)) "
    "AND (?13 IS NULL OR EXISTS (SELECT 1 FROM ad_scope_platforms "
    "WHERE id = ?13 AND status = 'published' AND retired = 0)) "
    "AND NOT EXISTS (SELECT 1 FROM patterns h WHERE h.status = 'hidden' "
    "AND h.submitter_id = ?17 AND h.canonical_hash = ?15 AND h.source_language = ?10 "
    "AND h.sponsor_key = ?8 AND h.removal_reason IS NOT 'withdrawn' AND "
    + _BANNED
    + ") RETURNING community_id, status"
)
# A pattern stored hidden is never logged.
LOG_PUBLISHED = strikes.log_upsert("community_id = ?1 AND status = 'active'")
SIMILAR_SQL = (
    "SELECT community_id, canonical_text FROM patterns WHERE sponsor_key = ?1 "
    "AND source_language = ?2 AND status IN ('active', 'removed') AND canonical_text IS NOT NULL "
    "AND community_id <> ?3 ORDER BY created_at DESC LIMIT ?4"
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
    return reason(code, "text_template", message)


def _show_hash(guid: str) -> str:
    return sha256(guid.encode("utf-8")).hexdigest()


def _gate_reads(sub: PatternSubmission, prepared: Prepared, writer: Writer) -> list[Statement]:
    """The independent reads of the database gates, run as one batch."""
    reads: list[Statement] = [
        (
            HASH_SQL,
            [
                prepared.canonical_hash,
                prepared.language,
                prepared.sponsor_key,
                writer.public_id,
                writer.ip_hash,
                prepared.other_hash,
            ],
        )
    ]
    if sub.variant_of:
        reads.append(
            (
                VARIANT_SQL,
                [
                    sub.variant_of,
                    prepared.sponsor_key,
                    prepared.language,
                    writer.public_id,
                    writer.ip_hash,
                ],
            )
        )
    scope = sub.network_id if sub.tier == Tier.network else sub.ad_platform_id
    if scope:
        reads.append((SCOPE_SQL[sub.tier.value], [scope]))
    return reads


def _judge(sub: PatternSubmission, results: list[Result]) -> tuple[list[GateReason], Row | None]:
    """The database gates over the reads' results. Returns the failures and an exact duplicate."""
    rows = results[0].rows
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
    # The older row is the one an unbanned writer would have owned or duplicated.
    found = [r for r in rows if r["kind"] in ("duplicate", "own_hidden")]  # hidden or published
    if found:
        return [], min(found, key=lambda r: (r["created_at"], r["kind"] != "own_hidden"))
    reasons: list[GateReason] = []
    later = iter(results[1:])
    if sub.variant_of and not next(later).rows:
        reasons.append(
            reason(
                ErrorCode.variant_link,
                "variant_of",
                "variant_of must be an active pattern with the same sponsor and language",
            )
        )
    if (sub.network_id if sub.tier == Tier.network else sub.ad_platform_id) and not next(
        later
    ).rows:
        field = "network_id" if sub.tier == Tier.network else "ad_platform_id"
        reasons.append(
            reason(
                ErrorCode.tier,
                field,
                "the id is not a published, active entry in the ad scope lists",
            )
        )
    return reasons, None


def _create_statements(
    sub: PatternSubmission, prepared: Prepared, writer: Writer, community_id: str, now: str
) -> tuple[list[Statement], int]:
    """The write batch and the position of the insert in it."""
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
                now,
                writer.ip_hash,
                prepared.canonical_text,
                prepared.other_hash,
            ],
        )
    )
    insert_at = len(statements) - 1
    if sub.tier != Tier.show:
        statements.append(strikes.numbered(LOG_PUBLISHED, [community_id, now]))
    return statements, insert_at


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
        score = similarity.overlap(
            mine, similarity.features_of(row["canonical_text"], prepared.language)
        )
        if score > best:
            best_id, best = row["community_id"], score
    if best_id and best >= similarity.THRESHOLD:
        await events.notify_limited(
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
    stamp = iso(now)
    submitter_key, ip_key = rate_limits.counter_keys(
        RateKind.submissions, writer.public_id, writer.ip_hash
    )
    state = (
        await db.fetch_all(
            WRITER_STATE_SQL,
            [writer.public_id, writer.ip_hash, submitter_key, ip_key, day_window(now)],
        )
    )[0]
    limits = limits_from_row(state)
    over = rate_limits.over_cap(
        RateKind.submissions, limits, now, state["submitter_count"], state["ip_count"]
    )
    if over:
        raise rate_limited(over)
    reasons, prepared = static_gates(sub)
    if reasons or prepared is None:
        raise rejected(reasons)
    first_time = not state["published"]
    reasons, duplicate = _judge(sub, await db.batch(_gate_reads(sub, prepared, writer)))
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
    statements, insert_at = _create_statements(sub, prepared, writer, new_id, stamp)
    try:
        inserted = (await db.batch(statements))[insert_at].rows
        if not inserted:
            # A takedown or removal landed after the gates read; refuse as they now do.
            late, twin = _judge(sub, await db.batch(_gate_reads(sub, prepared, writer)))
            if twin:
                return await _confirm_existing(
                    db, twin["id"], prepared, writer, stamp, limits.strike_threshold
                )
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
        late, twin = _judge(sub, await db.batch(_gate_reads(sub, prepared, writer)))
        if late:
            raise rejected(late) from None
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
    if inserted[0]["status"] == "active":
        _announce(db, notifier, sub, prepared, new_id, writer, first_time, variant, now)
    return SubmitOutcome(201, response)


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
    window = hour_window(now)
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
        notifier.schedule(events.notify_limited(db, notifier, name, payload, window))
    if not variant:
        notifier.schedule(
            _similarity_signal(db, notifier, sub, prepared, community_id, writer, window)
        )
