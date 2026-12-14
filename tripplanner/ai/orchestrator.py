import asyncio
import hashlib
import json
import logging
import math
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from time import perf_counter
from typing import Literal
from uuid import uuid4

from pydantic import ValidationError

from tripplanner.ai.budget import DailyBudget
from tripplanner.ai.circuit_breaker import CircuitBreaker
from tripplanner.ai.context import ContextBuilder
from tripplanner.ai.gateway import ProviderGateway
from tripplanner.ai.prompt import PROMPT_VERSION, PromptRenderer
from tripplanner.ai.validation import (
    reconcile_verified_missing_data,
    validate_plan_draft,
)
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, ProviderFailure, TripPlannerError
from tripplanner.models import LiveTravelInfo, PlanDraft, PlanRequest, PlanResponse
from tripplanner.providers.base import PlanProvider
from tripplanner.services.live_travel import LiveTravelService
from tripplanner.storage.store import TripPlannerStore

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
        provider_gateway: ProviderGateway | None = None,
        overall_deadline_seconds: float | None = None,
        cache_store: TripPlannerStore | None = None,
        provider_fingerprint: str | None = None,
    ) -> None:
        self._provider = provider
        self._settings = settings
        self._budget = budget
        self._context_builder = context_builder or ContextBuilder(settings.max_context_tokens)
        self._prompt_renderer = prompt_renderer or PromptRenderer()
        self._live_travel_service = live_travel_service or LiveTravelService(
            nominatim_base_url=str(settings.nominatim_base_url)
        )
        self._fallback_provider = fallback_provider
        self._cache_store = cache_store
        self._provider_fingerprint = provider_fingerprint or settings.provider
        self._overall_deadline_seconds = overall_deadline_seconds or (
            settings.ollama_overall_deadline_seconds
            if settings.provider == "ollama"
            else settings.overall_deadline_seconds
        )
        self._provider_gateway = provider_gateway or ProviderGateway(
            provider,
            settings,
            CircuitBreaker(
                settings.circuit_breaker_failure_threshold,
                settings.circuit_breaker_recovery_seconds,
            ),
            asyncio.Semaphore(settings.max_concurrent_ai_requests),
            deadline_seconds=self._overall_deadline_seconds,
        )

    async def create(
        self,
        request: PlanRequest,
        on_stage: Callable[[str, str], Awaitable[None]] | None = None,
        *,
        owner_id: str | None = None,
        request_id: str | None = None,
    ) -> PlanResponse:
        started = perf_counter()
        correlation_id = request_id or str(uuid4())
        request_deadline = (
            asyncio.get_running_loop().time() + self._overall_deadline_seconds
        )
        live_info = await self._live_travel_service.collect(request)
        live_info_data = (
            live_info.model_dump(
                mode="json",
                exclude_none=True,
                exclude={
                    "city_summary",
                    "country_info",
                    "walking_estimate",
                    "resolved_location",
                    "geocoder",
                    "geocoding_ambiguous",
                    "location_alternatives",
                    "places_source",
                    "data_warnings",
                },
            )
            if live_info
            else None
        )
        context = self._context_builder.build(request, live_info_data)
        cache_key = (
            self._cache_key(owner_id, context.context_hash)
            if owner_id is not None and self._cache_store is not None
            else None
        )
        if cache_key is not None and self._cache_store is not None:
            cached_data = await self._cache_store.get_plan_cache(owner_id, cache_key)
            if cached_data is not None:
                try:
                    cached_draft = PlanDraft.model_validate(cached_data)
                    reconcile_verified_missing_data(
                        cached_draft, request, live_info
                    )
                    validate_plan_draft(cached_draft, request, live_info)
                except (ValidationError, TripPlannerError) as exc:
                    await self._cache_store.delete_plan_cache(owner_id, cache_key)
                    logger.warning(
                        "Invalid cached plan discarded",
                        extra={
                            "cache_key": cache_key,
                            "error_code": (
                                exc.code.value
                                if isinstance(exc, TripPlannerError)
                                else "schema_validation_failed"
                            ),
                        },
                    )
                else:
                    if on_stage is not None:
                        await on_stage("validating", "Знайдено перевірений план у кеші.")
                    logger.info(
                        "AI plan served from cache",
                        extra={
                            "request_id": correlation_id,
                            "prompt_version": PROMPT_VERSION,
                            "provider": "cache",
                            "model": self._provider_fingerprint,
                            "status": "ok",
                            "cache_hit": True,
                            "total_duration_ms": round((perf_counter() - started) * 1000, 2),
                            "context_hash": context.context_hash,
                        },
                    )
                    return self._build_response(
                        request, cached_draft, live_info, "cache"
                    )
        feedback = ""

        for attempt in range(2):
            prompt = self._prompt_renderer.render(context, feedback)
            estimated_input_tokens = max(1, math.ceil(len(prompt) / 4))
            try:
                await self._budget.reserve_async(
                    estimated_input_tokens, self._settings.max_output_tokens
                )
            except TripPlannerError as exc:
                self._log_failure(
                    correlation_id=correlation_id,
                    error_type=exc.code.value,
                    started=started,
                    attempt=attempt + 1,
                    context_hash=context.context_hash,
                )
                raise
            try:
                if on_stage is not None:
                    await on_stage("generating", "Створюємо маршрут за вашими побажаннями.")
                completion = await self._provider_gateway.generate(
                    request, prompt, deadline=request_deadline
                )
                if on_stage is not None:
                    await on_stage("validating", "Перевіряємо дати, структуру та логіку плану.")
                draft = PlanDraft.model_validate_json(completion.content)
                reconcile_verified_missing_data(draft, request, live_info)
                validate_plan_draft(
                    draft, request, live_info, require_structured=True
                )
            except ProviderFailure as exc:
                if self._fallback_provider is not None and exc.code in {
                    ErrorCode.INVALID_OUTPUT,
                    ErrorCode.PROVIDER_TIMEOUT,
                    ErrorCode.PROVIDER_UNAVAILABLE,
                    ErrorCode.RATE_LIMITED,
                }:
                    return await self._create_fallback(
                        request,
                        live_info,
                        on_stage,
                        exc.code.value,
                        request_id=correlation_id,
                    )
                self._log_failure(
                    correlation_id=correlation_id,
                    error_type=exc.code.value,
                    started=started,
                    attempt=attempt + 1,
                    context_hash=context.context_hash,
                )
                raise
            except (ValidationError, json.JSONDecodeError) as exc:
                if isinstance(exc, ValidationError):
                    first_err = exc.errors()[0] if exc.errors() else {}
                    loc = ".".join(str(part) for part in first_err.get("loc", ()))
                    msg = str(first_err.get("msg", "validation error"))[:120]
                    feedback = (
                        f"schema_validation_failed ({loc}: {msg}): return strictly one valid "
                        "JSON object matching the schema with no prose or extra keys."
                    )
                else:
                    feedback = (
                        "schema_validation_failed (invalid JSON syntax or truncated output): "
                        "return strictly one complete, concise JSON object matching the schema."
                    )
                if attempt == 1:
                    if self._fallback_provider is not None:
                        return await self._create_fallback(
                            request,
                            live_info,
                            on_stage,
                            "schema_validation_failed",
                            request_id=correlation_id,
                        )
                    self._log_failure(
                        correlation_id=correlation_id,
                        error_type=ErrorCode.INVALID_OUTPUT.value,
                        started=started,
                        attempt=attempt + 1,
                        context_hash=context.context_hash,
                    )
                    raise TripPlannerError(
                        ErrorCode.INVALID_OUTPUT, detail=feedback
                    ) from None
                continue
            except TripPlannerError as exc:
                if exc.code != ErrorCode.INVALID_OUTPUT:
                    self._log_failure(
                        correlation_id=correlation_id,
                        error_type=exc.code.value,
                        started=started,
                        attempt=attempt + 1,
                        context_hash=context.context_hash,
                    )
                    raise
                expected_dates_csv = ", ".join(
                    (request.start_date + timedelta(days=offset)).isoformat()
                    for offset in range((request.end_date - request.start_date).days + 1)
                )
                detail_prefix = f" ({exc.detail})" if exc.detail else ""
                feedback = (
                    f"domain_validation_failed{detail_prefix}: return one day for EVERY requested date in exact ascending order ({expected_dates_csv}); "
                    "use exactly 3 activities per day for trips up to 7 days and "
                    "exactly 2 for longer trips; include each required "
                    "missing_data label exactly once; set daily_budget_limit and "
                    "estimated_cost to null; copy exact 'name' from "
                    "live_information.attractions into place_name (never 'name_uk'); "
                    "do not copy the same full set of activities to another date; "
                    "use a non-flexible time_block for each activity."
                )
                if attempt == 1:
                    if self._fallback_provider is not None:
                        return await self._create_fallback(
                            request,
                            live_info,
                            on_stage,
                            "domain_validation_failed",
                            request_id=correlation_id,
                        )
                    self._log_failure(
                        correlation_id=correlation_id,
                        error_type=ErrorCode.INVALID_OUTPUT.value,
                        started=started,
                        attempt=attempt + 1,
                        context_hash=context.context_hash,
                    )
                    raise TripPlannerError(
                        ErrorCode.INVALID_OUTPUT, detail=exc.detail
                    ) from None
                continue

            actual_cost = (
                completion.input_tokens * self._settings.input_cost_per_million_tokens
                + completion.output_tokens * self._settings.output_cost_per_million_tokens
            ) / 1_000_000
            logger.info(
                "AI plan generated",
                extra={
                    "request_id": correlation_id,
                    "prompt_version": PROMPT_VERSION,
                    "provider": completion.source,
                    "model": completion.model,
                    "status": "ok",
                    "cache_hit": False,
                    "input_tokens": completion.input_tokens,
                    "output_tokens": completion.output_tokens,
                    "cost_usd_estimate": str(actual_cost),
                    "latency_ms": round(completion.latency_ms, 2),
                    "total_duration_ms": round((perf_counter() - started) * 1000, 2),
                    "validation_attempt": attempt + 1,
                    "context_hash": context.context_hash,
                },
            )
            plan = self._build_response(request, draft, live_info, completion.source)
            if cache_key is not None and owner_id is not None and self._cache_store is not None:
                await self._cache_store.set_plan_cache(
                    owner_id,
                    cache_key,
                    draft.model_dump(mode="json", exclude={"live_info"}),
                    datetime.now(timezone.utc)
                    + timedelta(seconds=self._settings.plan_cache_ttl_seconds),
                )
            return plan

        raise TripPlannerError(ErrorCode.INVALID_OUTPUT)

    def _log_failure(
        self,
        *,
        correlation_id: str,
        error_type: str,
        started: float,
        attempt: int,
        context_hash: str,
    ) -> None:
        logger.warning(
            "AI plan generation failed",
            extra={
                "request_id": correlation_id,
                "prompt_version": PROMPT_VERSION,
                "provider": self._settings.default_provider_mode,
                "model": self._provider_fingerprint,
                "status": "error",
                "error_type": error_type,
                "cache_hit": False,
                "total_duration_ms": round((perf_counter() - started) * 1000, 2),
                "validation_attempt": attempt,
                "context_hash": context_hash,
            },
        )

    def _cache_key(self, owner_id: str, context_hash: str) -> str:
        schema_hash = hashlib.sha256(
            json.dumps(
                PlanDraft.model_json_schema(),
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        payload = {
            "owner_id": owner_id,
            "context_hash": context_hash,
            "provider": self._provider_fingerprint,
            "prompt_version": PROMPT_VERSION,
            "schema_hash": schema_hash,
            "max_context_tokens": self._settings.max_context_tokens,
            "max_output_tokens": self._settings.max_output_tokens,
            "temperature": 0.2,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    async def _create_fallback(
        self,
        request: PlanRequest,
        live_info: LiveTravelInfo | None,
        on_stage: Callable[[str, str], Awaitable[None]] | None,
        reason: str,
        *,
        request_id: str | None = None,
    ) -> PlanResponse:
        if self._fallback_provider is None:
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        if on_stage is not None:
            await on_stage(
                "generating",
                "Локальна модель не підготувала коректний план; створюємо резервний маршрут.",
            )
        fallback_prompt = (
            json.dumps(
                {
                    "live_information": {
                        "attractions": [
                            place.model_dump(mode="json", exclude_none=True)
                            for place in live_info.attractions
                        ]
                    }
                },
                ensure_ascii=False,
            )
            if live_info and live_info.attractions
            else ""
        )
        completion = await self._fallback_provider.generate(request, fallback_prompt)
        draft = PlanDraft.model_validate_json(completion.content)
        reconcile_verified_missing_data(draft, request, live_info)
        validate_plan_draft(draft, request, live_info)
        logger.warning(
            "AI plan replaced with deterministic fallback",
            extra={
                "request_id": request_id,
                "code": reason if len(reason) <= 48 else "domain_validation_failed",
                "model": completion.model,
                "cache_hit": False,
            },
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
        reconcile_verified_missing_data(draft, request, live_info)
        draft.live_info = live_info
        places_by_name = {
            place.name.casefold(): place
            for place in (live_info.attractions if live_info else [])
        }
        for day, allocation in zip(
            draft.days, request.daily_budget_allocations, strict=True
        ):
            day.daily_budget_limit = allocation
            for activity in day.activities:
                if (
                    hasattr(activity, "place_name_uk")
                    and not activity.place_name_uk
                ):
                    matched = places_by_name.get(activity.place_name.casefold())
                    if matched is not None and matched.name_uk:
                        activity.place_name_uk = matched.name_uk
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
            travel_tips=draft.travel_tips,
            missing_data=draft.missing_data,
            live_info=draft.live_info,
            source=source,
            created_at=datetime.now(timezone.utc),
        )
