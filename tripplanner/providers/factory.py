from typing import Literal

from tripplanner.config import Settings
from tripplanner.providers.base import PlanProvider
from tripplanner.providers.mock import MockProvider
from tripplanner.providers.ollama import OllamaProvider
from tripplanner.providers.openai_compat import OpenAICompatProvider
from tripplanner.providers.recorded import RecordedProvider


ProviderMode = Literal["mock", "openai_compat", "ollama"]


def provider_fingerprint(settings: Settings, mode: ProviderMode) -> str:
    model = (
        settings.ollama_model
        if mode == "ollama"
        else settings.openai_compat_model
        if mode == "openai_compat"
        else "deterministic-mock"
    )
    return f"{mode}:{model}:{settings.max_output_tokens}:temperature=0.2"


def create_provider(settings: Settings, mode: ProviderMode) -> PlanProvider:
    provider: PlanProvider
    if mode == "mock":
        provider = MockProvider(settings)
    elif mode == "ollama":
        provider = OllamaProvider(settings)
    else:
        provider = OpenAICompatProvider(settings)

    if settings.recorded_mode in {"replay", "record", "passthrough"}:
        return RecordedProvider(
            provider,
            settings.recorded_path,
            settings.recorded_mode,
            fingerprint=provider_fingerprint(settings, mode),
        )
    return provider
