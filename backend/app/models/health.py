"""
Health responses. A client reads `contract_version` to check it is compatible with its pinned contract.
"""

from typing import Literal

from pydantic import Field

from app.models.common import ContractModel


class HealthResponse(ContractModel):
    status: Literal["healthy"]
    environment: str
    version: str = Field(description="Server version (semver), from backend/app/version.py.")
    contract_version: str = Field(description="API contract version this server implements.")


class ReadyResponse(ContractModel):
    status: Literal["ready", "not_ready"]
    database: Literal["connected", "disconnected"]
    environment: str
    version: str
    contract_version: str
