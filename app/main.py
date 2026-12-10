"""FastAPI application entrypoint and lifecycle management."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app import __version__
from app.api.routes_ml import router as ml_router
from app.api.routes_sim import router as sim_router
from app.api.routes_telemetry import router as telemetry_router
from app.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.security import configure_cors
from app.logging_config import configure_logging
from app.ml.inference import ForecastService
from app.schemas import HealthResponse
from app.sdn.simulator import FabricSimulator
from app.storage.repository import TelemetryRepository

logger = logging.getLogger(__name__)


async def _simulation_loop(app: FastAPI) -> None:
    """Periodic simulation tick updating fabric state and forecast-guided policy."""
    settings: Settings = app.state.settings
    sim: FabricSimulator = app.state.simulator
    service: ForecastService = app.state.forecast_service
    repo: TelemetryRepository = app.state.repository

    while True:
        try:
            predicted_max: float | None = None
            if service.is_loaded and len(sim.telemetry_history) >= settings.window_size:
                forecast = service.predict(
                    recent_samples=list(sim.telemetry_history),
                    window_size=settings.window_size,
                    interval_seconds=settings.tick_interval_seconds,
                    congestion_threshold=settings.congestion_threshold_pct,
                    mc_samples=settings.mc_dropout_samples,
                )
                if forecast.forecast:
                    predicted_max = max(pt.predicted_utilization for pt in forecast.forecast)

            prev_actions = len(sim.policy_actions)
            sample = sim.step(predicted_max_util=predicted_max)
            repo.save_telemetry(sample)
            if len(sim.policy_actions) > prev_actions:
                repo.save_policy_action(sim.policy_actions[-1])
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Simulation loop error: %s", exc)
        await asyncio.sleep(settings.tick_interval_seconds)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize runtime state on startup and clean up on shutdown."""
    settings: Settings = app.state.settings
    settings.model_dir.mkdir(parents=True, exist_ok=True)
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)

    repository = TelemetryRepository(settings.database_path)
    forecast_service = ForecastService(settings.model_dir)
    model_loaded = forecast_service.load()

    simulator = FabricSimulator(
        seed=settings.random_seed,
        congestion_threshold=settings.congestion_threshold_pct,
    )
    if settings.telemetry_mode == "simulation":
        simulator.warmup(ticks=max(settings.window_size, 24))

    app.state.repository = repository
    app.state.forecast_service = forecast_service
    app.state.simulator = simulator
    app.state.model_loaded = model_loaded

    sim_task: asyncio.Task[None] | None = None
    if settings.telemetry_mode == "simulation" and settings.enable_background_sim:
        sim_task = asyncio.create_task(_simulation_loop(app))

    logger.info(
        "NetPulse started (env=%s, mode=%s, model_loaded=%s)",
        settings.environment,
        settings.telemetry_mode,
        model_loaded,
    )
    try:
        yield
    finally:
        if sim_task is not None:
            sim_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sim_task
        logger.info("NetPulse shutting down")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()
    configure_logging(
        level=resolved_settings.log_level,
        json_logs=resolved_settings.environment == "production",
    )

    app = FastAPI(
        title=resolved_settings.app_name,
        version=__version__,
        description="Predictive SDN Traffic Engineering & Congestion Forecasting API",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.model_loaded = False

    configure_cors(app, resolved_settings)
    register_exception_handlers(app)

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next: object) -> Response:
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        start = time.perf_counter()
        response: Response = await call_next(request)  # type: ignore[operator]
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = f"{elapsed_ms:.2f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        logger.debug(
            "%s %s -> %s (%.2fms, request_id=%s)",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            request_id,
        )
        return response

    @app.get("/health", response_model=HealthResponse, tags=["system"])
    async def health() -> HealthResponse:
        """Liveness probe returning service status and active mode."""
        return HealthResponse(
            status="ok",
            version=__version__,
            telemetry_mode=resolved_settings.telemetry_mode,
            model_loaded=bool(getattr(app.state, "model_loaded", False)),
        )

    @app.get("/ready", response_model=HealthResponse, tags=["system"])
    async def ready() -> HealthResponse:
        """Readiness probe indicating whether the service is ready to serve traffic."""
        is_ready = resolved_settings.telemetry_mode == "simulation" or bool(
            getattr(app.state, "model_loaded", False)
        )
        return HealthResponse(
            status="ok" if is_ready else "degraded",
            version=__version__,
            telemetry_mode=resolved_settings.telemetry_mode,
            model_loaded=bool(getattr(app.state, "model_loaded", False)),
        )

    app.include_router(telemetry_router)
    app.include_router(ml_router)
    app.include_router(sim_router)

    static_dir = resolved_settings.base_dir / "app" / "static"
    templates_dir = resolved_settings.base_dir / "app" / "templates"
    if static_dir.exists():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    templates = Jinja2Templates(directory=str(templates_dir))

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def index(request: Request) -> Response:
        """Serve the operational traffic engineering console."""
        return templates.TemplateResponse(request, "index.html")

    return app


app = create_app()
