import json
import sqlite3
from datetime import datetime, timedelta
from threading import RLock
from typing import Any
from uuid import uuid4

from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.storage.sqlite_schema import (
    TERMINAL_JOB_STATUSES,
    _CANCELLED_MESSAGE,
    _INITIAL_JOB_MESSAGE,
    _INTERRUPTED_MESSAGE,
    _decode_json,
    _from_iso,
    _to_iso,
    _utc_now,
)


class SQLiteJobStoreMixin:
    _lock: RLock
    _connection: sqlite3.Connection

    async def enqueue_job(
        self, user_id: str, payload: dict[str, Any], fingerprint: str, key: str
    ) -> tuple[dict[str, Any], bool]:
        with self._lock, self._transaction():
            existing = self._connection.execute(
                """
                SELECT id, request_fingerprint FROM jobs
                WHERE user_id = ? AND idempotency_key = ?
                """,
                (user_id, key),
            ).fetchone()
            if existing is not None:
                if existing["request_fingerprint"] != fingerprint:
                    raise TripPlannerError(ErrorCode.IDEMPOTENCY_CONFLICT)
                return self._job_with_plan(existing["id"]), False

            now = _to_iso(_utc_now())
            job_id = str(uuid4())
            self._connection.execute(
                """
                INSERT INTO jobs (
                    id, user_id, request_json, request_fingerprint, idempotency_key,
                    status, stage_message, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?)
                """,
                (
                    job_id,
                    user_id,
                    json.dumps(payload, separators=(",", ":"), ensure_ascii=False),
                    fingerprint,
                    key,
                    _INITIAL_JOB_MESSAGE,
                    now,
                    now,
                ),
            )
            self._append_event(job_id, "queued", _INITIAL_JOB_MESSAGE)
            return self._job_with_plan(job_id), True

    async def has_job_for_idempotency_key(self, user_id: str, key: str) -> bool:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT 1 FROM jobs WHERE user_id = ? AND idempotency_key = ?
                """,
                (user_id, key),
            ).fetchone()
            return row is not None

    async def get_job(self, job_id: str, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT id FROM jobs WHERE id = ? AND user_id = ?", (job_id, user_id)
            ).fetchone()
            return self._job_with_plan(job_id) if row else None

    async def list_jobs(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT id FROM jobs WHERE user_id = ?
                ORDER BY created_at DESC LIMIT 100
                """,
                (user_id,),
            ).fetchall()
            return [self._job_with_plan(row["id"]) for row in rows]

    async def delete_job(self, job_id: str, user_id: str) -> str | None:
        with self._lock, self._transaction():
            row = self._connection.execute(
                "SELECT status FROM jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
            if row is None:
                return None
            if row["status"] not in TERMINAL_JOB_STATUSES:
                return row["status"]
            self._connection.execute(
                "DELETE FROM jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            )
            return "deleted"

    async def get_job_events(self, job_id: str, after_id: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT id, job_id, status, message, created_at FROM job_events
                WHERE job_id = ? AND id > ? ORDER BY id
                """,
                (job_id, after_id),
            ).fetchall()
            return [
                {
                    **dict(row),
                    "created_at": _from_iso(row["created_at"]),
                }
                for row in rows
            ]

    async def claim_job(self, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
        with self._lock, self._transaction():
            now = _utc_now()
            now_iso = _to_iso(now)
            expired = self._connection.execute(
                """
                SELECT id, status FROM jobs
                WHERE status IN ('preparing', 'generating', 'validating', 'cancel_requested')
                  AND lease_until IS NOT NULL AND lease_until < ?
                """,
                (now_iso,),
            ).fetchall()
            for row in expired:
                if row["status"] == "cancel_requested":
                    status = "cancelled"
                    message = _CANCELLED_MESSAGE
                    error_code = None
                else:
                    status = "interrupted"
                    message = _INTERRUPTED_MESSAGE
                    error_code = "worker_interrupted"
                self._connection.execute(
                    """
                    UPDATE jobs SET status = ?, stage_message = ?, error_code = ?,
                        updated_at = ?, worker_id = NULL, lease_until = NULL
                    WHERE id = ?
                    """,
                    (status, message, error_code, now_iso, row["id"]),
                )
                self._append_event(row["id"], status, message)

            job = self._connection.execute(
                "SELECT id FROM jobs WHERE status = 'queued' ORDER BY created_at LIMIT 1"
            ).fetchone()
            if job is None:
                return None
            message = "Перевіряємо параметри подорожі."
            self._connection.execute(
                """
                UPDATE jobs SET status = 'preparing', stage_message = ?, worker_id = ?,
                    lease_until = ?, updated_at = ? WHERE id = ?
                """,
                (
                    message,
                    worker_id,
                    _to_iso(now + timedelta(seconds=lease_seconds)),
                    _to_iso(now),
                    job["id"],
                ),
            )
            self._append_event(job["id"], "preparing", message)
            return self._job_with_plan(job["id"])

    async def update_job(
        self, job_id: str, status: str, message: str, *, error_code: str | None = None
    ) -> None:
        with self._lock, self._transaction():
            row = self._connection.execute(
                "SELECT status FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if (
                row is None
                or row["status"] in TERMINAL_JOB_STATUSES
                or (row["status"] == "cancel_requested" and status != "cancelled")
            ):
                return
            lease_until = None if status in TERMINAL_JOB_STATUSES else (
                self._connection.execute(
                    "SELECT lease_until FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()["lease_until"]
            )
            self._connection.execute(
                """
                UPDATE jobs SET status = ?, stage_message = ?, error_code = ?,
                    updated_at = ?, lease_until = ? WHERE id = ?
                """,
                (status, message, error_code, _to_iso(_utc_now()), lease_until, job_id),
            )
            self._append_event(job_id, status, message)

    async def save_plan(self, job_id: str, user_id: str, plan: dict[str, Any]) -> None:
        with self._lock, self._transaction():
            row = self._connection.execute(
                "SELECT status, user_id FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None or row["user_id"] != user_id:
                raise TripPlannerError(ErrorCode.NOT_FOUND)
            if row["status"] == "cancel_requested":
                self._connection.execute(
                    """
                    UPDATE jobs SET status = 'cancelled', stage_message = ?,
                        updated_at = ?, lease_until = NULL WHERE id = ?
                    """,
                    (_CANCELLED_MESSAGE, _to_iso(_utc_now()), job_id),
                )
                self._append_event(job_id, "cancelled", _CANCELLED_MESSAGE)
                return
            if row["status"] in TERMINAL_JOB_STATUSES:
                return
            self._connection.execute(
                """
                INSERT INTO plans (id, job_id, user_id, plan_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (job_id) DO NOTHING
                """,
                (
                    plan["id"],
                    job_id,
                    user_id,
                    json.dumps(plan, separators=(",", ":"), ensure_ascii=False),
                    _to_iso(_utc_now()),
                ),
            )
            self._connection.execute(
                """
                INSERT OR IGNORE INTO plan_revisions
                    (job_id, user_id, version, plan_json, created_at)
                SELECT job_id, user_id, version, plan_json, created_at
                FROM plans WHERE job_id = ?
                """,
                (job_id,),
            )
            message = "План готовий."
            self._connection.execute(
                """
                UPDATE jobs SET status = 'completed', stage_message = ?,
                    updated_at = ?, lease_until = NULL WHERE id = ?
                """,
                (message, _to_iso(_utc_now()), job_id),
            )
            self._append_event(job_id, "completed", message)

    async def update_plan(
        self,
        job_id: str,
        user_id: str,
        expected_version: int,
        plan: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock, self._transaction():
            row = self._connection.execute(
                """
                SELECT p.version FROM plans p
                JOIN jobs j ON j.id = p.job_id
                WHERE p.job_id = ? AND p.user_id = ? AND j.status = 'completed'
                """,
                (job_id, user_id),
            ).fetchone()
            if row is None:
                raise TripPlannerError(ErrorCode.NOT_FOUND)
            if row["version"] != expected_version:
                raise TripPlannerError(ErrorCode.PLAN_VERSION_CONFLICT)
            version = expected_version + 1
            updated_plan = {**plan, "version": version}
            created_at = _to_iso(_utc_now())
            serialized_plan = json.dumps(
                updated_plan, separators=(",", ":"), ensure_ascii=False
            )
            self._connection.execute(
                "UPDATE plans SET version = ?, plan_json = ? WHERE job_id = ?",
                (version, serialized_plan, job_id),
            )
            self._connection.execute(
                """
                INSERT INTO plan_revisions
                    (job_id, user_id, version, plan_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (job_id, user_id, version, serialized_plan, created_at),
            )
            return updated_plan

    async def list_plan_revisions(
        self, job_id: str, user_id: str
    ) -> list[dict[str, Any]]:
        with self._lock:
            owner = self._connection.execute(
                "SELECT 1 FROM plans WHERE job_id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
            if owner is None:
                raise TripPlannerError(ErrorCode.NOT_FOUND)
            rows = self._connection.execute(
                """
                SELECT version, created_at, plan_json FROM plan_revisions
                WHERE job_id = ? AND user_id = ? ORDER BY version
                """,
                (job_id, user_id),
            ).fetchall()
        return [
            {
                "version": row["version"],
                "created_at": _from_iso(row["created_at"]),
                "plan_json": _decode_json(row["plan_json"]),
            }
            for row in rows
        ]

    async def request_cancel(self, job_id: str, user_id: str) -> dict[str, Any] | None:
        with self._lock, self._transaction():
            row = self._connection.execute(
                "SELECT status FROM jobs WHERE id = ? AND user_id = ?",
                (job_id, user_id),
            ).fetchone()
            if row is None:
                return None
            status = row["status"]
            if status not in TERMINAL_JOB_STATUSES and status != "cancel_requested":
                if status == "queued":
                    updated_status = "cancelled"
                    message = _CANCELLED_MESSAGE
                else:
                    updated_status = "cancel_requested"
                    message = "Надіслано запит на скасування."
                lease = None if updated_status == "cancelled" else (
                    self._connection.execute(
                        "SELECT lease_until FROM jobs WHERE id = ?", (job_id,)
                    ).fetchone()["lease_until"]
                )
                self._connection.execute(
                    """
                    UPDATE jobs SET status = ?, stage_message = ?, updated_at = ?,
                        lease_until = ? WHERE id = ?
                    """,
                    (updated_status, message, _to_iso(_utc_now()), lease, job_id),
                )
                self._append_event(job_id, updated_status, message)
            return self._job_with_plan(job_id)

    async def get_job_status(self, job_id: str) -> str | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT status FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            return row["status"] if row else None

    async def heartbeat(self, job_id: str, worker_id: str, lease_seconds: int) -> bool:
        with self._lock, self._transaction():
            cursor = self._connection.execute(
                """
                UPDATE jobs SET lease_until = ?
                WHERE id = ? AND worker_id = ?
                  AND status IN ('preparing', 'generating', 'validating')
                """,
                (
                    _to_iso(_utc_now() + timedelta(seconds=lease_seconds)),
                    job_id,
                    worker_id,
                ),
            )
            return cursor.rowcount > 0

    def _append_event(self, job_id: str, status: str, message: str) -> None:
        self._connection.execute(
            """
            INSERT INTO job_events (job_id, status, message, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (job_id, status, message, _to_iso(_utc_now())),
        )

    def _job_with_plan(self, job_id: str) -> dict[str, Any]:
        row = self._connection.execute(
            """
            SELECT j.*,
                   p.plan_json AS plan_json,
                   COALESCE((SELECT max(id) FROM job_events WHERE job_id = j.id), 0)
                       AS latest_event_id
            FROM jobs j LEFT JOIN plans p ON p.job_id = j.id
            WHERE j.id = ?
            """,
            (job_id,),
        ).fetchone()
        if row is None:
            raise LookupError(f"Job does not exist: {job_id}")
        result = dict(row)
        result["request_json"] = _decode_json(result["request_json"])
        result["plan_json"] = _decode_json(result["plan_json"])
        for field in ("created_at", "updated_at", "lease_until"):
            result[field] = _from_iso(result[field])
        return result
