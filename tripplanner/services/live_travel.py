import asyncio
import math
import re
import time
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote, urlsplit

import httpx
from pydantic import ValidationError

from tripplanner.models import (
    CitySummary,
    ClimateSummary,
    CountryGuide,
    CurrencyConversion,
    LivePlace,
    LiveTravelInfo,
    PlanRequest,
    PublicHoliday,
    WalkingEstimate,
    WeatherDay,
)
from tripplanner.services.city_guides import (
    city_guide_location,
    city_guide_places,
)


class LiveTravelService:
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

    async def _geocode(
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
            }

        try:
            results = await self._search_geocoding(
                client, destination, count=8
            )
        except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
            results = []

        location = _open_meteo_location(results)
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
            "geocoder": "nominatim",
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
                    "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset,uv_index_max",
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
            sunrises = daily.get("sunrise")
            sunsets = daily.get("sunset")
            uv_indices = daily.get("uv_index_max")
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
                        sunrise=self._optional_hhmm(sunrises, index),
                        sunset=self._optional_hhmm(sunsets, index),
                        uv_index_max=self._optional_uv(uv_indices, index),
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
        currency: str | None,
    ) -> CurrencyConversion | None:
        if currency is None:
            return None
        if currency == request.currency:
            return CurrencyConversion(
                from_currency=request.currency,
                to_currency=currency,
                amount=request.budget,
                rate=Decimal("1"),
                effective_date=date.today(),
                source="identity",
            )
        if "UAH" in {request.currency, currency}:
            nbu = await self._nbu_conversion(client, request, currency)
            if nbu is not None:
                return nbu
        try:
            response = await client.get(
                "https://api.frankfurter.dev/v1/latest",
                params={"base": request.currency, "symbols": currency},
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(payload.get("rates"), dict):
                return None
            raw_rate = payload["rates"].get(currency)
            raw_date = payload.get("date")
            if (
                isinstance(raw_rate, bool)
                or not isinstance(raw_rate, (int, float))
                or not isinstance(raw_date, str)
            ):
                return None
            rate = Decimal(str(raw_rate))
            effective_date = date.fromisoformat(raw_date)
            if not rate.is_finite() or rate <= 0 or effective_date > date.today():
                return None
            return CurrencyConversion(
                from_currency=request.currency,
                to_currency=currency,
                amount=(request.budget * rate).quantize(Decimal("0.01")),
                rate=rate.quantize(Decimal("0.00000001")),
                effective_date=effective_date,
            )
        except (
            httpx.HTTPError,
            KeyError,
            TypeError,
            ValueError,
            InvalidOperation,
            ValidationError,
        ):
            return None

    async def _nbu_conversion(
        self,
        client: httpx.AsyncClient,
        request: PlanRequest,
        target_currency: str,
    ) -> CurrencyConversion | None:
        try:
            response = await client.get(
                "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange",
                params={"json": ""},
            )
            response.raise_for_status()
            rows = response.json()
            if not isinstance(rows, list):
                return None
            uah_per_code: dict[str, Decimal] = {"UAH": Decimal("1")}
            effective_date: date | None = None
            for row in rows:
                if not isinstance(row, dict):
                    continue
                code = row.get("cc")
                raw_rate = row.get("rate")
                raw_ex_date = row.get("exchangedate")
                if (
                    isinstance(code, str)
                    and len(code) == 3
                    and not isinstance(raw_rate, bool)
                    and isinstance(raw_rate, (int, float))
                    and raw_rate > 0
                ):
                    uah_per_code[code.upper()] = Decimal(str(raw_rate))
                    if effective_date is None and isinstance(raw_ex_date, str):
                        try:
                            effective_date = datetime.strptime(
                                raw_ex_date, "%d.%m.%Y"
                            ).date()
                        except ValueError:
                            pass
            from_uah = uah_per_code.get(request.currency)
            to_uah = uah_per_code.get(target_currency)
            if from_uah is None or to_uah is None or to_uah <= 0:
                return None
            rate = from_uah / to_uah
            if not rate.is_finite() or rate <= 0:
                return None
            return CurrencyConversion(
                from_currency=request.currency,
                to_currency=target_currency,
                amount=(request.budget * rate).quantize(Decimal("0.01")),
                rate=rate.quantize(Decimal("0.00000001")),
                effective_date=effective_date or date.today(),
                source="NBU",
            )
        except (
            httpx.HTTPError,
            TypeError,
            ValueError,
            InvalidOperation,
            ValidationError,
        ):
            return None

    async def _country_details(
        self, client: httpx.AsyncClient, country_code: str | None
    ) -> tuple[str | None, CountryGuide | None]:
        if country_code is None:
            return None, None
        known = {"CZ": "CZK", "ES": "EUR", "PL": "PLN", "UA": "UAH"}
        currency: str | None = None
        guide: CountryGuide | None = None
        try:
            response = await client.get(
                f"https://restcountries.com/v3.1/alpha/{country_code}",
                params={"fields": "currencies,name,languages,timezones,idd,car"},
            )
            response.raise_for_status()
            payload = response.json()
            if isinstance(payload, list):
                payload = payload[0] if payload else None
            if isinstance(payload, dict):
                if isinstance(payload.get("currencies"), dict):
                    currencies = payload["currencies"]
                    sorted_codes = sorted(
                        code for code, details in currencies.items()
                        if isinstance(code, str)
                        and len(code) == 3
                        and code.isalpha()
                        and isinstance(details, dict)
                    )
                    if sorted_codes:
                        currency = sorted_codes[0].upper()
                guide = self._parse_country_guide(payload)
        except (httpx.HTTPError, TypeError, ValueError, ValidationError):
            pass
        return currency or known.get(country_code), guide

    @staticmethod
    def _parse_country_guide(payload: dict[str, Any]) -> CountryGuide | None:
        name_block = payload.get("name")
        common_name = (
            name_block.get("common").strip()[:120]
            if isinstance(name_block, dict)
            and isinstance(name_block.get("common"), str)
            and name_block.get("common").strip()
            else None
        )
        raw_langs = payload.get("languages")
        languages = (
            [
                str(val).strip()
                for val in raw_langs.values()
                if isinstance(val, str) and val.strip()
            ][:8]
            if isinstance(raw_langs, dict)
            else []
        )
        raw_tz = payload.get("timezones")
        timezones = (
            [
                tz.strip()
                for tz in raw_tz
                if isinstance(tz, str) and tz.strip()
            ][:8]
            if isinstance(raw_tz, list)
            else []
        )
        idd = payload.get("idd")
        calling_code = None
        if isinstance(idd, dict) and isinstance(idd.get("root"), str):
            root = idd["root"].strip()
            suffixes = idd.get("suffixes")
            first_suffix = (
                str(suffixes[0]).strip()
                if isinstance(suffixes, list) and suffixes and len(suffixes) == 1
                else ""
            )
            if root:
                calling_code = f"{root}{first_suffix}"[:20]
        car = payload.get("car")
        side = (
            car.get("side")
            if isinstance(car, dict) and car.get("side") in {"left", "right"}
            else None
        )
        if not any([common_name, languages, timezones, calling_code, side]):
            return None
        return CountryGuide(
            name=common_name,
            languages=languages,
            timezones=timezones,
            calling_code=calling_code,
            driving_side=side,
        )

    async def _public_holidays(
        self,
        client: httpx.AsyncClient,
        country_code: str | None,
        start_date: date,
        end_date: date,
    ) -> list[PublicHoliday]:
        if not country_code:
            return []
        years = sorted({start_date.year, end_date.year})
        holidays: list[PublicHoliday] = []
        seen: set[tuple[date, str]] = set()
        for year in years:
            try:
                response = await client.get(
                    f"https://date.nager.at/api/v3/PublicHolidays/{year}/{country_code}",
                    timeout=3.0,
                )
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                items = response.json()
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    raw_date = item.get("date")
                    local_name = item.get("localName")
                    name = item.get("name")
                    if not all(
                        isinstance(val, str) and val.strip()
                        for val in (raw_date, local_name, name)
                    ):
                        continue
                    holiday_date = date.fromisoformat(raw_date)
                    if not start_date <= holiday_date <= end_date:
                        continue
                    key = (holiday_date, local_name.strip())
                    if key in seen:
                        continue
                    seen.add(key)
                    holidays.append(
                        PublicHoliday(
                            date=holiday_date,
                            local_name=local_name.strip()[:140],
                            name=name.strip()[:140],
                        )
                    )
            except (httpx.HTTPError, TypeError, ValueError, ValidationError):
                continue
        return holidays[:10]

    async def _city_summary(
        self, client: httpx.AsyncClient, destination: str
    ) -> CitySummary | None:
        if _coordinates_from_query(destination) is not None:
            return None
        city_name = destination.split(",")[0].strip()
        if len(city_name) < 2:
            return None
        primary_lang = _geocoding_language(city_name)
        langs = ["uk", "en"] if primary_lang in {"uk", "ru"} else ["en"]
        for lang in langs:
            try:
                encoded = quote(city_name.replace(" ", "_"), safe="")
                response = await client.get(
                    f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{encoded}",
                    timeout=3.0,
                )
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    continue
                if payload.get("type") == "disambiguation":
                    continue
                title = payload.get("title")
                extract = payload.get("extract")
                if (
                    not isinstance(title, str)
                    or not title.strip()
                    or not isinstance(extract, str)
                    or len(extract.strip()) < 30
                ):
                    continue
                thumb = payload.get("thumbnail")
                image_url = (
                    thumb.get("source")
                    if isinstance(thumb, dict)
                    and _is_safe_https_url(thumb.get("source"))
                    else None
                )
                desktop = (
                    payload.get("content_urls", {}).get("desktop")
                    if isinstance(payload.get("content_urls"), dict)
                    else None
                )
                page_url = (
                    desktop.get("page")
                    if isinstance(desktop, dict)
                    and _is_safe_https_url(desktop.get("page"))
                    else None
                )
                trimmed_extract = extract.strip()
                if len(trimmed_extract) > 480:
                    trimmed_extract = trimmed_extract[:477].rsplit(" ", 1)[0] + "…"
                return CitySummary(
                    title=title.strip()[:140],
                    extract=trimmed_extract,
                    image_url=image_url,
                    page_url=page_url,
                )
            except (httpx.HTTPError, TypeError, ValueError, ValidationError):
                continue
        return None

    async def _walking_estimate(
        self, client: httpx.AsyncClient, places: list[LivePlace]
    ) -> WalkingEstimate | None:
        stops = [
            place
            for place in places
            if place.latitude is not None
            and place.longitude is not None
            and _valid_coordinates(place.latitude, place.longitude)
        ][:5]
        if len(stops) < 2:
            return None
        coords = ";".join(
            f"{place.longitude:.6f},{place.latitude:.6f}" for place in stops
        )
        try:
            response = await client.get(
                f"https://router.project-osrm.org/route/v1/foot/{coords}",
                params={"overview": "false"},
                timeout=3.0,
            )
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                return None
            routes = payload.get("routes")
            if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
                return None
            distance = routes[0].get("distance")
            duration = routes[0].get("duration")
            if (
                isinstance(distance, bool)
                or isinstance(duration, bool)
                or not isinstance(distance, (int, float))
                or not isinstance(duration, (int, float))
                or distance < 0
                or duration < 0
            ):
                return None
            return WalkingEstimate(
                distance_meters=int(round(distance)),
                duration_seconds=int(round(duration)),
                stops=len(stops),
            )
        except (httpx.HTTPError, TypeError, ValueError, ValidationError):
            return None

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
    def _optional_hhmm(values: object, index: int) -> str | None:
        if not isinstance(values, list) or index >= len(values):
            return None
        value = values[index]
        if not isinstance(value, str):
            return None
        match = re.search(r"(\d{2}:\d{2})", value)
        return match.group(1) if match else None

    @staticmethod
    def _optional_uv(values: object, index: int) -> float | None:
        if not isinstance(values, list) or index >= len(values):
            return None
        value = values[index]
        if value is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        converted = float(value)
        return round(converted, 1) if math.isfinite(converted) and 0 <= converted <= 25 else None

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
