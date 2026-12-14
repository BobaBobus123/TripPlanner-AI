import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


MissingDataLabel = Literal[
    "live_weather",
    "current_prices",
    "opening_hours",
    "currency_conversion",
    "budget_estimates",
]
TimeBlock = Literal["morning", "midday", "afternoon", "evening", "flexible"]


class RegisterRequest(StrictModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=6, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("Invalid email address")
        return normalized


class LoginRequest(StrictModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("Invalid email address")
        return normalized


class ResendVerificationRequest(StrictModel):
    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("Invalid email address")
        return normalized


class VerifyEmailRequest(StrictModel):
    token: str = Field(min_length=32, max_length=128)


class PasswordResetRequest(StrictModel):
    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("Invalid email address")
        return normalized


class PasswordResetConfirmRequest(StrictModel):
    token: str = Field(min_length=32, max_length=128)
    password: str = Field(min_length=6, max_length=128)


class DeleteAccountRequest(StrictModel):
    password: str = Field(min_length=1, max_length=128)


class PlanRequest(StrictModel):
    destination: str = Field(min_length=1, max_length=100)
    origin: str | None = Field(default=None, max_length=100)
    start_date: date
    end_date: date
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    budget: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    traveler_count: int = Field(ge=1, le=20)
    interests: list[str] = Field(default_factory=list, max_length=10)
    constraints: list[str] = Field(default_factory=list, max_length=10)
    travel_style: Literal["budget", "balanced", "comfort"] = "balanced"
    accommodation_type: (
        Literal["hotel", "apartment", "hostel", "guesthouse"] | None
    ) = None
    weather_required: bool = False

    @field_validator("destination")
    @classmethod
    def normalize_destination(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Destination must not be blank")
        return normalized

    @field_validator("origin")
    @classmethod
    def normalize_origin(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else ""
        return normalized or None

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()

    @field_validator("interests", "constraints")
    @classmethod
    def normalize_preferences(cls, values: list[str]) -> list[str]:
        normalized = [value.strip() for value in values]
        if any(not value or len(value) > 80 for value in normalized):
            raise ValueError("Interests must contain 1 to 80 characters")
        return normalized

    @field_validator("end_date")
    @classmethod
    def validate_date_range(cls, end_date: date, info: ValidationInfo) -> date:
        start_date = info.data.get("start_date")
        if start_date is not None and end_date < start_date:
            raise ValueError("End date must be on or after start date")
        if start_date is not None and (end_date - start_date).days > 30:
            raise ValueError("A plan cannot exceed 31 calendar days")
        return end_date

    @property
    def daily_budget_allocations(self) -> list[Decimal]:
        day_count = (self.end_date - self.start_date).days + 1
        total_minor_units = int(self.budget * 100)
        base, remainder = divmod(total_minor_units, day_count)
        return [
            Decimal(base + int(index < remainder)).scaleb(-2)
            for index in range(day_count)
        ]


class ProviderModeRequest(StrictModel):
    mode: Literal["mock", "openai_compat", "ollama"]


class ItineraryActivity(StrictModel):
    place_name: str = Field(min_length=2, max_length=140)
    place_name_uk: str | None = Field(default=None, max_length=140)
    time_block: TimeBlock
    action: str = Field(min_length=12, max_length=240)
    why_it_fits: str = Field(min_length=8, max_length=200)
    logistics: str = Field(min_length=8, max_length=240)


class ItineraryDay(StrictModel):
    date: date
    activities: list[ItineraryActivity | str] = Field(min_length=1)
    daily_budget_limit: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=12,
        decimal_places=2,
        description="Server-calculated daily share of the user's total budget, not an actual cost estimate.",
    )
    estimated_cost: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2)

    @model_validator(mode="before")
    @classmethod
    def preserve_legacy_activity_schedule(cls, value: object) -> object:
        if not isinstance(value, dict):
            return value
        activities = value.get("activities")
        if isinstance(activities, list):
            for activity in activities:
                if isinstance(activity, dict):
                    activity.setdefault("time_block", "flexible")
        return value


class PlanDraftDay(ItineraryDay):
    activities: list[ItineraryActivity] = Field(min_length=1)


class WeatherDay(StrictModel):
    date: date
    temperature_min: float | None = Field(default=None, ge=-90, le=70)
    temperature_max: float | None = Field(default=None, ge=-90, le=70)
    precipitation_probability: int | None = Field(default=None, ge=0, le=100)
    weather_code: int | None = Field(default=None, ge=0, le=99)
    sunrise: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    sunset: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    uv_index_max: float | None = Field(default=None, ge=0, le=25)

    @model_validator(mode="after")
    def validate_temperature_range(self) -> "WeatherDay":
        if (
            self.temperature_min is not None
            and self.temperature_max is not None
            and self.temperature_min > self.temperature_max
        ):
            raise ValueError("Minimum temperature cannot exceed maximum temperature")
        return self


class ClimateSummary(StrictModel):
    reference_period: str = Field(min_length=9, max_length=20)
    average_temperature_min: float = Field(ge=-90, le=70)
    average_temperature_max: float = Field(ge=-90, le=70)
    average_precipitation_mm: float = Field(ge=0, le=1000)
    rainy_days_percent: int = Field(ge=0, le=100)
    source: Literal["Open-Meteo Archive"] = "Open-Meteo Archive"

    @model_validator(mode="after")
    def validate_temperature_range(self) -> "ClimateSummary":
        if self.average_temperature_min > self.average_temperature_max:
            raise ValueError(
                "Average minimum temperature cannot exceed average maximum temperature"
            )
        return self


class CurrencyConversion(StrictModel):
    from_currency: str = Field(pattern=r"^[A-Z]{3}$")
    to_currency: str = Field(pattern=r"^[A-Z]{3}$")
    amount: Decimal = Field(ge=0, max_digits=14, decimal_places=2)
    rate: Decimal = Field(gt=0, max_digits=14, decimal_places=8)
    effective_date: date
    source: Literal["Frankfurter", "NBU", "identity"] = "Frankfurter"


class PublicHoliday(StrictModel):
    date: date
    local_name: str = Field(min_length=1, max_length=140)
    name: str = Field(min_length=1, max_length=140)


class CountryGuide(StrictModel):
    name: str | None = Field(default=None, max_length=120)
    languages: list[str] = Field(default_factory=list, max_length=8)
    timezones: list[str] = Field(default_factory=list, max_length=8)
    calling_code: str | None = Field(default=None, max_length=20)
    driving_side: Literal["left", "right"] | None = None


class CitySummary(StrictModel):
    title: str = Field(min_length=1, max_length=140)
    extract: str = Field(min_length=1, max_length=500)
    image_url: str | None = Field(default=None, max_length=500)
    page_url: str | None = Field(default=None, max_length=500)


class WalkingEstimate(StrictModel):
    distance_meters: int = Field(ge=0)
    duration_seconds: int = Field(ge=0)
    stops: int = Field(ge=2, le=10)
    source: Literal["OSRM"] = "OSRM"


class LivePlace(StrictModel):
    name: str = Field(min_length=2, max_length=140)
    local_name: str | None = Field(default=None, max_length=140)
    name_uk: str | None = Field(default=None, max_length=140)
    category: str = Field(min_length=1, max_length=60)
    address: str | None = Field(default=None, max_length=180)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    source: Literal["OpenStreetMap", "Offline guide", "Wikipedia"] = "OpenStreetMap"


class LiveTravelInfo(StrictModel):
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    country_code: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")
    local_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    budget_conversion: CurrencyConversion | None = None
    weather: list[WeatherDay] = Field(default_factory=list)
    climate_summary: ClimateSummary | None = None
    holidays: list[PublicHoliday] = Field(default_factory=list)
    country_info: CountryGuide | None = None
    city_summary: CitySummary | None = None
    walking_estimate: WalkingEstimate | None = None
    attractions: list[LivePlace] = Field(default_factory=list)
    accommodations: list[LivePlace] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    resolved_location: str | None = Field(default=None, max_length=160)
    geocoder: Literal["open-meteo", "nominatim", "coordinates", "offline-guide"] | None = None
    geocoding_ambiguous: bool = False
    location_alternatives: list[str] = Field(default_factory=list, max_length=5)
    places_source: Literal["OpenStreetMap", "Wikipedia", "Offline guide", "Mixed", "None"] | None = None
    data_warnings: list[str] = Field(default_factory=list, max_length=6)


class GooglePlace(StrictModel):
    place_id: str
    name: str
    address: str | None = None
    latitude: float
    longitude: float
    maps_uri: str


class GoogleWalkingRoute(StrictModel):
    distance_meters: int = Field(ge=0)
    duration_seconds: int = Field(ge=0)
    stops: list[str] = Field(min_length=2, max_length=5)
    maps_uri: str


class GoogleMapsInfo(StrictModel):
    places: list[GooglePlace] = Field(max_length=5)
    walking_route: GoogleWalkingRoute | None = None
    attribution: Literal["Google Maps"] = "Google Maps"


class DestinationSearchResponse(StrictModel):
    suggestions: list[str] = Field(max_length=8)


class PlanDraft(StrictModel):
    days: list[PlanDraftDay]
    travel_tips: list[str] = Field(default_factory=list, max_length=5)
    missing_data: list[MissingDataLabel] = Field(default_factory=list)
    live_info: LiveTravelInfo | None = None


class PlanResponse(StrictModel):
    id: str
    destination: str
    origin: str | None = None
    start_date: date
    end_date: date
    currency: str
    budget: Decimal
    traveler_count: int
    days: list[ItineraryDay]
    travel_tips: list[str] = Field(default_factory=list, max_length=5)
    missing_data: list[MissingDataLabel]
    live_info: LiveTravelInfo | None = None
    source: Literal["main", "fallback", "cache", "mock", "ollama", "recorded"]
    created_at: datetime
    version: int = Field(default=1, ge=1)


class PlanEditRequest(StrictModel):
    expected_version: int = Field(ge=1)
    days: list[ItineraryDay] = Field(min_length=1, max_length=31)


class PlanEnvelope(StrictModel):
    plan: PlanResponse


class PlanRevisionResponse(StrictModel):
    version: int = Field(ge=1)
    created_at: datetime
    plan: PlanResponse


class PlanRevisionsResponse(StrictModel):
    revisions: list[PlanRevisionResponse]


class JobStatusResponse(StrictModel):
    id: UUID
    destination: str
    start_date: date
    end_date: date
    provider_mode: Literal["mock", "openai_compat", "ollama"] = "mock"
    status: Literal[
        "queued",
        "preparing",
        "generating",
        "validating",
        "completed",
        "failed",
        "cancel_requested",
        "cancelled",
        "interrupted",
    ]
    message: str
    error_code: str | None
    created_at: datetime
    updated_at: datetime
    latest_event_id: int
    plan: PlanResponse | None


class JobEnvelope(StrictModel):
    job: JobStatusResponse


class JobCreatedResponse(JobEnvelope):
    created: bool


class JobListResponse(StrictModel):
    jobs: list[JobStatusResponse]


def normalize_schema_for_contract(node: object) -> object:
    """Strip Pydantic-version-specific Decimal regex patterns while preserving explicit field patterns."""
    if isinstance(node, list):
        return [normalize_schema_for_contract(item) for item in node]
    if not isinstance(node, dict):
        return node

    any_of = node.get("anyOf")
    is_decimal_union = isinstance(any_of, list) and any(
        isinstance(opt, dict) and opt.get("type") == "number" for opt in any_of
    )
    normalized: dict[str, object] = {}
    for key, value in node.items():
        if key == "anyOf" and is_decimal_union and isinstance(value, list):
            cleaned_options = []
            for opt in value:
                cleaned = normalize_schema_for_contract(opt)
                if isinstance(cleaned, dict) and cleaned.get("type") == "string":
                    cleaned = {k: v for k, v in cleaned.items() if k != "pattern"}
                cleaned_options.append(cleaned)
            normalized[key] = cleaned_options
        else:
            normalized[key] = normalize_schema_for_contract(value)
    return normalized
