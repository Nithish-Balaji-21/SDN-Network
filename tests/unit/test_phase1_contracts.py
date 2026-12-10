"""Phase 1 unit tests for configuration and canonical domain schemas."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.schemas import (
    AlertSeverity,
    ForecastPoint,
    ForecastResponse,
    HealthResponse,
    PolicyAction,
    RoutingMode,
    TelemetrySample,
    TopologyLink,
    TopologyNode,
    TopologySnapshot,
    TrafficScenario,
)


def test_settings_defaults_and_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETPULSE_TELEMETRY_MODE", "live")
    monkeypatch.setenv("NETPULSE_PORT", "9001")
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.telemetry_mode == "live"
    assert settings.port == 9001
    assert settings.window_size == 24
    assert settings.forecast_horizon == 6
    get_settings.cache_clear()


def test_telemetry_sample_validation() -> None:
    sample = TelemetrySample(
        link_id="l1-s1",
        link_utilization_percent=72.5,
        latency_ms=4.2,
        packet_loss_percent=0.1,
        queue_depth=18.0,
        flow_count=12,
        throughput_mbps=7.25,
    )
    assert sample.source == "simulator"
    assert sample.timestamp.tzinfo is not None

    with pytest.raises(ValidationError):
        TelemetrySample(
            link_id="l1-s1",
            link_utilization_percent=120.0,  # invalid > 100
            latency_ms=4.2,
            packet_loss_percent=0.1,
            queue_depth=18.0,
            flow_count=12,
        )


def test_topology_and_forecast_contracts() -> None:
    topo = TopologySnapshot(
        nodes=[
            TopologyNode(id="s1", label="Spine 1", role="spine", dpid=257),
            TopologyNode(id="l1", label="Leaf 1", role="leaf", dpid=513),
        ],
        links=[
            TopologyLink(
                id="l1-s1",
                source="l1",
                target="s1",
                capacity_mbps=10.0,
                base_latency_ms=1.5,
                utilization_pct=42.0,
            )
        ],
    )
    assert len(topo.nodes) == 2
    assert topo.links[0].capacity_mbps == 10.0

    now = datetime.now(UTC)
    forecast = ForecastResponse(
        timestamp=now,
        model_name="lstm_mc_dropout",
        model_version="0.1.0",
        inference_latency_ms=1.8,
        congestion_probability=0.33,
        actual_recent=[],
        forecast=[
            ForecastPoint(
                step=1,
                timestamp=now,
                predicted_utilization=65.0,
                lower_bound=60.0,
                upper_bound=70.0,
            )
        ],
    )
    assert forecast.forecast[0].step == 1


def test_policy_action_and_health_contracts() -> None:
    action = PolicyAction(
        action_id=1,
        timestamp=datetime.now(UTC),
        action_type="proactive_reroute",
        severity=AlertSeverity.HIGH,
        target_link="l1-s1",
        command="set_group_weight dpid=513 group=50 port1=30 port2=70",
        rollback_command="set_group_weight dpid=513 group=50 port1=50 port2=50",
        reason="Predicted utilization >= 80%",
    )
    assert action.status == "applied"
    assert RoutingMode.PREDICTIVE.value == "predictive"
    assert TrafficScenario.MICROBURST.value == "microburst"

    health = HealthResponse(
        status="ok",
        version="0.1.0",
        telemetry_mode="simulation",
        model_loaded=False,
    )
    assert health.status == "ok"


def test_settings_instance_is_pure() -> None:
    s = Settings()
    assert s.app_name == "NetPulse SDN"
