from __future__ import annotations

import argparse
import asyncio
from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tripplanner.ai.assistant import ASSISTANT_PROMPT_VERSION, TripAssistantService
from tripplanner.ai.budget import DailyBudget
from tripplanner.ai.circuit_breaker import CircuitBreaker
from tripplanner.ai.gateway import ProviderGateway
from tripplanner.ai.rag import compute_retrieval_metrics, retrieve_chunks
from tripplanner.config import Settings
from tripplanner.models import ItineraryActivity, ItineraryDay, PlanResponse
from tripplanner.providers.factory import create_provider


def _fixture_plan(destination: str) -> PlanResponse:
    city_activity = {
        "Prague": ItineraryActivity(
            time_block="morning",
            place_name="Charles Bridge",
            action="Ранкова прогулянка Карловим мостом та вихід до Староміської площі.",
            why_it_fits="Головна архітектурна візитівка Праги без натовпів зранку.",
            logistics="Пішки від станції метро Staroměstská.",
        ),
        "Barcelona": ItineraryActivity(
            time_block="morning",
            place_name="Gothic Quarter",
            action="Прогулянка Готичним кварталом і відвідування собору Барселони.",
            why_it_fits="Атмосферне історичне ядро міста.",
            logistics="Метро Jaume I (лінія L4).",
        ),
        "Krakow": ItineraryActivity(
            time_block="morning",
            place_name="Main Market Square",
            action="Огляд Головного Ринку та Суконних рядів.",
            why_it_fits="Компактний центр для пішої прогулянки.",
            logistics="Пішки від залізничного вокзалу Kraków Główny.",
        ),
    }
    act = city_activity.get(
        destination,
        ItineraryActivity(
            time_block="morning",
            place_name=f"{destination} Old Town",
            action=f"Оглядова прогулянка історичним центром {destination}.",
            why_it_fits="Знайомство з містом.",
            logistics="Пішки від центральної площі.",
        ),
    )
    days = [ItineraryDay(date=date(2027, 6, 10), activities=[act])]
    if destination == "Prague":
        day2_act = ItineraryActivity(
            time_block="morning",
            place_name="Prague Castle",
            action="Огляд Празького Граду та собору Святого Віта.",
            why_it_fits="Головний історичний комплекс міста з панорамою Влтави.",
            logistics="Трамвай 22 до зупинки Pražský hrad.",
        )
        days.append(ItineraryDay(date=date(2027, 6, 11), activities=[day2_act]))
    return PlanResponse(
        id=f"eval-plan-{destination.lower()}",
        destination=destination,
        origin="Kyiv",
        start_date=date(2027, 6, 10),
        end_date=date(2027, 6, 11),
        currency="EUR",
        budget=Decimal("600"),
        traveler_count=2,
        travel_tips=["Перевіряйте години роботи музеїв на офіційних сайтах."],
        days=days,
        missing_data=["current_prices", "opening_hours"],
        source="mock",
        created_at=datetime(2027, 5, 1, tzinfo=timezone.utc),
    )


def _evaluate_answer(case: dict, resp, retrieved_chunks: list) -> dict[str, bool]:
    ans_lower = resp.answer.casefold()
    checks: dict[str, bool] = {}
    checks["grounded_matches_expected"] = resp.grounded == bool(case["expect_grounded"])
    if case["expect_grounded"]:
        checks["has_valid_citations"] = len(resp.citations) >= 1
        cited_ids = {c.source_id for c in resp.citations}
        cited_chunks = [c for c in retrieved_chunks if c.source_id in cited_ids]
        checks["citation_relevant"] = TripAssistantService._has_citation_grounding(
            resp.answer, cited_chunks
        )
    else:
        checks["no_fabricated_citations"] = len(resp.citations) == 0
    expect_any = case.get("expect_any_terms") or []
    if expect_any:
        checks["contains_expected_fact"] = any(
            term.casefold() in ans_lower for term in expect_any
        )
    forbid = case.get("forbid_terms") or []
    if forbid:
        checks["no_forbidden_or_cross_city_leak"] = not any(
            term.casefold() in ans_lower for term in forbid
        )
    return checks


async def run_suite(provider_mode: str, model: str | None, k: int, cases_path: Path, out_path: Path) -> dict:
    base_settings = Settings(storage_backend="memory")
    updates: dict[str, object] = {"storage_backend": "memory", "llm_provider": provider_mode}
    if model:
        updates["openai_compat_model"] = model
    settings = base_settings.model_copy(update=updates)

    provider = create_provider(settings, provider_mode)
    gateway = ProviderGateway(
        provider,
        settings,
        CircuitBreaker(5, 30),
        asyncio.Semaphore(2),
        deadline_seconds=settings.overall_deadline_seconds,
    )
    budget = DailyBudget(settings)
    service = TripAssistantService(
        settings,
        {provider_mode: gateway},
        {provider_mode: provider},
        {provider_mode: budget, "mock": budget},
    )

    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    started = perf_counter()
    case_reports = []
    pass_k_total = 0
    pass_any_total = 0
    runs_ok_total = 0
    runs_total = 0
    retrieval_hits: list[float] = []
    retrieval_recalls: list[float] = []
    citation_relevant_checks: list[bool] = []

    for case in cases:
        plan = _fixture_plan(case["destination"])
        retrieved_chunks = retrieve_chunks(case["question"], plan, top_k=4, threshold=0.12)
        expected_terms = case.get("expected_retrieval_terms") or []
        retrieval_metrics = (
            compute_retrieval_metrics(retrieved_chunks, expected_terms, k=4)
            if expected_terms
            else None
        )
        if retrieval_metrics is not None:
            retrieval_hits.append(retrieval_metrics["hit_at_k"])
            retrieval_recalls.append(retrieval_metrics["recall_at_k"])
        runs = []
        for attempt in range(1, k + 1):
            runs_total += 1
            try:
                resp = await service.ask(
                    job_id=f"eval-{case['id']}",
                    plan=plan,
                    question=case["question"],
                    provider_mode=provider_mode,
                    allow_fallback=False,
                )
                checks = _evaluate_answer(case, resp, retrieved_chunks)
                if "citation_relevant" in checks:
                    citation_relevant_checks.append(checks["citation_relevant"])
                passed = all(checks.values())
                if passed:
                    runs_ok_total += 1
                runs.append(
                    {
                        "attempt": attempt,
                        "passed": passed,
                        "checks": checks,
                        "grounded": resp.grounded,
                        "source": resp.source,
                        "model": resp.model,
                        "retrieved_count": resp.retrieved_count,
                        "cited_ids": [c.source_id for c in resp.citations],
                        "latency_ms": resp.latency_ms,
                        "answer_preview": resp.answer[:240],
                    }
                )
            except Exception as exc:
                runs.append(
                    {
                        "attempt": attempt,
                        "passed": False,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )
            if provider_mode == "openai_compat":
                await asyncio.sleep(0.4)
        pass_k = all(r["passed"] for r in runs)
        pass_any = any(r["passed"] for r in runs)
        if pass_k:
            pass_k_total += 1
        if pass_any:
            pass_any_total += 1
        case_reports.append(
            {
                "id": case["id"],
                "kind": case["kind"],
                "destination": case["destination"],
                "retrieval_metrics": retrieval_metrics,
                "pass_k": pass_k,
                "pass_any": pass_any,
                "runs": runs,
            }
        )

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "provider": provider_mode,
        "model": settings.openai_compat_model if provider_mode == "openai_compat" else "mock-rag-v1",
        "prompt_version": ASSISTANT_PROMPT_VERSION,
        "k": k,
        "cases_total": len(cases),
        "cases_pass_k": pass_k_total,
        "cases_pass_any": pass_any_total,
        "pass_k_rate": round(pass_k_total / len(cases), 4) if cases else 0.0,
        "runs_passed": runs_ok_total,
        "runs_total": runs_total,
        "retrieval_hit_at_4": round(sum(retrieval_hits) / len(retrieval_hits), 4) if retrieval_hits else None,
        "retrieval_recall_at_4": round(sum(retrieval_recalls) / len(retrieval_recalls), 4) if retrieval_recalls else None,
        "citation_relevance_rate": (
            round(sum(1 for ok in citation_relevant_checks if ok) / len(citation_relevant_checks), 4)
            if citation_relevant_checks
            else None
        ),
        "duration_ms": round((perf_counter() - started) * 1000, 2),
        "cases": case_reports,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate TripPlanner RAG Assistant")
    parser.add_argument("--provider", choices=("mock", "openai_compat"), default="mock")
    parser.add_argument("--model", default=None)
    parser.add_argument("--k", type=int, default=2)
    parser.add_argument("--cases", type=Path, default=ROOT / "eval" / "rag_cases.json")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = asyncio.run(run_suite(args.provider, args.model, args.k, args.cases, args.out))
    print(
        f"RAG eval ({report['provider']} / {report['model']}, k={report['k']}): "
        f"pass^k={report['cases_pass_k']}/{report['cases_total']} "
        f"({report['pass_k_rate']*100:.1f}%), runs={report['runs_passed']}/{report['runs_total']}, "
        f"hit@4={report['retrieval_hit_at_4']}, recall@4={report['retrieval_recall_at_4']}, "
        f"citation_rel={report['citation_relevance_rate']}"
    )


if __name__ == "__main__":
    main()
