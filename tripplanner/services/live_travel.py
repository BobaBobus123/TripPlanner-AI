import asyncio
import math
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from pydantic import ValidationError

from tripplanner.models import (
    ClimateSummary,
    CurrencyConversion,
    LivePlace,
    LiveTravelInfo,
    PlanRequest,
    WeatherDay,
)
from tripplanner.services.city_guides import (
    city_guide_location,
    city_guide_places,
)


class LiveTravelService:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport

    async def search_destinations(self, query: str) -> list[str]:
        query = query.strip()
        if not 2 <= len(query) <= 100:
            raise ValueError("Destination search query must contain 2 to 100 characters")
        async with asyncio.timeout(2.5):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(2.0),
                transport=self._transport,
                headers={"User-Agent": "TripPlanner-AI/1.0"},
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
            async with asyncio.timeout(8.0):
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(5.0),
                    transport=self._transport,
                    headers={"User-Agent": "TripPlanner-AI/1.0"},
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
                    currency_task = self._currency_conversion(
                        client, request, location.get("country_code")
                    )
                    (
                        (weather, weather_ok),
                        climate,
                        attractions,
                        accommodations,
                        currency_result,
                    ) = await asyncio.gather(
                        weather_task,
                        climate_task,
                        attractions_task,
                        accommodations_task,
                        currency_task,
                    )
                    local_currency, currency = currency_result
        except TimeoutError:
            return LiveTravelInfo(
                attractions=guides,
                sources=["Offline guide"] if guides else [],
            )

        places = _merge_places(guides, attractions)
        sources = ["Offline guide"] if guides else []
        if weather_ok:
            sources.append("Open-Meteo")
        if attractions or accommodations:
            sources.append("OpenStreetMap")
        if climate is not None and climate.source not in sources:
            sources.append(climate.source)
        if currency is not None and currency.source not in sources:
            sources.append(currency.source)

        return LiveTravelInfo(
            latitude=latitude,
            longitude=longitude,
            country_code=location.get("country_code"),
            local_currency=local_currency,
            budget_conversion=currency,
            weather=weather,
            climate_summary=climate,
            attractions=places,
            accommodations=accommodations,
            sources=sources,
        )

    async def _geocode(
        self, client: httpx.AsyncClient, destination: str
    ) -> dict[str, Any] | None:
        try:
            result = await self._search_geocoding(client, destination, count=1)
            if not result:
                return None
            raw_latitude = result[0].get("latitude")
            raw_longitude = result[0].get("longitude")
            if (
                isinstance(raw_latitude, bool)
                or isinstance(raw_longitude, bool)
                or not isinstance(raw_latitude, (int, float))
                or not isinstance(raw_longitude, (int, float))
            ):
                return None
            latitude = float(raw_latitude)
            longitude = float(raw_longitude)
            country_code = result[0].get("country_code")
            if (
                not math.isfinite(latitude)
                or not math.isfinite(longitude)
                or not -90 <= latitude <= 90
                or not -180 <= longitude <= 180
            ):
                return None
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
        except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
            return None

    @staticmethod
    async def _search_geocoding(
        client: httpx.AsyncClient, query: str, *, count: int
    ) -> list[dict[str, Any]]:
        if not 2 <= len(query.strip()) <= 100 or not 1 <= count <= 8:
            raise ValueError("Invalid geocoding tool arguments")
        response = await client.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": query, "count": count, "language": "en", "format": "json"},
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return []
        results = payload.get("results")
        if not isinstance(results, list) or len(results) > count:
            return []
        return [result for result in results if isinstance(result, dict)]

    async def _weather(
        self,
        client: httpx.AsyncClient,
        latitude: float,
        longitude: float,
        start_date: date,
        end_date: date,
    ) -> tuple[list[WeatherDay], bool]:
        try:
            _validate_coordinates(latitude, longitude)
            if end_date < start_date:
                raise ValueError("Weather range ends before it starts")
            today = date.today()
            forecast_limit = today + timedelta(days=16)
            forecast_start = max(start_date, today)
            forecast_end = min(end_date, forecast_limit)
            if forecast_start > forecast_end:
                return [], False
            response = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": latitude,
                    "longitude": longitude,
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                    "timezone": "auto",
                    "start_date": forecast_start.isoformat(),
                    "end_date": forecast_end.isoformat(),
                },
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("daily"), dict):
                return [], False
            daily = payload["daily"]
            dates = daily.get("time")
            highs = daily.get("temperature_2m_max")
            lows = daily.get("temperature_2m_min")
            rain_chances = daily.get("precipitation_probability_max")
            weather_codes = daily.get("weather_code")
            if (
                not isinstance(dates, list)
                or len(dates) > 31
                or not all(isinstance(day, str) for day in dates)
                or len(set(dates)) != len(dates)
                or not all(
                    isinstance(values, list) and len(values) == len(dates)
                    for values in (highs, lows, rain_chances, weather_codes)
                )
            ):
                return [], False
            weather: list[WeatherDay] = []
            for index, day in enumerate(dates):
                forecast_date = date.fromisoformat(day)
                if not start_date <= forecast_date <= end_date:
                    return [], False
                weather.append(
                    WeatherDay(
                        date=day,
                        temperature_min=self._optional_float(lows, index),
                        temperature_max=self._optional_float(highs, index),
                        precipitation_probability=self._optional_int(
                            rain_chances, index
                        ),
                        weather_code=self._optional_int(weather_codes, index),
                    )
                )
            return weather, bool(weather)
        except (httpx.HTTPError, KeyError, TypeError, ValueError, ValidationError, OverflowError):
            return [], False

    async def _climate_summary(
        self,
        client: httpx.AsyncClient,
        latitude: float,
        longitude: float,
        start_date: date,
        end_date: date,
        weather_required: bool,
    ) -> ClimateSummary | None:
        try:
            _validate_coordinates(latitude, longitude)
        except ValueError:
            return None
        if (
            not weather_required
            or (
                end_date <= date.today() + timedelta(days=16)
                and start_date >= date.today()
            )
        ):
            return None
        try:
            async with asyncio.timeout(6.0):
                response = await client.get(
                    "https://archive-api.open-meteo.com/v1/archive",
                    params={
                        "latitude": latitude,
                        "longitude": longitude,
                        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
                        "timezone": "auto",
                        "start_date": "1991-01-01",
                        "end_date": "2020-12-31",
                    },
                )
                response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("daily"), dict):
                return None
            daily = payload["daily"]
            dates = daily.get("time")
            maximums = daily.get("temperature_2m_max")
            minimums = daily.get("temperature_2m_min")
            precipitation = daily.get("precipitation_sum")
            if not all(isinstance(values, list) for values in (dates, maximums, minimums, precipitation)):
                return None

            target_dates = {
                (start_date + timedelta(days=offset)).strftime("%m-%d")
                for offset in range((end_date - start_date).days + 1)
            }
            samples: list[tuple[float, float, float]] = []
            for index, sample_date in enumerate(dates):
                if (
                    not isinstance(sample_date, str)
                    or sample_date[5:] not in target_dates
                    or index >= len(maximums)
                    or index >= len(minimums)
                    or index >= len(precipitation)
                ):
                    continue
                try:
                    raw_high = maximums[index]
                    raw_low = minimums[index]
                    raw_rain = precipitation[index]
                    if any(
                        isinstance(value, bool) or not isinstance(value, (int, float))
                        for value in (raw_high, raw_low, raw_rain)
                    ):
                        continue
                    high, low, rain = float(raw_high), float(raw_low), float(raw_rain)
                except (TypeError, ValueError):
                    continue
                if all(math.isfinite(value) for value in (high, low, rain)):
                    samples.append((high, low, rain))
            if not samples:
                return None

            return ClimateSummary(
                reference_period="1991-2020",
                average_temperature_min=sum(sample[1] for sample in samples) / len(samples),
                average_temperature_max=sum(sample[0] for sample in samples) / len(samples),
                average_precipitation_mm=sum(sample[2] for sample in samples) / len(samples),
                rainy_days_percent=round(
                    100 * sum(sample[2] >= 1 for sample in samples) / len(samples)
                ),
            )
        except (TimeoutError, httpx.HTTPError, TypeError, ValueError, ValidationError):
            return None

    async def _currency_conversion(
        self,
        client: httpx.AsyncClient,
        request: PlanRequest,
        country_code: str | None,
    ) -> tuple[str | None, CurrencyConversion | None]:
        currency = await self._country_currency(client, country_code)
        if currency is None:
            return None, None
        if currency == request.currency:
            return currency, CurrencyConversion(
                from_currency=request.currency,
                to_currency=currency,
                amount=request.budget,
                rate=Decimal("1"),
                effective_date=date.today(),
                source="identity",
            )
        try:
            response = await client.get(
                "https://api.frankfurter.dev/v1/latest",
                params={"base": request.currency, "symbols": currency},
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("rates"), dict):
                return currency, None
            raw_rate = payload["rates"].get(currency)
            raw_date = payload.get("date")
            if (
                isinstance(raw_rate, bool)
                or not isinstance(raw_rate, (int, float))
                or not isinstance(raw_date, str)
            ):
                return currency, None
            rate = Decimal(str(raw_rate))
            effective_date = date.fromisoformat(raw_date)
            if not rate.is_finite() or rate <= 0 or effective_date > date.today():
                return currency, None
            conversion = CurrencyConversion(
                from_currency=request.currency,
                to_currency=currency,
                amount=(request.budget * rate).quantize(Decimal("0.01")),
                rate=rate.quantize(Decimal("0.00000001")),
                effective_date=effective_date,
            )
            return currency, conversion
        except (
            httpx.HTTPError,
            KeyError,
            TypeError,
            ValueError,
            InvalidOperation,
            ValidationError,
        ):
            return currency, None

    async def _country_currency(
        self, client: httpx.AsyncClient, country_code: str | None
    ) -> str | None:
        if country_code is None:
            return None
        known = {"CZ": "CZK", "ES": "EUR", "PL": "PLN", "UA": "UAH"}
        try:
            response = await client.get(
                f"https://restcountries.com/v3.1/alpha/{country_code}",
                params={"fields": "currencies"},
            )
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, list):
                payload = payload[0] if payload else None
            if isinstance(payload, dict) and isinstance(payload.get("currencies"), dict):
                currencies = payload["currencies"]
                currency = sorted(
                    code for code, details in currencies.items()
                    if isinstance(code, str)
                    and len(code) == 3
                    and code.isalpha()
                    and isinstance(details, dict)
                )
                if currency:
                    return currency[0].upper()
        except (httpx.HTTPError, TypeError, ValueError):
            pass
        return known.get(country_code)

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
        return await self._fetch_overpass(client, query, 16)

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
            name = tags.get("name:uk") or tags.get("name") or tags.get("int_name")
            if not isinstance(name, str) or not name.strip():
                continue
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
                    name=name.strip()[:140],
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
    def _optional_float(values: object, index: int) -> float | None:
        if not isinstance(values, list) or index >= len(values):
            return None
        value = values[index]
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Invalid numeric value from Open-Meteo")
        try:
            converted = float(value)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("Invalid numeric value from Open-Meteo") from None
        if not math.isfinite(converted):
            raise ValueError("Invalid numeric value from Open-Meteo")
        return converted

    @staticmethod
    def _optional_int(values: object, index: int) -> int | None:
        if not isinstance(values, list) or index >= len(values):
            raise ValueError("Missing numeric value from Open-Meteo")
        value = values[index]
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Invalid integer value from Open-Meteo")
        try:
            converted = float(value)
        except OverflowError:
            raise ValueError("Invalid integer value from Open-Meteo") from None
        if not math.isfinite(converted) or not converted.is_integer():
            raise ValueError("Invalid integer value from Open-Meteo")
        return int(value)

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
