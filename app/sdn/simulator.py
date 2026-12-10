"""Deterministic discrete-time queueing simulator for spine-leaf fabrics."""

from __future__ import annotations

import math
from collections import deque
from datetime import UTC, datetime

import numpy as np

from app.schemas import (
    FlowRecord,
    PolicyAction,
    RoutingMode,
    TelemetrySample,
    TopologySnapshot,
    TrafficScenario,
)
from app.sdn.routing import HysteresisPolicyEngine, select_path
from app.sdn.topology import SpineLeafTopology


class FabricSimulator:
    """Physically coupled queueing and ECMP routing simulator."""

    def __init__(
        self,
        seed: int = 42,
        congestion_threshold: float = 80.0,
        history_limit: int = 300,
    ) -> None:
        self.topology = SpineLeafTopology()
        self.rng = np.random.default_rng(seed)
        self.congestion_threshold = congestion_threshold
        self.scenario = TrafficScenario.NORMAL
        self.routing_mode = RoutingMode.PREDICTIVE
        self.tick = 0

        self.link_utilizations: dict[str, float] = {
            link.id: 10.0 for link in self.topology.base_links
        }
        self.link_queues: dict[str, float] = {
            link.id: 8.0 for link in self.topology.base_links
        }
        self.policy_engine = HysteresisPolicyEngine(congestion_threshold=congestion_threshold)

        self.telemetry_history: deque[TelemetrySample] = deque(maxlen=history_limit)
        self.traditional_history: deque[TelemetrySample] = deque(maxlen=history_limit)
        self.active_flows: list[FlowRecord] = []
        self.policy_actions: deque[PolicyAction] = deque(maxlen=100)

    def set_scenario(
        self, scenario: TrafficScenario, routing_mode: RoutingMode | None = None
    ) -> None:
        self.scenario = scenario
        if routing_mode is not None:
            self.routing_mode = routing_mode

    def _offered_flow_demands(self) -> list[tuple[str, str, str, float]]:
        """Generate offered traffic demands (flow_id, src, dst, mbps) for the current scenario."""
        t = self.tick
        pairs = [("h1", "h3"), ("h1", "h4"), ("h2", "h3"), ("h2", "h4")]

        if self.scenario == TrafficScenario.NORMAL:
            base = 2.1 + 0.35 * math.sin(t / 10.0)
            count = 4
        elif self.scenario == TrafficScenario.GROWTH:
            base = min(4.2, 2.0 + (t % 40) * 0.065)
            count = 4
        elif self.scenario == TrafficScenario.MICROBURST:
            burst = 2.4 if (t % 12) < 3 else 0.0
            base = 2.0 + burst
            count = 4
        elif self.scenario == TrafficScenario.DDOS:
            base = 4.3 + 0.4 * math.sin(t / 5.0)
            count = 5
        else:  # DEGRADATION
            base = 2.4 + 0.3 * math.sin(t / 8.0)
            count = 4

        demands: list[tuple[str, str, str, float]] = []
        for idx in range(count):
            src, dst = pairs[idx % len(pairs)]
            jitter = float(self.rng.normal(0.0, 0.15))
            mbps = max(0.5, base + jitter)
            demands.append((f"flow-{t % 6}-{idx}", src, dst, mbps))
        return demands

    def step(self, predicted_max_util: float | None = None) -> TelemetrySample:
        """Advance simulation by one tick, updating link loads, queues, and flows."""
        self.tick += 1
        demands = self._offered_flow_demands()
        link_map = {link.id: link for link in self.topology.base_links}

        active_loads: dict[str, float] = {lid: 0.0 for lid in link_map}
        trad_loads: dict[str, float] = {lid: 0.0 for lid in link_map}

        # First compute traditional ECMP baseline load on the same offered demand
        for flow_id, src, dst, mbps in demands:
            trad_path, _ = select_path(
                self.topology,
                flow_id=flow_id,
                src=src,
                dst=dst,
                mode=RoutingMode.TRADITIONAL,
                link_utilizations=self.link_utilizations,
            )
            for lid in self.topology.path_link_ids(trad_path):
                trad_loads[lid] += mbps

        # Route each demand under the active routing_mode, updating incremental loads
        new_flows: list[FlowRecord] = []
        incremental_utils = dict(self.link_utilizations)
        for flow_id, src, dst, mbps in demands:
            path, reason = select_path(
                self.topology,
                flow_id=flow_id,
                src=src,
                dst=dst,
                mode=self.routing_mode,
                link_utilizations=incremental_utils,
                predicted_bottleneck_util=predicted_max_util,
                congestion_threshold=self.congestion_threshold,
            )
            lids = self.topology.path_link_ids(path)
            for lid in lids:
                active_loads[lid] += mbps
                cap = link_map[lid].capacity_mbps
                incremental_utils[lid] = min(100.0, (active_loads[lid] / cap) * 100.0)

            bottleneck_util = max((incremental_utils[lid] for lid in lids), default=0.0)
            flow_lat = sum(link_map[lid].base_latency_ms for lid in lids) + (
                0.012 * max(0.0, bottleneck_util - 60.0) ** 2
            )
            if self.scenario == TrafficScenario.DEGRADATION:
                flow_lat += 12.0
            flow_loss = max(0.0, (bottleneck_util - 88.0) * 0.25)
            new_flows.append(
                FlowRecord(
                    flow_id=flow_id,
                    src=src,
                    dst=dst,
                    path=path,
                    routing_mode=self.routing_mode,
                    throughput_mbps=round(mbps, 2),
                    latency_ms=round(flow_lat, 2),
                    jitter_ms=round(0.4 + bottleneck_util * 0.03, 2),
                    packet_loss_percent=round(min(10.0, flow_loss), 2),
                    hop_count=max(1, len(path) - 1),
                    reason=reason,
                )
            )

        # Update per-link utilization & queue depth using EWMA + buffer buildup
        for lid, link in link_map.items():
            instant_util = min(100.0, (active_loads[lid] / link.capacity_mbps) * 100.0)
            self.link_utilizations[lid] = round(
                0.35 * self.link_utilizations[lid] + 0.65 * instant_util, 2
            )
            queue_in = max(0.0, self.link_utilizations[lid] - 60.0) * 1.4
            self.link_queues[lid] = round(
                min(250.0, max(4.0, self.link_queues[lid] * 0.75 + queue_in)), 2
            )

        self.active_flows = new_flows

        # Primary spine uplink l1-s1 serves as the monitored bottleneck series
        monitored_link = "l1-s1"
        monitored_util = self.link_utilizations[monitored_link]
        monitored_queue = self.link_queues[monitored_link]
        avg_lat = (
            sum(f.latency_ms for f in new_flows) / len(new_flows) if new_flows else 2.0
        )
        avg_loss = (
            sum(f.packet_loss_percent for f in new_flows) / len(new_flows) if new_flows else 0.0
        )
        total_tp = sum(f.throughput_mbps for f in new_flows)

        sample = TelemetrySample(
            timestamp=datetime.now(UTC),
            link_id=monitored_link,
            link_utilization_percent=round(monitored_util, 2),
            latency_ms=round(avg_lat, 2),
            packet_loss_percent=round(avg_loss, 2),
            queue_depth=round(monitored_queue, 2),
            flow_count=len(new_flows) * 25,
            throughput_mbps=round(total_tp, 2),
            source="simulator",
        )
        self.telemetry_history.append(sample)

        trad_cap = link_map[monitored_link].capacity_mbps
        trad_util = min(100.0, (trad_loads[monitored_link] / trad_cap) * 100.0)
        trad_lat = 4.0 + 0.015 * max(0.0, trad_util - 55.0) ** 2
        trad_sample = TelemetrySample(
            timestamp=sample.timestamp,
            link_id=monitored_link,
            link_utilization_percent=round(trad_util, 2),
            latency_ms=round(trad_lat, 2),
            packet_loss_percent=round(min(10.0, max(0.0, (trad_util - 85.0) * 0.28)), 2),
            queue_depth=round(min(250.0, max(5.0, trad_util * 1.3)), 2),
            flow_count=len(demands) * 25,
            throughput_mbps=round(sum(d[3] for d in demands), 2),
            source="simulator",
        )
        self.traditional_history.append(trad_sample)

        action = self.policy_engine.evaluate(
            tick=self.tick,
            target_link=monitored_link,
            current_util=monitored_util,
            predicted_max_util=predicted_max_util,
        )
        if action is not None:
            self.policy_actions.append(action)

        return sample

    def warmup(self, ticks: int = 30) -> None:
        """Populate initial telemetry window so forecasting is immediately available."""
        for _ in range(ticks):
            self.step()

    def topology_snapshot(self) -> TopologySnapshot:
        return self.topology.snapshot(self.link_utilizations, self.link_queues)
