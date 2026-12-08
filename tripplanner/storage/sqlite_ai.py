import json
import sqlite3
from datetime import date, datetime, timedelta
from decimal import Decimal
from threading import RLock
from typing import Any

from tripplanner.storage.circuit import (
    acquire_circuit_probe,
    circuit_snapshot,
    record_circuit_failure,
    record_circuit_success,
    release_circuit_probe,
)
from tripplanner.storage.sqlite_schema import (
    _decode_json,
    _from_iso,
    _to_iso,
    _utc_now,
)


class SQLiteAIStoreMixin:
    _lock: RLock
    _connection: sqlite3.Connection

    async def reserve_ai_budget(
        self, usage_date: date, amount: Decimal, maximum: Decimal
    ) -> bool:
        with self._lock, self._transaction():
            row = self._connection.execute(
                """
                SELECT reserved_amount FROM ai_daily_budgets
                WHERE usage_date = ?
                """,
                (usage_date.isoformat(),),
            ).fetchone()
            reserved = Decimal(row["reserved_amount"]) if row else Decimal("0")
            if reserved + amount > maximum:
                return False
            self._connection.execute(
                """
                INSERT INTO ai_daily_budgets (usage_date, reserved_amount)
                VALUES (?, ?)
                ON CONFLICT (usage_date) DO UPDATE SET
                    reserved_amount = excluded.reserved_amount
                """,
                (usage_date.isoformat(), str(reserved + amount)),
            )
            return True

    def _provider_circuit_record(self, provider_mode: str) -> dict[str, Any]:
        row = self._connection.execute(
            """
            SELECT state, failure_count, opened_at, probe_lease_until
            FROM provider_circuit_breakers WHERE provider_mode = ?
            """,
            (provider_mode,),
        ).fetchone()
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
            "opened_at": _from_iso(row["opened_at"]),
            "probe_lease_until": _from_iso(row["probe_lease_until"]),
        }

    def _save_provider_circuit_record(
        self, provider_mode: str, record: dict[str, Any]
    ) -> None:
        self._connection.execute(
            """
            INSERT INTO provider_circuit_breakers (
                provider_mode, state, failure_count, opened_at, probe_lease_until
            )
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (provider_mode) DO UPDATE SET
                state = excluded.state,
                failure_count = excluded.failure_count,
                opened_at = excluded.opened_at,
                probe_lease_until = excluded.probe_lease_until
            """,
            (
                provider_mode,
                record["state"],
                record["failure_count"],
                _to_iso(record["opened_at"]) if record["opened_at"] else None,
                _to_iso(record["probe_lease_until"])
                if record["probe_lease_until"]
                else None,
            ),
        )

    async def acquire_provider_circuit(
        self,
        provider_mode: str,
        *,
        recovery_seconds: float,
        lease_seconds: float,
    ) -> dict[str, Any]:
        now = _utc_now()
        with self._lock, self._transaction():
            record = self._provider_circuit_record(provider_mode)
            allowed = acquire_circuit_probe(
                record,
                now=now,
                recovery_seconds=recovery_seconds,
                lease_seconds=lease_seconds,
            )
            self._save_provider_circuit_record(provider_mode, record)
            return {
                "allowed": allowed,
                **circuit_snapshot(
                    record, now=now, recovery_seconds=recovery_seconds
                ),
            }

    async def record_provider_circuit_success(self, provider_mode: str) -> None:
        with self._lock, self._transaction():
            record = self._provider_circuit_record(provider_mode)
            record_circuit_success(record)
            self._save_provider_circuit_record(provider_mode, record)

    async def record_provider_circuit_failure(
        self, provider_mode: str, *, failure_threshold: int
    ) -> None:
        now = _utc_now()
        with self._lock, self._transaction():
            record = self._provider_circuit_record(provider_mode)
            record_circuit_failure(
                record, now=now, failure_threshold=failure_threshold
            )
            self._save_provider_circuit_record(provider_mode, record)

    async def release_provider_circuit_probe(self, provider_mode: str) -> None:
        with self._lock, self._transaction():
            record = self._provider_circuit_record(provider_mode)
            release_circuit_probe(record)
            self._save_provider_circuit_record(provider_mode, record)

    async def get_provider_circuit_snapshot(
        self, provider_mode: str, *, recovery_seconds: float
    ) -> dict[str, Any]:
        with self._lock:
            record = self._provider_circuit_record(provider_mode)
            return circuit_snapshot(
                record, now=_utc_now(), recovery_seconds=recovery_seconds
            )

    async def get_plan_cache(
        self, owner_id: str, cache_key: str
    ) -> dict[str, Any] | None:
        now = _utc_now()
        with self._lock, self._transaction():
            self._connection.execute(
                "DELETE FROM plan_cache WHERE expires_at <= ?",
                (_to_iso(now),),
            )
            row = self._connection.execute(
                """
                SELECT draft_json FROM plan_cache
                WHERE owner_id = ? AND cache_key = ? AND expires_at > ?
                """,
                (owner_id, cache_key, _to_iso(now)),
            ).fetchone()
            return _decode_json(row["draft_json"]) if row else None

    async def set_plan_cache(
        self,
        owner_id: str,
        cache_key: str,
        draft: dict[str, Any],
        expires_at: datetime,
    ) -> None:
        with self._lock, self._transaction():
            self._connection.execute(
                """
                INSERT INTO plan_cache (owner_id, cache_key, draft_json, expires_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (owner_id, cache_key) DO UPDATE SET
                    draft_json = excluded.draft_json,
                    expires_at = excluded.expires_at
                """,
                (
                    owner_id,
                    cache_key,
                    json.dumps(draft, separators=(",", ":"), ensure_ascii=False),
                    _to_iso(expires_at),
                ),
            )

    async def delete_plan_cache(self, owner_id: str, cache_key: str) -> None:
        with self._lock, self._transaction():
            self._connection.execute(
                "DELETE FROM plan_cache WHERE owner_id = ? AND cache_key = ?",
                (owner_id, cache_key),
            )
