import json
import logging

from tripplanner.observability import (
    AllowlistedJsonlHandler,
    install_stdout_logging,
    remove_stdout_logging,
)


def test_jsonl_handler_writes_only_allowlisted_event_fields(tmp_path) -> None:
    path = tmp_path / "logs" / "app.jsonl"
    handler = AllowlistedJsonlHandler(path, max_bytes=4096, backup_count=2)
    record = logging.LogRecord(
        name="tripplanner.ai",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="AI plan generated",
        args=(),
        exc_info=None,
    )
    record.prompt_version = "plan-v5"
    record.provider = "ollama"
    record.model = "qwen2.5:3b"
    record.status = "ok"
    record.cache_hit = False
    record.input_tokens = 120
    record.output_tokens = 80
    record.cost_usd_estimate = "0.0000"
    record.latency_ms = 25.5
    record.total_duration_ms = 30.0
    record.validation_attempt = 1
    record.context_hash = "a" * 64
    record.secret_note = "private-model-and-secret"
    record.user_input = "private destination and preferences"
    handler.emit(record)
    handler.close()

    content = path.read_text(encoding="utf-8")
    entry = json.loads(content)
    assert entry["event"] == "ai_plan_generated"
    assert entry["provider"] == "ollama"
    assert entry["model"] == "qwen2.5:3b"
    assert entry["status"] == "ok"
    assert entry["cache_hit"] is False
    assert entry["context_hash"] == "a" * 64
    assert "secret_note" not in entry
    assert "private" not in content


def test_jsonl_handler_rotates_bounded_files(tmp_path) -> None:
    handler = AllowlistedJsonlHandler(
        tmp_path / "app.jsonl",
        max_bytes=1024,
        backup_count=1,
    )
    for index in range(20):
        record = logging.LogRecord(
            name="tripplanner.worker",
            level=logging.INFO,
            pathname=__file__,
            lineno=index,
            msg="Job stage changed",
            args=(),
            exc_info=None,
        )
        record.job_id = "12345678-1234-5678-1234-567812345678"
        record.stage = "generating"
        handler.emit(record)
    handler.close()

    assert (tmp_path / "app.jsonl").exists()
    assert (tmp_path / "app.jsonl.1").exists()


def test_stdout_handler_emits_only_allowlisted_fields(capsys) -> None:
    handler = install_stdout_logging()
    try:
        record = logging.LogRecord(
            name="tripplanner.ai",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="AI plan generated",
            args=(),
            exc_info=None,
        )
        record.prompt_version = "plan-v7"
        record.provider = "openai_compat"
        record.input_tokens = 20
        record.output_tokens = 30
        record.cost_usd_estimate = "0.001"
        record.latency_ms = 25.0
        record.total_duration_ms = 30.0
        record.validation_attempt = 1
        record.context_hash = "b" * 64
        record.api_key = "private-api-key"
        handler.emit(record)
    finally:
        remove_stdout_logging(handler)

    output = capsys.readouterr().out
    assert '"event":"ai_plan_generated"' in output
    assert '"provider":"openai_compat"' in output
    assert "private-api-key" not in output


def test_unhandled_failure_log_keeps_request_id_without_exception_details(capsys) -> None:
    handler = install_stdout_logging()
    try:
        record = logging.LogRecord(
            name="tripplanner",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Unhandled request failure",
            args=(),
            exc_info=None,
        )
        record.request_id = "a8e0732e-d1a0-4e5c-9fdf-154b3c6017e9"
        record.exception_type = "RuntimeError"
        record.exception_message = "private diagnostic"
        handler.emit(record)
    finally:
        remove_stdout_logging(handler)

    output = capsys.readouterr().out
    assert '"event":"unhandled_request_failure"' in output
    assert '"request_id":"a8e0732e-d1a0-4e5c-9fdf-154b3c6017e9"' in output
    assert '"exception_type":"RuntimeError"' in output
    assert "private diagnostic" not in output


def test_stdout_logging_enables_info_events_without_pii(capsys) -> None:
    app_logger = logging.getLogger("tripplanner")
    previous_level = app_logger.level
    app_logger.setLevel(logging.NOTSET)
    handler = install_stdout_logging()
    try:
        logging.getLogger("tripplanner.ai").info(
            "AI context assembled",
            extra={
                "context_hash": "c" * 64,
                "context_tokens_estimate": 150,
                "context_token_budget": 3000,
                "context_layers": ["trip"],
                "context_truncated": False,
                "email": "traveler@example.com",
            },
        )
    finally:
        remove_stdout_logging(handler)
        app_logger.setLevel(previous_level)

    output = capsys.readouterr().out
    assert '"event":"ai_context_assembled"' in output
    assert '"context_tokens_estimate":150' in output
    assert "traveler@example.com" not in output


def test_ai_plan_cache_hit_event_logs_allowlisted_fields(tmp_path) -> None:
    path = tmp_path / "logs" / "app.jsonl"
    handler = AllowlistedJsonlHandler(path, max_bytes=4096, backup_count=2)
    record = logging.LogRecord(
        name="tripplanner.ai",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="AI plan served from cache",
        args=(),
        exc_info=None,
    )
    record.prompt_version = "plan-v8"
    record.provider = "cache"
    record.model = "openai_compat"
    record.status = "ok"
    record.cache_hit = True
    record.total_duration_ms = 12.5
    record.context_hash = "d" * 64
    record.secret = "nvapi-must-not-leak"

    handler.emit(record)
    handler.close()
    raw = path.read_text(encoding="utf-8").strip()
    payload = json.loads(raw)

    assert payload["event"] == "ai_plan_cached"
    assert payload["cache_hit"] is True
    assert payload["status"] == "ok"
    assert payload["model"] == "openai_compat"
    assert "secret" not in payload
    assert "nvapi-must-not-leak" not in raw


def test_ai_plan_failed_event_logs_all_required_error_fields_without_secrets(tmp_path) -> None:
    path = tmp_path / "logs" / "app.jsonl"
    handler = AllowlistedJsonlHandler(path, max_bytes=4096, backup_count=2)
    record = logging.LogRecord(
        name="tripplanner.ai",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="AI plan generation failed",
        args=(),
        exc_info=None,
    )
    record.request_id = "11111111-2222-3333-4444-555555555555"
    record.prompt_version = "plan-v8"
    record.provider = "openai_compat"
    record.model = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    record.status = "error"
    record.error_type = "provider_timeout"
    record.cache_hit = False
    record.total_duration_ms = 30120.4
    record.validation_attempt = 1
    record.context_hash = "e" * 64
    record.api_key = "nvapi-secret-leak"

    handler.emit(record)
    handler.close()
    raw = path.read_text(encoding="utf-8").strip()
    payload = json.loads(raw)

    assert payload["event"] == "ai_plan_failed"
    assert payload["request_id"] == "11111111-2222-3333-4444-555555555555"
    assert payload["prompt_version"] == "plan-v8"
    assert payload["model"] == "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert payload["status"] == "error"
    assert payload["error_type"] == "provider_timeout"
    assert payload["cache_hit"] is False
    assert payload["total_duration_ms"] == 30120.4
    assert "api_key" not in payload
    assert "nvapi-secret-leak" not in raw


def test_jsonl_handler_allows_live_information_layer_and_fallback_event(tmp_path) -> None:
    path = tmp_path / "app.jsonl"
    handler = AllowlistedJsonlHandler(path, max_bytes=4096, backup_count=1)
    ctx_record = logging.LogRecord(
        name="tripplanner.ai",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="AI context assembled",
        args=(),
        exc_info=None,
    )
    ctx_record.context_hash = "c" * 64
    ctx_record.context_tokens_estimate = 500
    ctx_record.context_token_budget = 3000
    ctx_record.context_layers = ("trip", "live_information", "preferences.interests")
    ctx_record.context_truncated = False
    handler.emit(ctx_record)

    fb_record = logging.LogRecord(
        name="tripplanner.live_travel",
        level=logging.INFO,
        pathname=__file__,
        lineno=2,
        msg="Live travel fallback used",
        args=(),
        exc_info=None,
    )
    fb_record.geocoder = "open-meteo"
    fb_record.places_source = "wikipedia"
    fb_record.fallback_reason = "wikipedia_places_fallback"
    fb_record.geocoding_ambiguous = True
    fb_record.candidates_count = 3
    handler.emit(fb_record)
    handler.close()

    entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert entries[0]["context_layers"] == ["trip", "live_information", "preferences.interests"]
    assert entries[1]["event"] == "live_travel_fallback_used"
    assert entries[1]["places_source"] == "wikipedia"
    assert entries[1]["geocoding_ambiguous"] is True
