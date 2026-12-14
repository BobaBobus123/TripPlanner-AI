from dataclasses import dataclass
from typing import Literal, Protocol

from tripplanner.models import PlanRequest


@dataclass(frozen=True)
class ProviderCompletion:
    content: str
    input_tokens: int
    output_tokens: int
    model: str
    source: Literal["main", "mock", "ollama", "recorded"]
    latency_ms: float


class PlanProvider(Protocol):
    async def generate(self, request: PlanRequest, prompt: str) -> ProviderCompletion: ...


class PromptProvider(Protocol):
    async def generate_for_prompt(
        self,
        prompt: str,
        *,
        response_format: dict[str, object] | None = None,
        max_tokens: int | None = None,
    ) -> ProviderCompletion: ...
