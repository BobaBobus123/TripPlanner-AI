import json
import logging
import math
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone
from time import perf_counter
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from tripplanner.ai.budget import DailyBudget
from tripplanner.ai.context import ContextBuilder
from tripplanner.ai.prompt import PROMPT_VERSION, PromptRenderer
from tripplanner.ai.validation import validate_plan_draft
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, ProviderFailure, TripPlannerError
from tripplanner.models import LiveTravelInfo, PlanDraft, PlanRequest, PlanResponse
from tripplanner.providers.base import PlanProvider
from tripplanner.services.live_travel import LiveTravelService

logger = logging.getLogger("tripplanner.ai")


class PlanOrchestrator:
    def __init__(
        self,
        provider: PlanProvider,
        settings: Settings,
        budget: DailyBudget,
        context_builder: ContextBuilder | None = None,
        prompt_renderer: PromptRenderer | None = None,
        live_travel_service: LiveTravelService | None = None,
        fallback_provider: PlanProvider | None = None,
    ) -> None:
        self._provider = provider
        self._settings = settings
        self._budget = budget
        self._context_builder = context_builder or ContextBuilder(settings.max_context_tokens)
        self._prompt_renderer = prompt_renderer or PromptRenderer()
        self._live_travel_service = live_travel_service or LiveTravelService()
        self._fallback_provider = fallback_provider

    async def create(
        self,
        request: PlanRequest,
        on_stage: Callable[[str, str], Awaitable[None]] | None = None,
    ) -> PlanResponse:
        started = perf_counter()
        live_info = await self._live_travel_service.collect(request)
        live_info_data = live_info.model_dump(mode="json") if live_info else None
        context = self._context_builder.build(request, live_info_data)
        feedback = ""

        for attempt in range(2):
            prompt = self._prompt_renderer.render(context, feedback)
            estimated_input_tokens = max(1, math.ceil(len(prompt) / 4))
            self._budget.reserve(estimated_input_tokens, self._settings.max_output_tokens)
            try:
                if on_stage is not None:
                    await on_stage("generating", "Створюємо маршрут за вашими побажаннями.")
                completion = await self._provider.generate(request, prompt)
                if on_stage is not None:
                    await on_stage("validating", "Перевіряємо дати, структуру та логіку плану.")
                draft = PlanDraft.model_validate_json(completion.content)
                validate_plan_draft(draft, request)
            except ProviderFailure as exc:
                if self._fallback_provider is not None and exc.code in {
                    ErrorCode.INVALID_OUTPUT,
                    ErrorCode.PROVIDER_TIMEOUT,
                    ErrorCode.PROVIDER_UNAVAILABLE,
                }:
                    return await self._create_fallback(
                        request, live_info, on_stage, exc.code.value
                    )
                raise
            except (ValidationError, json.JSONDecodeError):
                feedback = "schema_validation_failed"
                if attempt == 1:
                    if self._fallback_provider is not None:
                        return await self._create_fallback(
                            request, live_info, on_stage, feedback
                        )
                    raise TripPlannerError(ErrorCode.INVALID_OUTPUT) from None
                continue
            except TripPlannerError as exc:
                if exc.code != ErrorCode.INVALID_OUTPUT:
                    raise
                feedback = (
                    "domain_validation_failed: return all requested dates in order; "
                    "use 2 or 3 different activities per day; include each required "
                    "missing_data label exactly once; use null costs and include "
                    "budget_estimates when current costs are not verified; do not copy "
                    "the same full set of activities to another date; do not invent "
                    "named places when no verified place data is provided."
                )
                if attempt == 1:
                    if self._fallback_provider is not None:
                        return await self._create_fallback(
                            request, live_info, on_stage, feedback
                        )
                    raise TripPlannerError(ErrorCode.INVALID_OUTPUT) from None
                continue

            actual_cost = (
                completion.input_tokens * self._settings.input_cost_per_million_tokens
                + completion.output_tokens * self._settings.output_cost_per_million_tokens
            ) / 1_000_000
            logger.info(
                "AI plan generated",
                extra={
                    "prompt_version": PROMPT_VERSION,
                    "provider": completion.source,
                    "model": completion.model,
                    "input_tokens": completion.input_tokens,
                    "output_tokens": completion.output_tokens,
                    "cost_usd_estimate": str(actual_cost),
                    "latency_ms": round(completion.latency_ms, 2),
                    "total_duration_ms": round((perf_counter() - started) * 1000, 2),
                    "validation_attempt": attempt + 1,
                    "context_hash": context.context_hash,
                },
            )
            return self._build_response(
                request, draft, live_info, completion.source
            )

        raise TripPlannerError(ErrorCode.INVALID_OUTPUT)

    async def _create_fallback(
        self,
        request: PlanRequest,
        live_info: LiveTravelInfo | None,
        on_stage: Callable[[str, str], Awaitable[None]] | None,
        reason: str,
    ) -> PlanResponse:
        if self._fallback_provider is None:
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        if on_stage is not None:
            await on_stage(
                "generating",
                "Локальна модель не підготувала коректний план; створюємо резервний маршрут.",
            )
        completion = await self._fallback_provider.generate(request, "")
        draft = PlanDraft.model_validate_json(completion.content)
        validate_plan_draft(draft, request)
        logger.warning(
            "AI plan replaced with deterministic fallback",
            extra={"reason": reason, "fallback_model": completion.model},
        )
        if on_stage is not None:
            await on_stage("validating", "Перевіряємо резервний маршрут.")
        return self._build_response(request, draft, live_info, "fallback")

    @staticmethod
    def _build_response(
        request: PlanRequest,
        draft: PlanDraft,
        live_info: LiveTravelInfo | None,
        source: Literal["main", "fallback", "cache", "mock", "ollama", "recorded"],
    ) -> PlanResponse:
        if live_info:
            draft.live_info = live_info
            if live_info.weather:
                draft.missing_data = [
                    item for item in draft.missing_data if item != "live_weather"
                ]
        return PlanResponse(
            id=str(uuid4()),
            destination=request.destination,
            origin=request.origin,
            start_date=request.start_date,
            end_date=request.end_date,
            currency=request.currency,
            budget=request.budget,
            traveler_count=request.traveler_count,
            days=draft.days,
            missing_data=draft.missing_data,
            live_info=draft.live_info,
            source=source,
            created_at=datetime.now(timezone.utc),
        )
