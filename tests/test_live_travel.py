import asyncio
from datetime import date, timedelta
from decimal import Decimal

import httpx

from tripplanner.models import PlanRequest
from tripplanner.services.live_travel import LiveTravelService


def test_destination_suggestions_remain_geocodable() -> None:
    forecast_date = (date.today() + timedelta(days=1)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "geocoding-api.open-meteo.com":
            assert request.url.params["language"] == "en"
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "Paris",
                            "admin1": "Ile-de-France",
                            "country": "France",
                            "latitude": 48.8566,
                            "longitude": 2.3522,
                        }
                    ]
                },
            )
        if request.url.host == "api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "daily": {
                        "time": [forecast_date],
                        "weather_code": [1],
                        "temperature_2m_max": [10],
                        "temperature_2m_min": [4],
                        "precipitation_probability_max": [10],
                    }
                },
            )
        assert request.url.host == "overpass-api.de"
        if "attraction" in request.content.decode():
            return httpx.Response(
                200,
                json={
                    "elements": [
                        {
                            "type": "node",
                            "lat": 48.8584,
                            "lon": 2.2945,
                            "tags": {"name": "Verified attraction", "tourism": "attraction"},
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"elements": []})

    service = LiveTravelService(httpx.MockTransport(handler))

    async def verify() -> None:
        suggestions = await service.search_destinations("Paris")
        assert suggestions == ["Paris, Ile-de-France, France"]
        request = PlanRequest(
            destination=suggestions[0],
            start_date=forecast_date,
            end_date=forecast_date,
            currency="EUR",
            budget=500,
            traveler_count=1,
        )
        info = await service.collect(request)
        assert len(info.weather) == 1
        assert [place.name for place in info.attractions] == ["Verified attraction"]
        assert "Open-Meteo" in info.sources
        assert "OpenStreetMap" in info.sources

    asyncio.run(verify())


def test_destination_suggestions_use_ukrainian_geocoding_language() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["language"] == "uk"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "name": "Київ",
                        "latitude": 50.45466,
                        "longitude": 30.5238,
                        "country": "Україна",
                    }
                ]
            },
        )

    suggestions = asyncio.run(
        LiveTravelService(httpx.MockTransport(handler)).search_destinations("Київ")
    )

    assert suggestions == ["Київ, Україна"]


def test_nominatim_resolves_landmarks_and_open_meteo_returns_weather() -> None:
    forecast_date = (date.today() + timedelta(days=1)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "Mount Fuji Airport",
                            "feature_code": "AIRP",
                            "latitude": 42.62502,
                            "longitude": -88.4501,
                            "country_code": "US",
                        }
                    ]
                },
            )
        if request.url.host == "nominatim.openstreetmap.org":
            assert request.url.params["q"] == "Eiffel Tower"
            assert request.headers["user-agent"].startswith("TripPlanner-AI/")
            return httpx.Response(
                200,
                json=[
                    {
                        "lat": "48.8582599",
                        "lon": "2.2945006",
                        "address": {"country_code": "fr"},
                    }
                ],
            )
        if request.url.host == "api.open-meteo.com":
            assert request.url.params["latitude"] == "48.8582599"
            assert request.url.params["longitude"] == "2.2945006"
            return httpx.Response(
                200,
                json={
                    "daily": {
                        "time": [forecast_date],
                        "weather_code": [1],
                        "temperature_2m_max": [12],
                        "temperature_2m_min": [7],
                        "precipitation_probability_max": [10],
                    }
                },
            )
        return httpx.Response(200, json={"elements": []})

    info = asyncio.run(
        LiveTravelService(httpx.MockTransport(handler)).collect(
            PlanRequest(
                destination="Eiffel Tower",
                start_date=forecast_date,
                end_date=forecast_date,
                currency="EUR",
                budget=500,
                traveler_count=1,
            )
        )
    )

    assert info.latitude == 48.8582599
    assert info.longitude == 2.2945006
    assert [day.date.isoformat() for day in info.weather] == [forecast_date]
    assert "Open-Meteo" in info.sources
    assert "© OpenStreetMap contributors (Nominatim)" in info.sources


def test_coordinate_destination_skips_geocoding() -> None:
    forecast_date = (date.today() + timedelta(days=1)).isoformat()
    hosts: set[str] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.add(request.url.host)
        if request.url.host == "api.open-meteo.com":
            assert request.url.params["latitude"] == "48.8583"
            assert request.url.params["longitude"] == "2.2945"
            return httpx.Response(
                200,
                json={
                    "daily": {
                        "time": [forecast_date],
                        "weather_code": [1],
                        "temperature_2m_max": [12],
                        "temperature_2m_min": [7],
                        "precipitation_probability_max": [10],
                    }
                },
            )
        return httpx.Response(200, json={"elements": []})

    info = asyncio.run(
        LiveTravelService(httpx.MockTransport(handler)).collect(
            PlanRequest(
                destination="48.8583, 2.2945",
                start_date=forecast_date,
                end_date=forecast_date,
                currency="EUR",
                budget=500,
                traveler_count=1,
            )
        )
    )

    assert info.latitude == 48.8583
    assert info.longitude == 2.2945
    assert [day.date.isoformat() for day in info.weather] == [forecast_date]
    assert "geocoding-api.open-meteo.com" not in hosts
    assert "nominatim.openstreetmap.org" not in hosts


def test_out_of_range_coordinate_destination_is_not_used_for_weather() -> None:
    hosts: set[str] = set()

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.add(request.url.host)
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(200, json={"results": []})
        if request.url.host == "nominatim.openstreetmap.org":
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"elements": []})

    info = asyncio.run(
        LiveTravelService(httpx.MockTransport(handler)).collect(
            PlanRequest(
                destination="91, 0",
                start_date=date.today() + timedelta(days=1),
                end_date=date.today() + timedelta(days=1),
                currency="EUR",
                budget=500,
                traveler_count=1,
            )
        )
    )

    assert info.weather == []
    assert "api.open-meteo.com" not in hosts


def test_currency_conversion_uses_country_currency_and_reference_rate() -> None:
    forecast_date = (date.today() + timedelta(days=1)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "latitude": 50.06,
                            "longitude": 19.94,
                            "country_code": "PL",
                        }
                    ]
                },
            )
        if request.url.host == "api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "daily": {
                        "time": [forecast_date],
                        "weather_code": [1],
                        "temperature_2m_max": [10],
                        "temperature_2m_min": [4],
                        "precipitation_probability_max": [10],
                    }
                },
            )
        if request.url.host == "restcountries.com":
            return httpx.Response(200, json={"currencies": {"PLN": {"name": "zloty"}}})
        if request.url.host == "api.frankfurter.dev":
            assert request.url.params["base"] == "EUR"
            assert request.url.params["symbols"] == "PLN"
            return httpx.Response(
                200,
                json={"date": date.today().isoformat(), "rates": {"PLN": 4.3}},
            )
        return httpx.Response(200, json={"elements": []})

    service = LiveTravelService(httpx.MockTransport(handler))
    payload = PlanRequest(
        destination="Krakow",
        start_date=forecast_date,
        end_date=forecast_date,
        currency="EUR",
        budget=100,
        traveler_count=1,
    )

    info = asyncio.run(service.collect(payload))

    assert info.country_code == "PL"
    assert info.local_currency == "PLN"
    assert info.budget_conversion is not None
    assert info.budget_conversion.amount == 430
    assert info.budget_conversion.rate == Decimal("4.30000000")
    assert info.budget_conversion.source == "Frankfurter"


def test_offline_city_guide_survives_geocoding_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(503)

    service = LiveTravelService(httpx.MockTransport(handler))
    payload = PlanRequest(
        destination="Прага",
        start_date="2027-05-10",
        end_date="2027-05-10",
        currency="CZK",
        budget=1000,
        traveler_count=1,
    )

    info = asyncio.run(service.collect(payload))

    assert "Offline guide" in info.sources
    assert any(place.name == "Вишеград" for place in info.attractions)


def test_offline_city_coordinates_allow_daily_weather_when_geocoding_fails() -> None:
    trip_start = date.today() + timedelta(days=1)
    trip_end = trip_start + timedelta(days=2)
    dates = [
        (trip_start + timedelta(days=offset)).isoformat()
        for offset in range(3)
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(503)
        if request.url.host == "api.open-meteo.com":
            assert request.url.params["latitude"] == "49.8397"
            assert request.url.params["longitude"] == "24.0297"
            return httpx.Response(
                200,
                json={
                    "daily": {
                        "time": dates,
                        "weather_code": [1, 3, 61],
                        "temperature_2m_max": [4, 5, 6],
                        "temperature_2m_min": [-1, 0, 1],
                        "precipitation_probability_max": [0, 10, 70],
                    }
                },
            )
        return httpx.Response(503)

    info = asyncio.run(
        LiveTravelService(httpx.MockTransport(handler)).collect(
            PlanRequest(
                destination="Львів",
                start_date=trip_start,
                end_date=trip_end,
                currency="UAH",
                budget=12000,
                traveler_count=2,
            )
        )
    )

    assert [day.date.isoformat() for day in info.weather] == dates
    assert info.latitude == 49.8397
    assert info.longitude == 24.0297
    assert "Open-Meteo" in info.sources


def test_invalid_weather_data_uses_offline_fallback() -> None:
    forecast_date = (date.today() + timedelta(days=1)).isoformat()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(
                200,
                json={"results": [{"latitude": 50.06, "longitude": 19.94}]},
            )
        if request.url.host == "api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "daily": {
                        "time": [forecast_date],
                        "weather_code": [1],
                        "temperature_2m_max": [100],
                        "temperature_2m_min": [4],
                        "precipitation_probability_max": [10],
                    }
                },
            )
        return httpx.Response(200, json={"elements": []})

    info = asyncio.run(
        LiveTravelService(httpx.MockTransport(handler)).collect(
            PlanRequest(
                destination="Krakow",
                start_date=forecast_date,
                end_date=forecast_date,
                currency="PLN",
                budget=1000,
                traveler_count=1,
            )
        )
    )

    assert info.weather == []
    assert "Open-Meteo" not in info.sources


def test_climate_summary_is_separate_from_long_range_forecast() -> None:
    trip_start = date.today() + timedelta(days=20)
    sample_dates = [
        f"{year}-{trip_start.month:02}-{trip_start.day:02}"
        for year in range(1991, 2021)
        if not (
            trip_start.month == 2
            and trip_start.day == 29
            and year % 4 != 0
        )
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(
                200,
                json={"results": [{"latitude": 50.06, "longitude": 19.94}]},
            )
        if request.url.host == "archive-api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "daily": {
                        "time": sample_dates,
                        "temperature_2m_max": [20] * len(sample_dates),
                        "temperature_2m_min": [10] * len(sample_dates),
                        "precipitation_sum": [0] * len(sample_dates),
                    }
                },
            )
        return httpx.Response(200, json={"elements": []})

    service = LiveTravelService(httpx.MockTransport(handler))
    payload = PlanRequest(
        destination="Krakow",
        start_date=trip_start,
        end_date=trip_start,
        currency="PLN",
        budget=1000,
        traveler_count=1,
        weather_required=True,
    )

    info = asyncio.run(service.collect(payload))

    assert info.weather == []
    assert info.climate_summary is not None
    assert info.climate_summary.reference_period == "1991-2020"
    assert info.climate_summary.average_temperature_min == 10
    assert info.climate_summary.average_temperature_max == 20
