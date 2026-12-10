"""Dataset generation, feature engineering, chronological splitting, and scaling."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
from sklearn.preprocessing import StandardScaler

RAW_FEATURES: tuple[str, ...] = (
    "link_utilization_percent",
    "latency_ms",
    "packet_loss_percent",
    "queue_depth",
    "flow_count",
)

ENGINEERED_FEATURES: tuple[str, ...] = (
    "link_utilization_percent",
    "latency_ms",
    "packet_loss_percent",
    "queue_depth",
    "flow_count",
    "util_roll_mean_5",
    "util_roll_std_5",
    "util_delta_1",
    "latency_delta_1",
    "queue_pressure_ratio",
)

TARGET_COLUMN = "link_utilization_percent"


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def generate_multi_regime_dataset(
    points: int = 3000,
    seed: int = 42,
    interval_seconds: float = 2.0,
    start_time: datetime | None = None,
) -> pd.DataFrame:
    """Generate a deterministic, physically coupled multi-regime telemetry dataset."""
    rng = np.random.default_rng(seed)
    t0 = start_time or datetime(2026, 1, 1, tzinfo=UTC)

    regimes = ("normal", "growth", "microburst", "ddos", "degradation")
    cycles = 3
    seg_len = max(1, points // (len(regimes) * cycles))

    rows: list[dict[str, float | int | str]] = []
    queue_depth = 15.0

    for idx in range(points):
        block_idx = idx // seg_len
        regime_idx = block_idx % len(regimes)
        regime = regimes[regime_idx]
        t_local = idx - block_idx * seg_len

        if regime == "normal":
            offered_util = 35.0 + 6.0 * math.sin(t_local / 18.0) + float(rng.normal(0.0, 2.0))
            base_lat = 5.0
            flows = int(_clamp(75.0 + 10.0 * math.sin(t_local / 20.0) + rng.normal(0, 3), 35, 140))
        elif regime == "growth":
            offered_util = (
                30.0
                + (t_local / max(seg_len, 1)) * 62.0
                + 6.0 * math.sin(t_local / 14.0)
                + float(rng.normal(0.0, 2.5))
            )
            base_lat = 5.5
            flows = int(
                _clamp(70.0 + (t_local / max(seg_len, 1)) * 130.0 + rng.normal(0, 4), 50, 240)
            )
        elif regime == "microburst":
            burst = 52.0 if (t_local % 20) < 4 else 0.0
            offered_util = 36.0 + burst + float(rng.normal(0.0, 3.5))
            base_lat = 6.0
            flows = int(_clamp(85.0 + burst * 0.4 + rng.normal(0, 5), 60, 280))
        elif regime == "ddos":
            offered_util = 86.0 + 7.0 * math.sin(t_local / 9.0) + float(rng.normal(0.0, 3.0))
            base_lat = 9.0
            flows = int(
                _clamp(250.0 + 35.0 * math.sin(t_local / 8.0) + rng.normal(0, 10), 170, 450)
            )
        else:  # degradation
            offered_util = 45.0 + 7.0 * math.sin(t_local / 16.0) + float(rng.normal(0.0, 2.5))
            base_lat = 16.0 + 5.0 * math.sin(t_local / 12.0)
            flows = int(_clamp(90.0 + 12.0 * math.sin(t_local / 18.0) + rng.normal(0, 4), 55, 170))

        util = _clamp(offered_util, 5.0, 100.0)
        # Coupled queue dynamics: queue builds above 65% utilization, drains below
        queue_delta = (util - 65.0) * 0.85 + float(rng.normal(0.0, 1.5))
        queue_depth = _clamp(queue_depth * 0.85 + max(0.0, queue_delta + 10.0), 4.0, 250.0)
        # Queueing latency scales nonlinearly near saturation
        queue_delay = (queue_depth / 12.0) + (0.015 * max(0.0, util - 70.0) ** 2)
        latency = _clamp(base_lat + queue_delay + float(rng.normal(0.0, 0.4)), 1.5, 150.0)
        # Packet loss emerges when queue exceeds buffer threshold (120 pkts)
        overflow = max(0.0, queue_depth - 120.0) / 130.0
        loss = _clamp(0.05 + overflow * 6.5 + float(rng.normal(0.0, 0.05)), 0.0, 10.0)

        rows.append(
            {
                "timestamp": (t0 + timedelta(seconds=idx * interval_seconds)).isoformat(),
                "regime": regime,
                "link_utilization_percent": round(util, 4),
                "latency_ms": round(latency, 4),
                "packet_loss_percent": round(loss, 4),
                "queue_depth": round(queue_depth, 4),
                "flow_count": flows,
            }
        )

    return pd.DataFrame(rows)


def engineer_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add causal rolling and delta features without any future lookahead."""
    out = df.copy()
    util = out["link_utilization_percent"].astype(float)
    lat = out["latency_ms"].astype(float)
    queue = out["queue_depth"].astype(float)

    out["util_roll_mean_5"] = util.rolling(window=5, min_periods=1).mean()
    out["util_roll_std_5"] = util.rolling(window=5, min_periods=1).std().fillna(0.0)
    out["util_delta_1"] = util.diff().fillna(0.0)
    out["latency_delta_1"] = lat.diff().fillna(0.0)
    out["queue_pressure_ratio"] = queue / 250.0
    return out


def chronological_split(
    df: pd.DataFrame,
    train_ratio: float = 0.70,
    val_ratio: float = 0.15,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Split a time-ordered DataFrame strictly chronologically into train/val/test."""
    n = len(df)
    if n < 30:
        raise ValueError(f"Dataset too small ({n} rows) for 3-way chronological split")
    train_end = int(n * train_ratio)
    val_end = int(n * (train_ratio + val_ratio))
    return (
        df.iloc[:train_end].reset_index(drop=True),
        df.iloc[train_end:val_end].reset_index(drop=True),
        df.iloc[val_end:].reset_index(drop=True),
    )


@dataclass
class FeatureTargetScaler:
    """StandardScaler wrapper fit strictly on training data for both X and y."""

    x_mean: list[float]
    x_scale: list[float]
    y_mean: float
    y_scale: float

    @classmethod
    def fit(cls, x_train: np.ndarray, y_train: np.ndarray) -> FeatureTargetScaler:
        n_samples, seq_len, n_features = x_train.shape
        x_scaler = StandardScaler()
        x_scaler.fit(x_train.reshape(n_samples * seq_len, n_features))

        y_scaler = StandardScaler()
        y_scaler.fit(y_train.reshape(-1, 1))

        return cls(
            x_mean=[float(v) for v in x_scaler.mean_],
            x_scale=[float(v) if v > 1e-8 else 1.0 for v in x_scaler.scale_],
            y_mean=float(y_scaler.mean_[0]),
            y_scale=float(y_scaler.scale_[0]) if float(y_scaler.scale_[0]) > 1e-8 else 1.0,
        )

    def transform_x(self, x: np.ndarray) -> np.ndarray:
        mean = np.asarray(self.x_mean, dtype=np.float32)
        scale = np.asarray(self.x_scale, dtype=np.float32)
        return ((x - mean) / scale).astype(np.float32)

    def transform_y(self, y: np.ndarray) -> np.ndarray:
        return ((y - self.y_mean) / self.y_scale).astype(np.float32)

    def inverse_transform_y(self, y_scaled: np.ndarray) -> np.ndarray:
        return (y_scaled * self.y_scale + self.y_mean).astype(np.float32)

    def to_dict(self) -> dict[str, object]:
        return {
            "x_mean": self.x_mean,
            "x_scale": self.x_scale,
            "y_mean": self.y_mean,
            "y_scale": self.y_scale,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, object]) -> FeatureTargetScaler:
        return cls(
            x_mean=[float(v) for v in payload["x_mean"]],  # type: ignore[attr-defined]
            x_scale=[float(v) for v in payload["x_scale"]],  # type: ignore[attr-defined]
            y_mean=float(payload["y_mean"]),  # type: ignore[arg-type]
            y_scale=float(payload["y_scale"]),  # type: ignore[arg-type]
        )


def build_windows(
    df: pd.DataFrame,
    window_size: int = 24,
    horizon: int = 6,
    feature_cols: tuple[str, ...] = ENGINEERED_FEATURES,
    target_col: str = TARGET_COLUMN,
) -> tuple[np.ndarray, np.ndarray]:
    """Create sliding-window (X, y) arrays from an engineered DataFrame."""
    features = df[list(feature_cols)].to_numpy(dtype=np.float32)
    targets = df[target_col].to_numpy(dtype=np.float32)

    total = len(df)
    limit = total - window_size - horizon + 1
    if limit <= 0:
        return (
            np.empty((0, window_size, len(feature_cols)), dtype=np.float32),
            np.empty((0, horizon), dtype=np.float32),
        )

    x_list = [features[i : i + window_size] for i in range(limit)]
    y_list = [targets[i + window_size : i + window_size + horizon] for i in range(limit)]
    return np.stack(x_list, axis=0), np.stack(y_list, axis=0)
