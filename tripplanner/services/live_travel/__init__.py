import asyncio
from typing import Any

import httpx

from tripplanner.models import LiveTravelInfo, PlanRequest
from tripplanner.services.city_guides import (
    city_guide_location,
    city_guide_places,
)
from tripplanner.services.live_travel.enrichment import EnrichmentMixin
from tripplanner.services.live_travel.geocoding import GeocodingMixin
from tripplanner.services.live_travel.helpers import (
    _merge_places,
    _valid_coordinates,
)
from tripplanner.services.live_travel.places import PlacesMixin
from tripplanner.services.live_travel.weather import WeatherMixin


class LiveTravelService(
    GeocodingMixin,
    WeatherMixin,
    EnrichmentMixin,
    PlacesMixin,
):
    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        nominatim_base_url: str = "https://nominatim.openstreetmap.org",
    ) -> None:
        self._transport = transport
        self._nominatim_base_url = nominatim_base_url.rstrip("/")
        self._nominatim_lock = asyncio.Lock()
        self._nominatim_last_request: float | None = None
        self._geocode_cache: dict[
            str, tuple[float, dict[str, Any] | None]
        ] = {}

    async def search_destinations(self, query: str) -> list[str]:
        query = query.strip()
        if not 2 <= len(query) <= 100:
            raise ValueError("Destination search query must contain 2 to 100 characters")
        async with asyncio.timeout(2.5):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(2.0),
                transport=self._transport,
                headers={
                    "User-Agent": (
                        "TripPlanner-AI/1.0 "
                        "(https://github.com/BobaBobus123/TripPlanner-AI)"
                    )
                },
            ) as client:
                results = await self._search_geocoding(client, query, count=8)

        suggestions: list[str] = []
        seen: set[str] = set()
        for result in results:
            parts = [
                value.strip()
                for key in ("name", "admin1", "country")
                if isinstance((value := result.get(key)), str) and value.strip()
            ]
            label = ", ".join(dict.fromkeys(parts))
            if label and len(label) <= 100 and label.casefold() not in seen:
                suggestions.append(label)
                seen.add(label.casefold())
        return suggestions

    async def collect(self, request: PlanRequest) -> LiveTravelInfo:
        guides = city_guide_places(request.destination)
        try:
            async with asyncio.timeout(12.0):
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(5.0),
                    transport=self._transport,
                    headers={
                        "User-Agent": (
                            "TripPlanner-AI/1.0 "
                            "(https://github.com/BobaBobus123/TripPlanner-AI)"
                        )
                    },
                ) as client:
                    location = await self._geocode(client, request.destination)
                    if location is None:
                        guide_location = city_guide_location(request.destination)
                        if guide_location is None:
                            return LiveTravelInfo(
                                attractions=guides,
                                sources=["Offline guide"] if guides else [],
                            )
                        latitude, longitude, country_code = guide_location
                        location = {
                            "latitude": latitude,
                            "longitude": longitude,
                            "country_code": country_code,
                        }

                    latitude = location["latitude"]
                    longitude = location["longitude"]
                    country_code = location.get("country_code")
                    weather_task = self._weather(
                        client, latitude, longitude, request.start_date, request.end_date
                    )
                    climate_task = self._climate_summary(
                        client,
                        latitude,
                        longitude,
                        request.start_date,
                        request.end_date,
                        request.weather_required,
                    )
                    attractions_task = self._overpass(
                        client, latitude, longitude
                    )
                    accommodations_task = self._overpass_accommodations(
                        client, latitude, longitude
                    )
                    country_task = self._country_details(client, country_code)
                    holidays_task = self._public_holidays(
                        client, country_code, request.start_date, request.end_date
                    )
                    summary_task = self._city_summary(client, request.destination)
                    (
                        (weather, weather_ok),
                        climate,
                        attractions,
                        accommodations,
                        (local_currency, country_info),
                        holidays,
                        city_summary,
                    ) = await asyncio.gather(
                        weather_task,
                        climate_task,
                        attractions_task,
                        accommodations_task,
                        country_task,
                        holidays_task,
                        summary_task,
                    )
                    currency = await self._currency_conversion(
                        client, request, local_currency
                    )
                    places = _merge_places(guides, attractions)
                    walking_estimate = await self._walking_estimate(client, places)
        except TimeoutError:
            return LiveTravelInfo(
                attractions=guides,
                sources=["Offline guide"] if guides else [],
            )

        sources = ["Offline guide"] if guides else []
        if location.get("geocoder") == "nominatim":
            sources.append("© OpenStreetMap contributors (Nominatim)")
        if weather_ok:
            sources.append("Open-Meteo")
        if any(p.source == "OpenStreetMap" for p in attractions) or accommodations:
            sources.append("OpenStreetMap")
        if climate is not None and climate.source not in sources:
            sources.append(climate.source)
        if currency is not None and currency.source not in sources:
            sources.append(currency.source)
        if holidays:
            sources.append("Nager.Date")
        if country_info is not None and "REST Countries" not in sources:
            sources.append("REST Countries")
        if city_summary is not None or any(p.source == "Wikipedia" for p in attractions):
            if "Wikipedia" not in sources:
                sources.append("Wikipedia")
        if walking_estimate is not None:
            sources.append("OSRM")

        return LiveTravelInfo(
            latitude=latitude,
            longitude=longitude,
            country_code=country_code,
            local_currency=local_currency,
            budget_conversion=currency,
            weather=weather,
            climate_summary=climate,
            holidays=holidays,
            country_info=country_info,
            city_summary=city_summary,
            walking_estimate=walking_estimate,
            attractions=places,
            accommodations=accommodations,
            sources=sources,
        )

__all__ = ["LiveTravelService"]
