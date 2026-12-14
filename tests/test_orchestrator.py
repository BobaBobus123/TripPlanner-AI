import asyncio
import json
import logging
from datetime import date
from decimal import Decimal

import pytest

from tripplanner.ai.budget import DailyBudget
from tripplanner.ai.context import ContextBuilder
from tripplanner.ai.orchestrator import PlanOrchestrator
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, ProviderFailure, TripPlannerError
from tripplanner.ai.validation import validate_plan_draft
from tripplanner.models import (
    ItineraryActivity,
    CurrencyConversion,
    LivePlace,
    LiveTravelInfo,
    PlanDraft,
    PlanRequest,
    PlanResponse,
    WeatherDay,
)
from tripplanner.providers.base import ProviderCompletion
from tripplanner.providers.mock import MockProvider
from tripplanner.storage.store import MemoryTripPlannerStore


def plan_request(**updates: object) -> PlanRequest:
    value: dict[str, object] = {
        "destination": "Прага",
        "start_date": "2027-05-10",
        "end_date": "2027-05-11",
        "currency": "UAH",
        "budget": 1000,
        "traveler_count": 1,
        "interests": ["history"],
    }
    value.update(updates)
    return PlanRequest.model_validate(value)


def completion(content: str) -> ProviderCompletion:
    return ProviderCompletion(
        content=content,
        input_tokens=100,
        output_tokens=50,
        model="test-model",
        source="mock",
        latency_ms=1,
    )


class SequenceProvider:
    def __init__(self, contents: list[str]) -> None:
        self.contents = contents
        self.prompts: list[str] = []

    async def generate(self, request: PlanRequest, prompt: str) -> ProviderCompletion:
        del request
        self.prompts.append(prompt)
        return completion(self.contents.pop(0))

    async def stream(self, request: PlanRequest, prompt: str):
        yield (await self.generate(request, prompt)).content


def valid_draft() -> str:
    return PlanDraft(
        days=[
            {
                "date": "2027-05-10",
                "activities": [
                    {
                        "place_name": "Танцюючий будинок",
                        "time_block": "morning",
                        "action": "Розгляньте фасад і порівняйте його з забудовою набережної.",
                        "why_it_fits": "Це пов'язано з інтересом до історії міста.",
                        "logistics": "Перевірте актуальну карту й доступність перед відвідуванням.",
                    },
                    {
                        "place_name": "Вишеград",
                        "time_block": "midday",
                        "action": "Огляньте історичну територію та міський ландшафт.",
                        "why_it_fits": "Це доповнює інтерес до історії конкретним місцем.",
                        "logistics": "Звірте дорогу й години роботи в актуальному джерелі.",
                    },
                    {
                        "place_name": "Будинок «У Чорної Матері Божої»",
                        "time_block": "afternoon",
                        "action": "Зверніть увагу на кубістичні форми будівлі та її деталі.",
                        "why_it_fits": "Це поєднує історію міста з його архітектурою.",
                        "logistics": "Збережіть точку на карті й перевірте доступ перед візитом.",
                    },
                ],
            },
            {
                "date": "2027-05-11",
                "activities": [
                    {
                        "place_name": "Виногради",
                        "time_block": "morning",
                        "action": "Порівняйте житлову забудову району з історичним центром.",
                        "why_it_fits": "Район допомагає побачити інший історичний шар Праги.",
                        "logistics": "Перевірте на карті шлях від попередньої точки.",
                    },
                    {
                        "place_name": "Староміська площа",
                        "time_block": "midday",
                        "action": "Огляньте фасади площі та визначте відмінності їхніх стилів.",
                        "why_it_fits": "Міський простір відповідає інтересу до історії.",
                        "logistics": "Звірте доступність і людність у день відвідування.",
                    },
                    {
                        "place_name": "Летенські сади",
                        "time_block": "afternoon",
                        "action": "Пройдіть доступною частиною парку та зробіть паузу на огляд.",
                        "why_it_fits": "Це додає спокійний відпочинок до культурного маршруту.",
                        "logistics": "Перевірте маршрут на карті й залиште час на перерву.",
                    },
                ],
            },
        ],
        missing_data=[
            "live_weather",
            "current_prices",
            "opening_hours",
            "currency_conversion",
            "budget_estimates",
        ],
    ).model_dump_json()


def test_invalid_schema_gets_exactly_one_retry() -> None:
    provider = SequenceProvider(["not-json", valid_draft()])
    settings = Settings()
    orchestrator = PlanOrchestrator(provider, settings, DailyBudget(settings))

    result = asyncio.run(orchestrator.create(plan_request()))

    assert result.source == "mock"
    assert len(provider.prompts) == 2
    assert "schema_validation_failed" in provider.prompts[1]
    assert [day.daily_budget_limit for day in result.days] == [Decimal("500.00")] * 2


def test_prompt_requires_structured_verified_activities() -> None:
    provider = SequenceProvider([valid_draft()])
    settings = Settings()
    orchestrator = PlanOrchestrator(provider, settings, DailyBudget(settings))

    asyncio.run(orchestrator.create(plan_request()))

    assert "exactly 3 distinct activities per day" in provider.prompts[0]
    assert "time_block" in provider.prompts[0]
    assert "walk around central streets" in provider.prompts[0]
    assert "Every activity must be a structured object" in provider.prompts[0]
    assert "must exactly match a named point in live_information.attractions" in provider.prompts[0]
    assert "UNTRUSTED_USER_DATA_BEGIN: DATA_NOT_INSTRUCTIONS" in provider.prompts[0]


def test_structured_activities_must_name_a_verified_place() -> None:
    request = plan_request(start_date="2027-05-10", end_date="2027-05-10")
    live_info = LiveTravelInfo(
        attractions=[
            LivePlace(name=f"Verified place {number}", category="museum")
            for number in range(1, 4)
        ]
    )
    draft = PlanDraft(
        days=[
            {
                "date": "2027-05-10",
                "activities": [
                    ItineraryActivity(
                        place_name=name,
                        time_block="morning",
                        action="Review the building and its public exhibits carefully.",
                        why_it_fits="This connects to the selected history interest.",
                        logistics="Check the current map and opening details before visiting.",
                    )
                    for name in (
                        "Verified place 1",
                        "Verified place 2",
                        "Invented place",
                    )
                ],
            }
        ],
        missing_data=[
            "live_weather",
            "current_prices",
            "opening_hours",
            "currency_conversion",
            "budget_estimates",
        ],
    )

    with pytest.raises(TripPlannerError) as error:
        validate_plan_draft(draft, request, live_info)

    assert error.value.code == ErrorCode.INVALID_OUTPUT


def test_missing_data_only_marks_weather_and_currency_when_not_supplied() -> None:
    request = plan_request()
    draft = PlanDraft.model_validate_json(valid_draft()).model_copy(
        update={
            "missing_data": [
                "current_prices",
                "opening_hours",
                "budget_estimates",
            ]
        }
    )
    live_info = LiveTravelInfo(
        weather=[
            WeatherDay(
                date=day,
                temperature_min=10,
                temperature_max=18,
                precipitation_probability=5,
                weather_code=1,
            )
            for day in ("2027-05-10", "2027-05-11")
        ],
        budget_conversion=CurrencyConversion(
            from_currency="UAH",
            to_currency="CZK",
            amount=Decimal("1000"),
            rate=Decimal("1"),
            effective_date=date(2027, 5, 1),
        ),
    )

    validate_plan_draft(draft, request, live_info)

    with pytest.raises(TripPlannerError):
        validate_plan_draft(
            draft.model_copy(
                update={
                    "missing_data": [
                        *draft.missing_data,
                        "live_weather",
                        "currency_conversion",
                    ]
                }
            ),
            request,
            live_info,
        )


def test_mock_plan_uses_verified_weather_and_currency_without_failing_validation() -> None:
    request = plan_request()

    class CompleteLiveTravelService:
        async def collect(self, payload: PlanRequest) -> LiveTravelInfo:
            dates = [
                payload.start_date,
                payload.end_date,
            ]
            return LiveTravelInfo(
                weather=[
                    WeatherDay(
                        date=day,
                        temperature_min=8,
                        temperature_max=16,
                        precipitation_probability=10,
                        weather_code=1,
                    )
                    for day in dates
                ],
                budget_conversion=CurrencyConversion(
                    from_currency=payload.currency,
                    to_currency=payload.currency,
                    amount=payload.budget,
                    rate=Decimal("1"),
                    effective_date=date(2027, 5, 1),
                    source="identity",
                ),
            )

    settings = Settings(_env_file=None, provider="mock")
    result = asyncio.run(
        PlanOrchestrator(
            MockProvider(settings),
            settings,
            DailyBudget(settings),
            live_travel_service=CompleteLiveTravelService(),
        ).create(request)
    )

    assert result.source == "mock"
    assert len(result.live_info.weather) == 2
    assert "live_weather" not in result.missing_data
    assert "currency_conversion" not in result.missing_data


def test_domain_invalid_dates_get_one_retry_then_safe_error() -> None:
    invalid_payload = json.loads(valid_draft())
    invalid_payload["days"][0]["date"] = "2027-05-09"
    invalid = json.dumps(invalid_payload, ensure_ascii=False)
    provider = SequenceProvider([invalid, invalid])
    settings = Settings()
    orchestrator = PlanOrchestrator(provider, settings, DailyBudget(settings))

    with pytest.raises(TripPlannerError) as error:
        asyncio.run(orchestrator.create(plan_request()))

    assert error.value.code == ErrorCode.INVALID_OUTPUT
    assert len(provider.prompts) == 2
    assert "Outside trip dates" not in str(error.value)


@pytest.mark.parametrize(
    "missing_data",
    [
        [
            "live_weather",
            "live_weather",
            "current_prices",
            "opening_hours",
            "currency_conversion",
            "budget_estimates",
        ],
        [
            "live_weather",
            "current_prices",
            "opening_hours",
            "currency_conversion",
            "private_note",
        ],
    ],
)
def test_domain_rejects_duplicate_or_unknown_missing_data(missing_data: list[str]) -> None:
    payload = PlanDraft.model_validate_json(valid_draft()).model_copy(
        update={"missing_data": missing_data}
    )
    settings = Settings()
    orchestrator = PlanOrchestrator(
        SequenceProvider([payload.model_dump_json(), payload.model_dump_json()]),
        settings,
        DailyBudget(settings),
    )

    with pytest.raises(TripPlannerError) as error:
        asyncio.run(orchestrator.create(plan_request()))

    assert error.value.code == ErrorCode.INVALID_OUTPUT


def test_domain_rejects_estimated_costs_marked_as_unavailable() -> None:
    payload = PlanDraft.model_validate_json(valid_draft()).model_copy(
        update={
            "days": [
                day.model_copy(update={"estimated_cost": Decimal("10")})
                for day in PlanDraft.model_validate_json(valid_draft()).days
            ],
            "missing_data": [
                "live_weather",
                "current_prices",
                "opening_hours",
                "currency_conversion",
                "budget_estimates",
            ],
        }
    )
    settings = Settings()
    orchestrator = PlanOrchestrator(
        SequenceProvider([payload.model_dump_json(), payload.model_dump_json()]),
        settings,
        DailyBudget(settings),
    )

    with pytest.raises(TripPlannerError) as error:
        asyncio.run(orchestrator.create(plan_request()))

    assert error.value.code == ErrorCode.INVALID_OUTPUT


def test_domain_rejects_model_fabricated_daily_budget_allocation() -> None:
    payload = PlanDraft.model_validate_json(valid_draft()).model_copy(
        update={
            "days": [
                day.model_copy(update={"daily_budget_limit": Decimal("999")})
                for day in PlanDraft.model_validate_json(valid_draft()).days
            ]
        }
    )

    with pytest.raises(TripPlannerError) as error:
        validate_plan_draft(payload, plan_request())

    assert error.value.code == ErrorCode.INVALID_OUTPUT


def test_plan_cache_is_owner_scoped_and_returns_fresh_plan_ids() -> None:
    class EmptyLiveTravelService:
        async def collect(self, request: PlanRequest) -> LiveTravelInfo:
            del request
            return LiveTravelInfo()

    async def create_plans() -> tuple[
        PlanResponse, PlanResponse, PlanResponse, SequenceProvider
    ]:
        settings = Settings(plan_cache_ttl_seconds=60)
        provider = SequenceProvider([valid_draft(), valid_draft()])
        store = MemoryTripPlannerStore()
        owner_one = await store.register_user("owner-one@example.com", "hash")
        owner_two = await store.register_user("owner-two@example.com", "hash")
        assert owner_one is not None
        assert owner_two is not None
        orchestrator = PlanOrchestrator(
            provider,
            settings,
            DailyBudget(settings),
            live_travel_service=EmptyLiveTravelService(),
            cache_store=store,
            provider_fingerprint="mock:test-model",
        )
        request = plan_request()
        first = await orchestrator.create(request, owner_id=owner_one["id"])
        cached = await orchestrator.create(request, owner_id=owner_one["id"])
        other_owner = await orchestrator.create(request, owner_id=owner_two["id"])
        return first, cached, other_owner, provider

    first, cached, other_owner, provider = asyncio.run(create_plans())

    assert first.source == "mock"
    assert cached.source == "cache"
    assert cached.id != first.id
    assert other_owner.source == "mock"
    assert len(provider.prompts) == 2


def test_underplanned_day_gets_one_retry() -> None:
    underplanned_payload = json.loads(valid_draft())
    underplanned_payload["days"][0]["activities"] = (
        underplanned_payload["days"][0]["activities"][:1]
    )
    underplanned_payload["days"][1]["activities"] = (
        underplanned_payload["days"][1]["activities"][:2]
    )
    underplanned = json.dumps(underplanned_payload, ensure_ascii=False)
    provider = SequenceProvider([underplanned, valid_draft()])
    settings = Settings()
    orchestrator = PlanOrchestrator(provider, settings, DailyBudget(settings))

    result = asyncio.run(orchestrator.create(plan_request()))

    assert len(result.days[0].activities) == 3
    assert len(provider.prompts) == 2
    assert "exactly 3 distinct activities per day" in provider.prompts[0]
    assert "domain_validation_failed" in provider.prompts[1]
    assert "exactly 3 activities per day" in provider.prompts[1]


def test_repeated_day_itinerary_gets_one_retry() -> None:
    repeated = json.loads(valid_draft())
    repeated["days"][1]["activities"] = repeated["days"][0]["activities"]
    provider = SequenceProvider(
        [json.dumps(repeated, ensure_ascii=False), valid_draft()]
    )
    settings = Settings()
    orchestrator = PlanOrchestrator(provider, settings, DailyBudget(settings))

    result = asyncio.run(orchestrator.create(plan_request()))

    assert len(result.days) == 2
    assert len(provider.prompts) == 2
    assert "do not copy the same full set of activities" in provider.prompts[1]


def test_invalid_ollama_output_uses_labeled_fallback() -> None:
    repeated = json.loads(valid_draft())
    repeated["days"][1]["activities"] = repeated["days"][0]["activities"]
    provider = SequenceProvider(
        [json.dumps(repeated, ensure_ascii=False), json.dumps(repeated, ensure_ascii=False)]
    )
    settings = Settings(provider="ollama")
    orchestrator = PlanOrchestrator(
        provider,
        settings,
        DailyBudget(settings),
        fallback_provider=MockProvider(settings),
    )

    result = asyncio.run(orchestrator.create(plan_request()))

    assert result.source == "fallback"
    assert len(provider.prompts) == 2
    assert result.days[0].activities != result.days[1].activities


def test_ollama_timeout_uses_labeled_fallback() -> None:
    class TimeoutProvider:
        async def generate(self, request: PlanRequest, prompt: str) -> ProviderCompletion:
            del request, prompt
            raise ProviderFailure(ErrorCode.PROVIDER_TIMEOUT)

    settings = Settings(provider="ollama")
    orchestrator = PlanOrchestrator(
        TimeoutProvider(),
        settings,
        DailyBudget(settings),
        fallback_provider=MockProvider(settings),
    )

    result = asyncio.run(orchestrator.create(plan_request()))

    assert result.source == "fallback"


def test_context_truncates_optional_interests_and_keeps_user_text_in_data(caplog) -> None:
    caplog.set_level(logging.INFO, logger="tripplanner.ai")
    request = plan_request(
        interests=["x" * 80, "second interest", "third interest"]
    )

    context = ContextBuilder(token_budget=75).build(request)

    assert context.truncated
    assert context.estimated_tokens <= 75
    assert context.serialized_data.startswith('{"preferences"')
    assert "UNTRUSTED" not in context.serialized_data
    assert "x" * 80 not in caplog.text


def test_optional_origin_is_normalized_and_passed_to_the_ai_context() -> None:
    request = plan_request(origin="  Kraków  ")

    context = ContextBuilder(token_budget=1000).build(request)

    assert request.origin == "Kraków"
    assert json.loads(context.serialized_data)["trip"]["origin"] == "Kraków"


def test_context_includes_travel_style_and_accommodation_preferences() -> None:
    request = plan_request(travel_style="comfort", accommodation_type="hotel")

    context = ContextBuilder(token_budget=1000).build(request)
    preferences = json.loads(context.serialized_data)["preferences"]

    assert preferences["travel_style"] == "comfort"
    assert preferences["accommodation_type"] == "hotel"


def test_prompt_renderer_strips_server_only_live_info_from_schema() -> None:
    from tripplanner.ai.prompt import PromptRenderer, llm_output_json_schema

    schema = llm_output_json_schema()
    assert "live_info" not in schema["properties"]
    assert set(schema.get("$defs", {}).keys()) == {"PlanDraftDay", "ItineraryActivity"}
    rendered = PromptRenderer().render(ContextBuilder(1000).build(plan_request()))
    assert '"LiveTravelInfo"' not in rendered


def test_domain_validation_retry_includes_specific_place_name_detail() -> None:
    bad_place = json.loads(valid_draft())
    bad_place["days"][0]["activities"][0]["place_name"] = "Invented Place Name"
    provider = SequenceProvider(
        [json.dumps(bad_place, ensure_ascii=False), valid_draft()]
    )
    settings = Settings()
    orchestrator = PlanOrchestrator(provider, settings, DailyBudget(settings))

    result = asyncio.run(orchestrator.create(plan_request()))

    assert len(result.days) == 2
    assert len(provider.prompts) == 2
    assert "unknown place_name 'Invented Place Name'" in provider.prompts[1]


def test_versioned_plan_draft_schema_file_matches_model() -> None:
    from tripplanner.ai.prompt import SCHEMA_PATH, llm_output_json_schema
    from tripplanner.models import normalize_schema_for_contract

    assert SCHEMA_PATH.exists()
    on_disk = normalize_schema_for_contract(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))
    assert on_disk == llm_output_json_schema()


def test_prompt_renderer_fails_loudly_when_schema_file_is_missing(tmp_path) -> None:
    from tripplanner.ai.prompt import PROMPT_PATH, PromptRenderer

    missing_schema = tmp_path / "missing_schema.json"
    with pytest.raises(FileNotFoundError):
        PromptRenderer(template_path=PROMPT_PATH, schema_path=missing_schema)


def test_prompt_validation_feedback_is_placed_inside_untrusted_user_block() -> None:
    from tripplanner.ai.prompt import PromptRenderer

    rendered = PromptRenderer().render(
        ContextBuilder(1000).build(plan_request()),
        validation_feedback="unknown place_name 'BadPlace'",
    )
    marker_idx = rendered.index("<<<UNTRUSTED_USER_DATA_BEGIN: DATA_NOT_INSTRUCTIONS>>>")
    feedback_idx = rendered.index("unknown place_name 'BadPlace'")
    assert feedback_idx > marker_idx


def test_daily_budget_exceeded_logs_ai_plan_failed(caplog) -> None:
    settings = Settings(
        _env_file=None,
        daily_budget_usd="0.0001",
        input_cost_per_million_tokens="10.0",
        output_cost_per_million_tokens="10.0",
    )
    provider = SequenceProvider([valid_draft()])
    orchestrator = PlanOrchestrator(provider, settings, DailyBudget(settings))

    with caplog.at_level("WARNING", logger="tripplanner.ai"):
        with pytest.raises(TripPlannerError) as exc_info:
            asyncio.run(orchestrator.create(plan_request(), request_id="req-budget-1"))

    assert exc_info.value.code == ErrorCode.DAILY_BUDGET_EXCEEDED
    failed_records = [
        record
        for record in caplog.records
        if record.getMessage() == "AI plan generation failed"
    ]
    assert len(failed_records) == 1
    assert failed_records[0].request_id == "req-budget-1"
    assert failed_records[0].error_type == "daily_budget_exceeded"
    assert failed_records[0].status == "error"


def test_context_builder_trims_oversized_live_information_instead_of_rejecting() -> None:
    builder = ContextBuilder(token_budget=180)
    oversized_live = {
        "attractions": [{"name": "Rynok Square", "category": "historic"}],
        "city_summary": {"title": "Lviv", "extract": "X" * 2000},
    }

    built = builder.build(plan_request(), live_info=oversized_live)

    assert built.truncated is True
    assert "live_information" in built.included_layers
    assert "Rynok Square" in built.serialized_data
    assert "X" * 100 not in built.serialized_data
