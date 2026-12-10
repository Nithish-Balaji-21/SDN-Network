"""Phase 6 edge-case, failure-mode, and validation tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.exceptions import ModelNotReadyError
from app.main import create_app
from app.ml.dataset import build_windows, chronological_split, generate_multi_regime_dataset
from app.ml.inference import ForecastService
from app.schemas import RoutingMode, TelemetrySample
from app.sdn.routing import select_path
from app.sdn.topology import SpineLeafTopology


def test_ml_edge_cases_and_missing_model(tmp_path: Path) -> None:
    # Too-small dataset for 3-way split
    small_df = generate_multi_regime_dataset(points=15, seed=1)
    with pytest.raises(ValueError, match="Dataset too small"):
        chronological_split(small_df)

    # Windowing with insufficient rows returns empty arrays
    x_empty, y_empty = build_windows(
        small_df,
        window_size=20,
        horizon=6,
        feature_cols=("link_utilization_percent",),
    )
    assert x_empty.shape == (0, 20, 1)
    assert y_empty.shape == (0, 6)

    # Missing model raises ModelNotReadyError
    service = ForecastService(tmp_path / "nonexistent")
    assert service.load() is False
    with pytest.raises(ModelNotReadyError):
        service.predict([
            TelemetrySample(
                link_utilization_percent=40.0,
                latency_ms=5.0,
                packet_loss_percent=0.1,
                queue_depth=15.0,
                flow_count=50,
            )
        ])


def test_topology_and_routing_unknown_nodes() -> None:
    topo = SpineLeafTopology()
    assert topo.get_candidate_paths("unknown-src", "h3") == []
    path, reason = select_path(
        topo, "flow-x", "unknown-src", "h3", RoutingMode.PREDICTIVE, {}
    )
    assert path == []
    assert reason == "no_path"


def test_api_503_when_model_missing_and_422_on_invalid_ingest(tmp_path: Path) -> None:
    settings = Settings(
        enable_background_sim=False,
        database_path=tmp_path / "edge.db",
        model_dir=tmp_path / "empty_models",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        pred_resp = client.get("/api/v1/predictions")
        assert pred_resp.status_code == 503
        assert pred_resp.json()["error"]["code"] == "model_not_ready"

        bad_ingest = client.post(
            "/api/v1/telemetry/ingest",
            json={
                "link_id": "l1-s1",
                "link_utilization_percent": 150.0,  # out of [0, 100]
                "latency_ms": 5.0,
                "packet_loss_percent": 0.1,
                "queue_depth": 12.0,
                "flow_count": 40,
            },
        )
        assert bad_ingest.status_code == 422
        assert bad_ingest.json()["error"]["code"] == "request_validation_error"
