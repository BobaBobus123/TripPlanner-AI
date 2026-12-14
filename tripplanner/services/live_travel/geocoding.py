import asyncio
import time
from typing import Any

import httpx

from tripplanner.services.live_travel.helpers import (
    _coordinates_from_query,
    _format_location_label,
    _geocoding_language,
    _open_meteo_location,
    _rank_open_meteo_results,
    _valid_coordinates,
)


class GeocodingClient:
    """Handles Open-Meteo and rate-limited Nominatim geocoding with bounded TTL cache."""

    def __init__(self, nominatim_base_url: str = "https://nominatim.openstreetmap.org") -> None:
        self._nominatim_base_url = nominatim_base_url.rstrip("/")
        self._nominatim_lock = asyncio.Lock()
        self._nominatim_last_request: float | None = None
        self._geocode_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}

    async def search_destinations(self, client: httpx.AsyncClient, query: str) -> list[str]:
        results = await self._search_geocoding(client, query, count=8)
        ranked = _rank_open_meteo_results(results, query) or results
        suggestions: list[str] = []
        seen: set[str] = set()
        for result in ranked:
            label = _format_location_label(result)
            if label and len(label) <= 100 and label.casefold() not in seen:
                suggestions.append(label)
                seen.add(label.casefold())
        return suggestions

    async def geocode(
        self, client: httpx.AsyncClient, destination: str
    ) -> dict[str, Any] | None:
        cache_key = destination.strip().casefold()
        cached, location = self._cached_geocode(cache_key)
        if cached:
            return location

        coordinates = _coordinates_from_query(destination)
        if coordinates is not None:
            return {
                "latitude": coordinates[0],
                "longitude": coordinates[1],
                "country_code": None,
                "resolved_location": f"{coordinates[0]:.4f}, {coordinates[1]:.4f}",
                "geocoder": "coordinates",
                "geocoding_ambiguous": False,
                "location_alternatives": [],
            }

        try:
            results = await self._search_geocoding(
                client, destination, count=8
            )
        except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
            results = []

        location = _open_meteo_location(results, destination)
        if location is not None:
            self._store_geocode(cache_key, location, ttl_seconds=86400)
            return location

        return await self._nominatim_geocode(client, destination, cache_key)

    def _cached_geocode(
        self, cache_key: str
    ) -> tuple[bool, dict[str, Any] | None]:
        entry = self._geocode_cache.get(cache_key)
        if entry is None:
            return False, None
        expires_at, location = entry
        if expires_at <= time.monotonic():
            del self._geocode_cache[cache_key]
            return False, None
        return True, dict(location) if location is not None else None

    def _store_geocode(
        self,
        cache_key: str,
        location: dict[str, Any] | None,
        *,
        ttl_seconds: int,
    ) -> None:
        if len(self._geocode_cache) >= 512:
            self._geocode_cache.pop(next(iter(self._geocode_cache)))
        self._geocode_cache[cache_key] = (
            time.monotonic() + ttl_seconds,
            dict(location) if location is not None else None,
        )

    async def _nominatim_geocode(
        self,
        client: httpx.AsyncClient,
        destination: str,
        cache_key: str,
    ) -> dict[str, Any] | None:
        async with self._nominatim_lock:
            cached, location = self._cached_geocode(cache_key)
            if cached:
                return location
            loop = asyncio.get_running_loop()
            if self._nominatim_last_request is not None:
                delay = 1.0 - (loop.time() - self._nominatim_last_request)
                if delay > 0:
                    await asyncio.sleep(delay)
            self._nominatim_last_request = loop.time()
            try:
                response = await client.get(
                    f"{self._nominatim_base_url}/search",
                    params={
                        "q": destination,
                        "format": "jsonv2",
                        "limit": 1,
                        "addressdetails": 1,
                    },
                    headers={"Accept-Language": _geocoding_language(destination)},
                )
                response.raise_for_status()
                results = response.json()
            except (httpx.HTTPError, TypeError, ValueError):
                return None

        if not isinstance(results, list) or not results:
            self._store_geocode(cache_key, None, ttl_seconds=300)
            return None
        result = results[0]
        if not isinstance(result, dict):
            self._store_geocode(cache_key, None, ttl_seconds=300)
            return None
        try:
            latitude = float(result["lat"])
            longitude = float(result["lon"])
        except (KeyError, TypeError, ValueError, OverflowError):
            self._store_geocode(cache_key, None, ttl_seconds=300)
            return None
        if not _valid_coordinates(latitude, longitude):
            self._store_geocode(cache_key, None, ttl_seconds=300)
            return None
        address = result.get("address")
        country_code = address.get("country_code") if isinstance(address, dict) else None
        display_name = result.get("display_name")
        resolved = (
            ", ".join(part.strip() for part in display_name.split(",")[:3] if part.strip())[:160]
            if isinstance(display_name, str) and display_name.strip()
            else destination.strip()[:160]
        )
        location = {
            "latitude": latitude,
            "longitude": longitude,
            "country_code": (
                country_code.upper()
                if isinstance(country_code, str)
                and len(country_code) == 2
                and country_code.isalpha()
                else None
            ),
            "resolved_location": resolved,
            "geocoder": "nominatim",
            "geocoding_ambiguous": False,
            "location_alternatives": [],
        }
        self._store_geocode(cache_key, location, ttl_seconds=86400)
        return location

    @staticmethod
    async def _search_geocoding(
        client: httpx.AsyncClient, query: str, *, count: int
    ) -> list[dict[str, Any]]:
        if not 2 <= len(query.strip()) <= 100 or not 1 <= count <= 8:
            raise ValueError("Invalid geocoding tool arguments")
        response = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={
                "name": query,
                "count": count,
                "language": _geocoding_language(query),
                "format": "json",
            },
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return []
        results = payload.get("results")
        if not isinstance(results, list) or len(results) > count:
            return []
        return [result for result in results if isinstance(result, dict)]
