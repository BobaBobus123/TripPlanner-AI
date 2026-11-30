from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from threading import Lock

from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.storage.store import TripPlannerStore


class DailyBudget:
    def __init__(
        self, settings: Settings, store: TripPlannerStore | None = None
    ) -> None:
        self._settings = settings
        self._store = store
        self._lock = Lock()
        self._day = datetime.now(timezone.utc).date()
        self._reserved = Decimal("0")

    def reserve(self, input_tokens: int, output_tokens: int) -> Decimal:
        estimated_cost = self._estimate_cost(input_tokens, output_tokens)
        if self._store is not None:
            raise RuntimeError("Use reserve_async with a persistent budget store")
        self._reserve_local(estimated_cost)
        return estimated_cost

    async def reserve_async(self, input_tokens: int, output_tokens: int) -> Decimal:
        estimated_cost = self._estimate_cost(input_tokens, output_tokens)
        if self._store is None:
            self._reserve_local(estimated_cost)
            return estimated_cost
        now = datetime.now(timezone.utc)
        reserved = await self._store.reserve_ai_budget(
            now.date(),
            estimated_cost,
            self._settings.daily_budget_usd,
        )
        if not reserved:
            raise TripPlannerError(
                ErrorCode.DAILY_BUDGET_EXCEEDED,
                retry_after=self._seconds_until_next_day(now),
            )
        return estimated_cost

    def _estimate_cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        estimated_cost = (
            Decimal(input_tokens) * self._settings.input_cost_per_million_tokens
            + Decimal(output_tokens) * self._settings.output_cost_per_million_tokens
        ) / Decimal(1_000_000)
        return estimated_cost

    def _reserve_local(self, estimated_cost: Decimal) -> None:
        now = datetime.now(timezone.utc)
        with self._lock:
            if now.date() != self._day:
                self._day = now.date()
                self._reserved = Decimal("0")
            if self._reserved + estimated_cost > self._settings.daily_budget_usd:
                raise TripPlannerError(
                    ErrorCode.DAILY_BUDGET_EXCEEDED,
                    retry_after=self._seconds_until_next_day(now),
                )
            self._reserved += estimated_cost

    @staticmethod
    def _seconds_until_next_day(now: datetime) -> int:
        return max(
            1,
            int(
                (
                    datetime.combine(
                        now.date() + timedelta(days=1), time.min, timezone.utc
                    )
                    - now
                ).total_seconds()
            ),
        )
