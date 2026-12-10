"""Scenario control, simulation stepping, and policy audit endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.config import Settings
from app.ml.inference import ForecastService
from app.schemas import PolicyAction, ScenarioRequest, TelemetrySample
from app.sdn.simulator import FabricSimulator
from app.storage.repository import TelemetryRepository

router = APIRouter(prefix="/api/v1", tags=["simulation"])


@router.get("/policy/actions", response_model=list[PolicyAction])
async def get_policy_actions(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[PolicyAction]:
    sim: FabricSimulator = request.app.state.simulator
    return list(reversed(list(sim.policy_actions)[-limit:]))


@router.post("/simulation/scenario")
async def update_scenario(payload: ScenarioRequest, request: Request) -> dict[str, Any]:
    sim: FabricSimulator = request.app.state.simulator
    sim.set_scenario(payload.scenario, payload.routing_mode)
    return {
        "scenario": sim.scenario.value,
        "routing_mode": sim.routing_mode.value,
        "tick": sim.tick,
    }


@router.post("/simulation/step", response_model=TelemetrySample)
async def step_simulation(request: Request) -> TelemetrySample:
    """Advance the simulator by 1 tick, running forecast-guided policy if model is loaded."""
    sim: FabricSimulator = request.app.state.simulator
    service: ForecastService = request.app.state.forecast_service
    settings: Settings = request.app.state.settings
    repo: TelemetryRepository = request.app.state.repository

    predicted_max: float | None = None
    if service.is_loaded and len(sim.telemetry_history) >= settings.window_size:
        forecast = service.predict(
            recent_samples=list(sim.telemetry_history),
            window_size=settings.window_size,
            interval_seconds=settings.tick_interval_seconds,
            congestion_threshold=settings.congestion_threshold_pct,
            mc_samples=settings.mc_dropout_samples,
        )
        if forecast.forecast:
            predicted_max = max(pt.predicted_utilization for pt in forecast.forecast)

    prev_actions = len(sim.policy_actions)
    sample = sim.step(predicted_max_util=predicted_max)
    repo.save_telemetry(sample)
    if len(sim.policy_actions) > prev_actions:
        repo.save_policy_action(sim.policy_actions[-1])
    return sample
