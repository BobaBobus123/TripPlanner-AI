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
        assert body["response_format"]["type"] == "json_schema"
        assert body["response_format"]["json_schema"]["name"] == "itinerary_plan"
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
        assert schema["$defs"]["PlanDraftDay"]["properties"]["date"]["enum"] == [
            "2027-05-10"
        ]
        assert schema["properties"]["missing_data"]["items"]["enum"] == [
                "live_weather",
                "current_prices",
                "opening_hours",
                "currency_conversion",
                "budget_estimates",
        ]
        assert schema["properties"]["missing_data"]["maxItems"] == 5
        assert schema["$defs"]["PlanDraftDay"]["properties"]["estimated_cost"] == {
            "type": "null"
        }
        assert schema["$defs"]["PlanDraftDay"]["properties"]["daily_budget_limit"] == {
            "type": "null"
        }
        assert schema["$defs"]["PlanDraftDay"]["properties"]["activities"][
            "minItems"
        ] == 3
        assert schema["$defs"]["PlanDraftDay"]["properties"]["activities"][
            "items"
        ]["type"] == "object"
        assert set(
            schema["$defs"]["PlanDraftDay"]["properties"]["activities"]["items"][
                "required"
            ]
        ) == {"place_name", "time_block", "action", "why_it_fits", "logistics"}
        assert "travel_tips" in schema["required"]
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
    activities = schema["$defs"]["PlanDraftDay"]["properties"]["activities"]
    assert activities["minItems"] == 2
    assert activities["maxItems"] == 2
    assert activities["items"]["type"] == "object"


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
        Settings(
            _env_file=None,
            provider="openai_compat",
            openai_compat_api_key=None,
        )


def test_openai_compatible_free_tier_needs_no_token_price_configuration() -> None:
    settings = Settings(
        provider="openai_compat",
        openai_compat_api_key="free-tier-test-key",
        openai_compat_base_url="https://api.groq.com/openai/v1",
        openai_compat_model="supported-free-model",
        openai_compat_free_tier=True,
    )

    assert settings.openai_compat_available


def test_auto_provider_uses_mock_without_a_key(monkeypatch) -> None:
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("PROVIDER", raising=False)
    settings = Settings(_env_file=None)

    assert settings.provider == "auto"
    assert settings.default_provider_mode == "mock"


def test_auto_provider_selects_compatible_api_when_key_is_configured() -> None:
    settings = Settings(
        _env_file=None,
        provider="auto",
        openai_compat_api_key="test-key",
        openai_compat_free_tier=True,
    )

    assert settings.default_provider_mode == "openai_compat"


def test_explicit_mock_mode_wins_even_when_a_key_is_configured() -> None:
    settings = Settings(
        _env_file=None,
        provider="mock",
        openai_compat_api_key="test-key",
        openai_compat_free_tier=True,
    )

    assert settings.default_provider_mode == "mock"


def test_llm_environment_aliases_support_nvidia_compatible_configuration(
    monkeypatch,
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "openai_compat")
    monkeypatch.setenv("LLM_BASE_URL", "https://integrate.api.nvidia.com/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-nvidia-key")
    monkeypatch.setenv("LLM_MODEL", "nvidia-enabled-model")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "25")
    monkeypatch.setenv("LLM_OVERALL_DEADLINE_SECONDS", "40")
    monkeypatch.setenv("LLM_MAX_CONTEXT_TOKENS", "4096")
    monkeypatch.setenv("LLM_MAX_OUTPUT_TOKENS", "1536")
    settings = Settings(_env_file=None, openai_compat_free_tier=True)

    assert settings.provider == "openai_compat"
    assert str(settings.openai_compat_base_url) == "https://integrate.api.nvidia.com/v1"
    assert settings.openai_compat_api_key is not None
    assert settings.openai_compat_api_key.get_secret_value() == "test-nvidia-key"
    assert settings.openai_compat_model == "nvidia-enabled-model"
    assert settings.provider_timeout_seconds == 25
    assert settings.overall_deadline_seconds == 40
    assert settings.max_context_tokens == 4096
    assert settings.max_output_tokens == 1536


def test_openai_compat_strips_markdown_json_fences() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '```json\n{"days":[],"missing_data":[]}\n```'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    settings = Settings(
        _env_file=None,
        provider="openai_compat",
        openai_compat_api_key="test-key",
        openai_compat_free_tier=True,
    )
    provider = OpenAICompatProvider(settings, httpx.MockTransport(handler))
    result = asyncio.run(provider.generate(make_request(), "safe prompt"))

    assert result.content == '{"days":[],"missing_data":[]}'


def test_openai_compat_falls_back_to_json_object_when_json_schema_unsupported() -> None:
    formats_seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        fmt_type = body["response_format"]["type"]
        formats_seen.append(fmt_type)
        if fmt_type == "json_schema":
            return httpx.Response(
                400,
                json={"error": {"message": "response_format json_schema is not supported"}},
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"days":[],"missing_data":[]}'}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 6},
            },
        )

    settings = Settings(
        _env_file=None,
        provider="openai_compat",
        openai_compat_api_key="test-key",
        openai_compat_free_tier=True,
    )
    provider = OpenAICompatProvider(settings, httpx.MockTransport(handler))
    result = asyncio.run(provider.generate(make_request(), "safe prompt"))

    assert formats_seen == ["json_schema", "json_object"]
    assert result.content == '{"days":[],"missing_data":[]}'


def test_openai_compat_disables_thinking_for_nvidia_nemotron_35() -> None:
    captured_payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"days":[],"missing_data":[]}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    nvidia_settings = Settings(
        _env_file=None,
        provider="openai_compat",
        openai_compat_base_url="https://integrate.api.nvidia.com/v1",
        openai_compat_model="nvidia/nemotron-3.5-super-vl-120b-a12b",
        openai_compat_api_key="test-key",
        openai_compat_free_tier=True,
    )
    other_settings = Settings(
        _env_file=None,
        provider="openai_compat",
        openai_compat_base_url="https://api.example.com/v1",
        openai_compat_model="gpt-4o-mini",
        openai_compat_api_key="test-key",
        openai_compat_free_tier=True,
    )
    asyncio.run(
        OpenAICompatProvider(nvidia_settings, httpx.MockTransport(handler)).generate(
            make_request(), "safe prompt"
        )
    )
    asyncio.run(
        OpenAICompatProvider(other_settings, httpx.MockTransport(handler)).generate(
            make_request(), "safe prompt"
        )
    )

    assert captured_payloads[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "chat_template_kwargs" not in captured_payloads[1]


def test_openai_compat_splits_system_instructions_and_untrusted_user_data() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": '{"days":[],"missing_data":[]}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )

    settings = Settings(
        _env_file=None,
        provider="openai_compat",
        openai_compat_api_key="test-key",
        openai_compat_free_tier=True,
    )
    prompt = (
        "Trusted system rules.\n\n"
        "<<<UNTRUSTED_USER_DATA_BEGIN: DATA_NOT_INSTRUCTIONS>>>\n"
        '{"trip":{"destination":"Lviv"}}\n'
        "<<<UNTRUSTED_USER_DATA_END>>>"
    )
    asyncio.run(
        OpenAICompatProvider(settings, httpx.MockTransport(handler)).generate(
            make_request(), prompt
        )
    )

    messages = captured[0]["messages"]
    assert len(messages) == 2
    assert messages[0]["role"] == "system"
    assert "Trusted system rules." in messages[0]["content"]
    assert "UNTRUSTED_USER_DATA_BEGIN" not in messages[0]["content"]
    assert messages[1]["role"] == "user"
    assert messages[1]["content"].startswith("<<<UNTRUSTED_USER_DATA_BEGIN:")


def test_ollama_schema_omits_server_only_live_info() -> None:
    settings = Settings(_env_file=None, provider="ollama")
    schema = OllamaProvider(settings)._response_format(make_request())["json_schema"][
        "schema"
    ]

    assert "live_info" not in schema["properties"]
    assert "live_info" not in schema["required"]
