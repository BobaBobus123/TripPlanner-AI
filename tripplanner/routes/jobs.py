import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import StreamingResponse

from tripplanner.auth import require_user
from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.models import (
    DestinationSearchResponse,
    GoogleMapsInfo,
    JobCreatedResponse,
    JobEnvelope,
    JobListResponse,
    PlanEditRequest,
    PlanEnvelope,
    PlanRequest,
    PlanResponse,
    PlanRevisionsResponse,
)
from tripplanner.routes.export import (
    render_plan_ics,
    render_plan_markdown,
    serialize_job,
)
from tripplanner.services.google_maps import GoogleMapsService
from tripplanner.services.trip_planning import TripPlanningService

logger = logging.getLogger("tripplanner")
TERMINAL_JOB_STATUSES = {"completed", "failed", "cancelled", "interrupted"}


def build_jobs_router(
    trip_planning_service: TripPlanningService,
) -> APIRouter:
    router = APIRouter()

    @router.get(
        "/api/v1/destinations/search",
        response_model=DestinationSearchResponse,
        summary="Знайти міста й регіони",
    )
    async def search_destinations(
        request: Request,
        q: str = Query(min_length=2, max_length=100),
        user: dict[str, Any] = Depends(require_user),
    ) -> DestinationSearchResponse:
        query = q.strip()
        if len(query) < 2:
            raise TripPlannerError(ErrorCode.INVALID_REQUEST)
        try:
            suggestions = (
                await request.app.state.live_travel_service.search_destinations(query)
            )
        except (httpx.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning(
                "Destination search failed",
                extra={"error_type": type(exc).__name__},
            )
            raise TripPlannerError(ErrorCode.LOCATION_SEARCH_UNAVAILABLE) from exc
        return DestinationSearchResponse(suggestions=suggestions)

    @router.post(
        "/api/v1/jobs",
        status_code=202,
        response_model=JobCreatedResponse,
        summary="Поставити створення плану в чергу",
    )
    async def create_job(
        payload: PlanRequest,
        request: Request,
        response: Response,
        user: dict[str, Any] = Depends(require_user),
        idempotency_key: str | None = Header(
            default=None, alias="Idempotency-Key", min_length=1, max_length=128
        ),
    ) -> dict[str, Any]:
        job, created = await trip_planning_service.create_job(
            user["id"],
            payload,
            idempotency_key,
            request_id=getattr(request.state, "request_id", None),
        )
        response.headers["Location"] = f"/api/v1/jobs/{job['id']}"
        return {"job": serialize_job(job), "created": created}

    @router.get(
        "/api/v1/jobs",
        response_model=JobListResponse,
        summary="Отримати список подорожей",
    )
    async def list_jobs(
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        return {
            "jobs": [
                serialize_job(job)
                for job in await trip_planning_service.list_jobs(user["id"])
            ]
        }

    @router.get(
        "/api/v1/jobs/{job_id}",
        response_model=JobEnvelope,
        summary="Перевірити стан створення плану",
    )
    async def get_job(
        job_id: UUID, user: dict[str, Any] = Depends(require_user)
    ) -> dict[str, Any]:
        job = await trip_planning_service.get_job(str(job_id), user["id"])
        return {"job": serialize_job(job)}

    @router.post(
        "/api/v1/jobs/{job_id}/variants",
        status_code=202,
        response_model=JobCreatedResponse,
        summary="Створити новий варіант маршруту",
    )
    async def create_job_variant(
        job_id: UUID,
        request: Request,
        response: Response,
        user: dict[str, Any] = Depends(require_user),
        idempotency_key: str | None = Header(
            default=None, alias="Idempotency-Key", min_length=1, max_length=128
        ),
    ) -> dict[str, Any]:
        job, created = await trip_planning_service.create_variant(
            str(job_id),
            user["id"],
            idempotency_key,
            request_id=getattr(request.state, "request_id", None),
        )
        response.headers["Location"] = f"/api/v1/jobs/{job['id']}"
        return {"job": serialize_job(job), "created": created}

    @router.delete(
        "/api/v1/jobs/{job_id}",
        status_code=204,
        summary="Видалити завершений маршрут і його версії",
    )
    async def delete_job(
        job_id: UUID, user: dict[str, Any] = Depends(require_user)
    ) -> None:
        await trip_planning_service.delete_job(str(job_id), user["id"])

    @router.put(
        "/api/v1/jobs/{job_id}/plan",
        response_model=PlanEnvelope,
        summary="Зберегти перевірену версію плану",
    )
    async def update_job_plan(
        job_id: UUID,
        payload: PlanEditRequest,
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        saved = await trip_planning_service.update_plan(
            str(job_id), user["id"], payload
        )
        return {"plan": saved}

    @router.get(
        "/api/v1/jobs/{job_id}/revisions",
        response_model=PlanRevisionsResponse,
        summary="Отримати версії плану",
    )
    async def get_plan_revisions(
        job_id: UUID,
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        revisions = await trip_planning_service.list_plan_revisions(
            str(job_id), user["id"]
        )
        return {
            "revisions": [
                {
                    "version": revision["version"],
                    "created_at": revision["created_at"].isoformat(),
                    "plan": revision["plan_json"],
                }
                for revision in revisions
            ]
        }

    @router.get(
        "/api/v1/jobs/{job_id}/export",
        summary="Експортувати план у JSON, Markdown або iCalendar",
    )
    async def export_job_plan(
        job_id: UUID,
        format: str = Query(default="markdown", pattern="^(markdown|json|ics)$"),
        user: dict[str, Any] = Depends(require_user),
    ) -> Response:
        job = await trip_planning_service.get_job_with_plan(str(job_id), user["id"])
        plan = PlanResponse.model_validate(job["plan_json"])
        if format == "json":
            content = json.dumps(
                plan.model_dump(mode="json"),
                ensure_ascii=False,
                indent=2,
            )
            filename = f"trip-plan-{job_id}.json"
            media_type = "application/json"
        elif format == "ics":
            content = render_plan_ics(plan)
            filename = f"trip-plan-{job_id}.ics"
            media_type = "text/calendar; charset=utf-8"
        else:
            content = render_plan_markdown(plan)
            filename = f"trip-plan-{job_id}.md"
            media_type = "text/markdown"
        return Response(
            content=content,
            media_type=media_type,
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    @router.get(
        "/api/v1/jobs/{job_id}/google-maps",
        response_model=GoogleMapsInfo,
        summary="Знайти місця й піший маршрут",
    )
    async def get_google_maps_info(
        job_id: UUID,
        request: Request,
        response: Response,
        user: dict[str, Any] = Depends(require_user),
    ) -> GoogleMapsInfo:
        job = await trip_planning_service.get_job(str(job_id), user["id"])
        response.headers["Cache-Control"] = "no-store"
        service: GoogleMapsService = request.app.state.google_maps_service
        if not service.is_configured:
            raise TripPlannerError(ErrorCode.MAPS_NOT_CONFIGURED)
        try:
            return await service.find_places_and_walking_route(
                job["request_json"]["destination"]
            )
        except (httpx.HTTPError, TimeoutError, ValueError, TypeError, KeyError) as exc:
            logger.warning(
                "Google Maps lookup failed",
                extra={"error_type": type(exc).__name__},
            )
            raise TripPlannerError(ErrorCode.MAPS_PROVIDER_UNAVAILABLE) from exc

    @router.post(
        "/api/v1/jobs/{job_id}/cancel",
        response_model=JobEnvelope,
        summary="Скасувати створення плану",
    )
    async def cancel_job(
        job_id: UUID, user: dict[str, Any] = Depends(require_user)
    ) -> dict[str, Any]:
        job = await trip_planning_service.cancel_job(str(job_id), user["id"])
        return {"job": serialize_job(job)}

    @router.get(
        "/api/v1/jobs/{job_id}/events", summary="Отримувати оновлення виконання плану"
    )
    async def stream_job_events(
        job_id: UUID,
        request: Request,
        user: dict[str, Any] = Depends(require_user),
        last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
        after_id: int = 0,
    ):
        job_id_str = str(job_id)
        await trip_planning_service.get_job(job_id_str, user["id"])
        try:
            cursor = max(after_id, int(last_event_id or 0))
        except ValueError:
            cursor = after_id

        async def events() -> AsyncIterator[str]:
            nonlocal cursor
            last_heartbeat = asyncio.get_running_loop().time()
            while True:
                if await request.is_disconnected():
                    return
                try:
                    batch, current = await trip_planning_service.get_job_events(
                        job_id_str, user["id"], cursor
                    )
                except TripPlannerError as exc:
                    if exc.code != ErrorCode.NOT_FOUND:
                        raise
                    return
                for event in batch:
                    cursor = event["id"]
                    data = json.dumps(
                        {
                            "status": event["status"],
                            "message": event["message"],
                            "created_at": event["created_at"].isoformat(),
                        },
                        ensure_ascii=False,
                    )
                    yield f"id: {cursor}\nevent: progress\ndata: {data}\n\n"
                if (
                    current["status"] in TERMINAL_JOB_STATUSES
                    and cursor >= current["latest_event_id"]
                ):
                    return
                now = asyncio.get_running_loop().time()
                if now - last_heartbeat >= 15:
                    yield ": heartbeat\n\n"
                    last_heartbeat = now
                await asyncio.sleep(1)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return router
