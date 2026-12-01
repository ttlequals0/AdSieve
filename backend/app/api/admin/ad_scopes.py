"""
Admin actions on ad scopes.

Read candidates, add, approve and retire networks and ad platforms. Used
by the scheduled refresh job. See docs/design.md, "Decision: ad scopes".

Not implemented yet.
"""

from fastapi import APIRouter

router = APIRouter()
