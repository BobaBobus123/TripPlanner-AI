import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from tripplanner.ai.budget import DailyBudget
from tripplanner.ai.circuit_breaker import CircuitBreaker
from tripplanner.ai.gateway import ProviderGateway
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, ProviderFailure, TripPlannerError
from tripplanner.models import PlanRequest
from tripplanner.providers.base import ProviderCompletion
from tripplanner.providers.ollama import OllamaProvider
from tripplanner.providers.openai_compat import OpenAICompatProvider
from tripplanner.providers.recorded import RecordedProvider
from tripplanner.storage.store import MemoryTripPlannerStore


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


def test_daily_budget_is_shared_between_instances_using_the_store() -> None:
    async def reserve_twice() -> None:
        settings = Settings(
            daily_budget_usd="0.001",
            input_cost_per_million_tokens="1000",
            output_cost_per_million_tokens="0",
        )
        store = MemoryTripPlannerStore()
        first = DailyBudget(settings, store)
        second = DailyBudget(settings, store)
        await first.reserve_async(input_tokens=1, output_tokens=0)

        with pytest.raises(TripPlannerError) as error:
            await second.reserve_async(input_tokens=1, output_tokens=0)

        assert error.value.code == ErrorCode.DAILY_BUDGET_EXCEEDED

    asyncio.run(reserve_twice())


def test_provider_gateway_retries_temporary_failures_with_bounded_jitter() -> None:
    class FlakyProvider:
        calls = 0

        async def generate(self, request: PlanRequest, prompt: str) -> ProviderCompletion:
            del request, prompt
            self.calls += 1
            if self.calls == 1:
                raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)
            return ProviderCompletion(
                content="{}",
                input_tokens=1,
                output_tokens=1,
                model="mock",
                source="mock",
                latency_ms=1,
            )

    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)

    async def run() -> tuple[ProviderCompletion, FlakyProvider]:
        settings = Settings(
            provider_max_retries=1,
            provider_retry_base_delay_seconds=0.2,
            provider_retry_max_delay_seconds=1,
        )
        provider = FlakyProvider()
        gateway = ProviderGateway(
            provider,
            settings,
            CircuitBreaker(3, 10),
            asyncio.Semaphore(1),
            deadline_seconds=2,
            sleep=sleep,
            random_value=lambda: 0.5,
        )
        completion = await gateway.generate(make_request(), "prompt")
        return completion, provider

    completion, provider = asyncio.run(run())

    assert completion.content == "{}"
    assert provider.calls == 2
    assert delays == pytest.approx([0.3])


def test_circuit_breaker_opens_allows_one_probe_and_recovers() -> None:
    async def exercise() -> dict[str, int | str | None]:
        breaker = CircuitBreaker(failure_threshold=2, recovery_seconds=0.01)
        assert breaker.acquire()
        breaker.record_failure()
        assert breaker.acquire()
        breaker.record_failure()
        assert not breaker.acquire()
        await asyncio.sleep(0.02)
        assert breaker.snapshot()["state"] == "half_open"
        assert breaker.acquire()
        assert not breaker.acquire()
        breaker.record_success()
        return breaker.snapshot()

    snapshot = asyncio.run(exercise())

    assert snapshot == {
        "state": "closed",
        "failure_count": 0,
        "retry_after_seconds": None,
    }


def test_provider_gateway_shares_breaker_state_through_store() -> None:
    class UnavailableProvider:
        calls = 0

        async def generate(self, request: PlanRequest, prompt: str) -> ProviderCompletion:
            del request, prompt
            self.calls += 1
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)

    async def run() -> tuple[UnavailableProvider, ProviderFailure]:
        settings = Settings(
            provider_max_retries=0,
            circuit_breaker_failure_threshold=1,
        )
        store = MemoryTripPlannerStore()
        provider = UnavailableProvider()

        def make_gateway() -> ProviderGateway:
            return ProviderGateway(
                provider,
                settings,
                CircuitBreaker(1, 30),
                asyncio.Semaphore(2),
                deadline_seconds=1,
                breaker_store=store,
                provider_mode="ollama",
            )

        with pytest.raises(ProviderFailure):
            await make_gateway().generate(make_request(), "prompt")
        with pytest.raises(ProviderFailure) as error:
            await make_gateway().generate(make_request(), "prompt")
        return provider, error.value

    provider, error = asyncio.run(run())

    assert provider.calls == 1
    assert error.code == ErrorCode.PROVIDER_UNAVAILABLE
    assert error.retry_after == 30


def test_provider_gateway_semaphore_caps_concurrent_calls() -> None:
    class ConcurrentProvider:
        def __init__(self) -> None:
            self.active = 0
            self.maximum_active = 0

        async def generate(self, request: PlanRequest, prompt: str) -> ProviderCompletion:
            del request, prompt
            self.active += 1
            self.maximum_active = max(self.maximum_active, self.active)
            await asyncio.sleep(0.005)
            self.active -= 1
            return ProviderCompletion(
                content="{}",
                input_tokens=1,
                output_tokens=1,
                model="mock",
                source="mock",
                latency_ms=1,
            )

    async def run() -> ConcurrentProvider:
        settings = Settings()
        provider = ConcurrentProvider()
        gateway = ProviderGateway(
            provider,
            settings,
            CircuitBreaker(3, 10),
            asyncio.Semaphore(1),
            deadline_seconds=1,
        )
        await asyncio.gather(
            *(
                gateway.generate(make_request(), "prompt")
                for _ in range(3)
            )
        )
        return provider

    provider = asyncio.run(run())

    assert provider.maximum_active == 1


def test_provider_gateway_does_not_retry_beyond_retry_after_cap() -> None:
    class RateLimitedProvider:
        calls = 0

        async def generate(self, request: PlanRequest, prompt: str) -> ProviderCompletion:
            del request, prompt
            self.calls += 1
            raise ProviderFailure(ErrorCode.RATE_LIMITED, retry_after=7)

    async def run() -> tuple[RateLimitedProvider, ProviderFailure]:
        settings = Settings(
            provider_max_retries=2,
            provider_retry_max_delay_seconds=2,
        )
        provider = RateLimitedProvider()
        gateway = ProviderGateway(
            provider,
            settings,
            CircuitBreaker(3, 10),
            asyncio.Semaphore(1),
            deadline_seconds=1,
        )
        with pytest.raises(ProviderFailure) as error:
            await gateway.generate(make_request(), "prompt")
        return provider, error.value

    provider, error = asyncio.run(run())

    assert provider.calls == 1
    assert error.code == ErrorCode.RATE_LIMITED
    assert error.retry_after == 7


def test_live_provider_requires_configuration_at_startup() -> None:
    with pytest.raises(ValidationError, match="OPENAI_COMPAT_API_KEY is required"):
        Settings(provider="openai_compat")
