"""Safe model loading and MC-Dropout inference service."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import torch

from app.core.exceptions import ModelNotReadyError
from app.ml.dataset import ENGINEERED_FEATURES, FeatureTargetScaler, engineer_features
from app.ml.models import LSTMConfig, LSTMForecaster
from app.schemas import ForecastPoint, ForecastResponse, ModelBenchmarkResult, TelemetrySample


class ForecastService:
    """Loads versioned weights-only LSTM artifacts and serves calibrated forecasts."""

    def __init__(self, model_dir: Path, device: str = "cpu") -> None:
        self.model_dir = model_dir
        self.device = device
        self.model: LSTMForecaster | None = None
        self.scaler: FeatureTargetScaler | None = None
        self.config: LSTMConfig | None = None
        self.metadata: dict[str, Any] = {}
        self.benchmarks: list[ModelBenchmarkResult] = []

    @property
    def is_loaded(self) -> bool:
        return self.model is not None and self.scaler is not None and self.config is not None

    def load(self) -> bool:
        """Load weights (weights_only=True) and metadata JSON if present."""
        weights_path = self.model_dir / "lstm_weights.pt"
        meta_path = self.model_dir / "lstm_metadata.json"
        if not weights_path.exists() or not meta_path.exists():
            return False

        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        config = LSTMConfig(**metadata["config"])
        scaler = FeatureTargetScaler.from_dict(metadata["scaler"])

        model = LSTMForecaster(config).to(self.device)
        state_dict = torch.load(weights_path, map_location=self.device, weights_only=True)
        model.load_state_dict(state_dict)
        model.eval()

        self.model = model
        self.scaler = scaler
        self.config = config
        self.metadata = metadata

        bench_path = self.model_dir / "benchmark_results.json"
        if bench_path.exists():
            raw_bench = json.loads(bench_path.read_text(encoding="utf-8"))
            self.benchmarks = [ModelBenchmarkResult(**item) for item in raw_bench]
        elif "test_metrics" in metadata:
            self.benchmarks = [ModelBenchmarkResult(**metadata["test_metrics"])]

        return True

    def predict(
        self,
        recent_samples: list[TelemetrySample],
        window_size: int = 24,
        interval_seconds: float = 2.0,
        congestion_threshold: float = 80.0,
        mc_samples: int = 20,
    ) -> ForecastResponse:
        """Generate multi-step utilization forecast with 90% MC-Dropout intervals."""
        if not self.is_loaded or self.model is None or self.scaler is None or self.config is None:
            raise ModelNotReadyError("Forecasting model artifact is not loaded")

        if len(recent_samples) < window_size:
            raise ModelNotReadyError(
                f"Insufficient telemetry history: need {window_size}, got {len(recent_samples)}"
            )

        window_records = [
            {
                "link_utilization_percent": s.link_utilization_percent,
                "latency_ms": s.latency_ms,
                "packet_loss_percent": s.packet_loss_percent,
                "queue_depth": s.queue_depth,
                "flow_count": s.flow_count,
            }
            for s in recent_samples[-window_size:]
        ]
        df = engineer_features(pd.DataFrame(window_records))
        x_raw = df[list(ENGINEERED_FEATURES)].to_numpy(dtype=np.float32)[None, :, :]
        x_scaled = self.scaler.transform_x(x_raw)
        x_tensor = torch.tensor(x_scaled, dtype=torch.float32, device=self.device)

        t0 = time.perf_counter()
        mean_s, lower_s, upper_s = self.model.predict_mc_dropout(x_tensor, mc_samples=mc_samples)
        latency_ms = (time.perf_counter() - t0) * 1000.0

        mean = np.clip(self.scaler.inverse_transform_y(mean_s)[0], 0.0, 100.0)
        lower = np.clip(self.scaler.inverse_transform_y(lower_s)[0], 0.0, 100.0)
        upper = np.clip(self.scaler.inverse_transform_y(upper_s)[0], 0.0, 100.0)

        now = datetime.now(UTC)
        forecast_points: list[ForecastPoint] = []
        congested_steps = 0
        for idx in range(len(mean)):
            pred_val = float(mean[idx])
            low_val = float(min(lower[idx], pred_val))
            high_val = float(max(upper[idx], pred_val))
            if pred_val >= congestion_threshold:
                congested_steps += 1
            forecast_points.append(
                ForecastPoint(
                    step=idx + 1,
                    timestamp=now + timedelta(seconds=interval_seconds * (idx + 1)),
                    predicted_utilization=round(pred_val, 2),
                    lower_bound=round(low_val, 2),
                    upper_bound=round(high_val, 2),
                )
            )

        return ForecastResponse(
            timestamp=now,
            model_name=str(self.metadata.get("model_name", "lstm_mc_dropout")),
            model_version=str(self.metadata.get("version", "0.1.0")),
            inference_latency_ms=round(latency_ms, 3),
            congestion_probability=round(congested_steps / max(len(mean), 1), 3),
            actual_recent=recent_samples[-min(12, len(recent_samples)) :],
            forecast=forecast_points,
        )
