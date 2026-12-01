"""
Show-tier lookup by hash prefix.

`GET /v1/shows/{prefix}`: every show whose guid hash starts with the
prefix. See docs/design.md, "Decision: show tier".

Not implemented yet.
"""

from fastapi import APIRouter

router = APIRouter()
