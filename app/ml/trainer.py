"""Reproducible PyTorch LSTM training and safe model artifact serialization."""

from __future__ import annotations

import copy
import json
import math
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
import torch
import torch.nn as nn
import torch.optim as optim

from app.ml.baselines import benchmark_single_sample_latency_ms, evaluate_predictions
from app.ml.dataset import ENGINEERED_FEATURES, FeatureTargetScaler
from app.ml.models import LSTMConfig, LSTMForecaster
from app.schemas import ModelBenchmarkResult


def set_seed(seed: int) -> None:
    """Fix Python, NumPy, and PyTorch random seeds for reproducibility."""
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


@dataclass
class TrainConfig:
    epochs: int = 35
    batch_size: int = 64
    learning_rate: float = 1e-3
    weight_decay: float = 1e-4
    patience: int = 7
    grad_clip: float = 1.0
    seed: int = 42
    device: str = "cpu"


def train_lstm_forecaster(
    x_train: np.ndarray,
    y_train: np.ndarray,
    x_val: np.ndarray,
    y_val: np.ndarray,
    model_config: LSTMConfig,
    train_config: TrainConfig,
) -> tuple[LSTMForecaster, FeatureTargetScaler, dict[str, list[float]]]:
    """Train LSTMForecaster with scaled targets, LR scheduling, and early stopping."""
    set_seed(train_config.seed)

    scaler = FeatureTargetScaler.fit(x_train, y_train)
    x_train_s = scaler.transform_x(x_train)
    y_train_s = scaler.transform_y(y_train)
    x_val_s = scaler.transform_x(x_val)
    y_val_s = scaler.transform_y(y_val)

    device = torch.device(train_config.device)
    model = LSTMForecaster(model_config).to(device)
    optimizer = optim.AdamW(
        model.parameters(),
        lr=train_config.learning_rate,
        weight_decay=train_config.weight_decay,
    )
    scheduler = optim.lr_scheduler.ReduceLROnPlateau(
        optimizer, mode="min", factor=0.5, patience=3
    )
    criterion = nn.MSELoss()

    train_ds = torch.utils.data.TensorDataset(
        torch.tensor(x_train_s, dtype=torch.float32),
        torch.tensor(y_train_s, dtype=torch.float32),
    )
    train_loader = torch.utils.data.DataLoader(
        train_ds, batch_size=train_config.batch_size, shuffle=True
    )

    x_val_t = torch.tensor(x_val_s, dtype=torch.float32, device=device)
    y_val_t = torch.tensor(y_val_s, dtype=torch.float32, device=device)

    best_val_loss = math.inf
    best_state = copy.deepcopy(model.state_dict())
    no_improve = 0
    history: dict[str, list[float]] = {"train_loss": [], "val_loss": []}

    for _ in range(train_config.epochs):
        model.train()
        batch_losses: list[float] = []
        for bx, by in train_loader:
            bx, by = bx.to(device), by.to(device)
            optimizer.zero_grad()
            preds = model(bx)
            loss = criterion(preds, by)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), train_config.grad_clip)
            optimizer.step()
            batch_losses.append(float(loss.item()))

        model.eval()
        with torch.no_grad():
            val_loss = float(criterion(model(x_val_t), y_val_t).item())

        scheduler.step(val_loss)
        history["train_loss"].append(float(np.mean(batch_losses)))
        history["val_loss"].append(val_loss)

        if val_loss < best_val_loss - 1e-4:
            best_val_loss = val_loss
            best_state = copy.deepcopy(model.state_dict())
            no_improve = 0
        else:
            no_improve += 1
            if no_improve >= train_config.patience:
                break

    model.load_state_dict(best_state)
    model.eval()
    return model, scaler, history


def evaluate_lstm_on_split(
    model: LSTMForecaster,
    scaler: FeatureTargetScaler,
    x_eval: np.ndarray,
    y_eval: np.ndarray,
    congestion_threshold: float = 80.0,
    split: str = "test",
    device: str = "cpu",
) -> ModelBenchmarkResult:
    """Evaluate trained LSTM on raw (unscaled) evaluation windows."""
    x_eval_s = scaler.transform_x(x_eval)
    x_t = torch.tensor(x_eval_s, dtype=torch.float32, device=device)
    model.eval()
    with torch.no_grad():
        preds_s = model(x_t).cpu().numpy()
    preds = scaler.inverse_transform_y(preds_s)

    sample_t = x_t[:1]
    p95_ms = benchmark_single_sample_latency_ms(
        lambda w: model(w), sample_t  # type: ignore[arg-type]
    )
    split_lit: Literal["validation", "test"] = "validation" if split == "validation" else "test"
    return evaluate_predictions(
        model_name="lstm_mc_dropout",
        y_true=y_eval,
        y_pred=preds,
        congestion_threshold=congestion_threshold,
        inference_p95_ms=p95_ms,
        split=split_lit,
    )


def save_model_bundle(
    model_dir: Path,
    model: LSTMForecaster,
    scaler: FeatureTargetScaler,
    config: LSTMConfig,
    test_metrics: ModelBenchmarkResult,
    version: str = "0.1.0",
) -> tuple[Path, Path]:
    """Save weights-only PyTorch checkpoint and JSON metadata sidecar."""
    model_dir.mkdir(parents=True, exist_ok=True)
    weights_path = model_dir / "lstm_weights.pt"
    meta_path = model_dir / "lstm_metadata.json"

    torch.save(model.state_dict(), weights_path)
    metadata: dict[str, Any] = {
        "model_name": "lstm_mc_dropout",
        "version": version,
        "trained_at": datetime.now(UTC).isoformat(),
        "feature_schema": list(ENGINEERED_FEATURES),
        "config": config.to_dict(),
        "scaler": scaler.to_dict(),
        "test_metrics": test_metrics.model_dump(),
    }
    meta_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return weights_path, meta_path
