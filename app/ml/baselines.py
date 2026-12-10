"""Classical forecasting baselines and unified evaluation metrics."""

from __future__ import annotations

import math
import time
from typing import Literal, Protocol

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.multioutput import MultiOutputRegressor

from app.schemas import ModelBenchmarkResult


class WindowForecaster(Protocol):
    """Protocol shared by all baseline forecasters."""

    name: str

    def fit(self, x_train: np.ndarray, y_train: np.ndarray) -> None: ...
    def predict(self, x: np.ndarray) -> np.ndarray: ...


class PersistenceForecaster:
    """Predicts the last observed target value across all future steps."""

    name = "persistence"

    def __init__(self, target_feature_idx: int = 0, horizon: int = 6) -> None:
        self.target_feature_idx = target_feature_idx
        self.horizon = horizon

    def fit(self, x_train: np.ndarray, y_train: np.ndarray) -> None:
        return None

    def predict(self, x: np.ndarray) -> np.ndarray:
        last_val = x[:, -1, self.target_feature_idx : self.target_feature_idx + 1]
        return np.repeat(last_val, self.horizon, axis=1).astype(np.float32)


class MovingAverageForecaster:
    """Predicts the trailing window mean across all future steps."""

    name = "moving_average"

    def __init__(self, target_feature_idx: int = 0, horizon: int = 6, lookback: int = 6) -> None:
        self.target_feature_idx = target_feature_idx
        self.horizon = horizon
        self.lookback = lookback

    def fit(self, x_train: np.ndarray, y_train: np.ndarray) -> None:
        return None

    def predict(self, x: np.ndarray) -> np.ndarray:
        trailing = x[:, -self.lookback :, self.target_feature_idx]
        mean_val = np.mean(trailing, axis=1, keepdims=True)
        return np.repeat(mean_val, self.horizon, axis=1).astype(np.float32)


class RidgeForecaster:
    """Multi-output Ridge regression on flattened windows."""

    name = "ridge"

    def __init__(self, alpha: float = 10.0) -> None:
        self.model = Ridge(alpha=alpha, solver="svd")

    def fit(self, x_train: np.ndarray, y_train: np.ndarray) -> None:
        flat_x = x_train.reshape(x_train.shape[0], -1)
        self.model.fit(flat_x, y_train)

    def predict(self, x: np.ndarray) -> np.ndarray:
        flat_x = x.reshape(x.shape[0], -1)
        return np.asarray(self.model.predict(flat_x), dtype=np.float32)


class HistGBRForecaster:
    """Multi-output Histogram Gradient Boosting Regressor on flattened windows."""

    name = "hist_gbr"

    def __init__(self, random_state: int = 42) -> None:
        base = HistGradientBoostingRegressor(
            max_iter=120,
            max_depth=6,
            learning_rate=0.06,
            random_state=random_state,
        )
        self.model = MultiOutputRegressor(base)

    def fit(self, x_train: np.ndarray, y_train: np.ndarray) -> None:
        flat_x = x_train.reshape(x_train.shape[0], -1)
        self.model.fit(flat_x, y_train)

    def predict(self, x: np.ndarray) -> np.ndarray:
        flat_x = x.reshape(x.shape[0], -1)
        return np.asarray(self.model.predict(flat_x), dtype=np.float32)


def evaluate_predictions(
    model_name: str,
    y_true: np.ndarray,
    y_pred: np.ndarray,
    congestion_threshold: float = 80.0,
    inference_p95_ms: float = 0.0,
    split: Literal["validation", "test"] = "test",
) -> ModelBenchmarkResult:
    """Compute regression and congestion-detection classification metrics."""
    mse = float(np.mean((y_true - y_pred) ** 2))
    rmse = math.sqrt(mse)
    mae = float(np.mean(np.abs(y_true - y_pred)))
    ss_res = float(np.sum((y_true - y_pred) ** 2))
    ss_tot = float(np.sum((y_true - np.mean(y_true)) ** 2))
    r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0

    tp = int(np.sum((y_true >= congestion_threshold) & (y_pred >= congestion_threshold)))
    fp = int(np.sum((y_true < congestion_threshold) & (y_pred >= congestion_threshold)))
    fn = int(np.sum((y_true >= congestion_threshold) & (y_pred < congestion_threshold)))

    precision = tp / max(tp + fp, 1)
    recall = tp / max(tp + fn, 1)
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    return ModelBenchmarkResult(
        model_name=model_name,
        rmse=round(rmse, 4),
        mae=round(mae, 4),
        r2=round(r2, 4),
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
        inference_p95_ms=round(inference_p95_ms, 4),
        split=split,
    )


def benchmark_single_sample_latency_ms(
    predict_fn: object,
    sample_window: np.ndarray,
    runs: int = 30,
) -> float:
    """Measure p95 single-window inference latency in milliseconds."""
    latencies: list[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        predict_fn(sample_window)  # type: ignore[operator]
        latencies.append((time.perf_counter() - t0) * 1000.0)
    return float(np.percentile(latencies, 95))
