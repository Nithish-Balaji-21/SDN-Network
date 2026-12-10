"""Telemetry, topology, flow, and live Ryu ingestion endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from app.core.security import verify_ingest_api_key
from app.schemas import FlowRecord, TelemetrySample, TopologySnapshot
from app.sdn.simulator import FabricSimulator
from app.storage.repository import TelemetryRepository

router = APIRouter(prefix="/api/v1", tags=["telemetry"])


@router.get("/topology", response_model=TopologySnapshot)
async def get_topology(request: Request) -> TopologySnapshot:
    sim: FabricSimulator = request.app.state.simulator
    return sim.topology_snapshot()


@router.get("/metrics")
async def get_current_metrics(request: Request) -> dict[str, Any]:
    sim: FabricSimulator = request.app.state.simulator
    active = sim.telemetry_history[-1] if sim.telemetry_history else None
    trad = sim.traditional_history[-1] if sim.traditional_history else None
    return {
        "scenario": sim.scenario.value,
        "routing_mode": sim.routing_mode.value,
        "tick": sim.tick,
        "active": active.model_dump(mode="json") if active else None,
        "traditional_baseline": trad.model_dump(mode="json") if trad else None,
    }


@router.get("/metrics/history", response_model=list[TelemetrySample])
async def get_metrics_history(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
) -> list[TelemetrySample]:
    sim: FabricSimulator = request.app.state.simulator
    return list(sim.telemetry_history)[-limit:]


@router.get("/flows", response_model=list[FlowRecord])
async def get_active_flows(request: Request) -> list[FlowRecord]:
    sim: FabricSimulator = request.app.state.simulator
    return sim.active_flows


@router.post(
    "/telemetry/ingest",
    response_model=TelemetrySample,
    dependencies=[Depends(verify_ingest_api_key)],
)
async def ingest_live_telemetry(
    sample: TelemetrySample,
    request: Request,
) -> TelemetrySample:
    """Ingest live OpenFlow telemetry pushed from a Ryu controller."""
    sim: FabricSimulator = request.app.state.simulator
    repo: TelemetryRepository = request.app.state.repository
    sim.telemetry_history.append(sample)
    if sample.link_id in sim.link_utilizations:
        sim.link_utilizations[sample.link_id] = sample.link_utilization_percent
        sim.link_queues[sample.link_id] = sample.queue_depth
    repo.save_telemetry(sample)
    return sample
