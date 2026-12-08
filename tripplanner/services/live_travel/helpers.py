import math
import re
from typing import Any
from urllib.parse import urlsplit

from tripplanner.models import LivePlace


def _is_safe_https_url(value: object) -> bool:
    if not isinstance(value, str) or len(value) > 500:
        return False
    parsed = urlsplit(value)
    return parsed.scheme == "https" and bool(parsed.hostname)


def _merge_places(guides: list[LivePlace], live_places: list[LivePlace]) -> list[LivePlace]:
    merged: list[LivePlace] = []
    seen: set[str] = set()
    for place in (*live_places, *guides):
        key = place.name.casefold()
        if key in seen:
            continue
        seen.add(key)
        merged.append(place)
    return merged[:20]


def _validate_coordinates(latitude: float, longitude: float) -> None:
    if (
        isinstance(latitude, bool)
        or isinstance(longitude, bool)
        or not isinstance(latitude, (int, float))
        or not isinstance(longitude, (int, float))
    ):
        raise ValueError("Invalid latitude or longitude")
    try:
        numeric_latitude = float(latitude)
        numeric_longitude = float(longitude)
    except OverflowError:
        raise ValueError("Invalid latitude or longitude") from None
    if (
        not math.isfinite(numeric_latitude)
        or not math.isfinite(numeric_longitude)
        or not -90 <= numeric_latitude <= 90
        or not -180 <= numeric_longitude <= 180
    ):
        raise ValueError("Invalid latitude or longitude")


def _valid_coordinates(latitude: float, longitude: float) -> bool:
    try:
        _validate_coordinates(latitude, longitude)
    except ValueError:
        return False
    return True


def _coordinates_from_query(destination: str) -> tuple[float, float] | None:
    match = re.fullmatch(
        r"\s*([+-]?\d{1,2}(?:\.\d+)?)\s*[,;]\s*"
        r"([+-]?\d{1,3}(?:\.\d+)?)\s*",
        destination,
    )
    if match is None:
        return None
    latitude, longitude = float(match.group(1)), float(match.group(2))
    if not _valid_coordinates(latitude, longitude):
        return None
    return latitude, longitude


def _geocoding_language(query: str) -> str:
    if any(character in query.casefold() for character in "іїєґ"):
        return "uk"
    if any("\u0400" <= character <= "\u04ff" for character in query):
        return "ru"
    return "en"


def _open_meteo_location(
    results: list[dict[str, Any]],
) -> dict[str, Any] | None:
    for result in results:
        feature_code = result.get("feature_code")
        if isinstance(feature_code, str) and not feature_code.startswith("PPL"):
            continue
        raw_latitude = result.get("latitude")
        raw_longitude = result.get("longitude")
        if (
            isinstance(raw_latitude, bool)
            or isinstance(raw_longitude, bool)
            or not isinstance(raw_latitude, (int, float))
            or not isinstance(raw_longitude, (int, float))
        ):
            continue
        try:
            latitude, longitude = float(raw_latitude), float(raw_longitude)
        except OverflowError:
            continue
        if not _valid_coordinates(latitude, longitude):
            continue
        country_code = result.get("country_code")
        return {
            "latitude": latitude,
            "longitude": longitude,
            "country_code": (
                country_code.upper()
                if isinstance(country_code, str)
                and len(country_code) == 2
                and country_code.isalpha()
                else None
            ),
        }
    return None
