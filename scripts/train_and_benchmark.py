"""Train LSTM forecaster and benchmark against classical baselines on held-out test data."""

from __future__ import annotations

import json
from pathlib import Path

from app.config import get_settings
from app.ml.baselines import (
    HistGBRForecaster,
    MovingAverageForecaster,
    PersistenceForecaster,
    RidgeForecaster,
    WindowForecaster,
    benchmark_single_sample_latency_ms,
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
from app.ml.models import LSTMConfig
from app.ml.trainer import (
    TrainConfig,
    evaluate_lstm_on_split,
    save_model_bundle,
    train_lstm_forecaster,
)
from app.schemas import ModelBenchmarkResult


def run_benchmark(
    points: int = 3000,
    seed: int = 42,
    epochs: int = 30,
    model_dir: Path | None = None,
) -> list[ModelBenchmarkResult]:
    """Execute end-to-end training and held-out test evaluation."""
    settings = get_settings()
    out_dir = model_dir or settings.model_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_df = generate_multi_regime_dataset(
        points=points, seed=seed, interval_seconds=settings.tick_interval_seconds
    )
    feat_df = engineer_features(raw_df)
    train_df, val_df, test_df = chronological_split(feat_df, train_ratio=0.70, val_ratio=0.15)

    x_train, y_train = build_windows(train_df, settings.window_size, settings.forecast_horizon)
    x_val, y_val = build_windows(val_df, settings.window_size, settings.forecast_horizon)
    x_test, y_test = build_windows(test_df, settings.window_size, settings.forecast_horizon)

    results: list[ModelBenchmarkResult] = []
    baselines: list[WindowForecaster] = [
        PersistenceForecaster(target_feature_idx=0, horizon=settings.forecast_horizon),
        MovingAverageForecaster(
            target_feature_idx=0, horizon=settings.forecast_horizon, lookback=6
        ),
        RidgeForecaster(alpha=10.0),
        HistGBRForecaster(random_state=seed),
    ]

    scaler_for_baselines = FeatureTargetScaler.fit(x_train, y_train)
    x_train_s = scaler_for_baselines.transform_x(x_train)
    x_test_s = scaler_for_baselines.transform_x(x_test)

    for baseline in baselines:
        if baseline.name in ("ridge", "hist_gbr"):
            baseline.fit(x_train_s, y_train)
            preds = baseline.predict(x_test_s)
            p95_ms = benchmark_single_sample_latency_ms(baseline.predict, x_test_s[:1])
        else:
            baseline.fit(x_train, y_train)
            preds = baseline.predict(x_test)
            p95_ms = benchmark_single_sample_latency_ms(baseline.predict, x_test[:1])
        results.append(
            evaluate_predictions(
                model_name=baseline.name,
                y_true=y_test,
                y_pred=preds,
                congestion_threshold=settings.congestion_threshold_pct,
                inference_p95_ms=p95_ms,
                split="test",
            )
        )

    lstm_cfg = LSTMConfig(
        input_size=len(ENGINEERED_FEATURES),
        hidden_size=64,
        num_layers=2,
        dropout=0.2,
        horizon=settings.forecast_horizon,
    )
    train_cfg = TrainConfig(epochs=epochs, seed=seed)
    model, scaler, _ = train_lstm_forecaster(
        x_train=x_train,
        y_train=y_train,
        x_val=x_val,
        y_val=y_val,
        model_config=lstm_cfg,
        train_config=train_cfg,
    )
    lstm_result = evaluate_lstm_on_split(
        model=model,
        scaler=scaler,
        x_eval=x_test,
        y_eval=y_test,
        congestion_threshold=settings.congestion_threshold_pct,
        split="test",
    )
    results.append(lstm_result)

    save_model_bundle(
        model_dir=out_dir,
        model=model,
        scaler=scaler,
        config=lstm_cfg,
        test_metrics=lstm_result,
    )
    bench_path = out_dir / "benchmark_results.json"
    bench_path.write_text(
        json.dumps([r.model_dump() for r in results], indent=2),
        encoding="utf-8",
    )
    return results


if __name__ == "__main__":
    benchmark_results = run_benchmark()
    print(f"{'Model':<18} {'RMSE':>8} {'MAE':>8} {'R2':>8} {'F1':>8} {'p95(ms)':>9}")
    print("-" * 64)
    for res in benchmark_results:
        print(
            f"{res.model_name:<18} {res.rmse:>8.3f} {res.mae:>8.3f} "
            f"{res.r2:>8.3f} {res.f1:>8.3f} {res.inference_p95_ms:>9.3f}"
        )
