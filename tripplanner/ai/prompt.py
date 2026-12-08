from datetime import date
from pathlib import Path
import json
from string import Template

from tripplanner.ai.context import BuiltContext
from tripplanner.models import PlanDraft

PROMPT_VERSION = "plan-v8"
SCHEMA_VERSION = "plan-draft-v8"
PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "plan_v8.txt"
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schemas" / "plan_draft_v8.json"


def llm_output_json_schema() -> dict[str, object]:
    """Return a compact PlanDraft JSON Schema containing only fields the LLM outputs."""
    schema = PlanDraft.model_json_schema()
    properties = dict(schema.get("properties", {}))
    properties.pop("live_info", None)
    schema["properties"] = properties
    defs = schema.get("$defs")
    if isinstance(defs, dict):
        kept = {
            key: value
            for key, value in defs.items()
            if key in {"PlanDraftDay", "ItineraryActivity"}
        }
        schema["$defs"] = kept
    return schema


def _describe_required_schedule(serialized_data: str) -> str:
    try:
        payload = json.loads(serialized_data)
        dates = payload.get("trip", {}).get("dates", {})
        start = date.fromisoformat(dates["start"])
        end = date.fromisoformat(dates["end"])
    except (ValueError, TypeError, KeyError):
        return "follow the trip.dates range and activity count rules above"
    day_count = (end - start).days + 1
    per_day = 3 if day_count <= 7 else 2
    return (
        f"{day_count} calendar day(s) ({start.isoformat()} through {end.isoformat()} inclusive), "
        f"return {day_count} day object(s) with exactly {per_day} distinct structured activities per day."
    )


class PromptRenderer:
    def __init__(
        self,
        template_path: Path = PROMPT_PATH,
        schema_path: Path = SCHEMA_PATH,
    ) -> None:
        self._template = Template(template_path.read_text(encoding="utf-8"))
        schema_obj = (
            json.loads(schema_path.read_text(encoding="utf-8"))
            if schema_path.exists()
            else llm_output_json_schema()
        )
        self._schema_json = json.dumps(
            schema_obj, ensure_ascii=False, separators=(",", ":")
        )

    def render(self, context: BuiltContext, validation_feedback: str = "") -> str:
        return self._template.safe_substitute(
            schema=self._schema_json,
            context=context.serialized_data,
            required_schedule=_describe_required_schedule(context.serialized_data),
            validation_feedback=validation_feedback or "none",
        )
