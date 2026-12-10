"""Phase 3 ML pipeline tests: dataset integrity, baselines, LSTM MC-Dropout, and safe loading."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from app.ml.baselines import (
    HistGBRForecaster,
    MovingAverageForecaster,
    PersistenceForecaster,
    RidgeForecaster,
    evaluate_predictions,
)
from app.ml.dataset import (
    ENGINEERED_FEATURES,
    FeatureTargetScaler,
    build_windows,
    chronological_split,
    engineer_features,
    generate_multi_regime_dataset,
)
from app.ml.inference import ForecastService
from app.ml.models import LSTMConfig
from app.ml.trainer import (
    TrainConfig,
    evaluate_lstm_on_split,
    save_model_bundle,
    train_lstm_forecaster,
)
from app.schemas import TelemetrySample


def test_chronological_split_and_feature_engineering() -> None:
    df = generate_multi_regime_dataset(points=200, seed=7)
    feat = engineer_features(df)
    assert list(ENGINEERED_FEATURES) == [col for col in ENGINEERED_FEATURES if col in feat.columns]
    assert not feat[list(ENGINEERED_FEATURES)].isna().any().any()

    train_df, val_df, test_df = chronological_split(feat, train_ratio=0.7, val_ratio=0.15)
    assert len(train_df) == 140
    assert len(val_df) == 30
    assert len(test_df) == 30
    assert train_df["timestamp"].iloc[-1] < val_df["timestamp"].iloc[0]
    assert val_df["timestamp"].iloc[-1] < test_df["timestamp"].iloc[0]


def test_scaler_roundtrip_and_window_shapes() -> None:
    df = engineer_features(generate_multi_regime_dataset(points=150, seed=11))
    x, y = build_windows(df, window_size=12, horizon=4)
    assert x.shape[1:] == (12, len(ENGINEERED_FEATURES))
    assert y.shape[1:] == (4,)

    scaler = FeatureTargetScaler.fit(x, y)
    restored = FeatureTargetScaler.from_dict(scaler.to_dict())
    y_scaled = restored.transform_y(y)
    y_back = restored.inverse_transform_y(y_scaled)
    assert np.allclose(y, y_back, atol=1e-4)


def test_baselines_and_lstm_end_to_end(tmp_path: Path) -> None:
    df = engineer_features(generate_multi_regime_dataset(points=360, seed=42))
    train_df, val_df, test_df = chronological_split(df)
    x_train, y_train = build_windows(train_df, window_size=16, horizon=4)
    x_val, y_val = build_windows(val_df, window_size=16, horizon=4)
    x_test, y_test = build_windows(test_df, window_size=16, horizon=4)

    for model in (
        PersistenceForecaster(horizon=4),
        MovingAverageForecaster(horizon=4, lookback=4),
        RidgeForecaster(alpha=5.0),
        HistGBRForecaster(random_state=42),
    ):
        model.fit(x_train, y_train)
        preds = model.predict(x_test)
        assert preds.shape == y_test.shape
        res = evaluate_predictions(model.name, y_test, preds, split="test")
        assert res.rmse >= 0.0

    cfg = LSTMConfig(
        input_size=len(ENGINEERED_FEATURES),
        hidden_size=16,
        num_layers=1,
        dropout=0.1,
        horizon=4,
    )
    lstm, scaler, history = train_lstm_forecaster(
        x_train,
        y_train,
        x_val,
        y_val,
        cfg,
        TrainConfig(epochs=4, batch_size=32, seed=42),
    )
    assert len(history["train_loss"]) >= 1
    metrics = evaluate_lstm_on_split(lstm, scaler, x_test, y_test, split="test")
    assert metrics.model_name == "lstm_mc_dropout"

    save_model_bundle(tmp_path, lstm, scaler, cfg, metrics, version="test-0.1")

    service = ForecastService(tmp_path)
    assert service.load() is True
    assert service.is_loaded is True

    samples = [
        TelemetrySample(
            link_utilization_percent=float(row["link_utilization_percent"]),
            latency_ms=float(row["latency_ms"]),
            packet_loss_percent=float(row["packet_loss_percent"]),
            queue_depth=float(row["queue_depth"]),
            flow_count=int(row["flow_count"]),
        )
        for _, row in test_df.iloc[:20].iterrows()
    ]
    forecast = service.predict(samples, window_size=16, mc_samples=5)
    assert len(forecast.forecast) == 4
    for pt in forecast.forecast:
        assert 0.0 <= pt.lower_bound <= pt.predicted_utilization <= pt.upper_bound <= 100.0
