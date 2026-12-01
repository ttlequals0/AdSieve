"""
Pattern submission.

`POST /v1/patterns`: one pattern per request. Runs the server gates, the
exact-duplicate and variant-link checks, and the similarity signal.
See docs/design.md, "Decision: submission" and "Decision: dedupe".

Not implemented yet.
"""

from fastapi import APIRouter

router = APIRouter()
