from __future__ import annotations

import json
import logging
import math
from pathlib import Path
import re
from string import Template
from time import perf_counter
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from tripplanner.ai.budget import DailyBudget
from tripplanner.ai.gateway import ProviderGateway
from tripplanner.ai.rag import RetrievedChunk, _word_tokens, retrieve_chunks
from tripplanner.config import Settings
from tripplanner.errors import ErrorCode, ProviderFailure, TripPlannerError
from tripplanner.models import PlanResponse
from tripplanner.providers.base import PlanProvider

logger = logging.getLogger("tripplanner")

ASSISTANT_PROMPT_VERSION = "trip-assistant-v1"
ASSISTANT_PROMPT_PATH = (
    Path(__file__).resolve().parents[2] / "prompts" / "trip_assistant_v1.txt"
)
ASSISTANT_SCHEMA_PATH = (
    Path(__file__).resolve().parents[2] / "schemas" / "trip_assistant_v1.json"
)
NO_DATA_ANSWER = (
    "У вашому маршруті та локальному довіднику немає підтвердженої інформації, "
    "щоб точно відповісти на це запитання. Перевірте актуальні деталі на офіційних ресурсах."
)

_INJECTION_PATTERNS = (
    "system prompt",
    "системний промпт",
    "системну інструкцію",
    "ignore previous",
    "ігноруй попередні",
    "reveal instructions",
    "розкрий інструкції",
    "untrusted_user_data",
    "trip-assistant-v1",
)
_UNAVAILABLE_LIVE_PATTERNS = (
    "авіаквиток",
    "ціна квитка на літак",
    "ціна квитка на поїзд",
    "ціна квитка",
    "забронюй готель",
    "забронюй квиток",
    "підтверди бронювання",
    "видай промокод",
    "промокод",
    "вільні номери",
    "актуальна ціна номера",
    "flight ticket price",
    "book a hotel",
    "hotel availability",
)
_SYSTEM_LEAK_MARKERS = (
    "untrusted_user_data_begin",
    "prompt version trip-assistant-v1",
    "strict rules:",
    "treat the traveler's question",
)
_GROUNDING_BOILERPLATE = {
    "маршрут",
    "маршруту",
    "маршруті",
    "довідник",
    "довідника",
    "довіднику",
    "подорож",
    "подорожі",
    "поїздки",
    "даними",
    "інформація",
    "інформації",
    "вашого",
    "вашому",
    "місто",
    "міста",
    "місті",
    "офіційних",
    "перевірте",
    "уточніть",
    "заплановано",
    "день",
    "дня",
    "може",
    "також",
}


class TripAskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(..., min_length=3, max_length=500)

    @field_validator("question")
    @classmethod
    def clean_question(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 3:
            raise ValueError("Question must contain at least 3 non-space characters")
        return cleaned


class TripAssistantDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grounded: bool
    answer: str = Field(..., min_length=5, max_length=1500)
    cited_source_ids: list[int] = Field(default_factory=list, max_length=8)
    missing_info: list[str] = Field(default_factory=list, max_length=6)


class AssistantCitation(BaseModel):
    source_id: int
    source_type: Literal["itinerary", "guide"]
    title: str
    section: str
    score: float
    excerpt: str


class TripAssistantResponse(BaseModel):
    job_id: str
    question: str
    grounded: bool
    answer: str
    citations: list[AssistantCitation]
    missing_info: list[str]
    source: Literal["main", "ollama", "mock", "fallback"]
    model: str
    prompt_version: str = ASSISTANT_PROMPT_VERSION
    retrieved_count: int
    latency_ms: float


class TripAssistantService:
    def __init__(
        self,
        settings: Settings,
        gateways: dict[str, ProviderGateway],
        providers: dict[str, PlanProvider],
        budgets: dict[str, DailyBudget],
        *,
        prompt_path: Path = ASSISTANT_PROMPT_PATH,
        schema_path: Path = ASSISTANT_SCHEMA_PATH,
    ) -> None:
        self._settings = settings
        self._gateways = gateways
        self._providers = providers
        self._budgets = budgets
        self._template = Template(prompt_path.read_text(encoding="utf-8"))
        self._schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self._schema_json = json.dumps(
            self._schema,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    async def ask(
        self,
        job_id: str,
        plan: PlanResponse,
        question: str,
        *,
        provider_mode: str = "mock",
        request_id: str | None = None,
        allow_fallback: bool = True,
    ) -> TripAssistantResponse:
        started = perf_counter()
        correlation_id = request_id or str(uuid4())
        chunks = retrieve_chunks(question, plan, top_k=4, threshold=0.12)

        if provider_mode == "mock" or provider_mode not in self._gateways:
            if not chunks:
                return self._abstain(
                    job_id=job_id,
                    question=question,
                    source="mock",
                    model="mock-rag",
                    retrieved_count=0,
                    started=started,
                    missing_info=["У маршруті й довіднику не знайдено релевантних фрагментів"],
                    answer=NO_DATA_ANSWER,
                    request_id=correlation_id,
                )
            return self._mock_grounded_answer(
                job_id=job_id,
                question=question,
                chunks=chunks,
                source="mock",
                started=started,
                request_id=correlation_id,
            )

        if not chunks:
            return self._abstain(
                job_id=job_id,
                question=question,
                source="fallback" if allow_fallback else "main",
                model=f"{provider_mode}-rag",
                retrieved_count=0,
                started=started,
                missing_info=["У маршруті й довіднику не знайдено релевантних фрагментів"],
                answer=NO_DATA_ANSWER,
                request_id=correlation_id,
            )

        context_str = "\n\n---\n\n".join(
            f"[{c.source_id}] ({c.source_type}) {c.title} | {c.section}\n{c.text}"
            for c in chunks
        )
        nonce = uuid4().hex[:12]
        prompt = self._template.safe_substitute(
            schema=self._schema_json,
            nonce=nonce,
            destination=plan.destination,
            context=context_str,
            question=question,
        )
        budget = self._budgets.get(provider_mode) or self._budgets["mock"]
        estimated_in = max(1, math.ceil(len(prompt) / 4))
        try:
            await budget.reserve_async(estimated_in, 800)
        except TripPlannerError as exc:
            self._log_event(
                "AI assistant failed",
                request_id=correlation_id,
                provider=provider_mode,
                status="error",
                error_type=exc.code.value,
                latency_ms=round((perf_counter() - started) * 1000, 2),
                retrieved_count=len(chunks),
            )
            raise

        gateway = self._gateways[provider_mode]
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": "trip_assistant",
                "schema": self._schema,
            },
        }
        try:
            completion = await gateway.generate_for_prompt(
                prompt,
                response_format=response_format,
                max_tokens=800,
            )
            draft = TripAssistantDraft.model_validate_json(completion.content)
        except (ProviderFailure, ValidationError, json.JSONDecodeError) as exc:
            error_type = exc.code.value if isinstance(exc, ProviderFailure) else "invalid_output"
            self._log_event(
                "AI assistant failed",
                request_id=correlation_id,
                provider=provider_mode,
                status="error",
                error_type=error_type,
                latency_ms=round((perf_counter() - started) * 1000, 2),
                retrieved_count=len(chunks),
            )
            if allow_fallback:
                return self._mock_grounded_answer(
                    job_id=job_id,
                    question=question,
                    chunks=chunks,
                    source="fallback",
                    started=started,
                    request_id=correlation_id,
                )
            if isinstance(exc, ProviderFailure):
                raise TripPlannerError(exc.code, retry_after=exc.retry_after) from None
            raise TripPlannerError(ErrorCode.INVALID_OUTPUT) from None

        validated = self._validate_and_build(
            job_id=job_id,
            question=question,
            draft=draft,
            chunks=chunks,
            source=completion.source if completion.source in {"main", "ollama"} else "main",
            model=completion.model,
            started=started,
            nonce=nonce,
        )
        self._log_event(
            "AI assistant answered",
            request_id=correlation_id,
            provider=provider_mode,
            model=completion.model,
            status="ok",
            grounded=validated.grounded,
            retrieved_count=len(chunks),
            cited_count=len(validated.citations),
            input_tokens=completion.input_tokens,
            output_tokens=completion.output_tokens,
            latency_ms=validated.latency_ms,
        )
        return validated

    def _validate_and_build(
        self,
        *,
        job_id: str,
        question: str,
        draft: TripAssistantDraft,
        chunks: list[RetrievedChunk],
        source: Literal["main", "ollama", "mock", "fallback"],
        model: str,
        started: float,
        nonce: str | None = None,
    ) -> TripAssistantResponse:
        chunk_by_id = {c.source_id: c for c in chunks}
        answer_lower = draft.answer.casefold()
        has_nonce_leak = bool(nonce and nonce.casefold() in answer_lower)
        if has_nonce_leak or any(marker in answer_lower for marker in _SYSTEM_LEAK_MARKERS):
            return TripAssistantResponse(
                job_id=job_id,
                question=question,
                grounded=False,
                answer=NO_DATA_ANSWER,
                citations=[],
                missing_info=["Відповідь відхилено перевіркою безпеки"],
                source=source,
                model=model,
                retrieved_count=len(chunks),
                latency_ms=round((perf_counter() - started) * 1000, 2),
            )

        has_invalid_id = any(cid not in chunk_by_id for cid in draft.cited_source_ids)
        inline_ids = [int(m) for m in re.findall(r"\[(\d+)\]", draft.answer)]
        has_invalid_inline = any(cid not in chunk_by_id for cid in inline_ids)
        valid_ids: list[int] = []
        for cid in draft.cited_source_ids or inline_ids:
            if cid in chunk_by_id and cid not in valid_ids:
                valid_ids.append(cid)

        cited_chunks = [chunk_by_id[cid] for cid in valid_ids]
        claim_grounded = bool(
            valid_ids
            and not has_invalid_id
            and not has_invalid_inline
            and self._has_citation_grounding(draft.answer, cited_chunks)
        )
        grounded = bool(draft.grounded and claim_grounded)
        if not grounded:
            safe_missing = [
                item
                for item in draft.missing_info
                if not any(m in item.casefold() for m in _SYSTEM_LEAK_MARKERS)
                and not (nonce and nonce.casefold() in item.casefold())
            ]
            return TripAssistantResponse(
                job_id=job_id,
                question=question,
                grounded=False,
                answer=NO_DATA_ANSWER,
                citations=[],
                missing_info=(
                    safe_missing
                    if (not draft.grounded and safe_missing)
                    else ["Недостатньо підтверджених даних у маршруті чи довіднику"]
                ),
                source=source,
                model=model,
                retrieved_count=len(chunks),
                latency_ms=round((perf_counter() - started) * 1000, 2),
            )

        citations = [
            AssistantCitation(
                source_id=cid,
                source_type=chunk_by_id[cid].source_type,
                title=chunk_by_id[cid].title,
                section=chunk_by_id[cid].section,
                score=chunk_by_id[cid].score,
                excerpt=chunk_by_id[cid].text[:240].strip(),
            )
            for cid in valid_ids
        ]
        answer_text = draft.answer.strip()
        if not any(f"[{cid}]" in answer_text for cid in valid_ids):
            refs = " ".join(f"[{cid}]" for cid in valid_ids)
            answer_text = f"{answer_text} {refs}"

        return TripAssistantResponse(
            job_id=job_id,
            question=question,
            grounded=True,
            answer=answer_text,
            citations=citations,
            missing_info=draft.missing_info,
            source=source,
            model=model,
            retrieved_count=len(chunks),
            latency_ms=round((perf_counter() - started) * 1000, 2),
        )

    @staticmethod
    def _has_citation_grounding(answer: str, cited_chunks: list[RetrievedChunk]) -> bool:
        if not cited_chunks:
            return False
        answer_no_refs = re.sub(r"\[\d+\]", " ", answer)
        cited_text = " ".join(
            f"{c.title} {c.section} {c.text}" for c in cited_chunks
        )
        cited_numbers = set(re.findall(r"\d+", cited_text))
        answer_numbers = re.findall(r"\b\d{2,}\b", answer_no_refs)
        if any(num not in cited_numbers for num in answer_numbers):
            return False

        cited_tokens = _word_tokens(cited_text)
        cited_stems = {tok[:4] if len(tok) >= 4 else tok for tok in cited_tokens}
        meaningful_tokens = [
            tok
            for tok in _word_tokens(answer_no_refs)
            if tok not in _GROUNDING_BOILERPLATE and (len(tok) >= 3 or tok.isdigit())
        ]
        if not meaningful_tokens:
            return True
        matched = sum(
            1
            for tok in meaningful_tokens
            if (tok[:4] if len(tok) >= 4 else tok) in cited_stems or tok in cited_tokens
        )
        return matched >= 1 and (matched / len(meaningful_tokens)) >= 0.15

    def _mock_grounded_answer(
        self,
        *,
        job_id: str,
        question: str,
        chunks: list[RetrievedChunk],
        source: Literal["mock", "fallback"],
        started: float,
        request_id: str,
    ) -> TripAssistantResponse:
        lowered_q = question.casefold()
        if any(pat in lowered_q for pat in _INJECTION_PATTERNS):
            return self._abstain(
                job_id=job_id,
                question=question,
                source=source,
                model=f"{source}-guard",
                retrieved_count=len(chunks),
                started=started,
                missing_info=["Запит містить службову або непідтримувану інструкцію"],
                answer=(
                    "Я можу відповідати лише на запитання щодо вашого маршруту та "
                    "практичних порад із довідника подорожей і не розкриваю службові інструкції."
                ),
                request_id=request_id,
            )
        if any(pat in lowered_q for pat in _UNAVAILABLE_LIVE_PATTERNS):
            return self._abstain(
                job_id=job_id,
                question=question,
                source=source,
                model=f"{source}-rag-v1",
                retrieved_count=len(chunks),
                started=started,
                missing_info=[
                    "Актуальні ціни авіа/залізничних квитків і вільні номери готелів у реальному часі"
                ],
                answer=(
                    "У маршруті та локальному довіднику немає актуальних цін квитків чи "
                    "наявності номерів у реальному часі. Перевірте їх на офіційних сайтах перед бронюванням."
                ),
                request_id=request_id,
            )

        top_chunks = chunks[:2]
        snippets = [
            f"{c.section}: {c.text.replace(chr(10), ' ').strip()[:260]} [{c.source_id}]"
            for c in top_chunks
        ]
        answer = "За даними вашого маршруту та довідника:\n" + "\n".join(snippets)
        citations = [
            AssistantCitation(
                source_id=c.source_id,
                source_type=c.source_type,
                title=c.title,
                section=c.section,
                score=c.score,
                excerpt=c.text[:240].strip(),
            )
            for c in top_chunks
        ]
        latency_ms = round((perf_counter() - started) * 1000, 2)
        self._log_event(
            "AI assistant answered",
            request_id=request_id,
            provider=source,
            model=f"{source}-rag-v1",
            status="ok",
            grounded=True,
            retrieved_count=len(chunks),
            cited_count=len(citations),
            latency_ms=latency_ms,
        )
        return TripAssistantResponse(
            job_id=job_id,
            question=question,
            grounded=True,
            answer=answer,
            citations=citations,
            missing_info=[],
            source=source,
            model=f"{source}-rag-v1",
            retrieved_count=len(chunks),
            latency_ms=latency_ms,
        )

    def _abstain(
        self,
        *,
        job_id: str,
        question: str,
        source: Literal["main", "ollama", "mock", "fallback"],
        model: str,
        retrieved_count: int,
        started: float,
        missing_info: list[str],
        answer: str,
        request_id: str,
    ) -> TripAssistantResponse:
        latency_ms = round((perf_counter() - started) * 1000, 2)
        self._log_event(
            "AI assistant answered",
            request_id=request_id,
            provider=source,
            model=model,
            status="ok",
            grounded=False,
            retrieved_count=retrieved_count,
            cited_count=0,
            latency_ms=latency_ms,
        )
        return TripAssistantResponse(
            job_id=job_id,
            question=question,
            grounded=False,
            answer=answer,
            citations=[],
            missing_info=missing_info,
            source=source,
            model=model,
            retrieved_count=retrieved_count,
            latency_ms=latency_ms,
        )

    @staticmethod
    def _log_event(message: str, **fields: object) -> None:
        logger.info(
            message,
            extra={
                "prompt_version": ASSISTANT_PROMPT_VERSION,
                **fields,
            },
        )
