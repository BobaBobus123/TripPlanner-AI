from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from psycopg.types.json import Jsonb

from tripplanner.storage.circuit import (
    acquire_circuit_probe,
    circuit_snapshot,
    record_circuit_failure,
    record_circuit_success,
    release_circuit_probe,
)
from tripplanner.storage.postgres import PostgresDatabase


class PostgresAIStoreMixin:
    _database: PostgresDatabase

    async def reserve_ai_budget(
        self, usage_date: date, amount: Decimal, maximum: Decimal
    ) -> bool:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO ai_daily_budgets (usage_date, reserved_amount)
                VALUES (%s, 0)
                ON CONFLICT (usage_date) DO NOTHING
                """,
                (usage_date,),
            )
            row = await (
                await connection.execute(
                    """
                    UPDATE ai_daily_budgets
                    SET reserved_amount = reserved_amount + %s
                    WHERE usage_date = %s
                      AND reserved_amount + %s <= %s
                    RETURNING reserved_amount
                    """,
                    (amount, usage_date, amount, maximum),
                )
            ).fetchone()
        return row is not None

    @staticmethod
    def _provider_circuit_record(row: dict[str, Any] | None) -> dict[str, Any]:
        if row is None:
            return {
                "state": "closed",
                "failure_count": 0,
                "opened_at": None,
                "probe_lease_until": None,
            }
        return {
            "state": row["state"],
            "failure_count": row["failure_count"],
            "opened_at": row["opened_at"],
            "probe_lease_until": row["probe_lease_until"],
        }

    async def acquire_provider_circuit(
        self,
        provider_mode: str,
        *,
        recovery_seconds: float,
        lease_seconds: float,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO provider_circuit_breakers (
                        provider_mode, state, failure_count
                    )
                    VALUES (%s, 'closed', 0)
                    ON CONFLICT (provider_mode) DO NOTHING
                    """,
                    (provider_mode,),
                )
                row = await (
                    await connection.execute(
                        """
                        SELECT state, failure_count, opened_at, probe_lease_until
                        FROM provider_circuit_breakers
                        WHERE provider_mode = %s
                        FOR UPDATE
                        """,
                        (provider_mode,),
                    )
                ).fetchone()
                record = self._provider_circuit_record(row)
                allowed = acquire_circuit_probe(
                    record,
                    now=now,
                    recovery_seconds=recovery_seconds,
                    lease_seconds=lease_seconds,
                )
                await connection.execute(
                    """
                    UPDATE provider_circuit_breakers
                    SET state = %s, failure_count = %s,
                        opened_at = %s, probe_lease_until = %s
                    WHERE provider_mode = %s
                    """,
                    (
                        record["state"],
                        record["failure_count"],
                        record["opened_at"],
                        record["probe_lease_until"],
                        provider_mode,
                    ),
                )
        return {
            "allowed": allowed,
            **circuit_snapshot(
                record, now=now, recovery_seconds=recovery_seconds
            ),
        }

    async def record_provider_circuit_success(self, provider_mode: str) -> None:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO provider_circuit_breakers (
                        provider_mode, state, failure_count
                    )
                    VALUES (%s, 'closed', 0)
                    ON CONFLICT (provider_mode) DO NOTHING
                    """,
                    (provider_mode,),
                )
                row = await (
                    await connection.execute(
                        """
                        SELECT state, failure_count, opened_at, probe_lease_until
                        FROM provider_circuit_breakers
                        WHERE provider_mode = %s FOR UPDATE
                        """,
                        (provider_mode,),
                    )
                ).fetchone()
                record = self._provider_circuit_record(row)
                record_circuit_success(record)
                await connection.execute(
                    """
                    UPDATE provider_circuit_breakers
                    SET state = %s, failure_count = %s,
                        opened_at = %s, probe_lease_until = %s
                    WHERE provider_mode = %s
                    """,
                    (
                        record["state"],
                        record["failure_count"],
                        record["opened_at"],
                        record["probe_lease_until"],
                        provider_mode,
                    ),
                )

    async def record_provider_circuit_failure(
        self, provider_mode: str, *, failure_threshold: int
    ) -> None:
        now = datetime.now(timezone.utc)
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                await connection.execute(
                    """
                    INSERT INTO provider_circuit_breakers (
                        provider_mode, state, failure_count
                    )
                    VALUES (%s, 'closed', 0)
                    ON CONFLICT (provider_mode) DO NOTHING
                    """,
                    (provider_mode,),
                )
                row = await (
                    await connection.execute(
                        """
                        SELECT state, failure_count, opened_at, probe_lease_until
                        FROM provider_circuit_breakers
                        WHERE provider_mode = %s FOR UPDATE
                        """,
                        (provider_mode,),
                    )
                ).fetchone()
                record = self._provider_circuit_record(row)
                record_circuit_failure(
                    record,
                    now=now,
                    failure_threshold=failure_threshold,
                )
                await connection.execute(
                    """
                    UPDATE provider_circuit_breakers
                    SET state = %s, failure_count = %s,
                        opened_at = %s, probe_lease_until = %s
                    WHERE provider_mode = %s
                    """,
                    (
                        record["state"],
                        record["failure_count"],
                        record["opened_at"],
                        record["probe_lease_until"],
                        provider_mode,
                    ),
                )

    async def release_provider_circuit_probe(self, provider_mode: str) -> None:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """
                        SELECT state, failure_count, opened_at, probe_lease_until
                        FROM provider_circuit_breakers
                        WHERE provider_mode = %s FOR UPDATE
                        """,
                        (provider_mode,),
                    )
                ).fetchone()
                if row is None:
                    return
                record = self._provider_circuit_record(row)
                release_circuit_probe(record)
                await connection.execute(
                    """
                    UPDATE provider_circuit_breakers
                    SET probe_lease_until = %s
                    WHERE provider_mode = %s
                    """,
                    (record["probe_lease_until"], provider_mode),
                )

    async def get_provider_circuit_snapshot(
        self, provider_mode: str, *, recovery_seconds: float
    ) -> dict[str, Any]:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    """
                    SELECT state, failure_count, opened_at, probe_lease_until
                    FROM provider_circuit_breakers
                    WHERE provider_mode = %s
                    """,
                    (provider_mode,),
                )
            ).fetchone()
        return circuit_snapshot(
            self._provider_circuit_record(row),
            now=datetime.now(timezone.utc),
            recovery_seconds=recovery_seconds,
        )

    async def get_plan_cache(
        self, owner_id: str, cache_key: str
    ) -> dict[str, Any] | None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                "DELETE FROM plan_cache WHERE expires_at <= now()"
            )
            row = await (
                await connection.execute(
                    """
                    SELECT draft_json FROM plan_cache
                    WHERE owner_id = %s::uuid
                      AND cache_key = %s
                      AND expires_at > now()
                    """,
                    (owner_id, cache_key),
                )
            ).fetchone()
        return dict(row["draft_json"]) if row else None

    async def set_plan_cache(
        self,
        owner_id: str,
        cache_key: str,
        draft: dict[str, Any],
        expires_at: datetime,
    ) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO plan_cache (owner_id, cache_key, draft_json, expires_at)
                VALUES (%s::uuid, %s, %s, %s)
                ON CONFLICT (owner_id, cache_key) DO UPDATE SET
                    draft_json = EXCLUDED.draft_json,
                    expires_at = EXCLUDED.expires_at
                """,
                (owner_id, cache_key, Jsonb(draft), expires_at),
            )

    async def delete_plan_cache(self, owner_id: str, cache_key: str) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                "DELETE FROM plan_cache WHERE owner_id = %s::uuid AND cache_key = %s",
                (owner_id, cache_key),
            )
