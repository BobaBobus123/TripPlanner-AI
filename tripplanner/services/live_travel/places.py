import math
from typing import Any

import httpx
from pydantic import ValidationError

from tripplanner.models import LivePlace
from tripplanner.services.live_travel.helpers import (
    _valid_coordinates,
    _validate_coordinates,
)


_WIKI_NON_POI_MARKERS = (
    "arrondissement",
    "administrative division",
    "commune in",
    "department of",
    "municipality",
    "oblast",
    "raion",
    "county",
    "province",
    "diocese",
    "archdiocese",
    "electoral district",
    "siege of",
    "battle of",
    "treaty of",
    "attack",
    "shooting",
    "murder",
    "massacre",
    "election",
    "disaster",
    "protest",
    "tramway",
    "tram network",
    "tram line",
    "metro line",
    "subway line",
    "railway line",
    "railway network",
    "bus network",
    "airport",
    "football club",
    "list of",
    "history of",
    "demographics of",
    "битва",
    "облога",
    "трамвай",
    "тролейбус",
    "міська рада",
    "область",
    "район",
)


def _classify_wiki_category(title: str, description: str) -> str:
    combined = f"{title} {description}".casefold()
    if any(k in combined for k in ("museum", "gallery", "exhibition", "kunsthalle", "louvre", "музей", "галере")):
        return "museum"
    if any(k in combined for k in ("park", "garden", "botanical", "zoo", "arboretum", "jardin", "парк", "сад", "ботаніч", "зоопарк")):
        return "park"
    if any(
        k in combined
        for k in (
            "castle", "palace", "fortress", "citadel", "monument", "memorial",
            "cathedral", "basilica", "church", "abbey", "synagogue", "mosque",
            "historic", "square", "plaza", "tower", "gate", "bridge",
            "замок", "палац", "фортец", "пам'ятник", "меморіал", "собор", "церкв", "історич", "площа", "міст",
        )
    ):
        return "historic"
    if any(k in combined for k in ("theater", "theatre", "opera", "concert hall", "architecture", "building", "villa", "театр", "опер", "архітектур", "альтанка")):
        return "architecture"
    if any(k in combined for k in ("market", "hall", "bazaar", "cafe", "café", "restaurant", "bakery", "brewery", "ринок", "базар", "кафе", "ресторан")):
        return "food"
    if any(k in combined for k in ("district", "quarter", "neighbourhood", "neighborhood", "old town")):
        return "district"
    return "attraction"


class PlacesClient:
    """Fetches tourist POIs and accommodations from Overpass with filtered Wikipedia fallback."""

    def __init__(self, *, allow_wikipedia_fallback: bool = True) -> None:
        self._allow_wikipedia_fallback = allow_wikipedia_fallback

    async def get_attractions(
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
        if not places and self._allow_wikipedia_fallback:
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
                    "gslimit": 24,
                    "format": "json",
                },
                timeout=4.0,
            )
            response.raise_for_status()
            payload = response.json()
            items = payload.get("query", {}).get("geosearch", []) if isinstance(payload, dict) else []
            raw_candidates: list[dict[str, Any]] = [item for item in items if isinstance(item, dict)]
            page_ids = [
                str(item["pageid"])
                for item in raw_candidates
                if isinstance(item.get("pageid"), int)
            ][:24]
            descriptions = await self._fetch_wiki_descriptions(client, page_ids)

            places: list[LivePlace] = []
            seen: set[str] = set()
            for item in raw_candidates:
                title = item.get("title")
                lat = item.get("lat")
                lon = item.get("lon")
                if not isinstance(title, str) or len(title.strip()) < 2:
                    continue
                clean_title = title.strip()[:140]
                page_id = item.get("pageid")
                desc = descriptions.get(page_id, "") if isinstance(page_id, int) else ""
                combined_lower = f"{clean_title} {desc}".casefold()
                if (
                    clean_title[:4].isdigit()
                    or any(noise in combined_lower for noise in _WIKI_NON_POI_MARKERS)
                    or clean_title.casefold() in seen
                ):
                    continue
                seen.add(clean_title.casefold())
                places.append(
                    LivePlace(
                        name=clean_title,
                        local_name=clean_title,
                        category=_classify_wiki_category(clean_title, desc),
                        latitude=float(lat) if isinstance(lat, (int, float)) and not isinstance(lat, bool) else None,
                        longitude=float(lon) if isinstance(lon, (int, float)) and not isinstance(lon, bool) else None,
                        source="Wikipedia",
                    )
                )
                if len(places) >= 16:
                    break
            return places
        except (httpx.HTTPError, TypeError, ValueError, ValidationError):
            return []

    @staticmethod
    async def _fetch_wiki_descriptions(
        client: httpx.AsyncClient, page_ids: list[str]
    ) -> dict[int, str]:
        if not page_ids:
            return {}
        try:
            response = await client.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "prop": "description",
                    "pageids": "|".join(page_ids),
                    "format": "json",
                },
                timeout=3.0,
            )
            response.raise_for_status()
            pages = response.json().get("query", {}).get("pages", {})
            if not isinstance(pages, dict):
                return {}
            out: dict[int, str] = {}
            for key, page in pages.items():
                if not isinstance(page, dict):
                    continue
                desc = page.get("description")
                if isinstance(desc, str) and desc.strip():
                    try:
                        out[int(key)] = desc.strip()
                    except ValueError:
                        continue
            return out
        except (httpx.HTTPError, TypeError, ValueError):
            return {}

    async def get_accommodations(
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
