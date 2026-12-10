"""Environment-driven application configuration."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="NETPULSE_",
        extra="ignore",
    )

    app_name: str = "NetPulse SDN"
    environment: Literal["development", "staging", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    host: str = "127.0.0.1"
    port: int = Field(default=8000, ge=1, le=65535)
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:8000", "http://localhost:8000"]
    )

    # Operational mode: 'simulation' (queueing engine) or 'live' (Ryu telemetry ingest)
    telemetry_mode: Literal["simulation", "live"] = "simulation"
    enable_background_sim: bool = True
    tick_interval_seconds: float = Field(default=2.0, gt=0.1, le=60.0)
    random_seed: int = 42

    # ML & Forecasting settings
    window_size: int = Field(default=24, ge=4, le=256)
    forecast_horizon: int = Field(default=6, ge=1, le=48)
    congestion_threshold_pct: float = Field(default=80.0, ge=10.0, le=99.0)
    mc_dropout_samples: int = Field(default=20, ge=1, le=100)

    # Paths
    base_dir: Path = Field(default_factory=lambda: Path(__file__).resolve().parent.parent)
    model_dir: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parent.parent / "artifacts" / "models"
    )
    database_path: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parent.parent / "data" / "netpulse.db"
    )

    # Optional ingest auth key for live Ryu controller push
    ingest_api_key: str | None = None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
