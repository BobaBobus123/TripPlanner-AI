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
