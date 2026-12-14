import logging
import math
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from tripplanner.models import (
    CitySummary,
    CountryGuide,
    CurrencyConversion,
    LivePlace,
    PlanRequest,
    PublicHoliday,
    WalkingEstimate,
)
from tripplanner.services.live_travel.helpers import (
    _coordinates_from_query,
    _geocoding_language,
    _is_safe_https_url,
    _valid_coordinates,
    _validate_coordinates,
)

logger = logging.getLogger("tripplanner.live_travel")


class EnrichmentClient:
    """Collects currency rates, country metadata, public holidays, city overview, and walking estimate."""

    async def get_currency_conversion(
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
                            logger.debug("Skipping unparseable NBU exchange date")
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

    async def get_country_details(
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
        except (httpx.HTTPError, TypeError, ValueError, ValidationError) as exc:
            logger.debug("Country details lookup skipped: %s", type(exc).__name__)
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

    async def get_public_holidays(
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

    async def get_city_summary(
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

    async def get_walking_estimate(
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
