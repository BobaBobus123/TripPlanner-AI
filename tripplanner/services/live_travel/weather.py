import asyncio
import math
import re
from datetime import date, timedelta
from typing import Any

import httpx
from pydantic import ValidationError

from tripplanner.models import ClimateSummary, WeatherDay
from tripplanner.services.live_travel.helpers import _validate_coordinates


class WeatherClient:
    """Fetches daily weather forecasts and historical climate summaries from Open-Meteo."""

    async def get_weather(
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

    async def get_climate_summary(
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
