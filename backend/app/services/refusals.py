"""
The predicates that refuse text by hash or by ban, shared by submission and by every path that
publishes a stored row again, so a restore never publishes what a submission would refuse.
`h` and `o` are SQL expressions for the text's hash under each stopword mode.
"""


def banned(submitter: str, ip_hash: str) -> str:
    """Condition: the submitter is shadowbanned or the IP hash is banned (SQL expressions)."""
    return (
        f"(EXISTS (SELECT 1 FROM submitters WHERE public_id = {submitter} AND shadowbanned = 1) "  # noqa: S608 - interpolates fixed constants only, never input
        f"OR EXISTS (SELECT 1 FROM ip_bans WHERE ip_hash = {ip_hash}))"
    )


def not_banned(submitter: str, ip_hash: str) -> str:
    return "NOT " + banned(submitter, ip_hash)


def taken_down(h: str, o: str) -> str:
    """Condition on `takedown_hashes t`."""
    return f"t.canonical_hash IN ({h}, {o})"


def removed(h: str, o: str, exclude: str = "NULL") -> str:
    """Condition on `patterns r`: removed text, except a withdrawal, which frees it.

    `exclude` is an expression for a community ID the row must not be, so a restore does not
    refuse itself.
    """
    return (
        f"r.canonical_hash IN ({h}, {o}) AND r.status = 'removed' "
        f"AND r.removal_reason IS NOT 'withdrawn' AND r.community_id IS NOT {exclude}"
    )


def duplicate(h: str, language: str, sponsor: str, alias: str = "d") -> str:
    """Condition on a published row of the same text, language and sponsor."""
    return (
        f"{alias}.canonical_hash = {h} AND {alias}.source_language = {language} "
        f"AND {alias}.sponsor_key = {sponsor} AND {alias}.status IN ('active', 'archived')"
    )


def republishable(row: str = "patterns") -> str:
    """Condition on the row `row`: a fresh submission of its text would be accepted.

    A row with no other-mode hash is never republished; the seed import fills it.
    """
    h, o = f"{row}.canonical_hash", f"{row}.other_hash"
    return (
        f"{o} IS NOT NULL AND NOT EXISTS (SELECT 1 FROM takedown_hashes t WHERE {taken_down(h, o)}) "  # noqa: S608 - interpolates fixed constants only, never input
        f"AND NOT EXISTS (SELECT 1 FROM patterns r WHERE {removed(h, o, f'{row}.community_id')}) "
        f"AND NOT EXISTS (SELECT 1 FROM patterns d WHERE {duplicate(h, f'{row}.source_language', f'{row}.sponsor_key')} "
        f"AND d.community_id <> {row}.community_id)"
    )
