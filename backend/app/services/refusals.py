"""
The predicates that refuse text by hash, shared by submission and by every path that
publishes a stored row again, so a restore never publishes what a submission would refuse.
`h` and `o` are SQL expressions for the text's hash under each stopword mode.
"""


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
        f"AND r.removal_reason <> 'withdrawn' AND r.community_id IS NOT {exclude}"
    )


def duplicate(h: str, language: str, sponsor: str, alias: str = "d") -> str:
    """Condition on a published row of the same text, language and sponsor."""
    return (
        f"{alias}.canonical_hash = {h} AND {alias}.source_language = {language} "
        f"AND {alias}.sponsor_key = {sponsor} AND {alias}.status IN ('active', 'archived')"
    )
