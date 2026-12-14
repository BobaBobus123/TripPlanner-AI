import asyncio
import random
from collections.abc import Awaitable, Callable

from tripplanner.ai.circuit_breaker import CircuitBreaker
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, ProviderFailure
from tripplanner.models import PlanRequest
from tripplanner.providers.base import PlanProvider, ProviderCompletion
from tripplanner.storage.store import TripPlannerStore

TRANSIENT_PROVIDER_ERRORS = {
    ErrorCode.PROVIDER_TIMEOUT,
    ErrorCode.PROVIDER_UNAVAILABLE,
    ErrorCode.RATE_LIMITED,
}


class ProviderGateway:
    def __init__(
        self,
        provider: PlanProvider,
        settings: Settings,
        circuit_breaker: CircuitBreaker,
        semaphore: asyncio.Semaphore,
        *,
        deadline_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        random_value: Callable[[], float] = random.random,
        breaker_store: TripPlannerStore | None = None,
        provider_mode: str | None = None,
    ) -> None:
        if (breaker_store is None) != (provider_mode is None):
            raise ValueError("breaker_store and provider_mode must be set together")
        self._provider = provider
        self._settings = settings
        self._circuit_breaker = circuit_breaker
        self._semaphore = semaphore
        self._deadline_seconds = deadline_seconds
        self._sleep = sleep
        self._random_value = random_value
        self._breaker_store = breaker_store
        self._provider_mode = provider_mode

    @property
    def circuit_breaker(self) -> CircuitBreaker:
        return self._circuit_breaker

    async def generate(
        self,
        request: PlanRequest,
        prompt: str,
        *,
        deadline: float | None = None,
    ) -> ProviderCompletion:
        return await self._execute_with_retry(
            lambda: self._provider.generate(request, prompt),
            deadline=deadline,
        )

    async def generate_for_prompt(
        self,
        prompt: str,
        *,
        response_format: dict[str, object] | None = None,
        max_tokens: int | None = None,
        deadline: float | None = None,
    ) -> ProviderCompletion:
        generate_fn = getattr(self._provider, "generate_for_prompt", None)
        if not callable(generate_fn):
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)
        return await self._execute_with_retry(
            lambda: generate_fn(
                prompt, response_format=response_format, max_tokens=max_tokens
            ),
            deadline=deadline,
        )

    async def _execute_with_retry(
        self,
        call_fn: Callable[[], Awaitable[ProviderCompletion]],
        *,
        deadline: float | None = None,
    ) -> ProviderCompletion:
        if self._breaker_store is None:
            allowed = self._circuit_breaker.acquire()
            snapshot = self._circuit_breaker.snapshot()
        else:
            snapshot = await self._breaker_store.acquire_provider_circuit(
                self._provider_mode,
                recovery_seconds=self._settings.circuit_breaker_recovery_seconds,
                lease_seconds=max(60, self._deadline_seconds + 30),
            )
            allowed = snapshot["allowed"]
        if not allowed:
            raise ProviderFailure(
                ErrorCode.PROVIDER_UNAVAILABLE,
                retry_after=snapshot["retry_after_seconds"],
            )

        loop = asyncio.get_running_loop()
        request_deadline = deadline or loop.time() + self._deadline_seconds
        try:
            for attempt in range(self._settings.provider_max_retries + 1):
                remaining = request_deadline - loop.time()
                if remaining <= 0:
                    raise ProviderFailure(ErrorCode.PROVIDER_TIMEOUT)
                try:
                    async with self._semaphore:
                        async with asyncio.timeout(remaining):
                            completion = await call_fn()
                except TimeoutError:
                    failure = ProviderFailure(ErrorCode.PROVIDER_TIMEOUT)
                except ProviderFailure as exc:
                    failure = exc
                else:
                    await self._record_success()
                    return completion

                if failure.code not in TRANSIENT_PROVIDER_ERRORS:
                    await self._record_success()
                    raise failure

                delay = self._retry_delay(failure, attempt)
                remaining = request_deadline - loop.time()
                if (
                    attempt >= self._settings.provider_max_retries
                    or delay is None
                    or delay >= remaining
                ):
                    if delay is not None and delay >= remaining:
                        failure = ProviderFailure(ErrorCode.PROVIDER_TIMEOUT)
                    await self._record_failure()
                    raise failure
                await self._sleep(delay)
        except asyncio.CancelledError:
            await self._release_probe()
            raise

        await self._record_failure()
        raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)

    async def _record_success(self) -> None:
        if self._breaker_store is None:
            self._circuit_breaker.record_success()
            return
        await self._breaker_store.record_provider_circuit_success(
            self._provider_mode
        )

    async def _record_failure(self) -> None:
        if self._breaker_store is None:
            self._circuit_breaker.record_failure()
            return
        await self._breaker_store.record_provider_circuit_failure(
            self._provider_mode,
            failure_threshold=self._settings.circuit_breaker_failure_threshold,
        )

    async def _release_probe(self) -> None:
        if self._breaker_store is None:
            self._circuit_breaker.release_probe()
            return
        await self._breaker_store.release_provider_circuit_probe(
            self._provider_mode
        )

    def _retry_delay(
        self, failure: ProviderFailure, attempt: int
    ) -> float | None:
        if failure.retry_after is not None:
            if failure.retry_after > self._settings.provider_retry_max_delay_seconds:
                return None
            return float(failure.retry_after)
        maximum = self._settings.provider_retry_max_delay_seconds
        base = min(
            maximum,
            self._settings.provider_retry_base_delay_seconds * (2**attempt),
        )
        return min(maximum, base + base * self._random_value())
