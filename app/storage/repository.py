"""SQLite repository for persisting telemetry samples and policy actions."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from app.schemas import AlertSeverity, PolicyAction, TelemetrySample


class TelemetryRepository:
    """Lightweight SQLite store for telemetry history and policy audit logs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    link_id TEXT NOT NULL,
                    link_utilization_percent REAL NOT NULL,
                    latency_ms REAL NOT NULL,
                    packet_loss_percent REAL NOT NULL,
                    queue_depth REAL NOT NULL,
                    flow_count INTEGER NOT NULL,
                    throughput_mbps REAL NOT NULL,
                    source TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS policy_actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action_id INTEGER NOT NULL,
                    timestamp TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    target_link TEXT NOT NULL,
                    command TEXT NOT NULL,
                    rollback_command TEXT,
                    status TEXT NOT NULL,
                    reason TEXT NOT NULL
                )
                """
            )

    def save_telemetry(self, sample: TelemetrySample) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO telemetry_samples (
                    timestamp, link_id, link_utilization_percent, latency_ms,
                    packet_loss_percent, queue_depth, flow_count, throughput_mbps, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sample.timestamp.isoformat(),
                    sample.link_id,
                    sample.link_utilization_percent,
                    sample.latency_ms,
                    sample.packet_loss_percent,
                    sample.queue_depth,
                    sample.flow_count,
                    sample.throughput_mbps,
                    sample.source,
                ),
            )

    def get_recent_telemetry(self, limit: int = 100) -> list[TelemetrySample]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT timestamp, link_id, link_utilization_percent, latency_ms,
                       packet_loss_percent, queue_depth, flow_count, throughput_mbps, source
                FROM telemetry_samples
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        samples = [
            TelemetrySample(
                timestamp=datetime.fromisoformat(row["timestamp"]),
                link_id=row["link_id"],
                link_utilization_percent=row["link_utilization_percent"],
                latency_ms=row["latency_ms"],
                packet_loss_percent=row["packet_loss_percent"],
                queue_depth=row["queue_depth"],
                flow_count=row["flow_count"],
                throughput_mbps=row["throughput_mbps"],
                source=row["source"],
            )
            for row in reversed(rows)
        ]
        return samples

    def save_policy_action(self, action: PolicyAction) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO policy_actions (
                    action_id, timestamp, action_type, severity, target_link,
                    command, rollback_command, status, reason
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    action.action_id,
                    action.timestamp.isoformat(),
                    action.action_type,
                    action.severity.value,
                    action.target_link,
                    action.command,
                    action.rollback_command,
                    action.status,
                    action.reason,
                ),
            )

    def get_recent_policy_actions(self, limit: int = 50) -> list[PolicyAction]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT action_id, timestamp, action_type, severity, target_link,
                       command, rollback_command, status, reason
                FROM policy_actions
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            PolicyAction(
                action_id=row["action_id"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                action_type=row["action_type"],
                severity=AlertSeverity(row["severity"]),
                target_link=row["target_link"],
                command=row["command"],
                rollback_command=row["rollback_command"],
                status=row["status"],
                reason=row["reason"],
            )
            for row in rows
        ]
