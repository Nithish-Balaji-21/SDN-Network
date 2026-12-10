"""Phase 4 unit tests for SDN topology, routing policies, simulator, and SQLite repo."""

from __future__ import annotations

from pathlib import Path

from app.schemas import RoutingMode, TelemetrySample, TrafficScenario
from app.sdn.routing import HysteresisPolicyEngine, select_path
from app.sdn.simulator import FabricSimulator
from app.sdn.topology import SpineLeafTopology
from app.storage.repository import TelemetryRepository


def test_topology_candidate_paths() -> None:
    topo = SpineLeafTopology()
    paths = topo.get_candidate_paths("h1", "h3")
    assert len(paths) == 2
    assert ["h1", "l1", "s1", "l2", "h3"] in paths
    assert ["h1", "l1", "s2", "l2", "h3"] in paths


def test_routing_policies_and_predictive_avoidance() -> None:
    topo = SpineLeafTopology()
    utils = {
        "h1-l1": 20.0,
        "l1-s1": 55.0,
        "l1-s2": 30.0,
        "l2-s1": 40.0,
        "l2-s2": 25.0,
        "h3-l2": 20.0,
    }

    reactive_path, _ = select_path(topo, "f1", "h1", "h3", RoutingMode.REACTIVE, utils)
    assert "s2" in reactive_path

    # Even if s1 is currently slightly lower, predictive avoidance shifts away when forecast >= 80%
    utils_s1_low = {"l1-s1": 35.0, "l1-s2": 45.0, "l2-s1": 35.0, "l2-s2": 45.0}
    pred_path, reason = select_path(
        topo,
        "f2",
        "h1",
        "h3",
        RoutingMode.PREDICTIVE,
        utils_s1_low,
        predicted_bottleneck_util=86.0,
        congestion_threshold=80.0,
    )
    assert "s2" in pred_path
    assert "predictive_avoidance" in reason


def test_hysteresis_policy_cooldown_and_rollback() -> None:
    engine = HysteresisPolicyEngine(
        congestion_threshold=80.0, hysteresis_margin=10.0, cooldown_ticks=3
    )
    # Trigger proactive reroute
    act1 = engine.evaluate(tick=1, target_link="l1-s1", current_util=65.0, predicted_max_util=85.0)
    assert act1 is not None
    assert act1.action_type == "proactive_reroute"

    # Still above hysteresis clear threshold (70%) -> no rollback
    res_mid = engine.evaluate(
        tick=2, target_link="l1-s1", current_util=74.0, predicted_max_util=72.0
    )
    assert res_mid is None

    # Drops below 70% -> triggers rollback
    rb = engine.evaluate(tick=4, target_link="l1-s1", current_util=62.0, predicted_max_util=60.0)
    assert rb is not None
    assert rb.status == "rolled_back"

    # Cooldown prevents immediate re-trigger on tick 5
    res_cd = engine.evaluate(
        tick=5, target_link="l1-s1", current_util=85.0, predicted_max_util=88.0
    )
    assert res_cd is None


def test_simulator_and_sqlite_repository(tmp_path: Path) -> None:
    sim = FabricSimulator(seed=42)
    sim.warmup(ticks=10)
    assert len(sim.telemetry_history) == 10
    assert len(sim.active_flows) >= 4

    sim.set_scenario(TrafficScenario.DDOS, RoutingMode.PREDICTIVE)
    sample = sim.step(predicted_max_util=90.0)
    assert sample.link_utilization_percent >= 0.0

    repo = TelemetryRepository(tmp_path / "test.db")
    repo.save_telemetry(TelemetrySample(
        link_id="l1-s1",
        link_utilization_percent=55.0,
        latency_ms=4.5,
        packet_loss_percent=0.1,
        queue_depth=22.0,
        flow_count=100,
        throughput_mbps=5.5,
    ))
    rows = repo.get_recent_telemetry(limit=5)
    assert len(rows) == 1
    assert rows[0].link_utilization_percent == 55.0
