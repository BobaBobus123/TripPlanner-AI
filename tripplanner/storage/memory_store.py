from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from threading import RLock
from typing import Any
from uuid import uuid4

from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.storage.circuit import (
    acquire_circuit_probe,
    circuit_snapshot,
    record_circuit_failure,
    record_circuit_success,
    release_circuit_probe,
)
from tripplanner.storage.protocol import TERMINAL_JOB_STATUSES


class MemoryTripPlannerStore:
    def __init__(self) -> None:
        self._lock = RLock()
        self._settings: dict[str, str] = {}
        self._users: dict[str, dict[str, Any]] = {}
        self._email_verification_tokens: dict[str, dict[str, Any]] = {}
        self._password_reset_tokens: dict[str, dict[str, Any]] = {}
        self._sessions: dict[str, dict[str, Any]] = {}
        self._login_attempts: dict[str, tuple[datetime, int]] = {}
        self._jobs: dict[str, dict[str, Any]] = {}
        self._idempotency: dict[tuple[str, str], str] = {}
        self._events: dict[str, list[dict[str, Any]]] = {}
        self._plans: dict[str, dict[str, Any]] = {}
        self._ai_daily_budgets: dict[date, Decimal] = {}
        self._provider_circuits: dict[str, dict[str, Any]] = {}
        self._plan_cache: dict[
            tuple[str, str], tuple[dict[str, Any], datetime]
        ] = {}
        self._next_event_id = 1

    async def initialize_provider_mode(self, default: str) -> None:
        with self._lock:
            self._settings.setdefault("provider_mode", default)

    async def get_provider_mode(self, default: str) -> str:
        with self._lock:
            return self._settings.get("provider_mode", default)

    async def set_provider_mode(self, mode: str) -> None:
        with self._lock:
            self._settings["provider_mode"] = mode

    async def get_account_provider_mode(self, user_id: str) -> str | None:
        with self._lock:
            return self._settings.get(f"account_provider_mode:{user_id}")

    async def set_account_provider_mode(self, user_id: str, mode: str) -> None:
        with self._lock:
            self._settings[f"account_provider_mode:{user_id}"] = mode

    async def register_user(self, email: str, password_hash: str) -> dict[str, Any] | None:
        with self._lock:
            if any(user["email"] == email for user in self._users.values()):
                return None
            user = {
                "id": str(uuid4()),
                "email": email,
                "password_hash": password_hash,
                "email_verified": False,
            }
            self._users[user["id"]] = user
            return dict(user)

    async def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._lock:
            return next(
                (dict(user) for user in self._users.values() if user["email"] == email),
                None,
            )

    async def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            user = self._users.get(user_id)
            return dict(user) if user else None

    async def delete_user(self, user_id: str) -> bool:
        with self._lock:
            if self._users.pop(user_id, None) is None:
                return False
            self._settings.pop(f"account_provider_mode:{user_id}", None)
            job_ids = {
                job_id
                for job_id, job in self._jobs.items()
                if job["user_id"] == user_id
            }
            for job_id in job_ids:
                self._jobs.pop(job_id, None)
                self._events.pop(job_id, None)
                self._plans.pop(job_id, None)
            self._idempotency = {
                key: value
                for key, value in self._idempotency.items()
                if key[0] != user_id
            }
            self._sessions = {
                key: value
                for key, value in self._sessions.items()
                if value["user_id"] != user_id
            }
            self._email_verification_tokens = {
                key: value
                for key, value in self._email_verification_tokens.items()
                if value["user_id"] != user_id
            }
            self._password_reset_tokens = {
                key: value
                for key, value in self._password_reset_tokens.items()
                if value["user_id"] != user_id
            }
            self._plan_cache = {
                key: value
                for key, value in self._plan_cache.items()
                if key[0] != user_id
            }
            return True

    async def create_email_verification(
        self, user_id: str, token_hash: str, expires_at: datetime
    ) -> None:
        with self._lock:
            if user_id not in self._users:
                return
            self._email_verification_tokens = {
                key: value
                for key, value in self._email_verification_tokens.items()
                if value["user_id"] != user_id
            }
            self._email_verification_tokens[token_hash] = {
                "user_id": user_id,
                "expires_at": expires_at,
            }

    async def verify_email_token(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock:
            token = self._email_verification_tokens.pop(token_hash, None)
            if token is None or token["expires_at"] <= datetime.now(timezone.utc):
                return None
            user = self._users.get(token["user_id"])
            if user is None:
                return None
            user["email_verified"] = True
            self._email_verification_tokens = {
                key: value
                for key, value in self._email_verification_tokens.items()
                if value["user_id"] != token["user_id"]
            }
            return {
                "id": user["id"],
                "email": user["email"],
                "email_verified": True,
            }

    async def create_password_reset_token(
        self, user_id: str, token_hash: str, expires_at: datetime
    ) -> None:
        with self._lock:
            if user_id not in self._users:
                return
            now = datetime.now(timezone.utc)
            self._password_reset_tokens = {
                key: value
                for key, value in self._password_reset_tokens.items()
                if value["user_id"] != user_id and value["expires_at"] > now
            }
            self._password_reset_tokens[token_hash] = {
                "user_id": user_id,
                "expires_at": expires_at,
            }

    async def consume_password_reset_token(
        self, token_hash: str, new_password_hash: str
    ) -> bool:
        with self._lock:
            token = self._password_reset_tokens.pop(token_hash, None)
            if token is None or token["expires_at"] <= datetime.now(timezone.utc):
                return False
            user_id = token["user_id"]
            user = self._users.get(user_id)
            if user is None:
                return False
            user["password_hash"] = new_password_hash
            self._sessions = {
                key: value
                for key, value in self._sessions.items()
                if value["user_id"] != user_id
            }
            self._password_reset_tokens = {
                key: value
                for key, value in self._password_reset_tokens.items()
                if value["user_id"] != user_id
            }
            return True

    async def record_login_attempt(
        self, attempt_key: str, window_seconds: int, maximum: int
    ) -> bool:
        with self._lock:
            now = datetime.now(timezone.utc)
            self._login_attempts = {
                key: value
                for key, value in self._login_attempts.items()
                if value[0] + timedelta(days=1) > now
            }
            window = self._login_attempts.get(attempt_key)
            if window is None or window[0] + timedelta(seconds=window_seconds) <= now:
                self._login_attempts[attempt_key] = (now, 1)
                return True
            attempts = window[1] + 1
            self._login_attempts[attempt_key] = (window[0], attempts)
            return attempts <= maximum

    async def clear_login_attempts(self, attempt_key: str) -> None:
        with self._lock:
            self._login_attempts.pop(attempt_key, None)

    async def reserve_ai_budget(
        self, usage_date: date, amount: Decimal, maximum: Decimal
    ) -> bool:
        with self._lock:
            reserved = self._ai_daily_budgets.get(usage_date, Decimal("0"))
            if reserved + amount > maximum:
                return False
            self._ai_daily_budgets[usage_date] = reserved + amount
            return True

    async def acquire_provider_circuit(
        self,
        provider_mode: str,
        *,
        recovery_seconds: float,
        lease_seconds: float,
    ) -> dict[str, Any]:
        with self._lock:
            now = datetime.now(timezone.utc)
            record = self._provider_circuits.setdefault(
                provider_mode,
                {
                    "state": "closed",
                    "failure_count": 0,
                    "opened_at": None,
                    "probe_lease_until": None,
                },
            )
            allowed = acquire_circuit_probe(
                record,
                now=now,
                recovery_seconds=recovery_seconds,
                lease_seconds=lease_seconds,
            )
            return {
                "allowed": allowed,
                **circuit_snapshot(
                    record, now=now, recovery_seconds=recovery_seconds
                ),
            }

    async def record_provider_circuit_success(self, provider_mode: str) -> None:
        with self._lock:
            record = self._provider_circuits.setdefault(
                provider_mode,
                {
                    "state": "closed",
                    "failure_count": 0,
                    "opened_at": None,
                    "probe_lease_until": None,
                },
            )
            record_circuit_success(record)

    async def record_provider_circuit_failure(
        self, provider_mode: str, *, failure_threshold: int
    ) -> None:
        with self._lock:
            record = self._provider_circuits.setdefault(
                provider_mode,
                {
                    "state": "closed",
                    "failure_count": 0,
                    "opened_at": None,
                    "probe_lease_until": None,
                },
            )
            record_circuit_failure(
                record,
                now=datetime.now(timezone.utc),
                failure_threshold=failure_threshold,
            )

    async def release_provider_circuit_probe(self, provider_mode: str) -> None:
        with self._lock:
            record = self._provider_circuits.get(provider_mode)
            if record is not None:
                release_circuit_probe(record)

    async def get_provider_circuit_snapshot(
        self, provider_mode: str, *, recovery_seconds: float
    ) -> dict[str, Any]:
        with self._lock:
            record = self._provider_circuits.get(
                provider_mode,
                {
                    "state": "closed",
                    "failure_count": 0,
                    "opened_at": None,
                    "probe_lease_until": None,
                },
            )
            return circuit_snapshot(
                record,
                now=datetime.now(timezone.utc),
                recovery_seconds=recovery_seconds,
            )

    async def get_plan_cache(
        self, owner_id: str, cache_key: str
    ) -> dict[str, Any] | None:
        with self._lock:
            identity = (owner_id, cache_key)
            cached = self._plan_cache.get(identity)
            if cached is None:
                return None
            draft, expires_at = cached
            if expires_at <= datetime.now(timezone.utc):
                del self._plan_cache[identity]
                return None
            return deepcopy(draft)

    async def set_plan_cache(
        self,
        owner_id: str,
        cache_key: str,
        draft: dict[str, Any],
        expires_at: datetime,
    ) -> None:
        with self._lock:
            if owner_id not in self._users:
                raise TripPlannerError(ErrorCode.NOT_FOUND)
            self._plan_cache[(owner_id, cache_key)] = (
                deepcopy(draft),
                expires_at.astimezone(timezone.utc),
            )

    async def delete_plan_cache(self, owner_id: str, cache_key: str) -> None:
        with self._lock:
            self._plan_cache.pop((owner_id, cache_key), None)

    async def create_session(
        self, token_hash: str, user_id: str, csrf_token: str, expires_at: datetime
    ) -> None:
        with self._lock:
            self._sessions[token_hash] = {
                "user_id": user_id,
                "csrf_token": csrf_token,
                "expires_at": expires_at,
            }

    async def get_session(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock:
            session = self._sessions.get(token_hash)
            if session is None:
                return None
            if session["expires_at"] <= datetime.now(timezone.utc):
                del self._sessions[token_hash]
                return None
            return dict(session)

    async def delete_session(self, token_hash: str) -> None:
        with self._lock:
            self._sessions.pop(token_hash, None)

    async def enqueue_job(
        self, user_id: str, payload: dict[str, Any], fingerprint: str, key: str
    ) -> tuple[dict[str, Any], bool]:
        with self._lock:
            identity = (user_id, key)
            existing_id = self._idempotency.get(identity)
            if existing_id is not None:
                existing = self._jobs[existing_id]
                if existing["request_fingerprint"] != fingerprint:
                    raise TripPlannerError(ErrorCode.IDEMPOTENCY_CONFLICT)
                return self._job_with_plan(existing_id), False
            now = datetime.now(timezone.utc)
            job = {
                "id": str(uuid4()),
                "user_id": user_id,
                "request_json": payload,
                "request_fingerprint": fingerprint,
                "idempotency_key": key,
                "status": "queued",
                "stage_message": "Запит прийнято. Очікуємо на обробку.",
                "error_code": None,
                "worker_id": None,
                "lease_until": None,
                "created_at": now,
                "updated_at": now,
            }
            self._jobs[job["id"]] = job
            self._idempotency[identity] = job["id"]
            self._events[job["id"]] = []
            self._append_event(job["id"], "queued", job["stage_message"])
            return self._job_with_plan(job["id"]), True

    async def has_job_for_idempotency_key(self, user_id: str, key: str) -> bool:
        with self._lock:
            return (user_id, key) in self._idempotency

    async def get_job(self, job_id: str, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job["user_id"] != user_id:
                return None
            return self._job_with_plan(job_id)

    async def list_jobs(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            jobs = [
                self._job_with_plan(job_id)
                for job_id, job in self._jobs.items()
                if job["user_id"] == user_id
            ]
            return sorted(jobs, key=lambda job: job["created_at"], reverse=True)

    async def delete_job(self, job_id: str, user_id: str) -> str | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job["user_id"] != user_id:
                return None
            if job["status"] not in TERMINAL_JOB_STATUSES:
                return job["status"]
            del self._jobs[job_id]
            self._events.pop(job_id, None)
            self._plans.pop(job_id, None)
            self._idempotency.pop((user_id, job["idempotency_key"]), None)
            return "deleted"

    async def get_job_events(self, job_id: str, after_id: int) -> list[dict[str, Any]]:
        with self._lock:
            return [
                dict(event)
                for event in self._events.get(job_id, [])
                if event["id"] > after_id
            ]

    async def claim_job(self, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
        with self._lock:
            now = datetime.now(timezone.utc)
            for job in self._jobs.values():
                if (
                    job["status"] in {"preparing", "generating", "validating"}
                    and job["lease_until"] is not None
                    and job["lease_until"] <= now
                ):
                    self._update_job(job, "interrupted", "Обробку перервано. Створіть нову спробу.")
                elif (
                    job["status"] == "cancel_requested"
                    and job["lease_until"] is not None
                    and job["lease_until"] <= now
                ):
                    self._update_job(job, "cancelled", "Завдання скасовано.")
            job = next((item for item in self._jobs.values() if item["status"] == "queued"), None)
            if job is None:
                return None
            job["worker_id"] = worker_id
            job["lease_until"] = now + timedelta(seconds=lease_seconds)
            self._update_job(job, "preparing", "Перевіряємо параметри подорожі.")
            return self._job_with_plan(job["id"])

    async def update_job(
        self, job_id: str, status: str, message: str, *, error_code: str | None = None
    ) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if (
                job is not None
                and job["status"] not in TERMINAL_JOB_STATUSES
                and not (job["status"] == "cancel_requested" and status != "cancelled")
            ):
                self._update_job(job, status, message, error_code=error_code)

    async def save_plan(self, job_id: str, user_id: str, plan: dict[str, Any]) -> None:
        with self._lock:
            job = self._jobs[job_id]
            if job["user_id"] != user_id:
                raise TripPlannerError(ErrorCode.NOT_FOUND)
            if job["status"] == "cancel_requested":
                self._update_job(job, "cancelled", "Завдання скасовано.")
                return
            created_at = datetime.now(timezone.utc)
            self._plans[job_id] = {
                "user_id": user_id,
                "plan_json": plan,
                "version": 1,
                "revisions": [
                    {
                        "version": 1,
                        "created_at": created_at,
                        "plan_json": dict(plan),
                    }
                ],
            }
            self._update_job(job, "completed", "План готовий.")

    async def update_plan(
        self,
        job_id: str,
        user_id: str,
        expected_version: int,
        plan: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock:
            current = self._plans.get(job_id)
            if current is None or current["user_id"] != user_id:
                raise TripPlannerError(ErrorCode.NOT_FOUND)
            if current["version"] != expected_version:
                raise TripPlannerError(ErrorCode.PLAN_VERSION_CONFLICT)
            version = expected_version + 1
            updated_plan = {**plan, "version": version}
            created_at = datetime.now(timezone.utc)
            current["version"] = version
            current["plan_json"] = updated_plan
            current["revisions"].append(
                {
                    "version": version,
                    "created_at": created_at,
                    "plan_json": dict(updated_plan),
                }
            )
            return dict(updated_plan)

    async def list_plan_revisions(
        self, job_id: str, user_id: str
    ) -> list[dict[str, Any]]:
        with self._lock:
            current = self._plans.get(job_id)
            if current is None or current["user_id"] != user_id:
                raise TripPlannerError(ErrorCode.NOT_FOUND)
            return [dict(revision) for revision in current["revisions"]]

    async def request_cancel(self, job_id: str, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job["user_id"] != user_id:
                return None
            if job["status"] == "queued":
                self._update_job(job, "cancelled", "Завдання скасовано.")
            elif job["status"] in {"preparing", "generating", "validating"}:
                self._update_job(job, "cancel_requested", "Надіслано запит на скасування.")
            return self._job_with_plan(job_id)

    async def get_job_status(self, job_id: str) -> str | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job["status"] if job else None

    async def heartbeat(self, job_id: str, worker_id: str, lease_seconds: int) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job["worker_id"] != worker_id:
                return False
            if job["status"] in TERMINAL_JOB_STATUSES or job["status"] == "cancel_requested":
                return False
            job["lease_until"] = datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)
            return True

    def _append_event(self, job_id: str, status: str, message: str) -> None:
        event = {
            "id": self._next_event_id,
            "job_id": job_id,
            "status": status,
            "message": message,
            "created_at": datetime.now(timezone.utc),
        }
        self._events[job_id].append(event)
        self._next_event_id += 1

    def _update_job(
        self, job: dict[str, Any], status: str, message: str, *, error_code: str | None = None
    ) -> None:
        job.update(
            status=status,
            stage_message=message,
            error_code=error_code,
            updated_at=datetime.now(timezone.utc),
        )
        self._append_event(job["id"], status, message)

    def _job_with_plan(self, job_id: str) -> dict[str, Any]:
        job = dict(self._jobs[job_id])
        plan = self._plans.get(job_id)
        job["plan_json"] = plan["plan_json"] if plan else None
        job["latest_event_id"] = (
            self._events[job_id][-1]["id"] if self._events[job_id] else 0
        )
        return job
