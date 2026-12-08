import asyncio
from typing import Literal
from time import perf_counter
from urllib.parse import urlsplit

import httpx
from pydantic import SecretStr

from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, ProviderFailure
from tripplanner.models import PlanRequest
from tripplanner.providers.base import ProviderCompletion


class OpenAICompatProvider:
    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        base_url: str | None = None,
        api_key: SecretStr | None = None,
        model: str | None = None,
        source: Literal["main", "ollama"] = "main",
        timeout_seconds: float | None = None,
        overall_deadline_seconds: float | None = None,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._base_url = base_url or str(settings.openai_compat_base_url)
        self._api_key = api_key if api_key is not None else settings.openai_compat_api_key
        self._model = model or settings.openai_compat_model
        self._source = source
        self._timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.provider_timeout_seconds
        )
        self._overall_deadline_seconds = (
            overall_deadline_seconds
            if overall_deadline_seconds is not None
            else settings.overall_deadline_seconds
        )

    async def generate(self, request: PlanRequest, prompt: str) -> ProviderCompletion:
        if self._api_key is None:
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)
        headers = {"Authorization": f"Bearer {self._api_key.get_secret_value()}"}
        payload = {
            "model": self._model,
            "messages": self._build_messages(prompt),
            "temperature": 0.2,
            "max_tokens": self._settings.max_output_tokens,
            "response_format": self._response_format(request),
        }
        if (
            urlsplit(self._base_url).hostname == "integrate.api.nvidia.com"
            and self._model.startswith("nvidia/nemotron-3.5-")
        ):
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        url = f"{self._base_url.rstrip('/')}/chat/completions"
        timeout = httpx.Timeout(self._timeout_seconds)
        started = perf_counter()
        try:
            async with asyncio.timeout(self._overall_deadline_seconds):
                async with httpx.AsyncClient(timeout=timeout, transport=self._transport) as client:
                    response = await client.post(url, headers=headers, json=payload)
        except TimeoutError as exc:
            raise ProviderFailure(ErrorCode.PROVIDER_TIMEOUT) from exc
        except httpx.TimeoutException as exc:
            raise ProviderFailure(ErrorCode.PROVIDER_TIMEOUT) from exc
        except httpx.RequestError as exc:
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE) from exc

        if response.status_code == 429:
            retry_after = self._retry_after(response)
            raise ProviderFailure(ErrorCode.RATE_LIMITED, retry_after=retry_after)
        if response.status_code >= 500:
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)
        if response.is_error:
            raise ProviderFailure(ErrorCode.PROVIDER_UNAVAILABLE)

        try:
            body = response.json()
            choices = body["choices"]
            raw_content = choices[0]["message"]["content"]
            usage = body.get("usage", {})
            input_tokens = self._nonnegative_int(usage.get("prompt_tokens"))
            output_tokens = self._nonnegative_int(usage.get("completion_tokens"))
            if not isinstance(raw_content, str) or not raw_content.strip():
                raise ValueError("Missing completion content")
            content = self._clean_json_content(raw_content)
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderFailure(ErrorCode.INVALID_OUTPUT) from exc

        return ProviderCompletion(
            content=content,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            model=self._model,
            source=self._source,
            latency_ms=(perf_counter() - started) * 1000,
        )

    @staticmethod
    def _build_messages(prompt: str) -> list[dict[str, str]]:
        marker = "<<<UNTRUSTED_USER_DATA_BEGIN:"
        idx = prompt.find(marker)
        if idx > 0:
            system_part = prompt[:idx].strip()
            user_part = prompt[idx:].strip()
            if system_part and user_part:
                return [
                    {"role": "system", "content": system_part},
                    {"role": "user", "content": user_part},
                ]
        return [{"role": "user", "content": prompt}]

    @staticmethod
    def _clean_json_content(content: str) -> str:
        stripped = content.strip()
        if stripped.startswith("```"):
            lines = stripped.splitlines()
            if len(lines) >= 3 and lines[-1].strip().startswith("```"):
                return "\n".join(lines[1:-1]).strip()
        return stripped

    def _response_format(self, request: PlanRequest) -> dict[str, object]:
        del request
        return {"type": "json_object"}

    @staticmethod
    def _nonnegative_int(value: object) -> int:
        return value if isinstance(value, int) and value >= 0 else 0

    @staticmethod
    def _retry_after(response: httpx.Response) -> int | None:
        value = response.headers.get("Retry-After")
        if value is None:
            return None
        try:
            return max(1, min(3600, int(value)))
        except ValueError:
            return None
