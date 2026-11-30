from datetime import datetime, timedelta
from math import ceil
from typing import Any


def acquire_circuit_probe(
    record: dict[str, Any],
    *,
    now: datetime,
    recovery_seconds: float,
    lease_seconds: float,
) -> bool:
    opened_at = record["opened_at"]
    if (
        record["state"] == "open"
        and opened_at is not None
        and opened_at + timedelta(seconds=recovery_seconds) <= now
    ):
        record["state"] = "half_open"
        record["probe_lease_until"] = None

    lease_until = record["probe_lease_until"]
    if (
        record["state"] == "half_open"
        and lease_until is not None
        and lease_until <= now
    ):
        record["probe_lease_until"] = None

    if record["state"] == "open":
        return False
    if record["state"] == "half_open":
        if record["probe_lease_until"] is not None:
            return False
        record["probe_lease_until"] = now + timedelta(seconds=lease_seconds)
    return True


def circuit_snapshot(
    record: dict[str, Any], *, now: datetime, recovery_seconds: float
) -> dict[str, Any]:
    state = record["state"]
    opened_at = record["opened_at"]
    if (
        state == "open"
        and opened_at is not None
        and opened_at + timedelta(seconds=recovery_seconds) <= now
    ):
        state = "half_open"

    retry_after = None
    if state == "open" and opened_at is not None:
        retry_after = max(
            1,
            ceil(
                recovery_seconds - (now - opened_at).total_seconds()
            ),
        )
    return {
        "state": state,
        "failure_count": record["failure_count"],
        "retry_after_seconds": retry_after,
    }


def record_circuit_success(record: dict[str, Any]) -> None:
    if record["state"] == "open":
        return
    record.update(
        state="closed",
        failure_count=0,
        opened_at=None,
        probe_lease_until=None,
    )


def record_circuit_failure(
    record: dict[str, Any], *, now: datetime, failure_threshold: int
) -> None:
    if record["state"] == "open":
        return
    failures = record["failure_count"] + 1
    record["failure_count"] = failures
    record["probe_lease_until"] = None
    if record["state"] == "half_open" or failures >= failure_threshold:
        record.update(state="open", opened_at=now)


def release_circuit_probe(record: dict[str, Any]) -> None:
    if record["state"] == "half_open":
        record["probe_lease_until"] = None
