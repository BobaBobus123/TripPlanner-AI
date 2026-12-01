import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.storage.sqlite_store import SQLiteTripPlannerStore


def test_initialize_is_repeatable_and_users_and_sessions_survive_reopening(tmp_path) -> None:
    async def run():
        database_path = tmp_path / "tripplanner.sqlite3"
        store = SQLiteTripPlannerStore(database_path)
        await store.initialize()
        await store.initialize()
        user = await store.register_user("traveler@example.com", "password-hash")
        duplicate = await store.register_user("traveler@example.com", "other-hash")
        await store.create_session(
            "session-hash",
            user["id"],
            "csrf-value",
            datetime.now(timezone.utc) + timedelta(hours=1),
        )
        await store.close()

        reopened = SQLiteTripPlannerStore(database_path)
        await reopened.initialize()
        persisted_user = await reopened.get_user_by_email("traveler@example.com")
        persisted_session = await reopened.get_session("session-hash")
        await reopened.close()
        return user, duplicate, persisted_user, persisted_session

    user, duplicate, persisted_user, persisted_session = asyncio.run(run())
    assert user is not None
    assert duplicate is None
    assert persisted_user == user
    assert persisted_session["user_id"] == user["id"]
    assert persisted_session["csrf_token"] == "csrf-value"
    assert persisted_session["expires_at"].tzinfo == timezone.utc


def test_delete_user_cascades_through_jobs_plans_revisions_tokens_and_cache(tmp_path) -> None:
    async def run():
        store = SQLiteTripPlannerStore(tmp_path / "delete-account.sqlite3")
        await store.initialize()
        owner = await store.register_user("owner@example.com", "owner-hash")
        other = await store.register_user("other@example.com", "other-hash")
        expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        await store.create_session("owner-session", owner["id"], "csrf", expires_at)
        await store.create_email_verification(owner["id"], "email-token", expires_at)
        await store.create_password_reset_token(owner["id"], "reset-token", expires_at)
        owner_job, _ = await store.enqueue_job(
            owner["id"], {}, "owner-fingerprint", "owner-key"
        )
        other_job, _ = await store.enqueue_job(
            other["id"], {}, "other-fingerprint", "other-key"
        )
        await store.save_plan(
            owner_job["id"],
            owner["id"],
            {"id": "owner-plan", "version": 1, "days": []},
        )
        await store.set_plan_cache(
            owner["id"],
            "owner-cache",
            {"days": []},
            expires_at,
        )

        deleted = await store.delete_user(owner["id"])
        owner_user = await store.get_user_by_id(owner["id"])
        other_user = await store.get_user_by_id(other["id"])
        other_jobs = await store.list_jobs(other["id"])
        remaining_counts = {
            "sessions": store._connection.execute(
                "SELECT count(*) FROM sessions WHERE user_id = ?", (owner["id"],)
            ).fetchone()[0],
            "email_verification_tokens": store._connection.execute(
                "SELECT count(*) FROM email_verification_tokens WHERE user_id = ?",
                (owner["id"],),
            ).fetchone()[0],
            "password_reset_tokens": store._connection.execute(
                "SELECT count(*) FROM password_reset_tokens WHERE user_id = ?",
                (owner["id"],),
            ).fetchone()[0],
            "plan_cache": store._connection.execute(
                "SELECT count(*) FROM plan_cache WHERE owner_id = ?", (owner["id"],)
            ).fetchone()[0],
            "jobs": store._connection.execute(
                "SELECT count(*) FROM jobs WHERE user_id = ?", (owner["id"],)
            ).fetchone()[0],
            "job_events": store._connection.execute(
                "SELECT count(*) FROM job_events WHERE job_id = ?", (owner_job["id"],)
            ).fetchone()[0],
            "plans": store._connection.execute(
                "SELECT count(*) FROM plans WHERE user_id = ?", (owner["id"],)
            ).fetchone()[0],
            "plan_revisions": store._connection.execute(
                "SELECT count(*) FROM plan_revisions WHERE user_id = ?",
                (owner["id"],),
            ).fetchone()[0],
        }
        await store.close()
        return deleted, owner_user, other_user, other_job, other_jobs, remaining_counts

    (
        deleted,
        owner_user,
        other_user,
        other_job,
        other_jobs,
        remaining_counts,
    ) = asyncio.run(run())

    assert deleted is True
    assert owner_user is None
    assert other_user is not None
    assert [job["id"] for job in other_jobs] == [other_job["id"]]
    assert set(remaining_counts.values()) == {0}


def test_constructor_defers_schema_creation_and_initialize_can_repeat(tmp_path) -> None:
    async def run():
        database_path = tmp_path / "deferred.sqlite3"
        store = SQLiteTripPlannerStore(database_path)
        before = store._connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'users'"
        ).fetchone()
        await store.initialize()
        await store.initialize()
        after = store._connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'users'"
        ).fetchone()
        await store.close()
        return before, after

    before, after = asyncio.run(run())
    assert before is None
    assert after is not None


def test_ai_daily_budget_is_atomic_and_persists(tmp_path) -> None:
    async def reserve() -> tuple[bool, bool, bool]:
        path = tmp_path / "ai-budget.sqlite3"
        store = SQLiteTripPlannerStore(path)
        await store.initialize()
        today = date(2026, 11, 30)
        first = await store.reserve_ai_budget(
            today, Decimal("0.70"), Decimal("1.00")
        )
        rejected = await store.reserve_ai_budget(
            today, Decimal("0.40"), Decimal("1.00")
        )
        second = await store.reserve_ai_budget(
            today, Decimal("0.30"), Decimal("1.00")
        )
        await store.close()
        return first, rejected, second

    first, rejected, second = asyncio.run(reserve())

    assert first is True
    assert rejected is False
    assert second is True


def test_circuit_breaker_state_and_probe_lease_are_shared_between_stores(tmp_path) -> None:
    async def run() -> tuple[dict, dict, dict]:
        database_path = tmp_path / "shared-breaker.sqlite3"
        api_store = SQLiteTripPlannerStore(database_path)
        worker_store = SQLiteTripPlannerStore(database_path)
        await api_store.initialize()
        await worker_store.initialize()

        await api_store.acquire_provider_circuit(
            "ollama", recovery_seconds=0.01, lease_seconds=30
        )
        await api_store.record_provider_circuit_failure(
            "ollama", failure_threshold=1
        )
        blocked = await worker_store.acquire_provider_circuit(
            "ollama", recovery_seconds=0.01, lease_seconds=30
        )
        await asyncio.sleep(0.02)
        probe = await api_store.acquire_provider_circuit(
            "ollama", recovery_seconds=0.01, lease_seconds=0.01
        )
        competing_probe = await worker_store.acquire_provider_circuit(
            "ollama", recovery_seconds=0.01, lease_seconds=0.01
        )
        await asyncio.sleep(0.02)
        recovered_probe = await worker_store.acquire_provider_circuit(
            "ollama", recovery_seconds=0.01, lease_seconds=0.01
        )
        await worker_store.record_provider_circuit_success("ollama")
        recovered = await worker_store.get_provider_circuit_snapshot(
            "ollama", recovery_seconds=0.01
        )

        await api_store.close()
        await worker_store.close()
        return (
            blocked,
            {
                "probe": probe,
                "competing_probe": competing_probe,
                "recovered_probe": recovered_probe,
            },
            recovered,
        )

    blocked, probes, recovered = asyncio.run(run())

    assert blocked["allowed"] is False
    assert blocked["state"] == "open"
    assert probes["probe"]["allowed"] is True
    assert probes["probe"]["state"] == "half_open"
    assert probes["competing_probe"]["allowed"] is False
    assert probes["recovered_probe"]["allowed"] is True
    assert recovered == {
        "state": "closed",
        "failure_count": 0,
        "retry_after_seconds": None,
    }


def test_plan_cache_is_owner_scoped_and_expires(tmp_path) -> None:
    async def exercise() -> tuple[dict | None, dict | None]:
        store = SQLiteTripPlannerStore(tmp_path / "cache.sqlite3")
        await store.initialize()
        owner = await store.register_user("cache-owner@example.com", "hash")
        other = await store.register_user("other-owner@example.com", "hash")
        assert owner is not None
        assert other is not None
        now = datetime.now(timezone.utc)
        draft = {"days": [], "missing_data": ["live_weather"]}
        await store.set_plan_cache(
            owner["id"], "key", draft, now + timedelta(minutes=1)
        )
        await store.set_plan_cache(
            owner["id"], "expired", draft, now - timedelta(seconds=1)
        )
        owner_cache = await store.get_plan_cache(owner["id"], "key")
        other_cache = await store.get_plan_cache(other["id"], "key")
        expired_cache = await store.get_plan_cache(owner["id"], "expired")
        await store.close()
        return owner_cache, other_cache, expired_cache

    owner_cache, other_cache, expired_cache = asyncio.run(exercise())

    assert owner_cache == {"days": [], "missing_data": ["live_weather"]}
    assert other_cache is None
    assert expired_cache is None


def test_job_ownership_idempotency_events_and_plan_persist(tmp_path) -> None:
    async def run():
        store = SQLiteTripPlannerStore(tmp_path / "jobs.sqlite3")
        await store.initialize()
        owner = await store.register_user("owner@example.com", "hash")
        stranger = await store.register_user("stranger@example.com", "hash")

        first, created = await store.enqueue_job(
            owner["id"], {"destination": "Lviv"}, "fingerprint", "key"
        )
        replay, replay_created = await store.enqueue_job(
            owner["id"], {"destination": "Lviv"}, "fingerprint", "key"
        )
        stranger_job, stranger_created = await store.enqueue_job(
            stranger["id"], {"destination": "Lviv"}, "fingerprint", "key"
        )
        inaccessible = await store.get_job(first["id"], stranger["id"])
        stranger_cancel = await store.request_cancel(first["id"], stranger["id"])
        await store.claim_job("worker", 30)
        await store.update_job(first["id"], "generating", "Generating")
        await store.save_plan(
            first["id"], owner["id"], {"id": "plan-1", "destination": "Lviv"}
        )
        await store.close()

        reopened = SQLiteTripPlannerStore(tmp_path / "jobs.sqlite3")
        await reopened.initialize()
        completed = await reopened.get_job(first["id"], owner["id"])
        events = await reopened.get_job_events(first["id"], 0)
        await reopened.close()
        return (
            first,
            created,
            replay,
            replay_created,
            stranger_job,
            stranger_created,
            inaccessible,
            stranger_cancel,
            completed,
            events,
        )

    (
        first,
        created,
        replay,
        replay_created,
        stranger_job,
        stranger_created,
        inaccessible,
        stranger_cancel,
        completed,
        events,
    ) = asyncio.run(run())
    assert created is True
    assert replay_created is False
    assert replay["id"] == first["id"]
    assert stranger_created is True
    assert stranger_job["id"] != first["id"]
    assert inaccessible is None
    assert stranger_cancel is None
    assert completed["status"] == "completed"
    assert completed["plan_json"] == {"id": "plan-1", "destination": "Lviv"}
    assert [event["status"] for event in events] == [
        "queued",
        "preparing",
        "generating",
        "completed",
    ]
    assert completed["latest_event_id"] == events[-1]["id"]


def test_idempotency_conflict_and_save_plan_enforces_ownership(tmp_path) -> None:
    async def run():
        store = SQLiteTripPlannerStore(tmp_path / "conflict.sqlite3")
        await store.initialize()
        owner = await store.register_user("owner@example.com", "hash")
        stranger = await store.register_user("stranger@example.com", "hash")
        job, _ = await store.enqueue_job(owner["id"], {}, "one", "same-key")
        with pytest.raises(TripPlannerError) as error:
            await store.enqueue_job(owner["id"], {}, "two", "same-key")
        with pytest.raises(TripPlannerError) as ownership_error:
            await store.save_plan(job["id"], stranger["id"], {"id": "plan"})
        await store.close()
        return error.value.code, ownership_error.value.code

    conflict_code, ownership_code = asyncio.run(run())
    assert conflict_code == ErrorCode.IDEMPOTENCY_CONFLICT
    assert ownership_code == ErrorCode.NOT_FOUND


def test_cancellation_and_expired_worker_lease_recovery(tmp_path) -> None:
    async def run():
        store = SQLiteTripPlannerStore(tmp_path / "leases.sqlite3")
        await store.initialize()
        user = await store.register_user("traveler@example.com", "hash")

        queued, _ = await store.enqueue_job(user["id"], {}, "queued", "queued-key")
        cancelled_queued = await store.request_cancel(queued["id"], user["id"])
        assert cancelled_queued["status"] == "cancelled"

        interrupted, _ = await store.enqueue_job(user["id"], {}, "work", "work-key")
        claimed = await store.claim_job("worker-a", 0)
        assert claimed["id"] == interrupted["id"]
        assert await store.heartbeat(interrupted["id"], "worker-a", 30)
        assert not await store.heartbeat(interrupted["id"], "worker-b", 30)
        store._connection.execute(
            "UPDATE jobs SET lease_until = ? WHERE id = ?",
            ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), interrupted["id"]),
        )
        assert await store.claim_job("worker-b", 30) is None
        recovered = await store.get_job(interrupted["id"], user["id"])

        active, _ = await store.enqueue_job(user["id"], {}, "cancel", "cancel-key")
        await store.claim_job("worker-c", 30)
        requested = await store.request_cancel(active["id"], user["id"])
        assert requested["status"] == "cancel_requested"
        assert not await store.heartbeat(active["id"], "worker-c", 30)
        store._connection.execute(
            "UPDATE jobs SET lease_until = ? WHERE id = ?",
            ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), active["id"]),
        )
        await store.claim_job("worker-d", 30)
        recovered_cancel = await store.get_job(active["id"], user["id"])
        await store.close()
        return recovered, recovered_cancel

    recovered, recovered_cancel = asyncio.run(run())
    assert recovered["status"] == "interrupted"
    assert recovered["error_code"] == "worker_interrupted"
    assert recovered_cancel["status"] == "cancelled"


def test_provider_mode_verification_tokens_and_login_throttling(tmp_path) -> None:
    async def run():
        store = SQLiteTripPlannerStore(tmp_path / "account.sqlite3")
        await store.initialize()
        await store.initialize_provider_mode("mock")
        await store.set_provider_mode("openai_compat")
        user = await store.register_user("traveler@example.com", "hash")
        await store.create_email_verification(
            user["id"], "verification-hash", datetime.now(timezone.utc) + timedelta(minutes=5)
        )
        verified = await store.verify_email_token("verification-hash")
        reused = await store.verify_email_token("verification-hash")
        attempts = [
            await store.record_login_attempt("client", 900, 2)
            for _ in range(3)
        ]
        await store.clear_login_attempts("client")
        after_clear = await store.record_login_attempt("client", 900, 2)
        mode = await store.get_provider_mode("mock")
        await store.close()
        return mode, verified, reused, attempts, after_clear

    mode, verified, reused, attempts, after_clear = asyncio.run(run())
    assert mode == "openai_compat"
    assert verified["email_verified"] is True
    assert reused is None
    assert attempts == [True, True, False]
    assert after_clear is True


def test_account_provider_mode_is_persisted_and_removed_with_account(tmp_path) -> None:
    async def run():
        store = SQLiteTripPlannerStore(tmp_path / "account-mode.sqlite3")
        await store.initialize()
        user = await store.register_user("traveler@example.com", "hash")
        initial = await store.get_account_provider_mode(user["id"])
        await store.set_account_provider_mode(user["id"], "ollama")
        selected = await store.get_account_provider_mode(user["id"])
        deleted = await store.delete_user(user["id"])
        after_delete = await store.get_account_provider_mode(user["id"])
        await store.close()
        return initial, selected, deleted, after_delete

    initial, selected, deleted, after_delete = asyncio.run(run())
    assert initial is None
    assert selected == "ollama"
    assert deleted is True
    assert after_delete is None
