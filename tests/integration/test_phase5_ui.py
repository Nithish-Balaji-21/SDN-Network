"""Phase 5 integration tests for the operational web UI and static assets."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_ui_index_and_static_assets(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    settings = Settings(
        enable_background_sim=False,
        database_path=tmp_path / "ui_test.db",
        model_dir=repo_root / "artifacts" / "models",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        html_resp = client.get("/")
        assert html_resp.status_code == 200
        assert "text/html" in html_resp.headers["content-type"]
        html = html_resp.text
        assert "NetPulse" in html
        assert "Spine-Leaf Topology" in html
        assert "Held-Out Test Benchmark Comparison" in html
        # Ensure legacy hackathon slop is gone
        assert "#667eea" not in html
        assert "Hackathon" not in html
        assert "ROI" not in html

        css_resp = client.get("/static/css/app.css")
        assert css_resp.status_code == 200
        assert "--accent: #3b82f6" in css_resp.text

        js_resp = client.get("/static/js/app.js")
        assert js_resp.status_code == 200
        assert "/api/v1/predictions" in js_resp.text
