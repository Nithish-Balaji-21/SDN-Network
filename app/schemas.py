"""Canonical Pydantic v2 domain and API contracts."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field


class RoutingMode(StrEnum):
    """Supported ECMP path-selection policies."""

    TRADITIONAL = "traditional"
    REACTIVE = "reactive"
    PREDICTIVE = "predictive"


class TrafficScenario(StrEnum):
    """Supported traffic regimes for simulation and evaluation."""

    NORMAL = "normal"
    GROWTH = "growth"
    MICROBURST = "microburst"
    DDOS = "ddos"
    DEGRADATION = "degradation"


class AlertSeverity(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class TopologyNode(BaseModel):
    id: str
    label: str
    role: Literal["spine", "leaf", "host"]
    dpid: int | None = None
    ip: str | None = None


class TopologyLink(BaseModel):
    id: str
    source: str
    target: str
    capacity_mbps: float = Field(gt=0)
    base_latency_ms: float = Field(ge=0)
    utilization_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    queue_depth_pkts: float = Field(default=0.0, ge=0.0)


class TopologySnapshot(BaseModel):
    nodes: list[TopologyNode]
    links: list[TopologyLink]
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TelemetrySample(BaseModel):
    """Canonical per-interval telemetry sample (shared by simulator and Ryu bridge)."""

    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    link_id: str = "l1-s1"
    link_utilization_percent: float = Field(ge=0.0, le=100.0)
    latency_ms: float = Field(ge=0.0)
    packet_loss_percent: float = Field(ge=0.0, le=100.0)
    queue_depth: float = Field(ge=0.0)
    flow_count: int = Field(ge=0)
    throughput_mbps: float = Field(default=0.0, ge=0.0)
    source: Literal["simulator", "ryu"] = "simulator"


class FlowRecord(BaseModel):
    flow_id: str
    src: str
    dst: str
    path: list[str]
    routing_mode: RoutingMode
    throughput_mbps: float = Field(ge=0.0)
    latency_ms: float = Field(ge=0.0)
    jitter_ms: float = Field(ge=0.0)
    packet_loss_percent: float = Field(ge=0.0, le=100.0)
    hop_count: int = Field(ge=1)
    reason: str


class ForecastPoint(BaseModel):
    step: int = Field(ge=1)
    timestamp: datetime
    predicted_utilization: float = Field(ge=0.0, le=100.0)
    lower_bound: float = Field(ge=0.0, le=100.0)
    upper_bound: float = Field(ge=0.0, le=100.0)


class ForecastResponse(BaseModel):
    timestamp: datetime
    model_name: str
    model_version: str
    inference_latency_ms: float = Field(ge=0.0)
    congestion_probability: float = Field(ge=0.0, le=1.0)
    actual_recent: list[TelemetrySample]
    forecast: list[ForecastPoint]


class ModelBenchmarkResult(BaseModel):
    model_name: str
    rmse: float = Field(ge=0.0)
    mae: float = Field(ge=0.0)
    r2: float
    precision: float = Field(ge=0.0, le=1.0)
    recall: float = Field(ge=0.0, le=1.0)
    f1: float = Field(ge=0.0, le=1.0)
    inference_p95_ms: float = Field(ge=0.0)
    split: Literal["validation", "test"] = "test"


class PolicyAction(BaseModel):
    action_id: int
    timestamp: datetime
    action_type: str
    severity: AlertSeverity
    target_link: str
    command: str
    rollback_command: str | None = None
    status: Literal["applied", "rolled_back", "cooldown_skipped"] = "applied"
    reason: str


class ScenarioRequest(BaseModel):
    scenario: TrafficScenario
    routing_mode: RoutingMode | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    telemetry_mode: Literal["simulation", "live"]
    model_loaded: bool
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
