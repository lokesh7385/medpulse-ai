"""Application configuration with startup fail-fast secret validation."""

from __future__ import annotations

import json
import os
import secrets
from functools import lru_cache
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings loaded from environment / .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    dev_mode: bool = False
    enable_demo_mode: bool = False
    medpulse_secret_key: str = ""
    database_url: str = "sqlite:///./medpulse.db"
    static_dir: str = ""
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"]
    )
    cors_origin_regex: str | None = None
    rate_limit_per_minute: int = 240
    jwt_exp_minutes: int = 480
    cookie_name: str = "medpulse_session"
    max_csv_bytes: int = 2 * 1024 * 1024  # 2 MB

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors(cls, v: object) -> object:
        if isinstance(v, str):
            stripped = v.strip()
            if stripped.startswith("["):
                return json.loads(stripped)
            return [item.strip() for item in stripped.split(",") if item.strip()]
        return v

    def effective_cors_origins(self) -> list[str]:
        """Include Render's external HTTPS URL automatically when deployed on Render."""
        origins = list(self.cors_origins)
        render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
        if render_url and render_url not in origins:
            origins.append(render_url)
        return origins

    def resolve_secret_key(self) -> str:
        """Fail fast if MEDPULSE_SECRET_KEY is missing outside DEV_MODE."""
        if self.medpulse_secret_key:
            return self.medpulse_secret_key
        if not self.dev_mode:
            raise RuntimeError("MEDPULSE_SECRET_KEY must be set when DEV_MODE is false.")
        return _EPHEMERAL_DEV_SECRET


_EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(32)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached validated settings instance."""
    settings = Settings()
    settings.resolve_secret_key()
    return settings
