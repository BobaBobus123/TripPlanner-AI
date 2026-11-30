import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from tripplanner.ai.budget import DailyBudget
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, ProviderFailure, TripPlannerError
from tripplanner.models import PlanRequest
from tripplanner.providers.base import ProviderCompletion
from tripplanner.providers.ollama import OllamaProvider
from tripplanner.providers.openai_compat import OpenAICompatProvider
from tripplanner.providers.recorded import RecordedProvider


def make_request(destination: str = "SecretDestination") -> PlanRequest:
    return PlanRequest(
        destination=destination,
        start_date="2027-05-10",
        end_date="2027-05-10",
        currency="UAH",
        budget=1000,
        traveler_count=1,
        interests=["private interest"],
    )


def test_openai_compatible_provider_sends_structured_request() -> None:
    content = '{"days":[],"missing_data":[]}'
    settings = Settings(
        provider="openai_compat",
        openai_compat_api_key="test-key-never-log",
        input_cost_per_million_tokens="0.15",
        output_cost_per_million_tokens="0.60",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer test-key-never-log"
        body = json.loads(request.content)
        assert body["response_format"] == {"type": "json_object"}
        assert body["messages"][0]["content"] == "safe prompt"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    provider = OpenAICompatProvider(settings, httpx.MockTransport(handler))
    result = asyncio.run(provider.generate(make_request(), "safe prompt"))

    assert result.content == content
    assert result.input_tokens == 10
    assert result.output_tokens == 5
    assert result.source == "main"


def test_ollama_provider_uses_local_model_without_cloud_pricing() -> None:
    settings = Settings(
        provider="ollama",
        provider_timeout_seconds=1,
        overall_deadline_seconds=0.01,
        ollama_timeout_seconds=90,
        ollama_overall_deadline_seconds=1,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "http://127.0.0.1:11434/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer ollama"
        assert request.extensions["timeout"]["read"] == 90
        body = json.loads(request.content)
        assert body["model"] == "qwen2.5:3b"
        response_format = body["response_format"]
        assert response_format["type"] == "json_schema"
        schema = response_format["json_schema"]["schema"]
        assert schema["properties"]["days"]["minItems"] == 1
        assert schema["properties"]["days"]["maxItems"] == 1
        assert schema["$defs"]["ItineraryDay"]["properties"]["date"]["enum"] == [
            "2027-05-10"
        ]
        assert schema["properties"]["missing_data"]["enum"] == [
            [
                "live_weather",
                "current_prices",
                "opening_hours",
                "budget_estimates",
            ]
        ]
        assert schema["$defs"]["ItineraryDay"]["properties"]["estimated_cost"] == {
            "type": "null"
        }
        assert schema["$defs"]["ItineraryDay"]["properties"]["activities"][
            "minItems"
        ] == 3
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"days":[],"missing_data":[]}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    provider = OllamaProvider(settings, httpx.MockTransport(handler))
    result = asyncio.run(provider.generate(make_request(), "safe prompt"))

    assert result.source == "ollama"
    assert result.model == "qwen2.5:3b"
    assert DailyBudget(settings).reserve(result.input_tokens, result.output_tokens) == 0


def test_ollama_uses_two_activities_for_long_itineraries() -> None:
    settings = Settings(provider="ollama")
    provider = OllamaProvider(settings)
    request = PlanRequest(
        destination="Prague",
        start_date="2027-05-10",
        end_date="2027-05-22",
        currency="UAH",
        budget=1000,
        traveler_count=1,
    )

    schema = provider._response_format(request)["json_schema"]["schema"]

    assert schema["properties"]["days"]["minItems"] == 13
    assert schema["properties"]["days"]["maxItems"] == 13
    activities = schema["$defs"]["ItineraryDay"]["properties"]["activities"]
    assert activities["minItems"] == 2
    assert activities["maxItems"] == 2
    assert activities["items"]["maxLength"] == 160


def test_openai_rate_limit_is_controlled_and_does_not_echo_body() -> None:
    secret = "api-secret-should-not-leak"
    settings = Settings(
        provider="openai_compat",
        openai_compat_api_key=secret,
        input_cost_per_million_tokens="0.15",
        output_cost_per_million_tokens="0.60",
    )
    transport = httpx.MockTransport(
        lambda _request: httpx.Response(
            429,
            headers={"Retry-After": "7"},
            json={"error": {"message": secret}},
        )
    )
    provider = OpenAICompatProvider(settings, transport)

    with pytest.raises(ProviderFailure) as error:
        asyncio.run(provider.generate(make_request(), "prompt"))

    assert error.value.code == ErrorCode.RATE_LIMITED
    assert error.value.retry_after == 7
    assert secret not in str(error.value)


class FixedProvider:
    async def generate(self, request: PlanRequest, prompt: str) -> ProviderCompletion:
        del request, prompt
        return ProviderCompletion(
            content='{"days":[],"missing_data":[]}',
            input_tokens=11,
            output_tokens=4,
            model="mock",
            source="mock",
            latency_ms=2,
        )

def test_recorded_provider_stores_only_hash_key_and_replays(tmp_path) -> None:
    path = tmp_path / "recordings.jsonl"
    request = make_request()
    recording = RecordedProvider(FixedProvider(), path, "record")
    asyncio.run(recording.generate(request, "prompt"))
    content = path.read_text(encoding="utf-8")

    assert "SecretDestination" not in content
    assert "private interest" not in content
    record = json.loads(content)
    assert len(record["key"]) == 64

    replay = RecordedProvider(FixedProvider(), path, "replay")
    result = asyncio.run(replay.generate(request, "prompt"))
    assert result.source == "recorded"
    assert result.content == '{"days":[],"missing_data":[]}'

    with pytest.raises(ProviderFailure) as error:
        asyncio.run(replay.generate(request, "different prompt"))
    assert error.value.code == ErrorCode.PROVIDER_UNAVAILABLE


def test_daily_budget_rejects_estimated_cost_over_configured_limit() -> None:
    settings = Settings(
        daily_budget_usd="1.00",
        input_cost_per_million_tokens="1000",
        output_cost_per_million_tokens="0",
    )

    with pytest.raises(TripPlannerError) as error:
        DailyBudget(settings).reserve(input_tokens=2000, output_tokens=0)

    assert error.value.code == ErrorCode.DAILY_BUDGET_EXCEEDED


def test_live_provider_requires_configuration_at_startup() -> None:
    with pytest.raises(ValidationError, match="OPENAI_COMPAT_API_KEY is required"):
        Settings(provider="openai_compat")
