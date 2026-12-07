import asyncio
import logging
import sys
from decimal import Decimal
from typing import Any
from uuid import uuid4

from tripplanner.ai.orchestrator import PlanOrchestrator
from tripplanner.config import Settings
from tripplanner.errors import ERROR_CATALOG, TripPlannerError
from tripplanner.models import PlanRequest, PlanResponse
from tripplanner.observability import (
    install_jsonl_logging,
    install_stdout_logging,
    remove_jsonl_logging,
    remove_stdout_logging,
)
from tripplanner.providers.factory import create_provider, provider_fingerprint
from tripplanner.storage.store import TripPlannerStore

logger = logging.getLogger("tripplanner.worker")


def _configure_worker_event_loop_policy() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


class JobWorker:
    def __init__(
        self,
        store: TripPlannerStore,
        orchestrator: PlanOrchestrator,
        settings: Settings,
        *,
        orchestrators: dict[str, PlanOrchestrator] | None = None,
    ) -> None:
        self._store = store
        self._orchestrator = orchestrator
        self._orchestrators = orchestrators or {
            settings.default_provider_mode: orchestrator
        }
        self._settings = settings
        self._worker_id = str(uuid4())

    async def run(self) -> None:
        while True:
            job = await self._store.claim_job(
                self._worker_id, self._settings.worker_lease_seconds
            )
            if job is None:
                await asyncio.sleep(self._settings.worker_poll_seconds)
                continue
            logger.info(
                "Job stage changed",
                extra={"job_id": job["id"], "stage": "preparing"},
            )
            await self.process(job)

    async def process(self, job: dict[str, Any]) -> None:
        job_id = job["id"]
        user_id = job["user_id"]
        request_data = dict(job["request_json"])
        provider_mode = request_data.pop(
            "_provider_mode", self._settings.default_provider_mode
        )
        request_id = request_data.pop("_request_id", None) or job_id
        orchestrator = self._orchestrators.get(provider_mode)
        if orchestrator is None:
            await self._store.update_job(
                job_id,
                "failed",
                "Вибраний AI-провайдер недоступний.",
                error_code="provider_unavailable",
            )
            return
        if not self._settings.ai_enabled:
            await self._store.update_job(
                job_id,
                "failed",
                "Створення планів вимкнено адміністратором.",
                error_code="provider_unavailable",
            )
            return
        async def on_stage(status: str, message: str) -> None:
            logger.info(
                "Job stage changed",
                extra={"job_id": job_id, "stage": status},
            )
            await self._store.update_job(job_id, status, message)

        generation: asyncio.Task[PlanResponse] = asyncio.create_task(
            orchestrator.create(
                PlanRequest.model_validate(request_data),
                on_stage=on_stage,
                owner_id=user_id,
                request_id=request_id,
            )
        )
        monitor = asyncio.create_task(self._monitor(job_id, generation))
        monitor.add_done_callback(
            lambda task: self._cancel_generation_after_monitor_failure(task, generation)
        )
        try:
            plan = await generation
            if await self._store.get_job_status(job_id) == "cancel_requested":
                await self._store.update_job(job_id, "cancelled", "Завдання скасовано.")
                return
            await self._store.save_plan(job_id, user_id, plan.model_dump(mode="json"))
            logger.info(
                "Job stage changed",
                extra={"job_id": job_id, "stage": "completed"},
            )
        except asyncio.CancelledError:
            status = await self._store.get_job_status(job_id)
            if status == "cancel_requested":
                await self._store.update_job(job_id, "cancelled", "Завдання скасовано.")
            elif asyncio.current_task() and asyncio.current_task().cancelling():
                raise
        except TripPlannerError as exc:
            if await self._store.get_job_status(job_id) == "cancel_requested":
                await self._store.update_job(job_id, "cancelled", "Завдання скасовано.")
                return
            _, message, _ = ERROR_CATALOG[exc.code]
            if exc.retry_after is not None:
                message = f"{message} Спробуйте повторити через {exc.retry_after} с."
            logger.info(
                "Trip planning job failed",
                extra={"job_id": job_id, "request_id": request_id, "code": exc.code},
            )
            await self._store.update_job(
                job_id, "failed", message, error_code=exc.code.value
            )
        except Exception as exc:
            logger.exception(
                "Unexpected trip planning worker failure",
                extra={"job_id": job_id, "exception_type": type(exc).__name__},
            )
            if await self._store.get_job_status(job_id) == "cancel_requested":
                await self._store.update_job(job_id, "cancelled", "Завдання скасовано.")
            else:
                await self._store.update_job(
                    job_id,
                    "failed",
                    "Не вдалося створити план. Спробуйте ще раз.",
                    error_code="internal",
                )
        finally:
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)

    @staticmethod
    def _cancel_generation_after_monitor_failure(
        monitor: asyncio.Task, generation: asyncio.Task
    ) -> None:
        if monitor.cancelled():
            return
        error = monitor.exception()
        if error is not None:
            logger.error(
                "Job lease monitor failed",
                exc_info=(type(error), error, error.__traceback__),
            )
            generation.cancel()

    async def _monitor(self, job_id: str, generation: asyncio.Task) -> None:
        interval = min(
            max(1, self._settings.worker_poll_seconds),
            max(1, self._settings.worker_lease_seconds // 3),
        )
        while not generation.done():
            await asyncio.sleep(interval)
            status = await self._store.get_job_status(job_id)
            if status == "cancel_requested":
                generation.cancel()
                return
            if not await self._store.heartbeat(
                job_id, self._worker_id, self._settings.worker_lease_seconds
            ):
                generation.cancel()
                return


async def run_postgres_worker(settings: Settings) -> None:
    from tripplanner.ai.budget import DailyBudget
    from tripplanner.ai.circuit_breaker import CircuitBreaker
    from tripplanner.ai.gateway import ProviderGateway
    from tripplanner.ai.orchestrator import PlanOrchestrator
    from tripplanner.storage.postgres import PostgresDatabase
    from tripplanner.storage.store import PostgresTripPlannerStore

    log_handler = install_jsonl_logging(settings)
    stdout_handler = None
    database = PostgresDatabase(settings)
    try:
        if settings.app_env == "production":
            stdout_handler = install_stdout_logging()
        logger.info("Starting PostgreSQL job worker and connecting to database")
        await database.open()
        from tripplanner.storage.postgres import initialize_schema

        await initialize_schema(database)
        store = PostgresTripPlannerStore(database)
        await store.initialize_provider_mode(settings.default_provider_mode)
        logger.info("PostgreSQL job worker is ready and waiting for jobs")
        providers = {
            mode: create_provider(settings, mode)
            for mode in ("mock", "ollama", "openai_compat")
        }
        budget = DailyBudget(settings, store)
        zero_cost_budget = DailyBudget(
            settings.model_copy(
                update={
                    "input_cost_per_million_tokens": Decimal("0"),
                    "output_cost_per_million_tokens": Decimal("0"),
                }
            ),
            store,
        )
        provider_semaphore = asyncio.Semaphore(settings.max_concurrent_ai_requests)
        circuit_breakers = {
            mode: CircuitBreaker(
                settings.circuit_breaker_failure_threshold,
                settings.circuit_breaker_recovery_seconds,
            )
            for mode in providers
        }
        orchestrators = {
            mode: PlanOrchestrator(
                provider,
                settings,
                budget if mode == "openai_compat" else zero_cost_budget,
                fallback_provider=providers["mock"] if mode != "mock" else None,
                provider_gateway=ProviderGateway(
                    provider,
                    settings,
                    circuit_breakers[mode],
                    provider_semaphore,
                    deadline_seconds=(
                        settings.ollama_overall_deadline_seconds
                        if mode == "ollama"
                        else settings.overall_deadline_seconds
                    ),
                    breaker_store=store,
                    provider_mode=mode,
                ),
                overall_deadline_seconds=(
                    settings.ollama_overall_deadline_seconds
                    if mode == "ollama"
                    else settings.overall_deadline_seconds
                ),
                cache_store=store,
                provider_fingerprint=provider_fingerprint(settings, mode),
            )
            for mode, provider in providers.items()
        }
        await JobWorker(
            store,
            orchestrators[settings.default_provider_mode],
            settings,
            orchestrators=orchestrators,
        ).run()
    finally:
        try:
            await database.close()
        finally:
            remove_jsonl_logging(log_handler)
            if stdout_handler is not None:
                remove_stdout_logging(stdout_handler)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    _configure_worker_event_loop_policy()
    asyncio.run(run_postgres_worker(Settings()))
