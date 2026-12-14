import asyncio
import logging
import os
import re
import subprocess
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from tripplanner.ai.assistant import TripAssistantService
from tripplanner.ai.budget import DailyBudget
from tripplanner.ai.circuit_breaker import CircuitBreaker
from tripplanner.ai.gateway import ProviderGateway
from tripplanner.ai.orchestrator import PlanOrchestrator
from tripplanner.auth import AuthService
from tripplanner.config import Settings
from tripplanner.email import (
    DevelopmentVerificationMailer,
    SMTPVerificationMailer,
    VerificationMailer,
)
from tripplanner.errors import ErrorCode, TripPlannerError, error_response
from tripplanner.observability import (
    install_jsonl_logging,
    install_stdout_logging,
    remove_jsonl_logging,
    remove_stdout_logging,
)
from tripplanner.providers.factory import create_provider, provider_fingerprint
from tripplanner.routes import (
    build_assistant_router,
    build_auth_router,
    build_health_router,
    build_jobs_router,
    build_pages_router,
    build_settings_router,
    render_plan_ics,
    render_plan_markdown,
    serialize_job,
)
from tripplanner.services.google_maps import GoogleMapsService
from tripplanner.services.live_travel import LiveTravelService
from tripplanner.services.trip_planning import TripPlanningService
from tripplanner.storage.postgres import PostgresDatabase, initialize_schema
from tripplanner.storage.sqlite_store import SQLiteTripPlannerStore
from tripplanner.storage.store import (
    MemoryTripPlannerStore,
    PostgresTripPlannerStore,
    TripPlannerStore,
)
from tripplanner.worker import JobWorker

logger = logging.getLogger("tripplanner")
REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9._-]{1,128}\Z")
SAFE_ERROR_FIELDS = {
    "destination",
    "origin",
    "start_date",
    "end_date",
    "currency",
    "budget",
    "traveler_count",
    "interests",
    "constraints",
    "travel_style",
    "accommodation_type",
    "weather_required",
    "plan_id",
    "days",
    "expected_version",
    "question",
}
TERMINAL_JOB_STATUSES = {"completed", "failed", "cancelled", "interrupted"}
PUBLIC_AUTH_PATHS = {
    "/api/v1/auth/register",
    "/api/v1/auth/verify-email",
    "/api/v1/auth/resend-verification",
    "/api/v1/auth/password-reset",
    "/api/v1/auth/password-reset/confirm",
    "/api/v1/auth/login",
}


def _commit_hash() -> str:
    render_commit = os.environ.get("RENDER_GIT_COMMIT", "").strip()
    if re.fullmatch(r"[0-9a-fA-F]{7,40}", render_commit):
        return render_commit[:12].lower()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=1,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    commit = result.stdout.strip()
    return commit if re.fullmatch(r"[0-9a-fA-F]{7,40}", commit) else "unknown"


def create_app(
    settings: Settings | None = None,
    store: TripPlannerStore | None = None,
    email_sender: VerificationMailer | None = None,
) -> FastAPI:
    app_settings = settings or Settings()
    commit_hash = _commit_hash()
    database = (
        PostgresDatabase(app_settings)
        if store is None and app_settings.storage_backend == "postgres"
        else None
    )
    repository = store or (
        PostgresTripPlannerStore(database)
        if database
        else (
            SQLiteTripPlannerStore(app_settings.sqlite_path)
            if app_settings.storage_backend == "sqlite"
            else MemoryTripPlannerStore()
        )
    )
    trip_planning_service = TripPlanningService(repository, app_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        worker_task: asyncio.Task[None] | None = None
        log_handler = install_jsonl_logging(app_settings)
        stdout_handler = None
        try:
            if app_settings.app_env == "production":
                stdout_handler = install_stdout_logging()
            try:
                if database is not None:
                    await database.open()
                    await initialize_schema(database)
                elif isinstance(repository, SQLiteTripPlannerStore):
                    await repository.initialize()
                await repository.initialize_provider_mode(
                    app_settings.default_provider_mode
                )
                if (
                    app_settings.storage_backend in {"memory", "sqlite"}
                    or app_settings.run_worker_in_web
                ):
                    worker = JobWorker(
                        repository,
                        orchestrator,
                        app_settings,
                        orchestrators=orchestrators,
                    )
                    worker_task = asyncio.create_task(worker.run())
                yield
            finally:
                if worker_task is not None:
                    worker_task.cancel()
                    await asyncio.gather(worker_task, return_exceptions=True)
                if database is not None:
                    await database.close()
                elif isinstance(repository, SQLiteTripPlannerStore):
                    await repository.close()
        finally:
            remove_jsonl_logging(log_handler)
            if stdout_handler is not None:
                remove_stdout_logging(stdout_handler)

    app = FastAPI(
        title="TripPlanner AI — планування подорожей",
        description="Сервіс облікових записів, збережених подорожей і планування маршрутів.",
        version="0.2.0",
        lifespan=lifespan,
    )
    if app_settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=app_settings.cors_origins,
            allow_credentials=True,
            allow_methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=[
                "Content-Type",
                "Idempotency-Key",
                "Last-Event-ID",
                "X-CSRF-Token",
                "X-Request-ID",
            ],
            expose_headers=["Location", "Retry-After", "X-Request-ID"],
        )
    app.mount(
        "/assets",
        StaticFiles(directory=Path(__file__).parent / "static"),
        name="assets",
    )

    providers = {
        mode: create_provider(app_settings, mode)
        for mode in ("mock", "ollama", "openai_compat")
    }
    provider = providers[app_settings.default_provider_mode]
    daily_budget = DailyBudget(app_settings, repository)
    zero_cost_budget = DailyBudget(
        app_settings.model_copy(
            update={
                "input_cost_per_million_tokens": Decimal("0"),
                "output_cost_per_million_tokens": Decimal("0"),
            }
        ),
        repository,
    )
    live_travel_service = LiveTravelService(
        nominatim_base_url=str(app_settings.nominatim_base_url)
    )
    google_maps_service = GoogleMapsService(app_settings.google_maps_api_key)
    provider_semaphore = asyncio.Semaphore(
        app_settings.max_concurrent_ai_requests
    )
    def _build_circuit_breakers() -> dict[str, CircuitBreaker]:
        return {
            mode: CircuitBreaker(
                app_settings.circuit_breaker_failure_threshold,
                app_settings.circuit_breaker_recovery_seconds,
            )
            for mode in providers
        }

    def _build_gateways(
        breakers: dict[str, CircuitBreaker], *, mode_prefix: str = ""
    ) -> dict[str, ProviderGateway]:
        return {
            mode: ProviderGateway(
                selected_provider,
                app_settings,
                breakers[mode],
                provider_semaphore,
                deadline_seconds=(
                    app_settings.ollama_overall_deadline_seconds
                    if mode == "ollama"
                    else app_settings.overall_deadline_seconds
                ),
                breaker_store=repository,
                provider_mode=f"{mode_prefix}{mode}",
            )
            for mode, selected_provider in providers.items()
        }

    circuit_breakers = _build_circuit_breakers()
    provider_gateways = _build_gateways(circuit_breakers)
    assistant_circuit_breakers = _build_circuit_breakers()
    assistant_gateways = _build_gateways(
        assistant_circuit_breakers, mode_prefix="assistant:"
    )
    budgets_by_mode = {
        mode: (daily_budget if mode == "openai_compat" else zero_cost_budget)
        for mode in providers
    }
    orchestrators = {
        mode: PlanOrchestrator(
            selected_provider,
            app_settings,
            budgets_by_mode[mode],
            live_travel_service=live_travel_service,
            fallback_provider=providers["mock"] if mode != "mock" else None,
            provider_gateway=provider_gateways[mode],
            overall_deadline_seconds=(
                app_settings.ollama_overall_deadline_seconds
                if mode == "ollama"
                else app_settings.overall_deadline_seconds
            ),
            cache_store=repository,
            provider_fingerprint=provider_fingerprint(app_settings, mode),
        )
        for mode, selected_provider in providers.items()
    }
    orchestrator = orchestrators[app_settings.default_provider_mode]
    assistant_service = TripAssistantService(
        app_settings,
        assistant_gateways,
        providers,
        budgets_by_mode,
    )

    app.state.settings = app_settings
    app.state.provider = provider
    app.state.providers = providers
    app.state.plan_orchestrators = orchestrators
    app.state.ai_circuit_breakers = circuit_breakers
    app.state.assistant_circuit_breakers = assistant_circuit_breakers
    app.state.live_travel_service = live_travel_service
    app.state.google_maps_service = google_maps_service
    app.state.database = database
    app.state.store = repository
    app.state.trip_planning_service = trip_planning_service
    app.state.auth_service = AuthService(repository, app_settings)
    app.state.email_sender = email_sender or (
        SMTPVerificationMailer(app_settings)
        if app_settings.email_backend == "smtp"
        else DevelopmentVerificationMailer()
    )
    app.state.plan_orchestrator = orchestrator
    app.state.trip_assistant = assistant_service

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        candidate = request.headers.get("X-Request-ID", "")
        request_id = candidate if REQUEST_ID_PATTERN.fullmatch(candidate) else str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        # Allow origin Referer on trip map pages for OpenStreetMap tile usage policy;
        # keep strict no-referrer on API, auth, and token-bearing routes.
        is_map_page = request.url.path == "/" or request.url.path.startswith("/trips")
        response.headers["Referrer-Policy"] = (
            "strict-origin-when-cross-origin" if is_map_page else "no-referrer"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/assets/"):
            response.headers.setdefault("Cache-Control", "no-cache, must-revalidate")
        return response

    @app.exception_handler(RequestValidationError)
    async def request_validation_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        fields = sorted(
            {
                str(part)
                for error in exc.errors()
                for part in error["loc"]
                if part in SAFE_ERROR_FIELDS
            }
        )
        return error_response(
            request, ErrorCode.INVALID_REQUEST, fields=fields or ["request"]
        )

    @app.exception_handler(TripPlannerError)
    async def tripplanner_error_handler(
        request: Request, exc: TripPlannerError
    ) -> JSONResponse:
        return error_response(request, exc.code, retry_after=exc.retry_after)

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Unhandled request failure",
            extra={
                "request_id": request.state.request_id,
                "exception_type": type(exc).__name__,
            },
        )
        return error_response(request, ErrorCode.INTERNAL)

    app.include_router(build_pages_router())
    app.include_router(
        build_health_router(
            app_settings, repository, database, circuit_breakers, commit_hash
        )
    )
    app.include_router(build_auth_router(app_settings, repository))
    app.include_router(build_settings_router(app_settings, repository))
    app.include_router(build_jobs_router(trip_planning_service))
    app.include_router(build_assistant_router(repository, assistant_service))

    return app


app = create_app()

__all__ = [
    "PUBLIC_AUTH_PATHS",
    "REQUEST_ID_PATTERN",
    "SAFE_ERROR_FIELDS",
    "TERMINAL_JOB_STATUSES",
    "app",
    "create_app",
    "render_plan_ics",
    "render_plan_markdown",
    "serialize_job",
]
