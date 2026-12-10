"""Phase 2 integration tests for FastAPI core, exception handling, and security."""

from __future__ import annotations

from fastapi import Depends
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.exceptions import ResourceNotFoundError
from app.core.security import verify_ingest_api_key
from app.main import create_app


def test_health_and_ready_endpoints() -> None:
    app = create_app(Settings(environment="development", telemetry_mode="simulation"))
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["telemetry_mode"] == "simulation"
        assert "X-Request-ID" in resp.headers
        assert "X-Process-Time-Ms" in resp.headers
        assert resp.headers.get("X-Content-Type-Options") == "nosniff"
        assert resp.headers.get("X-Frame-Options") == "DENY"

        ready_resp = client.get("/ready")
        assert ready_resp.status_code == 200
        assert ready_resp.json()["status"] == "ok"


def test_centralized_domain_exception_handler() -> None:
    app = create_app(Settings())

    @app.get("/_test/not-found")
    async def _raise_not_found() -> None:
        raise ResourceNotFoundError("Link l9-s9 does not exist", {"link_id": "l9-s9"})

    with TestClient(app) as client:
        resp = client.get("/_test/not-found", headers={"X-Request-ID": "req-abc123"})
        assert resp.status_code == 404
        payload = resp.json()
        assert payload["error"]["code"] == "not_found"
        assert payload["error"]["request_id"] == "req-abc123"
        assert payload["error"]["details"]["link_id"] == "l9-s9"


def test_ingest_api_key_guard() -> None:
    settings = Settings(ingest_api_key="super-secret-key")
    app = create_app(settings)

    # Override dependency to use our test settings instance
    from app.config import get_settings

    app.dependency_overrides[get_settings] = lambda: settings

    @app.post("/_test/ingest", dependencies=[Depends(verify_ingest_api_key)])
    async def _ingest() -> dict[str, str]:
        return {"status": "accepted"}

    with TestClient(app) as client:
        unauthorized = client.post("/_test/ingest")
        assert unauthorized.status_code == 401
        assert unauthorized.json()["error"]["code"] == "unauthorized"

        wrong_key = client.post("/_test/ingest", headers={"X-API-Key": "wrong"})
        assert wrong_key.status_code == 401

        authorized = client.post("/_test/ingest", headers={"X-API-Key": "super-secret-key"})
        assert authorized.status_code == 200
        assert authorized.json() == {"status": "accepted"}
