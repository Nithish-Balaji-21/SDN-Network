"""ECMP path selection policies and hysteresis-guarded proactive rerouting."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from app.schemas import AlertSeverity, PolicyAction, RoutingMode
from app.sdn.topology import SpineLeafTopology


def select_path(
    topology: SpineLeafTopology,
    flow_id: str,
    src: str,
    dst: str,
    mode: RoutingMode,
    link_utilizations: dict[str, float],
    predicted_bottleneck_util: float | None = None,
    congestion_threshold: float = 80.0,
) -> tuple[list[str], str]:
    """Select an equal-cost path according to Traditional, Reactive, or Predictive ECMP."""
    paths = topology.get_candidate_paths(src, dst)
    if not paths:
        return [], "no_path"
    if len(paths) == 1:
        return paths[0], "single_shortest_path"

    if mode == RoutingMode.TRADITIONAL:
        digest = int(hashlib.sha256(flow_id.encode("utf-8")).hexdigest(), 16)
        chosen = paths[digest % len(paths)]
        return chosen, "static_5tuple_hash"

    # Score each candidate path by its bottleneck (maximum) link utilization
    scored: list[tuple[float, list[str]]] = []
    for path in paths:
        link_ids = topology.path_link_ids(path)
        bottleneck = max((link_utilizations.get(lid, 0.0) for lid in link_ids), default=0.0)
        if (
            mode == RoutingMode.PREDICTIVE
            and predicted_bottleneck_util is not None
            and predicted_bottleneck_util >= congestion_threshold
            and "s1" in path
        ):
            # Penalize primary spine path when forecast predicts impending saturation
            bottleneck = max(bottleneck, predicted_bottleneck_util)
        scored.append((bottleneck, path))

    best_score, best_path = min(scored, key=lambda item: item[0])
    reason = (
        f"predictive_avoidance(score={best_score:.1f}%)"
        if mode == RoutingMode.PREDICTIVE
        else f"least_utilized_bottleneck({best_score:.1f}%)"
    )
    return best_path, reason


class HysteresisPolicyEngine:
    """Issues OpenFlow group weight updates and rollbacks with cooldown protection."""

    def __init__(
        self,
        congestion_threshold: float = 80.0,
        hysteresis_margin: float = 10.0,
        cooldown_ticks: int = 4,
    ) -> None:
        self.congestion_threshold = congestion_threshold
        self.hysteresis_margin = hysteresis_margin
        self.cooldown_ticks = cooldown_ticks
        self._action_seq = 0
        self._last_action_tick = -cooldown_ticks
        self._active_reroute: PolicyAction | None = None

    def evaluate(
        self,
        tick: int,
        target_link: str,
        current_util: float,
        predicted_max_util: float | None,
    ) -> PolicyAction | None:
        """Decide whether to trigger a proactive reroute or roll back an active one."""
        if self._active_reroute is not None:
            clear_threshold = self.congestion_threshold - self.hysteresis_margin
            if current_util < clear_threshold and (
                predicted_max_util is None or predicted_max_util < clear_threshold
            ):
                self._action_seq += 1
                rollback = PolicyAction(
                    action_id=self._action_seq,
                    timestamp=datetime.now(UTC),
                    action_type="rollback_weights",
                    severity=AlertSeverity.LOW,
                    target_link=target_link,
                    command=self._active_reroute.rollback_command
                    or "set_group_weight dpid=513 group=50 port1=50 port2=50",
                    status="rolled_back",
                    reason=(
                        f"Utilization ({current_util:.1f}%) dropped below "
                        f"hysteresis threshold ({clear_threshold:.1f}%)"
                    ),
                )
                self._active_reroute = None
                self._last_action_tick = tick
                return rollback
            return None

        trigger_predicted = (
            predicted_max_util is not None and predicted_max_util >= self.congestion_threshold
        )
        trigger_reactive = current_util >= self.congestion_threshold
        if not (trigger_predicted or trigger_reactive):
            return None

        if (tick - self._last_action_tick) < self.cooldown_ticks:
            return None

        self._action_seq += 1
        action_type = "proactive_reroute" if trigger_predicted else "reactive_reroute"
        reason = (
            f"Forecast peak {predicted_max_util:.1f}% >= {self.congestion_threshold:.1f}%"
            if trigger_predicted and predicted_max_util is not None
            else f"Observed utilization {current_util:.1f}% >= {self.congestion_threshold:.1f}%"
        )
        action = PolicyAction(
            action_id=self._action_seq,
            timestamp=datetime.now(UTC),
            action_type=action_type,
            severity=AlertSeverity.HIGH,
            target_link=target_link,
            command="set_group_weight dpid=513 group=50 port1=25 port2=75",
            rollback_command="set_group_weight dpid=513 group=50 port1=50 port2=50",
            status="applied",
            reason=reason,
        )
        self._active_reroute = action
        self._last_action_tick = tick
        return action
