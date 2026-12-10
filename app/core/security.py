"""Security utilities: CORS configuration and optional API key guard."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, FastAPI, Header
from fastapi.middleware.cors import CORSMiddleware

from app.config import Settings, get_settings
from app.core.exceptions import AuthenticationError


def configure_cors(app: FastAPI, settings: Settings) -> None:
    """Configure explicit CORS origins (no wildcard credentials)."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type", "X-API-Key", "X-Request-ID"],
    )


def verify_ingest_api_key(
    settings: Annotated[Settings, Depends(get_settings)],
    x_api_key: Annotated[str | None, Header(alias="X-API-Key")] = None,
) -> None:
    """Enforce X-API-Key on telemetry ingest endpoints when configured."""
    if settings.ingest_api_key is None:
        return
    if not x_api_key or not secrets.compare_digest(x_api_key, settings.ingest_api_key):
        raise AuthenticationError("Invalid or missing X-API-Key")
