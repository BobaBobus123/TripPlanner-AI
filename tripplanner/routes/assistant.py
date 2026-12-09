from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from tripplanner.ai.assistant import (
    TripAskRequest,
    TripAssistantResponse,
    TripAssistantService,
)
from tripplanner.auth import auth_attempt_key, require_user
from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.models import PlanResponse
from tripplanner.storage.store import TripPlannerStore


def build_assistant_router(
    repository: TripPlannerStore,
    assistant_service: TripAssistantService,
) -> APIRouter:
    router = APIRouter()

    @router.post(
        "/api/v1/jobs/{job_id}/ask",
        response_model=TripAssistantResponse,
        summary="Поставити запитання RAG-помічнику за маршрутом і довідником міста",
    )
    async def ask_trip_assistant(
        job_id: str,
        payload: TripAskRequest,
        request: Request,
        user: dict[str, Any] = Depends(require_user),
    ) -> TripAssistantResponse:
        request.app.state.auth_service.validate_origin(request)
        rate_key = auth_attempt_key("assistant-ask", str(user["id"]))
        if not await repository.record_login_attempt(rate_key, 900, 30):
            raise TripPlannerError(ErrorCode.RATE_LIMITED, retry_after=900)

        job = await repository.get_job(job_id, user["id"])
        if job is None:
            raise TripPlannerError(ErrorCode.NOT_FOUND)
        if job.get("status") != "completed" or not job.get("plan_json"):
            raise TripPlannerError(ErrorCode.JOB_NOT_READY)

        plan = PlanResponse.model_validate(job["plan_json"])
        provider_mode = await repository.get_provider_mode(
            request.app.state.settings.default_provider_mode
        )
        return await assistant_service.ask(
            job_id=job_id,
            plan=plan,
            question=payload.question,
            provider_mode=provider_mode,
            request_id=getattr(request.state, "request_id", None),
        )

    return router
