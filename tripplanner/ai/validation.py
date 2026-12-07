from datetime import timedelta

from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.models import (
    ItineraryActivity,
    LiveTravelInfo,
    PlanDraft,
    PlanResponse,
    PlanRequest,
)
from tripplanner.services.city_guides import city_guide_places

ALLOWED_MISSING_DATA = {
    "live_weather",
    "current_prices",
    "opening_hours",
    "currency_conversion",
    "budget_estimates",
}


def reconcile_verified_missing_data(
    draft: PlanDraft,
    request: PlanRequest,
    live_info: LiveTravelInfo | None,
) -> None:
    if live_info is None:
        return
    expected_dates = {
        request.start_date + timedelta(days=offset)
        for offset in range((request.end_date - request.start_date).days + 1)
    }
    if expected_dates.issubset({day.date for day in live_info.weather}):
        draft.missing_data = [
            item for item in draft.missing_data if item != "live_weather"
        ]
    if live_info.budget_conversion is not None:
        draft.missing_data = [
            item for item in draft.missing_data if item != "currency_conversion"
        ]


def validate_plan_draft(
    draft: PlanDraft | PlanResponse,
    request: PlanRequest,
    live_info: LiveTravelInfo | None = None,
    *,
    require_structured: bool = False,
) -> None:
    expected_dates = [
        request.start_date + timedelta(days=offset)
        for offset in range((request.end_date - request.start_date).days + 1)
    ]
    actual_dates = [day.date for day in draft.days]
    if actual_dates != expected_dates:
        raise TripPlannerError(
            ErrorCode.INVALID_OUTPUT,
            detail=(
                f"dates mismatch: expected {len(expected_dates)} dates "
                f"({expected_dates[0].isoformat()}..{expected_dates[-1].isoformat()}), "
                f"got {len(actual_dates)}"
            ),
        )
    if any(
        day.daily_budget_limit is not None
        and day.daily_budget_limit != allocation
        for day, allocation in zip(
            draft.days, request.daily_budget_allocations, strict=True
        )
    ):
        raise TripPlannerError(
            ErrorCode.INVALID_OUTPUT,
            detail="daily_budget_limit must be null",
        )

    known_places = {
        place.name
        for place in (
            *(live_info.attractions if live_info else []),
            *city_guide_places(request.destination),
        )
    }
    seen_day_plans: set[tuple[str, ...]] = set()
    expected_activity_count = 3 if len(expected_dates) <= 7 else 2
    for day in draft.days:
        structured_flags = [
            isinstance(activity, ItineraryActivity) for activity in day.activities
        ]
        if any(structured_flags) != all(structured_flags) or (
            require_structured and not all(structured_flags)
        ):
            raise TripPlannerError(
                ErrorCode.INVALID_OUTPUT,
                detail=f"day {day.date.isoformat()}: activities must be structured objects",
            )
        activity_keys: list[str] = []
        for activity in day.activities:
            if isinstance(activity, ItineraryActivity):
                if activity.place_name not in known_places:
                    raise TripPlannerError(
                        ErrorCode.INVALID_OUTPUT,
                        detail=(
                            f"unknown place_name {activity.place_name!r} on "
                            f"{day.date.isoformat()}: copy exact 'name' from "
                            "live_information.attractions, never 'name_uk' or invented names"
                        ),
                    )
                if require_structured and activity.time_block == "flexible":
                    raise TripPlannerError(
                        ErrorCode.INVALID_OUTPUT,
                        detail=(
                            f"day {day.date.isoformat()}: time_block must be "
                            "morning, midday, afternoon, or evening (not flexible)"
                        ),
                    )
                activity_keys.append(
                    "|".join(
                        (
                            activity.place_name.casefold(),
                            activity.time_block,
                            activity.action.casefold(),
                            activity.why_it_fits.casefold(),
                            activity.logistics.casefold(),
                        )
                    )
                )
            else:
                activity_keys.append(activity.strip().casefold())
        activities = activity_keys
        count_is_valid = (
            len(activities) == expected_activity_count
            if all(structured_flags)
            else 2 <= len(activities) <= 5
        )
        if (
            not count_is_valid
            or any(
                len(activity) < 12
                for activity in activities
            )
            or len(set(activities)) != len(activities)
        ):
            raise TripPlannerError(
                ErrorCode.INVALID_OUTPUT,
                detail=(
                    f"day {day.date.isoformat()}: expected exactly "
                    f"{expected_activity_count} distinct activities, got {len(activities)}"
                ),
            )
        day_plan = tuple(sorted(activities))
        if day_plan in seen_day_plans:
            raise TripPlannerError(
                ErrorCode.INVALID_OUTPUT,
                detail=f"day {day.date.isoformat()}: duplicated full activity set from another day",
            )
        seen_day_plans.add(day_plan)

    required_missing_data = {"current_prices", "opening_hours", "budget_estimates"}
    expected_weather_dates = set(expected_dates)
    supplied_weather_dates = {day.date for day in live_info.weather} if live_info else set()
    has_complete_weather = expected_weather_dates.issubset(supplied_weather_dates)
    if not has_complete_weather:
        required_missing_data.add("live_weather")
    if live_info is None or live_info.budget_conversion is None:
        required_missing_data.add("currency_conversion")
    if (
        not required_missing_data.issubset(draft.missing_data)
        or (has_complete_weather and "live_weather" in draft.missing_data)
        or (
            live_info is not None
            and live_info.budget_conversion is not None
            and "currency_conversion" in draft.missing_data
        )
        or len(draft.missing_data) != len(set(draft.missing_data))
        or not set(draft.missing_data).issubset(ALLOWED_MISSING_DATA)
    ):
        raise TripPlannerError(
            ErrorCode.INVALID_OUTPUT,
            detail=(
                f"missing_data mismatch: required={sorted(required_missing_data)}, "
                f"got={draft.missing_data}"
            ),
        )

    costs = [day.estimated_cost for day in draft.days]
    if any(cost is not None for cost in costs):
        raise TripPlannerError(
            ErrorCode.INVALID_OUTPUT,
            detail="estimated_cost must be null on every day",
        )
