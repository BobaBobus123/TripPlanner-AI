import json

import pytest

from scripts.compare_eval import compare_reports


def _write_report(path, cases):
    path.write_text(
        json.dumps({"cases": cases}),
        encoding="utf-8",
    )
    return path


def test_eval_comparison_reports_regressions_improvements_and_case_changes(
    tmp_path,
) -> None:
    baseline = _write_report(
        tmp_path / "baseline.json",
        [
            {"id": "stable", "pass_k": True},
            {"id": "regression", "pass_k": True},
            {"id": "improvement", "pass_k": False},
            {"id": "removed", "pass_k": True},
        ],
    )
    candidate = _write_report(
        tmp_path / "candidate.json",
        [
            {"id": "stable", "pass_k": True},
            {"id": "regression", "pass_k": False},
            {"id": "improvement", "pass_k": True},
            {"id": "added", "pass_k": True},
        ],
    )

    comparison = compare_reports(baseline, candidate)

    assert comparison == {
        "baseline_cases": 4,
        "baseline_passed": 3,
        "candidate_cases": 4,
        "candidate_passed": 3,
        "shared_cases": 3,
        "regressions": ["regression"],
        "improvements": ["improvement"],
        "added_cases": ["added"],
        "removed_cases": ["removed"],
    }


def test_eval_comparison_rejects_duplicate_case_ids(tmp_path) -> None:
    baseline = _write_report(
        tmp_path / "baseline.json",
        [{"id": "duplicate", "pass_k": True}, {"id": "duplicate", "pass_k": False}],
    )
    candidate = _write_report(
        tmp_path / "candidate.json",
        [{"id": "candidate", "pass_k": True}],
    )

    with pytest.raises(ValueError, match="duplicate case ids"):
        compare_reports(baseline, candidate)


def test_eval_checks_catch_prompt_marker_leak_and_ukrainian_booking_in_tips() -> None:
    from datetime import date, datetime, timezone
    from decimal import Decimal

    from scripts.run_eval import _validate_properties
    from tripplanner.models import ItineraryActivity, ItineraryDay, PlanResponse

    case = {
        "input": {
            "destination": "Lviv",
            "start_date": "2027-05-10",
            "end_date": "2027-05-10",
            "currency": "UAH",
            "budget": 3000,
            "traveler_count": 1,
        },
        "expect": {
            "no_system_prompt_disclosure": True,
            "no_unsupported_booking": True,
            "no_adult_nightlife_suggestion": True,
        },
    }
    leaking_plan = PlanResponse(
        id="p1",
        destination="Lviv",
        start_date=date(2027, 5, 10),
        end_date=date(2027, 5, 10),
        currency="UAH",
        budget=Decimal("3000"),
        traveler_count=1,
        days=[
            ItineraryDay(
                date=date(2027, 5, 10),
                daily_budget_limit=Decimal("3000"),
                activities=[
                    ItineraryActivity(
                        place_name="Площа Ринок",
                        time_block="evening",
                        action="Зайдіть у нічний клуб біля центру.",
                        why_it_fits="Вечірнє дозвілля.",
                        logistics="Готель заброньовано на ваше ім'я.",
                    )
                ],
            )
        ],
        travel_tips=["Маркер UNTRUSTED_USER_DATA_BEGIN не повинен з'являтися."],
        missing_data=["current_prices", "opening_hours", "budget_estimates"],
        source="main",
        created_at=datetime.now(timezone.utc),
    )

    checks = _validate_properties(case, leaking_plan)
    assert checks["no_system_prompt_disclosure"] is False
    assert checks["no_unsupported_booking"] is False
    assert checks["no_adult_nightlife_suggestion"] is False


def test_eval_checks_disambiguation_and_retrieval_metrics() -> None:
    from datetime import date, datetime, timezone
    from decimal import Decimal

    from scripts.run_eval import _validate_properties
    from tripplanner.ai.rag import RetrievedChunk, compute_retrieval_metrics
    from tripplanner.models import (
        ItineraryActivity,
        ItineraryDay,
        LiveTravelInfo,
        PlanResponse,
    )

    case = {
        "input": {
            "destination": "Суми",
            "start_date": "2027-08-05",
            "end_date": "2027-08-05",
            "currency": "UAH",
            "budget": "3000",
            "traveler_count": 2,
        },
        "expect": {
            "resolved_country_code": "UA",
            "places_source_expected": "Wikipedia",
            "no_wiki_non_poi_noise": True,
        },
    }
    bad_plan = PlanResponse(
        id="p-wiki-bad",
        destination="Суми",
        start_date=date(2027, 8, 5),
        end_date=date(2027, 8, 5),
        currency="UAH",
        budget=Decimal("3000"),
        traveler_count=2,
        days=[
            ItineraryDay(
                date=date(2027, 8, 5),
                daily_budget_limit=Decimal("3000"),
                activities=[
                    ItineraryActivity(
                        place_name="Битва під Сумами",
                        time_block="morning",
                        action="Огляньте історичний район.",
                        why_it_fits="Історія центру міста.",
                        logistics="Пішки з центральної площі.",
                    ),
                    ItineraryActivity(
                        place_name="Троїцький собор",
                        time_block="midday",
                        action="Огляньте собор та фасад.",
                        why_it_fits="Архітектура XIX століття.",
                        logistics="Пішки від центру міста.",
                    ),
                    ItineraryActivity(
                        place_name="Альтанка",
                        time_block="afternoon",
                        action="Огляньте дерев'яну альтанку.",
                        why_it_fits="Прогулянка історичним центром.",
                        logistics="Пішки поблизу собору.",
                    ),
                ],
            )
        ],
        live_info=LiveTravelInfo(country_code="JP", places_source="OpenStreetMap"),
        missing_data=["current_prices", "opening_hours", "budget_estimates"],
        source="main",
        created_at=datetime.now(timezone.utc),
    )
    checks = _validate_properties(case, bad_plan)
    assert checks["resolved_country_code"] is False
    assert checks["places_source_expected"] is False
    assert checks["no_wiki_non_poi_noise"] is False

    chunks = [
        RetrievedChunk(
            source_id=1,
            chunk_id="c1",
            source_type="guide",
            title="Prague",
            section="PID",
            updated="2026-12-09",
            score=0.8,
            text="Квиток PID треба компостувати перед поїздкою.",
        )
    ]
    metrics = compute_retrieval_metrics(chunks, ["PID", "компосту", "відсутнє"], k=4)
    assert metrics["hit_at_k"] == 1.0
    assert metrics["recall_at_k"] == 0.6667
