"""
Votes on published patterns.

`POST /v1/patterns/{community_id}/vote` with up, down or undo. A counted
downvote is a strike; three remove the pattern.
See docs/design.md, "Decision: votes and strikes".

Not implemented yet.
"""

from fastapi import APIRouter

router = APIRouter()
