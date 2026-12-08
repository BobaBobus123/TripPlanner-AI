import re
from datetime import timedelta
from typing import Any

from tripplanner.models import ItineraryActivity, PlanResponse

_TIME_BLOCKS = {
    "morning": "Ранок",
    "midday": "Середина дня",
    "afternoon": "Після обіду",
    "evening": "Вечір",
    "flexible": "Час не задано",
}


def serialize_job(job: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(job["id"]),
        "destination": job["request_json"]["destination"],
        "start_date": job["request_json"]["start_date"],
        "end_date": job["request_json"]["end_date"],
        "provider_mode": job["request_json"].get("_provider_mode", "mock"),
        "status": job["status"],
        "message": job["stage_message"],
        "error_code": job["error_code"],
        "created_at": job["created_at"].isoformat(),
        "updated_at": job["updated_at"].isoformat(),
        "latest_event_id": job["latest_event_id"],
        "plan": job["plan_json"],
    }


def render_plan_markdown(plan: PlanResponse) -> str:
    def escape(value: str) -> str:
        normalized = " ".join(value.split())
        return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", normalized)

    lines = [
        f"# {escape(plan.destination)}",
        "",
        f"- Дати: {plan.start_date.isoformat()} — {plan.end_date.isoformat()}",
        f"- Бюджет: {plan.budget} {escape(plan.currency)}",
        f"- Мандрівники: {plan.traveler_count}",
        f"- Джерело: {escape(plan.source)}",
        f"- Версія плану: {plan.version}",
    ]
    if plan.origin:
        lines.append(f"- Виїзд із: {escape(plan.origin)}")
    if plan.live_info and plan.live_info.budget_conversion:
        conversion = plan.live_info.budget_conversion
        lines.append(
            f"- Бюджет у місцевій валюті: {conversion.amount} "
            f"{escape(conversion.to_currency)} (довідкова конвертація)"
        )
    if plan.travel_tips:
        lines.extend(["", "## Поради", ""])
        lines.extend(f"- {escape(tip)}" for tip in plan.travel_tips)
    if plan.missing_data:
        lines.extend(["", "## Дані для перевірки", ""])
        lines.extend(f"- {escape(item)}" for item in plan.missing_data)
    for day in plan.days:
        lines.extend(["", f"## {day.date.isoformat()}", ""])
        if day.daily_budget_limit is not None:
            lines.append(
                f"Ліміт бюджету на день: {day.daily_budget_limit} "
                f"{escape(plan.currency)} (частка загального бюджету, не прогноз цін)"
            )
        for activity in day.activities:
            if isinstance(activity, ItineraryActivity):
                place_label = activity.place_name
                if (
                    activity.place_name_uk
                    and activity.place_name_uk.casefold() != place_label.casefold()
                ):
                    place_label = f"{place_label} — {activity.place_name_uk}"
                lines.extend(
                    [
                        f"- **{_TIME_BLOCKS[activity.time_block]} · "
                        f"{escape(place_label)}**",
                        f"  - Що зробити: {escape(activity.action)}",
                        f"  - Чому підходить: {escape(activity.why_it_fits)}",
                        f"  - Логістика: {escape(activity.logistics)}",
                    ]
                )
            else:
                lines.append(f"- {escape(str(activity))}")
        if day.estimated_cost is not None:
            lines.extend(
                [
                    "",
                    f"Орієнтовні витрати: {day.estimated_cost} "
                    f"{escape(plan.currency)}",
                ]
            )
    return "\n".join(lines) + "\n"


def render_plan_ics(plan: PlanResponse) -> str:
    def ics_escape(value: str) -> str:
        cleaned = " ".join(value.split())
        return (
            cleaned.replace("\\", "\\\\")
            .replace(";", "\\;")
            .replace(",", "\\,")
        )

    stamp = plan.created_at.strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//TripPlanner AI//Itinerary//UK",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
    ]
    for index, day in enumerate(plan.days, start=1):
        start_str = day.date.strftime("%Y%m%d")
        end_str = (day.date + timedelta(days=1)).strftime("%Y%m%d")
        activity_lines = []
        for activity in day.activities:
            if isinstance(activity, ItineraryActivity):
                place_label = activity.place_name
                if (
                    activity.place_name_uk
                    and activity.place_name_uk.casefold() != place_label.casefold()
                ):
                    place_label = f"{place_label} ({activity.place_name_uk})"
                activity_lines.append(
                    f"{_TIME_BLOCKS[activity.time_block]} · {place_label}: "
                    f"{activity.action} ({activity.logistics})"
                )
            else:
                activity_lines.append(str(activity))
        description = "\\n".join(ics_escape(item) for item in activity_lines)
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{ics_escape(plan.id)}-day-{index}@tripplanner.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{start_str}",
                f"DTEND;VALUE=DATE:{end_str}",
                f"SUMMARY:{ics_escape(f'{plan.destination} — День {index}')}",
                f"LOCATION:{ics_escape(plan.destination)}",
                f"DESCRIPTION:{description}",
                "END:VEVENT",
            ]
        )
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
