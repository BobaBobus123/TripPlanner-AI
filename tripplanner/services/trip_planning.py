import hashlib
import json
from datetime import datetime, time, timedelta, timezone
from typing import Any
from uuid import uuid4

from tripplanner.ai.validation import validate_plan_draft
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.models import PlanEditRequest, PlanRequest, PlanResponse
from tripplanner.storage.store import TERMINAL_JOB_STATUSES, TripPlannerStore


class TripPlanningService:
    def __init__(self, store: TripPlannerStore, settings: Settings) -> None:
        self._store = store
        self._settings = settings

    async def create_job(
        self,
        owner_id: str,
        payload: PlanRequest,
        idempotency_key: str | None,
        request_id: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        if not self._settings.ai_enabled:
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        key = idempotency_key or str(uuid4())
        provider_mode = await self._store.get_account_provider_mode(owner_id)
        if provider_mode is None:
            provider_mode = await self._store.get_provider_mode(
                self._settings.default_provider_mode
            )
        if (
            provider_mode == "openai_compat"
            and not self._settings.openai_compat_available
        ):
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        if provider_mode == "ollama" and not self._settings.ollama_available:
            raise TripPlannerError(ErrorCode.PROVIDER_UNAVAILABLE)
        if not await self._store.has_job_for_idempotency_key(owner_id, key):
            now = datetime.now(timezone.utc)
            attempt_key = f"ai-job:{owner_id}:{now.date().isoformat()}"
            if not await self._store.record_login_attempt(
                attempt_key,
                24 * 60 * 60,
                self._settings.ai_jobs_per_user_per_day,
            ):
                retry_after = max(
                    1,
                    int(
                        (
                            datetime.combine(
                                now.date() + timedelta(days=1),
                                time.min,
                                timezone.utc,
                            )
                            - now
                        ).total_seconds()
                    ),
                )
                raise TripPlannerError(
                    ErrorCode.RATE_LIMITED,
                    retry_after=retry_after,
                )

        normalized = payload.model_dump(mode="json")
        normalized["_provider_mode"] = provider_mode
        if request_id:
            normalized["_request_id"] = request_id
        fingerprint_payload = {
            "request": payload.model_dump(mode="json"),
            "provider_mode": provider_mode,
        }
        fingerprint = hashlib.sha256(
            json.dumps(
                fingerprint_payload,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        return await self._store.enqueue_job(
            owner_id,
            normalized,
            fingerprint,
            key,
        )

    async def list_jobs(self, owner_id: str) -> list[dict[str, Any]]:
        return await self._store.list_jobs(owner_id)

    async def create_variant(
        self,
        job_id: str,
        owner_id: str,
        idempotency_key: str | None,
        request_id: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        job = await self.get_job(job_id, owner_id)
        if job["status"] != "completed" or job["plan_json"] is None:
            raise TripPlannerError(ErrorCode.JOB_NOT_READY)
        request_data = dict(job["request_json"])
        request_data.pop("_provider_mode", None)
        request_data.pop("_request_id", None)
        return await self.create_job(
            owner_id,
            PlanRequest.model_validate(request_data),
            idempotency_key,
            request_id=request_id,
        )

    async def delete_job(self, job_id: str, owner_id: str) -> None:
        result = await self._store.delete_job(job_id, owner_id)
        if result is None:
            raise TripPlannerError(ErrorCode.NOT_FOUND)
        if result != "deleted":
            raise TripPlannerError(ErrorCode.JOB_NOT_READY)

    async def get_job(self, job_id: str, owner_id: str) -> dict[str, Any]:
        job = await self._store.get_job(job_id, owner_id)
        if job is None:
            raise TripPlannerError(ErrorCode.NOT_FOUND)
        return job

    async def get_job_with_plan(
        self, job_id: str, owner_id: str
    ) -> dict[str, Any]:
        job = await self.get_job(job_id, owner_id)
        if job["plan_json"] is None:
            raise TripPlannerError(ErrorCode.NOT_FOUND)
        return job

    async def update_plan(
        self,
        job_id: str,
        owner_id: str,
        payload: PlanEditRequest,
    ) -> dict[str, Any]:
        job = await self.get_job_with_plan(job_id, owner_id)
        current = PlanResponse.model_validate(job["plan_json"])
        if payload.expected_version != current.version:
            raise TripPlannerError(ErrorCode.PLAN_VERSION_CONFLICT)

        request_data = dict(job["request_json"])
        request_data.pop("_provider_mode", None)
        request_data.pop("_request_id", None)
        original_request = PlanRequest.model_validate(request_data)
        edited_plan = current.model_copy(update={"days": payload.days})
        try:
            validate_plan_draft(edited_plan, original_request, current.live_info)
        except TripPlannerError as exc:
            if exc.code != ErrorCode.INVALID_OUTPUT:
                raise
            raise TripPlannerError(ErrorCode.INVALID_REQUEST) from None

        edited_data = current.model_dump(mode="json")
        edited_data["days"] = [day.model_dump(mode="json") for day in payload.days]
        edited_data["version"] = payload.expected_version + 1
        edited_plan = PlanResponse.model_validate(edited_data)
        return await self._store.update_plan(
            job_id,
            owner_id,
            payload.expected_version,
            edited_plan.model_dump(mode="json"),
        )

    async def list_plan_revisions(
        self, job_id: str, owner_id: str
    ) -> list[dict[str, Any]]:
        await self.get_job(job_id, owner_id)
        return await self._store.list_plan_revisions(job_id, owner_id)

    async def cancel_job(self, job_id: str, owner_id: str) -> dict[str, Any]:
        job = await self._store.request_cancel(job_id, owner_id)
        if job is None:
            raise TripPlannerError(ErrorCode.NOT_FOUND)
        return job

    async def get_job_events(
        self, job_id: str, owner_id: str, after_id: int
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        job = await self.get_job(job_id, owner_id)
        events = await self._store.get_job_events(job_id, after_id)
        return events, job
