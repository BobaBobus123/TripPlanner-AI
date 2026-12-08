import math
from typing import Any

import httpx
from pydantic import ValidationError

from tripplanner.models import LivePlace
from tripplanner.services.live_travel.helpers import (
    _valid_coordinates,
    _validate_coordinates,
)


class PlacesMixin:
    async def _overpass(
        self,
        client: httpx.AsyncClient,
        latitude: float,
        longitude: float,
    ) -> list[LivePlace]:
        query = self._overpass_query(
            latitude,
            longitude,
            (
                'nwr[tourism~"attraction|museum|gallery|viewpoint|zoo"]',
                "nwr[historic]",
                'nwr[leisure="park"]',
                'nwr[place~"neighbourhood|suburb|quarter"]',
                'nwr[building~"house|church|cathedral|museum"]',
            ),
        )
        places = await self._fetch_overpass(client, query, 16)
        if not places and self._transport is None:
            places = await self._wikipedia_geosearch_places(client, latitude, longitude)
        return places

    async def _wikipedia_geosearch_places(
        self, client: httpx.AsyncClient, latitude: float, longitude: float
    ) -> list[LivePlace]:
        try:
            _validate_coordinates(latitude, longitude)
            response = await client.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "list": "geosearch",
                    "gscoord": f"{latitude:.5f}|{longitude:.5f}",
                    "gsradius": 5000,
                    "gslimit": 16,
                    "format": "json",
                },
                timeout=4.0,
            )
            response.raise_for_status()
            payload = response.json()
            items = payload.get("query", {}).get("geosearch", []) if isinstance(payload, dict) else []
            places: list[LivePlace] = []
            seen: set[str] = set()
            for item in items:
                if not isinstance(item, dict):
                    continue
                title = item.get("title")
                lat = item.get("lat")
                lon = item.get("lon")
                if not isinstance(title, str) or len(title.strip()) < 2:
                    continue
                clean_title = title.strip()[:140]
                lowered_title = clean_title.casefold()
                if (
                    clean_title[:4].isdigit()
                    or any(
                        noise in lowered_title
                        for noise in ("attack", "shooting", "murder", "election", "disaster", "protest")
                    )
                    or lowered_title in seen
                ):
                    continue
                seen.add(lowered_title)
                places.append(
                    LivePlace(
                        name=clean_title,
                        local_name=clean_title,
                        category="attraction",
                        latitude=float(lat) if isinstance(lat, (int, float)) and not isinstance(lat, bool) else None,
                        longitude=float(lon) if isinstance(lon, (int, float)) and not isinstance(lon, bool) else None,
                        source="Wikipedia",
                    )
                )
            return places
        except (httpx.HTTPError, TypeError, ValueError, ValidationError):
            return []

    async def _overpass_accommodations(
        self, client: httpx.AsyncClient, latitude: float, longitude: float
    ) -> list[LivePlace]:
        query = self._overpass_query(
            latitude,
            longitude,
            ('nwr[tourism~"hotel|hostel|guest_house|apartment"]',),
        )
        return await self._fetch_overpass(client, query, 8)

    @staticmethod
    def _overpass_query(
        latitude: float, longitude: float, selectors: tuple[str, ...]
    ) -> str:
        _validate_coordinates(latitude, longitude)
        if not selectors or any(not selector.strip() for selector in selectors):
            raise ValueError("Overpass selectors must not be empty")
        clauses = ";".join(
            f"{selector}(around:5000,{latitude},{longitude})" for selector in selectors
        )
        return f"[out:json][timeout:8];({clauses};);out center 20;"

    async def _fetch_overpass(
        self, client: httpx.AsyncClient, query: str, limit: int
    ) -> list[LivePlace]:
        try:
            response = await client.post(
                "https://overpass-api.de/api/interpreter",
                data={"data": query},
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
                return []
            elements = payload["elements"]
        except (httpx.HTTPError, TypeError, ValueError):
            return []

        places: list[LivePlace] = []
        for element in elements:
            if not isinstance(element, dict):
                continue
            tags = element.get("tags")
            if not isinstance(tags, dict):
                continue
            raw_local = (
                tags.get("name")
                or tags.get("int_name")
                or tags.get("name:en")
                or tags.get("name:uk")
            )
            if not isinstance(raw_local, str) or not raw_local.strip():
                continue
            local_name = raw_local.strip()[:140]
            raw_uk = tags.get("name:uk")
            name_uk = (
                raw_uk.strip()[:140]
                if isinstance(raw_uk, str)
                and raw_uk.strip()
                and raw_uk.strip().casefold() != local_name.casefold()
                else None
            )
            address_parts = [
                value.strip()
                for key in ("addr:street", "addr:housenumber", "addr:city")
                if isinstance((value := tags.get(key)), str) and value.strip()
            ]
            address = ", ".join(address_parts) or None
            category = next(
                (
                    value.strip()
                    for key in ("tourism", "historic", "leisure", "place", "building")
                    if isinstance((value := tags.get(key)), str) and value.strip()
                ),
                "place",
            )
            try:
                place = LivePlace(
                    name=local_name,
                    local_name=local_name,
                    name_uk=name_uk,
                    category=category[:60],
                    address=address[:180] if address else None,
                    latitude=self._element_latitude(element),
                    longitude=self._element_longitude(element),
                )
            except ValidationError:
                continue
            places.append(place)
            if len(places) >= limit:
                break
        return places

    @staticmethod
    def _element_latitude(element: dict[str, object]) -> float | None:
        if isinstance(element.get("lat"), (int, float)) and not isinstance(
            element.get("lat"), bool
        ):
            try:
                value = float(element["lat"])
            except OverflowError:
                return None
            return value if math.isfinite(value) and -90 <= value <= 90 else None
        center = element.get("center")
        if (
            isinstance(center, dict)
            and isinstance(center.get("lat"), (int, float))
            and not isinstance(center.get("lat"), bool)
        ):
            try:
                value = float(center["lat"])
            except OverflowError:
                return None
            return value if math.isfinite(value) and -90 <= value <= 90 else None
        return None

    @staticmethod
    def _element_longitude(element: dict[str, object]) -> float | None:
        if isinstance(element.get("lon"), (int, float)) and not isinstance(
            element.get("lon"), bool
        ):
            try:
                value = float(element["lon"])
            except OverflowError:
                return None
            return value if math.isfinite(value) and -180 <= value <= 180 else None
        center = element.get("center")
        if (
            isinstance(center, dict)
            and isinstance(center.get("lon"), (int, float))
            and not isinstance(center.get("lon"), bool)
        ):
            try:
                value = float(center["lon"])
            except OverflowError:
                return None
            return value if math.isfinite(value) and -180 <= value <= 180 else None
        return None
