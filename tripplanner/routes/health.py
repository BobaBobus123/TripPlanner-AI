from fastapi import APIRouter

from tripplanner.ai.circuit_breaker import CircuitBreaker
from tripplanner.ai.prompt import PROMPT_VERSION
from tripplanner.config import Settings
from tripplanner.storage.postgres import PostgresDatabase
from tripplanner.storage.store import TripPlannerStore


def build_health_router(
    app_settings: Settings,
    repository: TripPlannerStore,
    database: PostgresDatabase | None,
    circuit_breakers: dict[str, CircuitBreaker],
    commit_hash: str,
) -> APIRouter:
    router = APIRouter()

    @router.get("/health", summary="Перевірити стан сервісу")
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
                    "demo"
                    if mode == "mock"
                    else "local"
                    if mode == "ollama"
                    else "live"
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

    @router.api_route("/health/live", methods=["GET", "HEAD"], include_in_schema=False)
    async def liveness():
        return {"status": "alive"}

    @router.get("/health/ready", include_in_schema=False)
    async def readiness():
        if database is not None:
            await database.health_check()
        return {"status": "ready", "storage": app_settings.storage_backend}

    return router
