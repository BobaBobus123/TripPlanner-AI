from enum import StrEnum
from math import ceil
from threading import Lock
from time import monotonic
from typing import TypedDict


class CircuitState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitSnapshot(TypedDict):
    state: str
    failure_count: int
    retry_after_seconds: int | None


class CircuitBreaker:
    def __init__(
        self,
        failure_threshold: int,
        recovery_seconds: float,
    ) -> None:
        self._failure_threshold = failure_threshold
        self._recovery_seconds = recovery_seconds
        self._lock = Lock()
        self._state = CircuitState.CLOSED
        self._failures = 0
        self._opened_at: float | None = None
        self._probe_in_flight = False

    def acquire(self) -> bool:
        with self._lock:
            self._refresh_state()
            if self._state == CircuitState.OPEN:
                return False
            if self._state == CircuitState.HALF_OPEN:
                if self._probe_in_flight:
                    return False
                self._probe_in_flight = True
            return True

    def record_success(self) -> None:
        with self._lock:
            if self._state == CircuitState.OPEN:
                return
            self._state = CircuitState.CLOSED
            self._failures = 0
            self._opened_at = None
            self._probe_in_flight = False

    def record_failure(self) -> None:
        with self._lock:
            if self._state == CircuitState.OPEN:
                return
            self._failures += 1
            if (
                self._state == CircuitState.HALF_OPEN
                or self._failures >= self._failure_threshold
            ):
                self._state = CircuitState.OPEN
                self._opened_at = monotonic()
            self._probe_in_flight = False

    def release_probe(self) -> None:
        with self._lock:
            self._probe_in_flight = False

    def snapshot(self) -> CircuitSnapshot:
        with self._lock:
            self._refresh_state()
            retry_after = None
            if self._state == CircuitState.OPEN and self._opened_at is not None:
                retry_after = max(
                    1,
                    ceil(
                        self._recovery_seconds
                        - (monotonic() - self._opened_at)
                    ),
                )
            return {
                "state": self._state.value,
                "failure_count": self._failures,
                "retry_after_seconds": retry_after,
            }

    def _refresh_state(self) -> None:
        if (
            self._state == CircuitState.OPEN
            and self._opened_at is not None
            and monotonic() - self._opened_at >= self._recovery_seconds
        ):
            self._state = CircuitState.HALF_OPEN
            self._probe_in_flight = False
