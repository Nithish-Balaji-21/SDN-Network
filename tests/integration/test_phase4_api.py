"""Phase 4 integration tests for all v1 SDN, ML, and simulation endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import create_app


def test_v1_endpoints_end_to_end(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    settings = Settings(
        enable_background_sim=False,
        database_path=tmp_path / "api_test.db",
        model_dir=repo_root / "artifacts" / "models",
        ingest_api_key="test-ingest-key",
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    with TestClient(app) as client:
        assert client.get("/api/v1/topology").status_code == 200
        metrics_resp = client.get("/api/v1/metrics")
        assert metrics_resp.status_code == 200
        assert metrics_resp.json()["active"] is not None

        hist_resp = client.get("/api/v1/metrics/history?limit=10")
        assert hist_resp.status_code == 200
        assert len(hist_resp.json()) == 10

        flows_resp = client.get("/api/v1/flows")
        assert flows_resp.status_code == 200
        assert len(flows_resp.json()) >= 1

        scen_resp = client.post(
            "/api/v1/simulation/scenario",
            json={"scenario": "microburst", "routing_mode": "predictive"},
        )
        assert scen_resp.status_code == 200
        assert scen_resp.json()["scenario"] == "microburst"

        step_resp = client.post("/api/v1/simulation/step")
        assert step_resp.status_code == 200

        # Predictions & benchmarks (model trained in Phase 3)
        pred_resp = client.get("/api/v1/predictions")
        assert pred_resp.status_code == 200
        assert len(pred_resp.json()["forecast"]) == settings.forecast_horizon

        bench_resp = client.get("/api/v1/benchmarks")
        assert bench_resp.status_code == 200
        assert len(bench_resp.json()) >= 1

        assert client.get("/api/v1/policy/actions").status_code == 200

        # Live ingest auth check
        payload = {
            "link_id": "l1-s1",
            "link_utilization_percent": 61.5,
            "latency_ms": 5.2,
            "packet_loss_percent": 0.1,
            "queue_depth": 24.0,
            "flow_count": 80,
            "throughput_mbps": 6.15,
            "source": "ryu",
        }
        assert client.post("/api/v1/telemetry/ingest", json=payload).status_code == 401
        ok_ingest = client.post(
            "/api/v1/telemetry/ingest",
            json=payload,
            headers={"X-API-Key": "test-ingest-key"},
        )
        assert ok_ingest.status_code == 200
        assert ok_ingest.json()["source"] == "ryu"
