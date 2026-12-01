"""
Catalog sync for the all, network and ad platform tiers.

`GET /v1/changes?since=<seq>`: upserts and removals in sequence order.
Carries no instance ID. See docs/design.md, "Decision: sync".

Not implemented yet.
"""

from fastapi import APIRouter

router = APIRouter()
