import asyncio
from datetime import date, timedelta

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
