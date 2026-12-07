import asyncio
from datetime import datetime, timezone
from threading import Event

import pytest
from fastapi.testclient import TestClient

from tripplanner.config import Settings
from tripplanner.main import create_app
from tripplanner.models import ItineraryActivity, ItineraryDay, PlanResponse
from tripplanner.storage.store import MemoryTripPlannerStore
from tripplanner.worker import JobWorker, _configure_worker_event_loop_policy


def test_worker_uses_selector_event_loop_policy_on_windows(monkeypatch) -> None:
    policy = object()
    configured = []
    monkeypatch.setattr("tripplanner.worker.sys.platform", "win32")
    monkeypatch.setattr(
        "tripplanner.worker.asyncio.WindowsSelectorEventLoopPolicy",
        lambda: policy,
    )
    monkeypatch.setattr(
        "tripplanner.worker.asyncio.set_event_loop_policy",
        configured.append,
    )

    _configure_worker_event_loop_policy()

    assert configured == [policy]


class TrackingOrchestrator:
    def __init__(self) -> None:
        self.calls = 0

    async def create(
        self, request, on_stage=None, *, owner_id=None, request_id=None
    ) -> PlanResponse:
        del owner_id, request_id
        self.calls += 1
        if on_stage is not None:
            await on_stage("generating", "Створюємо маршрут.")
        return PlanResponse(
            id="plan-id",
            destination=request.destination,
            start_date=request.start_date,
            end_date=request.end_date,
            currency=request.currency,
            budget=request.budget,
            traveler_count=request.traveler_count,
            days=[
                ItineraryDay(
                    date=request.start_date,
                    activities=[
                        ItineraryActivity(
                            place_name="Музей",
                            time_block="flexible",
                            action="Огляньте доступну частину музейної експозиції.",
                            why_it_fits="Це відповідає культурним інтересам мандрівника.",
                            logistics="Перевірте маршрут і години роботи перед візитом.",
                        )
                    ],
                )
            ],
            missing_data=[],
            source="main",
            created_at=datetime.now(timezone.utc),
        )


@pytest.mark.parametrize("enabled", [False, True])
def test_postgres_worker_can_be_embedded_in_web_process(
    enabled, monkeypatch, tmp_path
) -> None:
    started = Event()

    class FakeDatabase:
        async def open(self) -> None:
            pass

        async def close(self) -> None:
            pass

    async def skip_schema_initialization(_database) -> None:
        pass

    async def wait_for_shutdown(_worker) -> None:
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(
        "tripplanner.main.PostgresDatabase",
        lambda _settings: FakeDatabase(),
    )
    monkeypatch.setattr(
        "tripplanner.main.initialize_schema",
        skip_schema_initialization,
    )
    monkeypatch.setattr(JobWorker, "run", wait_for_shutdown)
    settings = Settings(
        app_env="test",
        storage_backend="postgres",
        database_url="postgresql://user:password@localhost/tripplanner",
        run_worker_in_web=enabled,
        app_log_path=tmp_path / "app.jsonl",
    )

    with TestClient(
        create_app(settings, store=MemoryTripPlannerStore())
    ) as client:
        assert client.get("/health/live").status_code == 200
        assert started.wait(timeout=1) is enabled


def test_worker_uses_provider_mode_saved_with_the_queued_job() -> None:
    async def scenario() -> tuple[int, int, str]:
        store = MemoryTripPlannerStore()
        user = await store.register_user("traveler@example.com", "password-hash")
        assert user is not None
        payload = {
            "destination": "Львів",
            "start_date": "2027-05-10",
            "end_date": "2027-05-10",
            "currency": "UAH",
            "budget": "1000",
            "traveler_count": 1,
            "interests": [],
            "constraints": [],
            "weather_required": False,
            "_provider_mode": "openai_compat",
        }
        await store.enqueue_job(user["id"], payload, "fingerprint", "request-key")
        job = await store.claim_job("worker", 30)
        assert job is not None

        mock = TrackingOrchestrator()
        live = TrackingOrchestrator()
        settings = Settings()
        await JobWorker(
            store,
            mock,
            settings,
            orchestrators={"mock": mock, "openai_compat": live},
        ).process(job)
        saved = await store.get_job(job["id"], user["id"])
        assert saved is not None
        return mock.calls, live.calls, saved["status"]

    mock_calls, live_calls, status = asyncio.run(scenario())

    assert mock_calls == 0
    assert live_calls == 1
    assert status == "completed"


def test_worker_respects_ai_kill_switch_for_previously_queued_jobs() -> None:
    async def scenario() -> tuple[int, str, str | None]:
        store = MemoryTripPlannerStore()
        user = await store.register_user("disabled@example.com", "password-hash")
        assert user is not None
        payload = {
            "destination": "Львів",
            "start_date": "2027-05-10",
            "end_date": "2027-05-10",
            "currency": "UAH",
            "budget": "1000",
            "traveler_count": 1,
            "interests": [],
            "constraints": [],
            "weather_required": False,
            "_provider_mode": "mock",
        }
        await store.enqueue_job(user["id"], payload, "one", "one")
        settings = Settings(ai_enabled=False)
        orchestrator = TrackingOrchestrator()
        worker = JobWorker(store, orchestrator, settings)
        job = await store.claim_job("worker", 30)
        assert job is not None
        await worker.process(job)
        saved = await store.get_job(job["id"], user["id"])
        assert saved is not None
        return orchestrator.calls, saved["status"], saved["error_code"]

    calls, status, error_code = asyncio.run(scenario())

    assert calls == 0
    assert status == "failed"
    assert error_code == "provider_unavailable"
