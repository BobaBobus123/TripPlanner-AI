from datetime import datetime, timedelta, timezone
from typing import Any

from psycopg.types.json import Jsonb

from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.storage.postgres import PostgresDatabase
from tripplanner.storage.protocol import TERMINAL_JOB_STATUSES


class PostgresJobStoreMixin:
    _database: PostgresDatabase

    async def enqueue_job(
        self, user_id: str, payload: dict[str, Any], fingerprint: str, key: str
    ) -> tuple[dict[str, Any], bool]:
        from uuid import uuid4

        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """
                        INSERT INTO jobs (
                            id, user_id, request_json, request_fingerprint,
                            idempotency_key, status, stage_message
                        )
                        VALUES (%s, %s, %s, %s, %s, 'queued', %s)
                        ON CONFLICT (user_id, idempotency_key) DO NOTHING
                        RETURNING *
                        """,
                        (
                            uuid4(),
                            user_id,
                            Jsonb(payload),
                            fingerprint,
                            key,
                            "Запит прийнято. Очікуємо на обробку.",
                        ),
                    )
                ).fetchone()
                created = row is not None
                if created:
                    await connection.execute(
                        "INSERT INTO job_events (job_id, status, message) VALUES (%s, %s, %s)",
                        (row["id"], "queued", row["stage_message"]),
                    )
                else:
                    row = await (
                        await connection.execute(
                            """
                            SELECT * FROM jobs
                            WHERE user_id = %s::uuid AND idempotency_key = %s
                            """,
                            (user_id, key),
                        )
                    ).fetchone()
                    if row["request_fingerprint"] != fingerprint:
                        raise TripPlannerError(ErrorCode.IDEMPOTENCY_CONFLICT)
                return await self._job_with_plan(connection, row), created

    async def has_job_for_idempotency_key(self, user_id: str, key: str) -> bool:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    """
                    SELECT 1 FROM jobs
                    WHERE user_id = %s::uuid AND idempotency_key = %s
                    """,
                    (user_id, key),
                )
            ).fetchone()
        return row is not None

    async def get_job(self, job_id: str, user_id: str) -> dict[str, Any] | None:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    """
                    SELECT j.*, p.plan_json,
                           COALESCE((SELECT max(id) FROM job_events WHERE job_id = j.id), 0)
                               AS latest_event_id
                    FROM jobs j LEFT JOIN plans p ON p.job_id = j.id
                    WHERE j.id = %s::uuid AND j.user_id = %s::uuid
                    """,
                    (job_id, user_id),
                )
            ).fetchone()
        return dict(row) if row else None

    async def list_jobs(self, user_id: str) -> list[dict[str, Any]]:
        async with self._database.pool.connection() as connection:
            rows = await (
                await connection.execute(
                    """
                    SELECT j.*, p.plan_json,
                           COALESCE((SELECT max(id) FROM job_events WHERE job_id = j.id), 0)
                               AS latest_event_id
                    FROM jobs j LEFT JOIN plans p ON p.job_id = j.id
                    WHERE j.user_id = %s::uuid ORDER BY j.created_at DESC LIMIT 100
                    """,
                    (user_id,),
                )
            ).fetchall()
        return [dict(row) for row in rows]

    async def delete_job(self, job_id: str, user_id: str) -> str | None:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """
                        SELECT status FROM jobs
                        WHERE id = %s::uuid AND user_id = %s::uuid
                        FOR UPDATE
                        """,
                        (job_id, user_id),
                    )
                ).fetchone()
                if row is None:
                    return None
                if row["status"] not in TERMINAL_JOB_STATUSES:
                    return row["status"]
                await connection.execute(
                    "DELETE FROM jobs WHERE id = %s::uuid AND user_id = %s::uuid",
                    (job_id, user_id),
                )
        return "deleted"

    async def get_job_events(self, job_id: str, after_id: int) -> list[dict[str, Any]]:
        async with self._database.pool.connection() as connection:
            rows = await (
                await connection.execute(
                    """
                    SELECT id, job_id, status, message, created_at
                    FROM job_events
                    WHERE job_id = %s::uuid AND id > %s
                    ORDER BY id
                    """,
                    (job_id, after_id),
                )
            ).fetchall()
        return [dict(row) for row in rows]

    async def claim_job(self, worker_id: str, lease_seconds: int) -> dict[str, Any] | None:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                expired = await (
                    await connection.execute(
                        """
                        UPDATE jobs SET status = 'interrupted',
                            stage_message = 'Обробку перервано. Створіть нову спробу.',
                            error_code = 'worker_interrupted',
                            updated_at = now(), worker_id = NULL, lease_until = NULL
                        WHERE status IN ('preparing', 'generating', 'validating')
                          AND lease_until < now()
                        RETURNING id
                        """
                    )
                ).fetchall()
                for row in expired:
                    await connection.execute(
                        """
                        INSERT INTO job_events (job_id, status, message)
                        VALUES (%s, 'interrupted', %s)
                        """,
                        (row["id"], "Обробку перервано. Створіть нову спробу."),
                    )
                cancelled = await (
                    await connection.execute(
                        """
                        UPDATE jobs SET status = 'cancelled',
                            stage_message = 'Завдання скасовано.',
                            updated_at = now(), worker_id = NULL, lease_until = NULL
                        WHERE status = 'cancel_requested' AND lease_until < now()
                        RETURNING id
                        """
                    )
                ).fetchall()
                for row in cancelled:
                    await connection.execute(
                        """
                        INSERT INTO job_events (job_id, status, message)
                        VALUES (%s, 'cancelled', %s)
                        """,
                        (row["id"], "Завдання скасовано."),
                    )
                job = await (
                    await connection.execute(
                        """
                        SELECT * FROM jobs WHERE status = 'queued'
                        ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED
                        """
                    )
                ).fetchone()
                if job is None:
                    return None
                message = "Перевіряємо параметри подорожі."
                updated = await (
                    await connection.execute(
                        """
                        UPDATE jobs SET status = 'preparing', stage_message = %s,
                            worker_id = %s, lease_until = now() + (%s * interval '1 second'),
                            updated_at = now()
                        WHERE id = %s::uuid RETURNING *
                        """,
                        (message, worker_id, lease_seconds, job["id"]),
                    )
                ).fetchone()
                await connection.execute(
                    "INSERT INTO job_events (job_id, status, message) VALUES (%s, %s, %s)",
                    (job["id"], "preparing", message),
                )
                return await self._job_with_plan(connection, updated)

    async def update_job(
        self, job_id: str, status: str, message: str, *, error_code: str | None = None
    ) -> None:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """
                        UPDATE jobs SET status = %s, stage_message = %s, error_code = %s,
                            updated_at = now(),
                            lease_until = CASE WHEN %s IN
                                ('completed', 'failed', 'cancelled', 'interrupted')
                                THEN NULL ELSE lease_until END
                        WHERE id = %s::uuid AND status NOT IN
                            ('completed', 'failed', 'cancelled', 'interrupted')
                          AND (status != 'cancel_requested' OR %s = 'cancelled')
                        RETURNING id
                        """,
                        (status, message, error_code, status, job_id, status),
                    )
                ).fetchone()
                if row:
                    await connection.execute(
                        "INSERT INTO job_events (job_id, status, message) VALUES (%s, %s, %s)",
                        (job_id, status, message),
                    )

    async def save_plan(self, job_id: str, user_id: str, plan: dict[str, Any]) -> None:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        "SELECT status, user_id FROM jobs WHERE id = %s::uuid FOR UPDATE",
                        (job_id,),
                    )
                ).fetchone()
                if row is None:
                    raise TripPlannerError(ErrorCode.NOT_FOUND)
                if str(row["user_id"]) != user_id:
                    raise TripPlannerError(ErrorCode.NOT_FOUND)
                if row["status"] == "cancel_requested":
                    message = "Завдання скасовано."
                    await connection.execute(
                        """
                        UPDATE jobs SET status = 'cancelled', stage_message = %s,
                            updated_at = now(), lease_until = NULL
                        WHERE id = %s::uuid
                        """,
                        (message, job_id),
                    )
                    await connection.execute(
                        "INSERT INTO job_events (job_id, status, message) VALUES (%s, 'cancelled', %s)",
                        (job_id, message),
                    )
                    return
                if row["status"] in TERMINAL_JOB_STATUSES:
                    return
                await connection.execute(
                    """
                    INSERT INTO plans (id, job_id, user_id, plan_json)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (job_id) DO NOTHING
                    """,
                    (plan["id"], job_id, row["user_id"], Jsonb(plan)),
                )
                await connection.execute(
                    """
                    INSERT INTO plan_revisions (job_id, user_id, version, plan_json)
                    SELECT job_id, user_id, version, plan_json FROM plans
                    WHERE job_id = %s::uuid
                    ON CONFLICT (job_id, version) DO NOTHING
                    """,
                    (job_id,),
                )
                message = "План готовий."
                await connection.execute(
                    """
                    UPDATE jobs SET status = 'completed', stage_message = %s,
                        updated_at = now(), lease_until = NULL
                    WHERE id = %s::uuid AND status != 'cancel_requested'
                    """,
                    (message, job_id),
                )
                await connection.execute(
                    """
                    INSERT INTO job_events (job_id, status, message)
                    SELECT %s::uuid, 'completed', %s
                    WHERE EXISTS (SELECT 1 FROM jobs WHERE id = %s::uuid AND status = 'completed')
                    """,
                    (job_id, message, job_id),
                )

    async def update_plan(
        self,
        job_id: str,
        user_id: str,
        expected_version: int,
        plan: dict[str, Any],
    ) -> dict[str, Any]:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """
                        SELECT p.version FROM plans p
                        JOIN jobs j ON j.id = p.job_id
                        WHERE p.job_id = %s::uuid AND p.user_id = %s::uuid
                          AND j.status = 'completed'
                        FOR UPDATE OF p
                        """,
                        (job_id, user_id),
                    )
                ).fetchone()
                if row is None:
                    raise TripPlannerError(ErrorCode.NOT_FOUND)
                if row["version"] != expected_version:
                    raise TripPlannerError(ErrorCode.PLAN_VERSION_CONFLICT)
                version = expected_version + 1
                updated_plan = {**plan, "version": version}
                await connection.execute(
                    """
                    UPDATE plans SET version = %s, plan_json = %s
                    WHERE job_id = %s::uuid
                    """,
                    (version, Jsonb(updated_plan), job_id),
                )
                await connection.execute(
                    """
                    INSERT INTO plan_revisions (job_id, user_id, version, plan_json)
                    VALUES (%s::uuid, %s::uuid, %s, %s)
                    """,
                    (job_id, user_id, version, Jsonb(updated_plan)),
                )
                return updated_plan

    async def list_plan_revisions(
        self, job_id: str, user_id: str
    ) -> list[dict[str, Any]]:
        async with self._database.pool.connection() as connection:
            owner = await (
                await connection.execute(
                    """
                    SELECT 1 FROM plans
                    WHERE job_id = %s::uuid AND user_id = %s::uuid
                    """,
                    (job_id, user_id),
                )
            ).fetchone()
            if owner is None:
                raise TripPlannerError(ErrorCode.NOT_FOUND)
            rows = await (
                await connection.execute(
                    """
                    SELECT version, created_at, plan_json FROM plan_revisions
                    WHERE job_id = %s::uuid AND user_id = %s::uuid
                    ORDER BY version
                    """,
                    (job_id, user_id),
                )
            ).fetchall()
        return [dict(row) for row in rows]

    async def request_cancel(self, job_id: str, user_id: str) -> dict[str, Any] | None:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """
                        UPDATE jobs SET
                            status = CASE WHEN status = 'queued' THEN 'cancelled'
                                          ELSE 'cancel_requested' END,
                            stage_message = CASE WHEN status = 'queued'
                                THEN 'Завдання скасовано.'
                                ELSE 'Надіслано запит на скасування.' END,
                            updated_at = now(),
                            lease_until = CASE WHEN status = 'queued' THEN NULL ELSE lease_until END
                        WHERE id = %s::uuid AND user_id = %s::uuid
                          AND status NOT IN
                            ('completed', 'failed', 'cancelled', 'interrupted', 'cancel_requested')
                        RETURNING *
                        """,
                        (job_id, user_id),
                    )
                ).fetchone()
                if row:
                    await connection.execute(
                        "INSERT INTO job_events (job_id, status, message) VALUES (%s, %s, %s)",
                        (job_id, row["status"], row["stage_message"]),
                    )
                if row is None:
                    row = await (
                        await connection.execute(
                            "SELECT * FROM jobs WHERE id = %s::uuid AND user_id = %s::uuid",
                            (job_id, user_id),
                        )
                    ).fetchone()
                return await self._job_with_plan(connection, row) if row else None

    async def get_job_status(self, job_id: str) -> str | None:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    "SELECT status FROM jobs WHERE id = %s::uuid", (job_id,)
                )
            ).fetchone()
        return row["status"] if row else None

    async def heartbeat(self, job_id: str, worker_id: str, lease_seconds: int) -> bool:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    """
                    UPDATE jobs SET lease_until = now() + (%s * interval '1 second')
                    WHERE id = %s::uuid AND worker_id = %s
                      AND status IN ('preparing', 'generating', 'validating')
                    RETURNING id
                    """,
                    (lease_seconds, job_id, worker_id),
                )
            ).fetchone()
        return row is not None

    @staticmethod
    async def _job_with_plan(connection: Any, row: dict[str, Any]) -> dict[str, Any]:
        result = dict(row)
        result["id"] = str(result["id"])
        result["user_id"] = str(result["user_id"])
        if "plan_json" not in result:
            plan = await (
                await connection.execute(
                    "SELECT plan_json FROM plans WHERE job_id = %s::uuid",
                    (result["id"],),
                )
            ).fetchone()
            result["plan_json"] = plan["plan_json"] if plan else None
        result["latest_event_id"] = (
            await (
                await connection.execute(
                    "                    SELECT COALESCE(max(id), 0) AS latest_event_id FROM job_events WHERE job_id = %s::uuid",
                    (result["id"],),
                )
            ).fetchone()
        )["latest_event_id"]
        return result
