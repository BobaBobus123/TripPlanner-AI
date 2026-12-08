import hashlib
import json
import logging
import math
from dataclasses import dataclass
from typing import Any

from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.models import PlanRequest

logger = logging.getLogger("tripplanner.ai")


@dataclass(frozen=True)
class BuiltContext:
    serialized_data: str
    context_hash: str
    estimated_tokens: int
    included_layers: tuple[str, ...]
    truncated: bool


class ContextBuilder:
    def __init__(self, token_budget: int) -> None:
        self._token_budget = token_budget

    def build(
        self,
        request: PlanRequest,
        live_info: dict[str, Any] | None = None,
    ) -> BuiltContext:
        core = {
            "destination": request.destination,
            "origin": request.origin,
            "dates": {
                "start": request.start_date.isoformat(),
                "end": request.end_date.isoformat(),
            },
            "budget": {
                "amount": str(request.budget),
                "currency": request.currency,
            },
            "traveler_count": request.traveler_count,
        }
        data = {
            "trip": {**core, "weather_required": request.weather_required},
            "preferences": {
                "interests": [],
                "constraints": [],
                "travel_style": request.travel_style,
                "accommodation_type": request.accommodation_type,
            },
        }
        truncated = False
        if live_info:
            candidate_with_live = {**data, "live_information": live_info}
            if self._estimate_tokens(self._serialize(candidate_with_live)) <= self._token_budget:
                data["live_information"] = live_info
            else:
                compact_live = {
                    key: live_info[key]
                    for key in ("attractions", "weather", "budget_conversion")
                    if key in live_info and live_info[key]
                }
                if (
                    compact_live
                    and self._estimate_tokens(
                        self._serialize({**data, "live_information": compact_live})
                    )
                    <= self._token_budget
                ):
                    data["live_information"] = compact_live
                truncated = True
        core_text = self._serialize(data)
        if self._estimate_tokens(core_text) > self._token_budget:
            raise TripPlannerError(ErrorCode.INVALID_REQUEST)

        included_preferences: dict[str, Any] = {
            "interests": [],
            "constraints": [],
            "travel_style": request.travel_style,
            "accommodation_type": request.accommodation_type,
        }
        preference_layers = (
            ("interests", request.interests),
            ("constraints", request.constraints),
        )
        for layer, values in preference_layers:
            for value in values:
                candidate_preferences = {
                    "interests": list(included_preferences["interests"]),
                    "constraints": list(included_preferences["constraints"]),
                    "travel_style": request.travel_style,
                    "accommodation_type": request.accommodation_type,
                }
                candidate_preferences[layer].append(value)
                candidate = {**data, "preferences": candidate_preferences}
                if self._estimate_tokens(self._serialize(candidate)) > self._token_budget:
                    truncated = True
                    continue
                included_preferences[layer].append(value)

        data["preferences"] = included_preferences
        preference_layers_included = tuple(
            f"preferences.{key}"
            for key in ("interests", "constraints")
            if included_preferences[key]
        )
        serialized = self._serialize(data)
        base_layers = (
            ("trip", "live_information") if "live_information" in data else ("trip",)
        )
        included_layers = (*base_layers, *preference_layers_included)
        context_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        token_count = self._estimate_tokens(serialized)
        logger.info(
            "AI context assembled",
            extra={
                "context_hash": context_hash,
                "context_tokens_estimate": token_count,
                "context_token_budget": self._token_budget,
                "context_layers": included_layers,
                "context_truncated": truncated,
            },
        )
        return BuiltContext(
            serialized_data=serialized,
            context_hash=context_hash,
            estimated_tokens=token_count,
            included_layers=included_layers,
            truncated=truncated,
        )

    @staticmethod
    def _serialize(value: dict[str, Any]) -> str:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    @staticmethod
    def _estimate_tokens(value: str) -> int:
        return max(1, math.ceil(len(value) / 4))
