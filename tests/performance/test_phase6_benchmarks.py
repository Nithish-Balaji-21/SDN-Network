"""Phase 6 performance benchmarks for ML inference and REST API latency."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.ml.inference import ForecastService
from app.schemas import TelemetrySample


def test_inference_and_api_latency_benchmarks(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    model_dir = repo_root / "artifacts" / "models"

    service = ForecastService(model_dir)
    assert service.load() is True

    samples = [
        TelemetrySample(
            link_id="l1-s1",
            link_utilization_percent=45.0 + (i % 15),
            latency_ms=6.0 + (i % 5) * 0.4,
            packet_loss_percent=0.1,
            queue_depth=25.0 + (i % 10),
            flow_count=90,
        )
        for i in range(30)
    ]

    # Warmup call
    service.predict(samples, window_size=24, mc_samples=20)

    inf_latencies_ms: list[float] = []
    for _ in range(15):
        t0 = time.perf_counter()
        service.predict(samples, window_size=24, mc_samples=20)
        inf_latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    inf_p95 = float(np.percentile(inf_latencies_ms, 95))
    assert inf_p95 < 150.0, f"MC-Dropout inference p95 too high: {inf_p95:.2f}ms"

    settings = Settings(
        enable_background_sim=False,
        database_path=tmp_path / "bench.db",
        model_dir=model_dir,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        api_latencies_ms: list[float] = []
        for _ in range(20):
            t0 = time.perf_counter()
            r = client.get("/api/v1/metrics")
            assert r.status_code == 200
            api_latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        api_p95 = float(np.percentile(api_latencies_ms, 95))
        assert api_p95 < 50.0, f"/api/v1/metrics p95 too high: {api_p95:.2f}ms"
