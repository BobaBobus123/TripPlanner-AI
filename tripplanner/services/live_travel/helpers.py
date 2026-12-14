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
    lowered = query.casefold()
    if any(character in lowered for character in "іїєґ"):
        return "uk"
    if any("\u0400" <= character <= "\u04ff" for character in lowered):
        if any(character in lowered for character in "ыэъё"):
            return "ru"
        return "uk"
    return "en"


def _format_location_label(result: dict[str, Any]) -> str:
    parts = [
        value.strip()
        for key in ("name", "admin1", "country")
        if isinstance((value := result.get(key)), str) and value.strip()
    ]
    return ", ".join(dict.fromkeys(parts))[:160]


def _candidate_score(
    result: dict[str, Any],
    city_hint: str,
    region_hints: list[str],
    index: int,
) -> tuple[int, int]:
    feature_code = result.get("feature_code")
    feature_rank = {
        "PPLC": 5_000_000,
        "PPLA": 2_000_000,
        "PPLA2": 500_000,
        "PPLA3": 100_000,
    }.get(feature_code if isinstance(feature_code, str) else "", 0)

    raw_pop = result.get("population")
    population = (
        int(raw_pop)
        if not isinstance(raw_pop, bool)
        and isinstance(raw_pop, (int, float))
        and raw_pop > 0
        else 0
    )

    name = str(result.get("name") or "").strip().casefold()
    exact_city = 10_000_000 if city_hint and name == city_hint else 0

    hint_fields = {
        str(result.get(k) or "").strip().casefold()
        for k in ("country", "country_code", "admin1")
        if isinstance(result.get(k), str) and str(result.get(k)).strip()
    }
    hint_bonus = 0
    for hint in region_hints:
        if hint in hint_fields or any(hint in f or f in hint for f in hint_fields if len(f) >= 2):
            hint_bonus += 1_000_000_000

    return (hint_bonus + exact_city + feature_rank + population, -index)


def _rank_open_meteo_results(
    results: list[dict[str, Any]],
    destination: str = "",
) -> list[dict[str, Any]]:
    parts = [p.strip().casefold() for p in destination.split(",") if p.strip()]
    city_hint = parts[0] if parts else ""
    region_hints = parts[1:] if len(parts) > 1 else []
    populated_places = [
        (idx, item)
        for idx, item in enumerate(results)
        if not isinstance(item.get("feature_code"), str)
        or item["feature_code"].startswith("PPL")
    ]
    if not populated_places:
        return []
    ranked = sorted(
        populated_places,
        key=lambda pair: _candidate_score(pair[1], city_hint, region_hints, pair[0]),
        reverse=True,
    )
    return [item for _, item in ranked]


def _open_meteo_location(
    results: list[dict[str, Any]],
    destination: str = "",
) -> dict[str, Any] | None:
    ranked = _rank_open_meteo_results(results, destination)
    valid_candidates: list[dict[str, Any]] = []
    for result in ranked:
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
        raw_cc = result.get("country_code")
        country_code = (
            raw_cc.upper()
            if isinstance(raw_cc, str) and len(raw_cc) == 2 and raw_cc.isalpha()
            else None
        )
        label = _format_location_label(result) or destination.strip()[:160]
        valid_candidates.append(
            {
                "latitude": latitude,
                "longitude": longitude,
                "country_code": country_code,
                "resolved_location": label,
                "geocoder": "open-meteo",
            }
        )

    if not valid_candidates:
        return None

    chosen = dict(valid_candidates[0])
    has_country_hint = "," in destination
    distinct_countries = {
        cand["country_code"]
        for cand in valid_candidates[:5]
        if cand["country_code"] is not None
    }
    alternatives: list[str] = []
    seen_labels = {chosen["resolved_location"].casefold()} if chosen["resolved_location"] else set()
    for cand in valid_candidates[1:6]:
        label = cand["resolved_location"]
        if label and label.casefold() not in seen_labels:
            alternatives.append(label)
            seen_labels.add(label.casefold())
    chosen["geocoding_ambiguous"] = (not has_country_hint) and len(distinct_countries) > 1
    chosen["location_alternatives"] = alternatives[:4] if chosen["geocoding_ambiguous"] else []
    return chosen
