import json
import logging
import math
import re
import sys
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from tripplanner.config import Settings

_EVENTS: dict[str, tuple[str, dict[str, str]]] = {
    "AI context assembled": (
        "ai_context_assembled",
        {
            "context_hash": "hash",
            "context_tokens_estimate": "int",
            "context_token_budget": "int",
            "context_layers": "layers",
            "context_truncated": "bool",
        },
    ),
    "AI plan generated": (
        "ai_plan_generated",
        {
            "request_id": "uuid",
            "prompt_version": "prompt_version",
            "provider": "provider",
            "model": "model",
            "status": "code",
            "cache_hit": "bool",
            "input_tokens": "int",
            "output_tokens": "int",
            "cost_usd_estimate": "decimal",
            "latency_ms": "number",
            "total_duration_ms": "number",
            "validation_attempt": "int",
            "context_hash": "hash",
        },
    ),
    "AI plan served from cache": (
        "ai_plan_cached",
        {
            "request_id": "uuid",
            "prompt_version": "prompt_version",
            "provider": "provider",
            "model": "model",
            "status": "code",
            "cache_hit": "bool",
            "total_duration_ms": "number",
            "context_hash": "hash",
        },
    ),
    "AI plan replaced with deterministic fallback": (
        "ai_plan_fallback_used",
        {
            "request_id": "uuid",
            "code": "code",
            "model": "model",
            "cache_hit": "bool",
        },
    ),
    "AI plan generation failed": (
        "ai_plan_failed",
        {
            "request_id": "uuid",
            "prompt_version": "prompt_version",
            "provider": "provider",
            "model": "model",
            "status": "code",
            "error_type": "code",
            "cache_hit": "bool",
            "total_duration_ms": "number",
            "validation_attempt": "int",
            "context_hash": "hash",
        },
    ),
    "AI assistant answered": (
        "ai_assistant_completed",
        {
            "request_id": "uuid",
            "prompt_version": "prompt_version",
            "provider": "provider",
            "model": "model",
            "status": "code",
            "grounded": "bool",
            "retrieved_count": "int",
            "cited_count": "int",
            "input_tokens": "int",
            "output_tokens": "int",
            "latency_ms": "number",
        },
    ),
    "AI assistant failed": (
        "ai_assistant_failed",
        {
            "request_id": "uuid",
            "prompt_version": "prompt_version",
            "provider": "provider",
            "status": "code",
            "error_type": "code",
            "retrieved_count": "int",
            "latency_ms": "number",
        },
    ),
    "Trip planning job failed": (
        "trip_planning_job_failed",
        {
            "job_id": "uuid",
            "request_id": "uuid",
            "code": "code",
        },
    ),
    "Unexpected trip planning worker failure": (
        "trip_planning_worker_failure",
        {
            "job_id": "uuid",
            "exception_type": "exception_type",
        },
    ),
    "Unhandled request failure": (
        "unhandled_request_failure",
        {"request_id": "uuid", "exception_type": "exception_type"},
    ),
    "Job stage changed": (
        "job_stage_changed",
        {"job_id": "uuid", "stage": "stage"},
    ),
    "Starting PostgreSQL job worker and connecting to database": (
        "worker_starting",
        {},
    ),
    "PostgreSQL job worker is ready and waiting for jobs": (
        "worker_ready",
        {},
    ),
    "Live travel fallback used": (
        "live_travel_fallback_used",
        {
            "geocoder": "code",
            "places_source": "code",
            "fallback_reason": "code",
            "geocoding_ambiguous": "bool",
            "candidates_count": "int",
        },
    ),
}

_SAFE_STAGES = {
    "queued",
    "preparing",
    "generating",
    "validating",
    "completed",
    "failed",
    "cancel_requested",
    "cancelled",
    "interrupted",
}
_SAFE_PROVIDERS = {
    "main",
    "fallback",
    "mock",
    "ollama",
    "openai_compat",
    "recorded",
    "cache",
}
_FIELD_PATTERNS = {
    "hash": re.compile(r"[0-9a-f]{64}\Z"),
    "prompt_version": re.compile(r"(?:plan|trip-assistant)-v[0-9]{1,4}\Z"),
    "code": re.compile(r"[a-z0-9_]{1,48}\Z"),
    "exception_type": re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}\Z"),
    "model": re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{1,79}\Z"),
}
_SAFE_CONTEXT_LAYERS = {
    "trip",
    "live_information",
    "preferences.interests",
    "preferences.constraints",
}
_SAFE_EVENT_JSONL = "_tripplanner_safe_event_jsonl"


class AllowlistedJsonlHandler(RotatingFileHandler):
    def __init__(
        self,
        filename: str | Path,
        max_bytes: int,
        backup_count: int,
    ) -> None:
        path = Path(filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        super().__init__(
            path,
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        safe_record = _allowlisted_record(record)
        if safe_record is not None:
            super().emit(safe_record)

    @staticmethod
    def _validated_value(validator: str, value: Any) -> Any:
        if validator == "int" and type(value) is int and value >= 0:
            return value
        if validator == "bool" and type(value) is bool:
            return value
        if validator == "number" and type(value) in {int, float}:
            number = float(value)
            if math.isfinite(number) and number >= 0:
                return number
        if validator == "decimal" and isinstance(value, str):
            if re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8})?", value):
                return value
        if (
            validator == "provider"
            and isinstance(value, str)
            and value in _SAFE_PROVIDERS
        ):
            return value
        if (
            validator == "stage"
            and isinstance(value, str)
            and value in _SAFE_STAGES
        ):
            return value
        if validator == "layers" and isinstance(value, (tuple, list)):
            if all(
                isinstance(item, str) and item in _SAFE_CONTEXT_LAYERS
                for item in value
            ):
                return list(value)
        if validator == "uuid" and isinstance(value, str):
            if re.fullmatch(
                r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
                value,
            ):
                return value
        pattern = _FIELD_PATTERNS.get(validator)
        if pattern is not None and isinstance(value, str) and pattern.fullmatch(value):
            return value
        return None


class AllowlistedStreamHandler(logging.StreamHandler):
    def __init__(self) -> None:
        super().__init__(sys.stdout)
        self.setFormatter(logging.Formatter("%(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        safe_record = _allowlisted_record(record)
        if safe_record is not None:
            super().emit(safe_record)


def _allowlisted_record(record: logging.LogRecord) -> logging.LogRecord | None:
    if getattr(record, _SAFE_EVENT_JSONL, False):
        return record
    event = _EVENTS.get(record.getMessage())
    if event is None:
        return None
    event_name, allowed_fields = event
    payload: dict[str, Any] = {
        "timestamp": datetime.fromtimestamp(
            record.created, tz=timezone.utc
        ).isoformat(),
        "event": event_name,
    }
    for field, validator in allowed_fields.items():
        value = getattr(record, field, None)
        safe_value = AllowlistedJsonlHandler._validated_value(validator, value)
        if safe_value is not None:
            payload[field] = safe_value
    safe_record = logging.LogRecord(
        name=record.name,
        level=record.levelno,
        pathname=record.pathname,
        lineno=record.lineno,
        msg=json.dumps(payload, ensure_ascii=True, separators=(",", ":")),
        args=(),
        exc_info=None,
    )
    setattr(safe_record, _SAFE_EVENT_JSONL, True)
    return safe_record


def install_jsonl_logging(settings: Settings) -> AllowlistedJsonlHandler:
    logger = logging.getLogger("tripplanner")
    if logger.level == logging.NOTSET or logger.level > logging.INFO:
        logger.setLevel(logging.INFO)
    handler = AllowlistedJsonlHandler(
        settings.app_log_path,
        settings.app_log_max_bytes,
        settings.app_log_backup_count,
    )
    logger.addHandler(handler)
    return handler


def install_stdout_logging() -> AllowlistedStreamHandler:
    logger = logging.getLogger("tripplanner")
    if logger.level == logging.NOTSET or logger.level > logging.INFO:
        logger.setLevel(logging.INFO)
    handler = AllowlistedStreamHandler()
    logger.addHandler(handler)
    logger.propagate = False
    return handler


def remove_jsonl_logging(handler: AllowlistedJsonlHandler) -> None:
    logging.getLogger("tripplanner").removeHandler(handler)
    handler.close()


def remove_stdout_logging(handler: AllowlistedStreamHandler) -> None:
    logger = logging.getLogger("tripplanner")
    logger.removeHandler(handler)
    handler.close()
    if not logger.handlers:
        logger.propagate = True
