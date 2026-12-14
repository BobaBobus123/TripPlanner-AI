import asyncio
import logging

import httpx

from tripplanner.models import LiveTravelInfo, PlanRequest
from tripplanner.services.city_guides import (
    city_guide_location,
    city_guide_places,
)
from tripplanner.services.live_travel.enrichment import EnrichmentClient
from tripplanner.services.live_travel.geocoding import GeocodingClient
from tripplanner.services.live_travel.helpers import _merge_places
from tripplanner.services.live_travel.places import PlacesClient
from tripplanner.services.live_travel.weather import WeatherClient

logger = logging.getLogger("tripplanner.live_travel")


class LiveTravelService:
    """Coordinates geocoding, weather, POI discovery, and reference enrichment."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        nominatim_base_url: str = "https://nominatim.openstreetmap.org",
        allow_wikipedia_fallback: bool | None = None,
    ) -> None:
        self._transport = transport
        self._geocoding = GeocodingClient(nominatim_base_url=nominatim_base_url)
        self._weather = WeatherClient()
        self._enrichment = EnrichmentClient()
        self._places = PlacesClient(
            allow_wikipedia_fallback=(
                transport is None
                if allow_wikipedia_fallback is None
                else allow_wikipedia_fallback
            )
        )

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
                return await self._geocoding.search_destinations(client, query)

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
                    location = await self._geocoding.geocode(client, request.destination)
                    if location is None:
                        guide_location = city_guide_location(request.destination)
                        if guide_location is None:
                            return LiveTravelInfo(
                                attractions=guides,
                                places_source="Offline guide" if guides else "None",
                                sources=["Offline guide"] if guides else [],
                                data_warnings=(
                                    []
                                    if guides
                                    else ["Не вдалося знайти координати напрямку в зовнішніх геокодерах."]
                                ),
                            )
                        latitude, longitude, country_code = guide_location
                        location = {
                            "latitude": latitude,
                            "longitude": longitude,
                            "country_code": country_code,
                            "resolved_location": request.destination.strip()[:160],
                            "geocoder": "offline-guide",
                            "geocoding_ambiguous": False,
                            "location_alternatives": [],
                        }

                    latitude = location["latitude"]
                    longitude = location["longitude"]
                    country_code = location.get("country_code")
                    (
                        (weather, weather_ok),
                        climate,
                        attractions,
                        accommodations,
                        (local_currency, country_info),
                        holidays,
                        city_summary,
                    ) = await asyncio.gather(
                        self._weather.get_weather(
                            client, latitude, longitude, request.start_date, request.end_date
                        ),
                        self._weather.get_climate_summary(
                            client,
                            latitude,
                            longitude,
                            request.start_date,
                            request.end_date,
                            request.weather_required,
                        ),
                        self._places.get_attractions(client, latitude, longitude),
                        self._places.get_accommodations(client, latitude, longitude),
                        self._enrichment.get_country_details(client, country_code),
                        self._enrichment.get_public_holidays(
                            client, country_code, request.start_date, request.end_date
                        ),
                        self._enrichment.get_city_summary(client, request.destination),
                    )
                    currency = await self._enrichment.get_currency_conversion(
                        client, request, local_currency
                    )
                    places = _merge_places(guides, attractions)
                    walking_estimate = await self._enrichment.get_walking_estimate(
                        client, places
                    )
        except TimeoutError:
            return LiveTravelInfo(
                attractions=guides,
                places_source="Offline guide" if guides else "None",
                sources=["Offline guide"] if guides else [],
                data_warnings=["Перевищено час очікування довідкових геосервісів."],
            )

        has_osm_places = any(p.source == "OpenStreetMap" for p in attractions)
        has_wiki_places = any(p.source == "Wikipedia" for p in attractions)
        if has_osm_places and guides:
            places_source = "Mixed"
        elif has_osm_places:
            places_source = "OpenStreetMap"
        elif has_wiki_places and guides:
            places_source = "Mixed"
        elif has_wiki_places:
            places_source = "Wikipedia"
        elif guides:
            places_source = "Offline guide"
        else:
            places_source = "None"

        sources = ["Offline guide"] if guides else []
        geocoder = location.get("geocoder")
        if geocoder == "nominatim":
            sources.append("© OpenStreetMap contributors (Nominatim)")
        if weather_ok:
            sources.append("Open-Meteo")
        if has_osm_places or accommodations:
            sources.append("OpenStreetMap")
        if climate is not None and climate.source not in sources:
            sources.append(climate.source)
        if currency is not None and currency.source not in sources:
            sources.append(currency.source)
        if holidays:
            sources.append("Nager.Date")
        if country_info is not None and "REST Countries" not in sources:
            sources.append("REST Countries")
        if city_summary is not None or has_wiki_places:
            if "Wikipedia" not in sources:
                sources.append("Wikipedia")
        if walking_estimate is not None:
            sources.append("OSRM")

        resolved_location = location.get("resolved_location")
        geocoding_ambiguous = bool(location.get("geocoding_ambiguous", False))
        alternatives = list(location.get("location_alternatives") or [])
        data_warnings: list[str] = []
        if geocoding_ambiguous and resolved_location:
            data_warnings.append(
                f"Назва міста знайдена в кількох країнах; обрано «{resolved_location}». "
                "За потреби уточніть країну через кому."
            )
        if has_wiki_places and not has_osm_places:
            data_warnings.append(
                "Сервіс OpenStreetMap Overpass не відповів; місця підібрано через резервний пошук Wikipedia."
            )
        if geocoder in {"nominatim", "offline-guide"} or geocoding_ambiguous or (has_wiki_places and not has_osm_places):
            reason = (
                "wikipedia_places_fallback"
                if (has_wiki_places and not has_osm_places)
                else "geocoding_ambiguous"
                if geocoding_ambiguous
                else f"geocoder_{geocoder}"
            )
            logger.info(
                "Live travel fallback used",
                extra={
                    "geocoder": str(geocoder or "unknown"),
                    "places_source": places_source.lower().replace(" ", "_"),
                    "fallback_reason": reason,
                    "geocoding_ambiguous": geocoding_ambiguous,
                    "candidates_count": len(alternatives),
                },
            )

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
            resolved_location=resolved_location,
            geocoder=geocoder,
            geocoding_ambiguous=geocoding_ambiguous,
            location_alternatives=alternatives,
            places_source=places_source,
            data_warnings=data_warnings,
        )

__all__ = ["LiveTravelService"]
