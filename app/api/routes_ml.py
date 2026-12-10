"""ML forecasting and benchmark comparison endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.config import Settings
from app.ml.inference import ForecastService
from app.schemas import ForecastResponse, ModelBenchmarkResult
from app.sdn.simulator import FabricSimulator

router = APIRouter(prefix="/api/v1", tags=["ml"])


@router.get("/predictions", response_model=ForecastResponse)
async def get_predictions(request: Request) -> ForecastResponse:
    service: ForecastService = request.app.state.forecast_service
    sim: FabricSimulator = request.app.state.simulator
    settings: Settings = request.app.state.settings
    return service.predict(
        recent_samples=list(sim.telemetry_history),
        window_size=settings.window_size,
        interval_seconds=settings.tick_interval_seconds,
        congestion_threshold=settings.congestion_threshold_pct,
        mc_samples=settings.mc_dropout_samples,
    )


@router.get("/benchmarks", response_model=list[ModelBenchmarkResult])
async def get_benchmarks(request: Request) -> list[ModelBenchmarkResult]:
    service: ForecastService = request.app.state.forecast_service
    return service.benchmarks
