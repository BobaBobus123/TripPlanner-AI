import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import subprocess
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, FastAPI, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from tripplanner.ai.budget import DailyBudget
from tripplanner.ai.circuit_breaker import CircuitBreaker
from tripplanner.ai.gateway import ProviderGateway
from tripplanner.ai.orchestrator import PlanOrchestrator
from tripplanner.auth import AuthService, auth_attempt_key, require_user
from tripplanner.config import Settings
from tripplanner.email import (
    DevelopmentVerificationMailer,
    SMTPVerificationMailer,
    VerificationMailer,
)
from tripplanner.errors import ErrorCode, TripPlannerError, error_response
from tripplanner.models import (
    DestinationSearchResponse,
    DemoAccessRequest,
    DeleteAccountRequest,
    GoogleMapsInfo,
    ItineraryActivity,
    PlanEditRequest,
    PlanEnvelope,
    JobCreatedResponse,
    JobEnvelope,
    JobListResponse,
    LoginRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    PlanRequest,
    PlanRevisionsResponse,
    PlanResponse,
    ProviderModeRequest,
    RegisterRequest,
    ResendVerificationRequest,
    VerifyEmailRequest,
)
from tripplanner.observability import (
    install_jsonl_logging,
    install_stdout_logging,
    remove_jsonl_logging,
    remove_stdout_logging,
)
from tripplanner.providers.factory import create_provider, provider_fingerprint
from tripplanner.storage.postgres import PostgresDatabase, initialize_schema
from tripplanner.storage.store import (
    MemoryTripPlannerStore,
    PostgresTripPlannerStore,
    TripPlannerStore,
)
from tripplanner.storage.sqlite_store import SQLiteTripPlannerStore
from tripplanner.services.live_travel import LiveTravelService
from tripplanner.services.google_maps import GoogleMapsService
from tripplanner.services.trip_planning import TripPlanningService
from tripplanner.ui import index_page
from tripplanner.worker import JobWorker
from tripplanner.ai.prompt import PROMPT_VERSION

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
}
TERMINAL_JOB_STATUSES = {"completed", "failed", "cancelled", "interrupted"}
PUBLIC_AUTH_PATHS = {
    "/api/v1/auth/register",
    "/api/v1/auth/verify-email",
    "/api/v1/auth/resend-verification",
    "/api/v1/auth/password-reset",
    "/api/v1/auth/password-reset/confirm",
    "/api/v1/auth/login",
    "/api/v1/demo/access",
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
        if app_settings.storage_backend == "postgres"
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
                "X-Demo-Token",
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
    circuit_breakers = {
        mode: CircuitBreaker(
            app_settings.circuit_breaker_failure_threshold,
            app_settings.circuit_breaker_recovery_seconds,
        )
        for mode in providers
    }
    orchestrators = {
        mode: PlanOrchestrator(
            selected_provider,
            app_settings,
            daily_budget if mode == "openai_compat" else zero_cost_budget,
            live_travel_service=live_travel_service,
            fallback_provider=providers["mock"] if mode != "mock" else None,
            provider_gateway=ProviderGateway(
                selected_provider,
                app_settings,
                circuit_breakers[mode],
                provider_semaphore,
                deadline_seconds=(
                    app_settings.ollama_overall_deadline_seconds
                    if mode == "ollama"
                    else app_settings.overall_deadline_seconds
                ),
                breaker_store=repository,
                provider_mode=mode,
            ),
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
    app.state.settings = app_settings
    app.state.provider = provider
    app.state.providers = providers
    app.state.plan_orchestrators = orchestrators
    app.state.ai_circuit_breakers = circuit_breakers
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

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        candidate = request.headers.get("X-Request-ID", "")
        request_id = candidate if REQUEST_ID_PATTERN.fullmatch(candidate) else str(uuid4())
        request.state.request_id = request_id
        demo_secret = (
            app_settings.demo_token.get_secret_value()
            if app_settings.demo_token is not None
            else None
        )
        protected_api = (
            request.url.path.startswith("/api/v1/")
            and request.url.path not in PUBLIC_AUTH_PATHS
            and request.method != "OPTIONS"
        )
        if protected_api and demo_secret is not None:
            supplied = request.headers.get("X-Demo-Token", "")
            cookie = request.cookies.get("tripplanner_demo", "")
            expected_cookie = hmac.new(
                demo_secret.encode("utf-8"),
                b"TripPlanner demo access v1",
                hashlib.sha256,
            ).hexdigest()
            token_valid = secrets.compare_digest(
                supplied.encode("utf-8"), demo_secret.encode("utf-8")
            )
            cookie_valid = secrets.compare_digest(cookie, expected_cookie)
            if not (token_valid or cookie_valid):
                response = error_response(
                    request, ErrorCode.DEMO_ACCESS_REQUIRED
                )
                response.headers["X-Request-ID"] = request_id
                response.headers["Referrer-Policy"] = "no-referrer"
                return response
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["Referrer-Policy"] = "no-referrer"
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

    @app.get("/", include_in_schema=False)
    async def home():
        return index_page()

    @app.post("/api/v1/demo/access", include_in_schema=False)
    async def grant_demo_access(
        payload: DemoAccessRequest, response: Response
    ) -> Response:
        configured = app_settings.demo_token
        if configured is None:
            return Response(status_code=204)
        expected = configured.get_secret_value()
        if not secrets.compare_digest(
            payload.token.encode("utf-8"), expected.encode("utf-8")
        ):
            raise TripPlannerError(ErrorCode.DEMO_ACCESS_REQUIRED)
        secure = (
            app_settings.session_cookie_secure
            if app_settings.session_cookie_secure is not None
            else app_settings.app_env == "production"
        )
        cookie_value = hmac.new(
            expected.encode("utf-8"),
            b"TripPlanner demo access v1",
            hashlib.sha256,
        ).hexdigest()
        response.set_cookie(
            "tripplanner_demo",
            cookie_value,
            max_age=12 * 60 * 60,
            httponly=True,
            secure=secure,
            samesite="lax",
            path="/",
        )
        response.status_code = 204
        return response

    @app.get("/login", include_in_schema=False)
    @app.get("/register", include_in_schema=False)
    @app.get("/verify-email", include_in_schema=False)
    @app.get("/forgot-password", include_in_schema=False)
    @app.get("/reset-password", include_in_schema=False)
    @app.get("/dashboard", include_in_schema=False)
    @app.get("/trips", include_in_schema=False)
    @app.get("/account", include_in_schema=False)
    @app.get("/new", include_in_schema=False)
    async def ui_page():
        return index_page()

    @app.get("/trips/{job_id:uuid}", include_in_schema=False)
    async def trip_page(job_id: UUID):
        return index_page()

    @app.get("/health", summary="Перевірити стан сервісу")
    async def health():
        if database is not None:
            await database.health_check()
        mode = await repository.get_provider_mode(
            app_settings.default_provider_mode
        )
        circuit_breaker_snapshots = {
            provider_mode: await repository.get_provider_circuit_snapshot(
                provider_mode,
                recovery_seconds=app_settings.circuit_breaker_recovery_seconds,
            )
            for provider_mode in circuit_breakers
        }
        return {
            "status": "ok" if app_settings.ai_enabled else "degraded",
            "commit": commit_hash,
            "checks": {
                "ready": True,
                "prompt_version": PROMPT_VERSION,
                "storage": app_settings.storage_backend,
                "ai_enabled": app_settings.ai_enabled,
                "circuit_breaker_scope": (
                    "process"
                    if app_settings.storage_backend == "memory"
                    else "shared_store"
                ),
                "circuit_breakers": circuit_breaker_snapshots,
                "provider": mode,
                "ai_mode": (
                    "demo" if mode == "mock" else "local" if mode == "ollama" else "live"
                ),
                "model": (
                    app_settings.ollama_model
                    if mode == "ollama"
                    else app_settings.openai_compat_model
                    if mode == "openai_compat"
                    else None
                ),
            },
        }

    @app.api_route("/health/live", methods=["GET", "HEAD"], include_in_schema=False)
    async def liveness():
        return {"status": "alive"}

    @app.get("/health/ready", include_in_schema=False)
    async def readiness():
        if database is not None:
            await database.health_check()
        return {"status": "ready", "storage": app_settings.storage_backend}

    def set_session_cookie(response: Response, token: str) -> None:
        secure = (
            app_settings.session_cookie_secure
            if app_settings.session_cookie_secure is not None
            else app_settings.app_env == "production"
        )
        response.set_cookie(
            "tripplanner_session",
            token,
            max_age=app_settings.session_ttl_hours * 3600,
            httponly=True,
            secure=secure,
            samesite="lax",
            path="/",
        )

    def make_verification_url(token: str) -> str:
        if app_settings.email_backend == "development":
            return f"/verify-email#token={quote(token, safe='')}"
        base_url = str(app_settings.public_base_url).rstrip("/")
        return f"{base_url}/verify-email#token={quote(token, safe='')}"

    def make_password_reset_url(token: str) -> str:
        if app_settings.email_backend == "development":
            return f"/reset-password#token={quote(token, safe='')}"
        base_url = str(app_settings.public_base_url).rstrip("/")
        return f"{base_url}/reset-password#token={quote(token, safe='')}"

    async def send_verification(user: dict[str, Any]) -> str | None:
        token = await app.state.auth_service.issue_email_verification(user["id"])
        verification_url = make_verification_url(token)
        await app.state.email_sender.send_verification(user["email"], verification_url)
        if app_settings.email_backend == "development":
            return verification_url
        return None

    @app.post("/api/v1/auth/register", status_code=201, summary="Створити обліковий запис")
    async def register(payload: RegisterRequest, request: Request):
        app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key("register", client_ip)
        if not await repository.record_login_attempt(attempt_key, 900, 10):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        await app.state.auth_service.register(payload.email, payload.password)
        return {
            "message": "Обліковий запис створено. Тепер можна увійти.",
        }

    @app.post(
        "/api/v1/auth/verify-email",
        summary="Підтвердити електронну пошту",
    )
    async def verify_email(payload: VerifyEmailRequest, request: Request):
        app.state.auth_service.validate_origin(request)
        user = await app.state.auth_service.verify_email(payload.token)
        if user is None:
            raise TripPlannerError(ErrorCode.INVALID_VERIFICATION_TOKEN)
        return {"message": "Електронну пошту підтверджено. Тепер можна увійти."}

    @app.post(
        "/api/v1/auth/resend-verification",
        summary="Повторно надіслати лист підтвердження",
    )
    async def resend_verification(
        payload: ResendVerificationRequest,
        request: Request,
    ):
        app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key(
            "resend-verification",
            f"{client_ip}:{payload.email}",
        )
        if not await repository.record_login_attempt(attempt_key, 900, 3):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        user = await repository.get_user_by_email(payload.email)
        verification_url = None
        if user is not None and not user.get("email_verified", False):
            verification_url = await send_verification(user)
        return {
            "message": "Якщо для цієї адреси є непідтверджений обліковий запис, ми надіслали лист.",
            "verification_url": verification_url,
            "development_only": app_settings.email_backend == "development",
        }

    @app.post(
        "/api/v1/auth/password-reset",
        summary="Запросити відновлення пароля",
    )
    async def request_password_reset(
        payload: PasswordResetRequest,
        request: Request,
    ):
        app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key(
            "password-reset",
            f"{client_ip}:{payload.email}",
        )
        if not await repository.record_login_attempt(attempt_key, 900, 3):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        user = await repository.get_user_by_email(payload.email)
        reset_url = None
        if user is not None:
            token = await app.state.auth_service.issue_password_reset(user["id"])
            reset_url = make_password_reset_url(token)
            await app.state.email_sender.send_password_reset(
                user["email"], reset_url
            )
            if app_settings.email_backend != "development":
                reset_url = None
        elif app_settings.email_backend == "development":
            reset_url = make_password_reset_url(uuid4().hex)
        return {
            "message": "Якщо обліковий запис із цією адресою існує, ми надіслали інструкцію з відновлення.",
            "reset_url": reset_url,
            "development_only": app_settings.email_backend == "development",
        }

    @app.post(
        "/api/v1/auth/password-reset/confirm",
        summary="Задати новий пароль",
    )
    async def confirm_password_reset(
        payload: PasswordResetConfirmRequest,
        request: Request,
    ):
        app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key("password-reset-confirm", client_ip)
        if not await repository.record_login_attempt(attempt_key, 900, 10):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        await app.state.auth_service.reset_password(payload.token, payload.password)
        return {"message": "Пароль змінено. Увійдіть із новим паролем."}

    @app.post("/api/v1/auth/login", summary="Увійти до облікового запису")
    async def login(payload: LoginRequest, request: Request, response: Response):
        app.state.auth_service.validate_origin(request)
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key("login", client_ip)
        user, token, csrf_token = await app.state.auth_service.login(
            payload.email, payload.password, attempt_key
        )
        set_session_cookie(response, token)
        return {"user": {"id": user["id"], "email": user["email"]}, "csrf_token": csrf_token}

    @app.get("/api/v1/auth/me", summary="Перевірити активний обліковий запис")
    async def current_user(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
        return {
            "user": {"id": user["id"], "email": user["email"]},
            "csrf_token": user["csrf_token"],
        }

    @app.delete(
        "/api/v1/auth/account",
        status_code=204,
        summary="Безповоротно видалити обліковий запис і всі подорожі",
    )
    async def delete_account(
        payload: DeleteAccountRequest,
        request: Request,
        response: Response,
        user: dict[str, Any] = Depends(require_user),
    ) -> None:
        client_ip = request.client.host if request.client else "unknown"
        attempt_key = auth_attempt_key(
            f"delete-account:{user['id']}",
            client_ip,
        )
        if not await repository.record_login_attempt(attempt_key, 900, 5):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)
        await app.state.auth_service.delete_account(user["id"], payload.password)
        await repository.clear_login_attempts(attempt_key)
        response.delete_cookie(
            "tripplanner_session",
            path="/",
            httponly=True,
            secure=(
                app_settings.session_cookie_secure
                if app_settings.session_cookie_secure is not None
                else app_settings.app_env == "production"
            ),
            samesite="lax",
        )

    @app.post("/api/v1/auth/logout", status_code=204, summary="Вийти з облікового запису")
    async def logout(
        request: Request,
        response: Response,
        _: dict[str, Any] = Depends(require_user),
    ) -> None:
        await app.state.auth_service.logout(request)
        response.delete_cookie(
            "tripplanner_session",
            path="/",
            httponly=True,
            secure=(
                app_settings.session_cookie_secure
                if app_settings.session_cookie_secure is not None
                else app_settings.app_env == "production"
            ),
            samesite="lax",
        )

    def is_app_admin(user: dict[str, Any]) -> bool:
        return bool(
            app_settings.app_admin_email
            and user.get("email", "").strip().lower() == app_settings.app_admin_email
        )

    def provider_settings(mode: str, user: dict[str, Any]) -> dict[str, Any]:
        available_modes = ["mock"]
        if app_settings.ollama_available:
            available_modes.append("ollama")
        if app_settings.openai_compat_available:
            available_modes.append("openai_compat")
        return {
            "mode": mode,
            "available_modes": available_modes,
            "is_admin": is_app_admin(user),
            "admin_configured": app_settings.app_admin_email is not None,
            "model": (
                app_settings.ollama_model
                if mode == "ollama"
                else app_settings.openai_compat_model
                if mode == "openai_compat"
                else None
            ),
        }

    @app.get("/api/v1/settings/provider", summary="Перевірити режим AI-провайдера")
    async def get_provider_settings(
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        mode = await repository.get_provider_mode(
            app_settings.default_provider_mode
        )
        return provider_settings(mode, user)

    @app.put("/api/v1/settings/provider", summary="Змінити глобальний режим AI")
    async def update_provider_settings(
        payload: ProviderModeRequest,
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        if not is_app_admin(user):
            raise TripPlannerError(ErrorCode.NOT_FOUND)
        if (
            payload.mode == "openai_compat"
            and not app_settings.openai_compat_available
        ):
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        if payload.mode == "ollama" and not app_settings.ollama_available:
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        await repository.set_provider_mode(payload.mode)
        return provider_settings(payload.mode, user)

    @app.get(
        "/api/v1/settings/account-provider",
        summary="Перевірити особистий режим AI",
    )
    async def get_account_provider_settings(
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        default_mode = await repository.get_provider_mode(
            app_settings.default_provider_mode
        )
        account_mode = await repository.get_account_provider_mode(user["id"])
        mode = account_mode or default_mode
        return {
            "mode": mode,
            "default_mode": default_mode,
            "uses_global_default": account_mode is None,
            **provider_settings(mode, user),
        }

    @app.put(
        "/api/v1/settings/account-provider",
        summary="Зберегти особистий режим AI",
    )
    async def update_account_provider_settings(
        payload: ProviderModeRequest,
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        if (
            payload.mode == "openai_compat"
            and not app_settings.openai_compat_available
        ):
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        if payload.mode == "ollama" and not app_settings.ollama_available:
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        await repository.set_account_provider_mode(user["id"], payload.mode)
        default_mode = await repository.get_provider_mode(
            app_settings.default_provider_mode
        )
        return {
            "mode": payload.mode,
            "default_mode": default_mode,
            "uses_global_default": False,
            **provider_settings(payload.mode, user),
        }

    @app.get(
        "/api/v1/destinations/search",
        response_model=DestinationSearchResponse,
        summary="Знайти міста й регіони",
    )
    async def search_destinations(
        request: Request,
        q: str = Query(min_length=2, max_length=100),
        user: dict[str, Any] = Depends(require_user),
    ) -> DestinationSearchResponse:
        query = q.strip()
        if len(query) < 2:
            raise TripPlannerError(ErrorCode.INVALID_REQUEST)
        try:
            suggestions = await request.app.state.live_travel_service.search_destinations(
                query
            )
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning(
                "Destination search failed",
                extra={"error_type": type(exc).__name__},
            )
            raise TripPlannerError(ErrorCode.LOCATION_SEARCH_UNAVAILABLE) from exc
        return DestinationSearchResponse(suggestions=suggestions)

    @app.post(
        "/api/v1/jobs",
        status_code=202,
        response_model=JobCreatedResponse,
        summary="Поставити створення плану в чергу",
    )
    async def create_job(
        payload: PlanRequest,
        response: Response,
        user: dict[str, Any] = Depends(require_user),
        idempotency_key: str | None = Header(
            default=None, alias="Idempotency-Key", min_length=1, max_length=128
        ),
    ) -> dict[str, Any]:
        job, created = await trip_planning_service.create_job(
            user["id"], payload, idempotency_key
        )
        response.headers["Location"] = f"/api/v1/jobs/{job['id']}"
        return {"job": serialize_job(job), "created": created}

    @app.get(
        "/api/v1/jobs",
        response_model=JobListResponse,
        summary="Отримати список подорожей",
    )
    async def list_jobs(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
        return {
            "jobs": [
                serialize_job(job)
                for job in await trip_planning_service.list_jobs(user["id"])
            ]
        }

    @app.get(
        "/api/v1/jobs/{job_id}",
        response_model=JobEnvelope,
        summary="Перевірити стан створення плану",
    )
    async def get_job(
        job_id: UUID, user: dict[str, Any] = Depends(require_user)
    ) -> dict[str, Any]:
        job = await trip_planning_service.get_job(str(job_id), user["id"])
        return {"job": serialize_job(job)}

    @app.post(
        "/api/v1/jobs/{job_id}/variants",
        status_code=202,
        response_model=JobCreatedResponse,
        summary="Створити новий варіант маршруту",
    )
    async def create_job_variant(
        job_id: UUID,
        response: Response,
        user: dict[str, Any] = Depends(require_user),
        idempotency_key: str | None = Header(
            default=None, alias="Idempotency-Key", min_length=1, max_length=128
        ),
    ) -> dict[str, Any]:
        job, created = await trip_planning_service.create_variant(
            str(job_id), user["id"], idempotency_key
        )
        response.headers["Location"] = f"/api/v1/jobs/{job['id']}"
        return {"job": serialize_job(job), "created": created}

    @app.delete(
        "/api/v1/jobs/{job_id}",
        status_code=204,
        summary="Видалити завершений маршрут і його версії",
    )
    async def delete_job(
        job_id: UUID, user: dict[str, Any] = Depends(require_user)
    ) -> None:
        await trip_planning_service.delete_job(str(job_id), user["id"])

    @app.put(
        "/api/v1/jobs/{job_id}/plan",
        response_model=PlanEnvelope,
        summary="Зберегти перевірену версію плану",
    )
    async def update_job_plan(
        job_id: UUID,
        payload: PlanEditRequest,
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        saved = await trip_planning_service.update_plan(
            str(job_id), user["id"], payload
        )
        return {"plan": saved}

    @app.get(
        "/api/v1/jobs/{job_id}/revisions",
        response_model=PlanRevisionsResponse,
        summary="Отримати версії плану",
    )
    async def get_plan_revisions(
        job_id: UUID,
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        revisions = await trip_planning_service.list_plan_revisions(
            str(job_id), user["id"]
        )
        return {
            "revisions": [
                {
                    "version": revision["version"],
                    "created_at": revision["created_at"].isoformat(),
                    "plan": revision["plan_json"],
                }
                for revision in revisions
            ]
        }

    @app.get(
        "/api/v1/jobs/{job_id}/export",
        summary="Експортувати план у JSON, Markdown або iCalendar",
    )
    async def export_job_plan(
        job_id: UUID,
        format: str = Query(default="markdown", pattern="^(markdown|json|ics)$"),
        user: dict[str, Any] = Depends(require_user),
    ) -> Response:
        job = await trip_planning_service.get_job_with_plan(str(job_id), user["id"])
        plan = PlanResponse.model_validate(job["plan_json"])
        if format == "json":
            content = json.dumps(
                plan.model_dump(mode="json"),
                ensure_ascii=False,
                indent=2,
            )
            filename = f"trip-plan-{job_id}.json"
            media_type = "application/json"
        elif format == "ics":
            content = render_plan_ics(plan)
            filename = f"trip-plan-{job_id}.ics"
            media_type = "text/calendar; charset=utf-8"
        else:
            content = render_plan_markdown(plan)
            filename = f"trip-plan-{job_id}.md"
            media_type = "text/markdown"
        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    @app.get(
        "/api/v1/jobs/{job_id}/google-maps",
        response_model=GoogleMapsInfo,
        summary="Знайти місця й піший маршрут",
    )
    async def get_google_maps_info(
        job_id: UUID,
        request: Request,
        response: Response,
        user: dict[str, Any] = Depends(require_user),
    ) -> GoogleMapsInfo:
        job = await trip_planning_service.get_job(str(job_id), user["id"])
        response.headers["Cache-Control"] = "no-store"
        service: GoogleMapsService = request.app.state.google_maps_service
        if not service.is_configured:
            raise TripPlannerError(ErrorCode.MAPS_NOT_CONFIGURED)
        try:
            return await service.find_places_and_walking_route(
                job["request_json"]["destination"]
            )
        except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError) as exc:
            logger.warning(
                "Google Maps lookup failed",
                extra={"error_type": type(exc).__name__},
            )
            raise TripPlannerError(ErrorCode.MAPS_PROVIDER_UNAVAILABLE) from exc

    @app.post(
        "/api/v1/jobs/{job_id}/cancel",
        response_model=JobEnvelope,
        summary="Скасувати створення плану",
    )
    async def cancel_job(
        job_id: UUID, user: dict[str, Any] = Depends(require_user)
    ) -> dict[str, Any]:
        job = await trip_planning_service.cancel_job(str(job_id), user["id"])
        return {"job": serialize_job(job)}

    @app.get("/api/v1/jobs/{job_id}/events", summary="Отримувати оновлення виконання плану")
    async def stream_job_events(
        job_id: UUID,
        request: Request,
        user: dict[str, Any] = Depends(require_user),
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        after_id: int = 0,
    ):
        job_id = str(job_id)
        job = await trip_planning_service.get_job(job_id, user["id"])
        try:
            cursor = max(after_id, int(last_event_id or 0))
        except ValueError:
            cursor = after_id

        async def events() -> AsyncIterator[str]:
            nonlocal cursor
            last_heartbeat = asyncio.get_running_loop().time()
            while True:
                if await request.is_disconnected():
                    return
                try:
                    batch, current = await trip_planning_service.get_job_events(
                        job_id, user["id"], cursor
                    )
                except TripPlannerError as exc:
                    if exc.code != ErrorCode.NOT_FOUND:
                        raise
                    return
                for event in batch:
                    cursor = event["id"]
                    data = json.dumps(
                        {
                            "status": event["status"],
                            "message": event["message"],
                            "created_at": event["created_at"].isoformat(),
                        },
                        ensure_ascii=False,
                    )
                    yield f"id: {cursor}\nevent: progress\ndata: {data}\n\n"
                if (
                    current["status"] in TERMINAL_JOB_STATUSES
                    and cursor >= current["latest_event_id"]
                ):
                    return
                now = asyncio.get_running_loop().time()
                if now - last_heartbeat >= 15:
                    yield ": heartbeat\n\n"
                    last_heartbeat = now
                await asyncio.sleep(1)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def serialize_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(job["id"]),
        "destination": job["request_json"]["destination"],
        "start_date": job["request_json"]["start_date"],
        "end_date": job["request_json"]["end_date"],
        "provider_mode": job["request_json"].get("_provider_mode", "mock"),
        "status": job["status"],
        "message": job["stage_message"],
        "error_code": job["error_code"],
        "created_at": job["created_at"].isoformat(),
        "updated_at": job["updated_at"].isoformat(),
        "latest_event_id": job["latest_event_id"],
        "plan": job["plan_json"],
    }


def render_plan_markdown(plan: PlanResponse) -> str:
    def escape(value: str) -> str:
        normalized = " ".join(value.split())
        return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", normalized)

    lines = [
        f"# {escape(plan.destination)}",
        "",
        f"- Дати: {plan.start_date.isoformat()} — {plan.end_date.isoformat()}",
        f"- Бюджет: {plan.budget} {escape(plan.currency)}",
        f"- Мандрівники: {plan.traveler_count}",
        f"- Джерело: {escape(plan.source)}",
        f"- Версія плану: {plan.version}",
    ]
    if plan.origin:
        lines.append(f"- Виїзд із: {escape(plan.origin)}")
    if plan.live_info and plan.live_info.budget_conversion:
        conversion = plan.live_info.budget_conversion
        lines.append(
            f"- Бюджет у місцевій валюті: {conversion.amount} "
            f"{escape(conversion.to_currency)} (довідкова конвертація)"
        )
    if plan.travel_tips:
        lines.extend(["", "## Поради", ""])
        lines.extend(f"- {escape(tip)}" for tip in plan.travel_tips)
    if plan.missing_data:
        lines.extend(["", "## Дані для перевірки", ""])
        lines.extend(f"- {escape(item)}" for item in plan.missing_data)
    time_blocks = {
        "morning": "Ранок",
        "midday": "Середина дня",
        "afternoon": "Після обіду",
        "evening": "Вечір",
        "flexible": "Час не задано",
    }
    for day in plan.days:
        lines.extend(["", f"## {day.date.isoformat()}", ""])
        if day.daily_budget_limit is not None:
            lines.append(
                f"Ліміт бюджету на день: {day.daily_budget_limit} "
                f"{escape(plan.currency)} (частка загального бюджету, не прогноз цін)"
            )
        for activity in day.activities:
            if isinstance(activity, ItineraryActivity):
                place_label = activity.place_name
                if (
                    activity.place_name_uk
                    and activity.place_name_uk.casefold() != place_label.casefold()
                ):
                    place_label = f"{place_label} — {activity.place_name_uk}"
                lines.extend(
                    [
                        f"- **{time_blocks[activity.time_block]} · "
                        f"{escape(place_label)}**",
                        f"  - Що зробити: {escape(activity.action)}",
                        f"  - Чому підходить: {escape(activity.why_it_fits)}",
                        f"  - Логістика: {escape(activity.logistics)}",
                    ]
                )
            else:
                lines.append(f"- {escape(str(activity))}")
        if day.estimated_cost is not None:
            lines.extend(
                [
                    "",
                    f"Орієнтовні витрати: {day.estimated_cost} "
                    f"{escape(plan.currency)}",
                ]
            )
    return "\n".join(lines) + "\n"


def render_plan_ics(plan: PlanResponse) -> str:
    from datetime import timedelta

    def ics_escape(value: str) -> str:
        cleaned = " ".join(value.split())
        return (
            cleaned.replace("\\", "\\\\")
            .replace(";", "\\;")
            .replace(",", "\\,")
        )

    time_blocks = {
        "morning": "Ранок",
        "midday": "Середина дня",
        "afternoon": "Після обіду",
        "evening": "Вечір",
        "flexible": "Час не задано",
    }
    stamp = plan.created_at.strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//TripPlanner AI//Itinerary//UK",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for index, day in enumerate(plan.days, start=1):
        start_str = day.date.strftime("%Y%m%d")
        end_str = (day.date + timedelta(days=1)).strftime("%Y%m%d")
        activity_lines = []
        for activity in day.activities:
            if isinstance(activity, ItineraryActivity):
                place_label = activity.place_name
                if (
                    activity.place_name_uk
                    and activity.place_name_uk.casefold() != place_label.casefold()
                ):
                    place_label = f"{place_label} ({activity.place_name_uk})"
                activity_lines.append(
                    f"{time_blocks[activity.time_block]} · {place_label}: "
                    f"{activity.action} ({activity.logistics})"
                )
            else:
                activity_lines.append(str(activity))
        description = "\\n".join(ics_escape(item) for item in activity_lines)
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{ics_escape(plan.id)}-day-{index}@tripplanner.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{start_str}",
                f"DTEND;VALUE=DATE:{end_str}",
                f"SUMMARY:{ics_escape(f'{plan.destination} — День {index}')}",
                f"LOCATION:{ics_escape(plan.destination)}",
                f"DESCRIPTION:{description}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


app = create_app()
