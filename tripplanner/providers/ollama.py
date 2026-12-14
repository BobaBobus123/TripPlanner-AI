import httpx
from pydantic import SecretStr

from tripplanner.config import Settings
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
