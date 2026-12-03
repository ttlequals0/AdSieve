"""
Application settings. A Worker reads variables and secrets from its `env` binding, so
settings are built from a mapping; plain Python uses the defaults.
"""

from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, Field, SecretStr

from app.version import __version__


class Settings(BaseModel):
    """Application settings."""

    APP_NAME: str = Field(default="AdSieve", description="Application name")
    APP_VERSION: str = Field(default=__version__, description="Application version")
    APP_DESCRIPTION: str = Field(
        default="Community pattern server for MinusPod",
        description="Application description",
    )
    ENVIRONMENT: str = Field(default="development", description="Environment name")
    # No defaults: a missing secret must fail closed, in every environment.
    IP_HASH_SECRET: SecretStr | None = Field(default=None, description="HMAC key for IP hashes")
    ADMIN_TOKEN: SecretStr | None = Field(default=None, description="Admin bearer token")
    EDGE_CACHE: str = Field(default="on", description="`off` skips the edge cache, for replay runs")
    WEBHOOK_URL: str | None = Field(default=None, description="Maintainer notification webhook")
    WEBHOOK_SECRET: SecretStr | None = Field(default=None, description="Webhook HMAC key")

    @property
    def production(self) -> bool:
        return self.ENVIRONMENT == "production"

    @classmethod
    def from_env(cls, env: Any = None) -> Settings:
        """
        Build settings from a mapping or a Worker env object, ignoring unknown and empty keys.
        A Worker env with no ENVIRONMENT counts as production, so a missing var hides the docs.
        """
        if env is None:
            return cls()
        known = {
            name: env.get(name) if isinstance(env, Mapping) else getattr(env, name, None)
            for name in cls.model_fields
        }
        values = {name: value for name, value in known.items() if value not in (None, "")}
        values.setdefault("ENVIRONMENT", "production")
        return cls(**values)


settings = Settings()
