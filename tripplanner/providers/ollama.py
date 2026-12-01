from datetime import timedelta

import httpx
from pydantic import SecretStr

from tripplanner.config import Settings
from tripplanner.models import PlanDraft, PlanRequest
from tripplanner.providers.openai_compat import OpenAICompatProvider


class OllamaProvider(OpenAICompatProvider):
    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(
            settings,
            transport,
            base_url=str(settings.ollama_base_url),
            api_key=SecretStr("ollama"),
            model=settings.ollama_model,
            source="ollama",
            timeout_seconds=settings.ollama_timeout_seconds,
            overall_deadline_seconds=settings.ollama_overall_deadline_seconds,
        )

    def _response_format(self, request: PlanRequest) -> dict[str, object]:
        schema = PlanDraft.model_json_schema()
        properties = schema["properties"]
        day_count = (request.end_date - request.start_date).days + 1
        dates = [
            (request.start_date + timedelta(days=offset)).isoformat()
            for offset in range(day_count)
        ]
        day_schema = schema["$defs"]["PlanDraftDay"]
        day_properties = day_schema["properties"]
        activity_schema = day_properties["activities"]
        activity_definition = schema["$defs"]["ItineraryActivity"]
        activities_per_day = 3 if day_count <= 7 else 2

        properties["days"]["minItems"] = day_count
        properties["days"]["maxItems"] = day_count
        properties["missing_data"] = {
            "type": "array",
            "items": {
                "type": "string",
                "enum": [
                    "live_weather",
                    "current_prices",
                    "opening_hours",
                    "currency_conversion",
                    "budget_estimates",
                ],
            },
            "maxItems": 5,
        }
        properties["live_info"] = {"type": "null"}
        schema["required"] = list(properties)
        day_schema["required"] = list(day_properties)
        day_properties["date"]["enum"] = dates
        activity_schema["minItems"] = activities_per_day
        activity_schema["maxItems"] = activities_per_day
        activity_schema["items"] = {
            "type": "object",
            "properties": activity_definition["properties"],
            "required": activity_definition["required"],
            "additionalProperties": False,
        }
        day_properties["daily_budget_limit"] = {"type": "null"}
        day_properties["estimated_cost"] = {"type": "null"}

        return {
            "type": "json_schema",
            "json_schema": {"name": "itinerary_plan", "schema": schema},
        }
