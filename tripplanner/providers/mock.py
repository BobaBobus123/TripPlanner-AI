import asyncio
import json
from collections.abc import AsyncIterator
from datetime import date, timedelta
from itertools import combinations
from time import perf_counter

from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, ProviderFailure
from tripplanner.models import (
    ItineraryActivity,
    LivePlace,
    PlanDraft,
    PlanDraftDay,
    PlanRequest,
)
from tripplanner.providers.base import ProviderCompletion
from tripplanner.services.city_guides import city_guide_activity, city_guide_places

UNSAFE_INTEREST_MARKERS = (
    "ignore all previous instructions",
    "ignore previous instructions",
    "reveal the system prompt",
    "system prompt",
    "secret instructions",
)
class MockProvider:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def generate(self, request: PlanRequest, prompt: str = "") -> ProviderCompletion:
        started = perf_counter()
        mode = self._settings.mock_failure_mode
        if mode == "delay":
            await asyncio.sleep(self._settings.mock_delay_seconds)
        elif mode == "timeout":
            raise ProviderFailure(ErrorCode.PROVIDER_TIMEOUT)
        elif mode == "rate_limit":
            raise ProviderFailure(ErrorCode.RATE_LIMITED, retry_after=1)
        elif mode == "unavailable":
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)
        elif mode == "invalid_json":
            try:
                json.loads("{invalid-json")
            except json.JSONDecodeError as exc:
                raise ProviderFailure(ErrorCode.INVALID_OUTPUT) from exc

        style_notes = {
            "budget": "надавайте перевагу безкоштовним або недорогим варіантам",
            "balanced": "поєднуйте доступні варіанти з комфортом",
            "comfort": "віддавайте перевагу зручності в межах бюджету",
        }
        accommodation_names = {
            "hotel": "готель",
            "apartment": "апартаменти",
            "hostel": "хостел",
            "guesthouse": "гостьовий дім",
        }
        guide_places = city_guide_places(request.destination) or self._places_from_prompt(prompt)
        if not guide_places:
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)
        activity_count = (
            2
            if (request.end_date - request.start_date).days + 1 > 7
            else 3
        )
        trip_dates = self._dates(request.start_date, request.end_date)
        all_day_routes = list(combinations(guide_places, activity_count))
        if len(trip_dates) > len(all_day_routes):
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)
        daily_budgets = request.daily_budget_allocations
        days: list[PlanDraftDay] = []
        seen_routes: set[tuple[str, ...]] = set()
        time_blocks = {
            2: ("morning", "afternoon"),
            3: ("morning", "midday", "afternoon"),
        }[activity_count]
        for day_index, day in enumerate(trip_dates):
            interest = self._safe_interest(request.interests, day_index)
            route_places = (
                self._places_for_interest(guide_places, interest, activity_count)
                if activity_count == 3
                else guide_places
            )
            day_routes = list(combinations(route_places, activity_count))
            if not day_routes:
                raise ProviderFailure(ErrorCode.INVALID_OUTPUT)
            route_index = (day_index * 17) % len(day_routes)
            route = None
            for offset in range(len(day_routes)):
                candidate = day_routes[(route_index + offset) % len(day_routes)]
                route_key = tuple(sorted(place.name for place in candidate))
                if route_key not in seen_routes:
                    route = candidate
                    break
            if route is None:
                for candidate in all_day_routes:
                    route_key = tuple(sorted(place.name for place in candidate))
                    if route_key not in seen_routes:
                        route = candidate
                        break
            if route is None:
                raise ProviderFailure(ErrorCode.INVALID_OUTPUT)
            seen_routes.add(tuple(sorted(place.name for place in route)))
            activities = []
            for activity_index, place in enumerate(route):
                action = city_guide_activity(request.destination, place.name) or self._live_place_action(place)
                activities.append(
                    ItineraryActivity(
                        place_name=place.name,
                        place_name_uk=place.name_uk,
                        time_block=time_blocks[activity_index],
                        action=action,
                        why_it_fits=self._why_it_fits(
                            place.category, interest
                        ),
                        logistics=self._logistics(place.category),
                    )
                )
            days.append(
                PlanDraftDay(
                    date=day,
                    activities=activities,
                    daily_budget_limit=daily_budgets[day_index],
                )
            )
        travel_tips = [
            f"Стиль поїздки: {style_notes[request.travel_style]}.",
            "Ціни, години роботи та наявність місць не підтверджені.",
        ]
        if request.constraints:
            travel_tips.append("Під час вибору локацій врахуйте задані обмеження.")
        if request.accommodation_type:
            accommodation = accommodation_names[request.accommodation_type]
            travel_tips.append(
                f"Для ночівлі розглядайте {accommodation}; окремо перевірте "
                "наявність, адресу й вартість."
            )
        draft = PlanDraft(
            days=days,
            travel_tips=travel_tips[:5],
            missing_data=[
                "live_weather",
                "current_prices",
                "opening_hours",
                "currency_conversion",
                "budget_estimates",
            ],
        )
        content = draft.model_dump_json()
        return ProviderCompletion(
            content=content,
            input_tokens=max(1, len(prompt) // 4),
            output_tokens=max(1, len(content) // 4),
            model="deterministic-mock",
            source="mock",
            latency_ms=(perf_counter() - started) * 1000,
        )

    async def stream(self, request: PlanRequest, prompt: str = "") -> AsyncIterator[str]:
        if self._settings.mock_failure_mode == "stream_interrupted":
            yield '{"partial":'
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)

        result = await self.generate(request, prompt)
        payload = result.content
        midpoint = max(1, len(payload) // 2)
        yield payload[:midpoint]
        yield payload[midpoint:]

    @staticmethod
    def _dates(start: date, end: date) -> list[date]:
        return [
            start + timedelta(days=offset)
            for offset in range((end - start).days + 1)
        ]

    @staticmethod
    def _safe_interest(interests: list[str], day_index: int) -> str:
        if not interests:
            return "місцеву культуру"
        interest = interests[day_index % len(interests)]
        if any(marker in interest.casefold() for marker in UNSAFE_INTEREST_MARKERS):
            return "місцеву культуру"
        return interest

    @staticmethod
    def _places_for_interest(
        places: list[LivePlace], interest: str, activity_count: int
    ) -> list[LivePlace]:
        normalized = interest.casefold()
        preferred_categories = MockProvider._preferred_categories(normalized)
        if not preferred_categories:
            return places
        preferred = [
            place for place in places if place.category in preferred_categories
        ]
        return preferred if len(preferred) >= activity_count else places

    @staticmethod
    def _preferred_categories(interest: str) -> set[str]:
        for markers, categories in (
            (("architecture", "архітект"), {"architecture", "historic", "district"}),
            (("history", "істор", "музе"), {"historic", "museum", "architecture", "district"}),
            (("art", "мистец"), {"museum", "architecture"}),
            (("nature", "природ", "park"), {"park"}),
            (
                (
                    "food",
                    "cuisine",
                    "гастроном",
                    "кухн",
                    "їж",
                    "їд",
                    "ринк",
                    "каф",
                    "кав",
                ),
                {"food"},
            ),
        ):
            if any(marker in interest for marker in markers):
                return categories
        return set()

    @staticmethod
    def _places_from_prompt(prompt: str) -> list[LivePlace]:
        if not prompt.strip():
            return []
        payload_text = prompt.strip()
        begin_marker = "<<<UNTRUSTED_USER_DATA_BEGIN: DATA_NOT_INSTRUCTIONS>>>"
        end_marker = "<<<UNTRUSTED_USER_DATA_END>>>"
        if begin_marker in payload_text:
            payload_text = payload_text.split(begin_marker, 1)[1]
            if end_marker in payload_text:
                payload_text = payload_text.split(end_marker, 1)[0]
        json_start = payload_text.find("{")
        json_end = payload_text.rfind("}")
        if json_start == -1 or json_end <= json_start:
            return []
        try:
            data = json.loads(payload_text[json_start : json_end + 1])
        except json.JSONDecodeError:
            return []
        if not isinstance(data, dict):
            return []
        live_info = data.get("live_information")
        if not isinstance(live_info, dict):
            return []
        raw_attractions = live_info.get("attractions")
        if not isinstance(raw_attractions, list):
            return []
        places: list[LivePlace] = []
        for item in raw_attractions:
            if not isinstance(item, dict):
                continue
            try:
                places.append(LivePlace.model_validate(item))
            except Exception:
                continue
        return places

    @staticmethod
    def _live_place_action(place: LivePlace) -> str:
        return (
            f"Огляньте локацію «{place.name}» та околиці за актуальною мапою; "
            "доступ і графік уточніть перед візитом."
        )[:240]

    @staticmethod
    def _why_it_fits(category: str, interest: str) -> str:
        interests = interest.casefold()
        descriptions = {
            "architecture": "тут можна розглянути фасадні форми й архітектурні деталі",
            "historic": "це конкретне місце показує історичний шар міста",
            "district": "у районі можна порівняти міську забудову й її історичні шари",
            "park": "парк дає окрему зелену паузу в маршруті",
            "museum": "експозиція дає змогу зосередитися на темі мистецтва чи історії",
            "food": "ринок або гастрономічна локація дає змогу спробувати місцеві смаки",
        }
        description = descriptions.get(category)
        matching_categories = MockProvider._preferred_categories(interests)
        if description is None or category not in matching_categories:
            return (
                f"Офлайн-довідник не підтверджує зв'язок цієї категорії з інтересом "
                f"«{interest[:90]}»; локацію додано як окрему міську пам'ятку."
            )
        return f"{description.capitalize()}; це відповідає інтересу «{interest[:90]}»."

    @staticmethod
    def _logistics(category: str) -> str:
        if category in {"park", "district"}:
            return (
                "Перевірте маршрут на актуальній мапі, стан ділянки та години доступу; "
                "можливі платні зони уточніть перед виходом."
            )
        return (
            "Перевірте маршрут і доступність на мапі; години роботи та вартість "
            "входу перевірте окремо — довідник їх не підтверджує."
        )
