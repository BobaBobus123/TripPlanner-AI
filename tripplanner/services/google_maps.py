import asyncio
import re
from urllib.parse import urlencode, urlsplit

import httpx
from pydantic import SecretStr

from tripplanner.models import GoogleMapsInfo, GooglePlace, GoogleWalkingRoute

PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
PLACES_FIELD_MASK = (
    "places.id,places.displayName,places.formattedAddress,"
    "places.location,places.googleMapsUri"
)
ROUTES_FIELD_MASK = (
    "routes.distanceMeters,routes.duration,"
    "routes.optimizedIntermediateWaypointIndex"
)
GOOGLE_MAPS_HOSTS = {"google.com", "www.google.com", "maps.google.com"}


class GoogleMapsService:
    def __init__(
        self,
        api_key: SecretStr | None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._transport = transport

    @property
    def is_configured(self) -> bool:
        return bool(
            self._api_key and self._api_key.get_secret_value().strip()
        )

    async def find_places_and_walking_route(self, destination: str) -> GoogleMapsInfo:
        if not self.is_configured or self._api_key is None:
            raise ValueError("Google Maps API key is not configured")

        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self._api_key.get_secret_value(),
        }
        async with asyncio.timeout(10):
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(5.0),
                transport=self._transport,
                headers=headers,
            ) as client:
                places_response = await client.post(
                    PLACES_URL,
                    headers={"X-Goog-FieldMask": PLACES_FIELD_MASK},
                    json={
                        "textQuery": f"popular tourist attractions in {destination}",
                        "languageCode": "uk",
                        "maxResultCount": 5,
                    },
                )
                places_response.raise_for_status()
                places = self._parse_places(places_response.json())
                stops = [
                    place for place in places
                    if -90 <= place.latitude <= 90 and -180 <= place.longitude <= 180
                ]
                walking_route = None
                if len(stops) >= 2:
                    route_response = await client.post(
                        ROUTES_URL,
                        headers={"X-Goog-FieldMask": ROUTES_FIELD_MASK},
                        json=self._route_request(stops),
                    )
                    route_response.raise_for_status()
                    walking_route = self._parse_route(route_response.json(), stops)

        return GoogleMapsInfo(places=places, walking_route=walking_route)

    @staticmethod
    def _parse_places(payload: object) -> list[GooglePlace]:
        if not isinstance(payload, dict):
            raise ValueError("Invalid Google Places response")
        raw_places = payload.get("places", [])
        if not isinstance(raw_places, list):
            raise ValueError("Invalid Google Places response")

        places: list[GooglePlace] = []
        for raw_place in raw_places[:5]:
            if not isinstance(raw_place, dict):
                continue
            display_name = raw_place.get("displayName")
            location = raw_place.get("location")
            if not isinstance(display_name, dict) or not isinstance(location, dict):
                continue
            place_id = raw_place.get("id")
            name = display_name.get("text")
            latitude = location.get("latitude")
            longitude = location.get("longitude")
            maps_uri = raw_place.get("googleMapsUri")
            if (
                not isinstance(place_id, str)
                or not place_id
                or not isinstance(name, str)
                or not name
                or not isinstance(latitude, (int, float))
                or not isinstance(longitude, (int, float))
                or not isinstance(maps_uri, str)
                or not GoogleMapsService._is_google_maps_uri(maps_uri)
            ):
                continue
            address = raw_place.get("formattedAddress")
            places.append(
                GooglePlace(
                    place_id=place_id,
                    name=name,
                    address=address if isinstance(address, str) else None,
                    latitude=float(latitude),
                    longitude=float(longitude),
                    maps_uri=maps_uri,
                )
            )
        return places

    @staticmethod
    def _route_request(stops: list[GooglePlace]) -> dict[str, object]:
        def waypoint(place: GooglePlace) -> dict[str, object]:
            return {
                "location": {
                    "latLng": {
                        "latitude": place.latitude,
                        "longitude": place.longitude,
                    }
                }
            }

        request: dict[str, object] = {
            "origin": waypoint(stops[0]),
            "destination": waypoint(stops[-1]),
            "travelMode": "WALK",
            "languageCode": "uk",
            "units": "METRIC",
        }
        if len(stops) > 2:
            request["intermediates"] = [waypoint(place) for place in stops[1:-1]]
            request["optimizeWaypointOrder"] = True
        return request

    @staticmethod
    def _parse_route(
        payload: object, stops: list[GooglePlace]
    ) -> GoogleWalkingRoute | None:
        if not isinstance(payload, dict):
            raise ValueError("Invalid Google Routes response")
        routes = payload.get("routes", [])
        if not isinstance(routes, list) or not routes:
            return None
        route = routes[0]
        if not isinstance(route, dict):
            raise ValueError("Invalid Google Routes response")
        distance = route.get("distanceMeters")
        duration = route.get("duration")
        duration_match = (
            re.fullmatch(r"(\d+(?:\.\d+)?)s", duration)
            if isinstance(duration, str)
            else None
        )
        if not isinstance(distance, int) or duration_match is None:
            raise ValueError("Invalid Google Routes response")

        intermediate_indices = route.get("optimizedIntermediateWaypointIndex")
        if len(stops) > 2:
            expected_indices = set(range(len(stops) - 2))
            if (
                not isinstance(intermediate_indices, list)
                or any(not isinstance(index, int) for index in intermediate_indices)
                or set(intermediate_indices) != expected_indices
                or len(intermediate_indices) != len(expected_indices)
            ):
                raise ValueError("Invalid Google Routes waypoint order")
            ordered_stops = [
                stops[0],
                *(stops[index + 1] for index in intermediate_indices),
                stops[-1],
            ]
        else:
            ordered_stops = stops

        coordinates = [
            f"{place.latitude:.6f},{place.longitude:.6f}" for place in ordered_stops
        ]
        maps_uri = "https://www.google.com/maps/dir/?" + urlencode(
            {
                "api": "1",
                "origin": coordinates[0],
                "destination": coordinates[-1],
                "waypoints": "|".join(coordinates[1:-1]),
                "travelmode": "walking",
            }
        )
        return GoogleWalkingRoute(
            distance_meters=distance,
            duration_seconds=int(float(duration_match.group(1))),
            stops=[place.name for place in ordered_stops],
            maps_uri=maps_uri,
        )

    @staticmethod
    def _is_google_maps_uri(value: str) -> bool:
        parsed = urlsplit(value)
        return (
            parsed.scheme == "https"
            and parsed.hostname in GOOGLE_MAPS_HOSTS
        )
