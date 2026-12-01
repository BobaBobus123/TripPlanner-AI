import argparse
import json
from pathlib import Path
from typing import Any


def _read_report(path: Path) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    cases = report.get("cases") if isinstance(report, dict) else None
    if not isinstance(cases, list):
        raise ValueError(f"{path} does not contain a cases array")
    identifiers = [case.get("id") for case in cases if isinstance(case, dict)]
    if len(identifiers) != len(cases) or any(
        not isinstance(identifier, str) or not identifier
        for identifier in identifiers
    ):
        raise ValueError(f"{path} contains a case without a valid id")
    if len(set(identifiers)) != len(identifiers):
        raise ValueError(f"{path} contains duplicate case ids")
    if any(type(case.get("pass_k")) is not bool for case in cases):
        raise ValueError(f"{path} contains a case without a boolean pass_k result")
    return report


def compare_reports(baseline_path: Path, candidate_path: Path) -> dict[str, Any]:
    baseline = _read_report(baseline_path)
    candidate = _read_report(candidate_path)
    baseline_cases = {case["id"]: case for case in baseline["cases"]}
    candidate_cases = {case["id"]: case for case in candidate["cases"]}
    shared_ids = sorted(baseline_cases.keys() & candidate_cases.keys())
    regressions = [
        case_id
        for case_id in shared_ids
        if baseline_cases[case_id]["pass_k"]
        and not candidate_cases[case_id]["pass_k"]
    ]
    improvements = [
        case_id
        for case_id in shared_ids
        if not baseline_cases[case_id]["pass_k"]
        and candidate_cases[case_id]["pass_k"]
    ]
    baseline_passed = sum(case["pass_k"] for case in baseline["cases"])
    candidate_passed = sum(case["pass_k"] for case in candidate["cases"])
    return {
        "baseline_cases": len(baseline_cases),
        "baseline_passed": baseline_passed,
        "candidate_cases": len(candidate_cases),
        "candidate_passed": candidate_passed,
        "shared_cases": len(shared_ids),
        "regressions": regressions,
        "improvements": improvements,
        "added_cases": sorted(candidate_cases.keys() - baseline_cases.keys()),
        "removed_cases": sorted(baseline_cases.keys() - candidate_cases.keys()),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare two offline TripPlanner eval reports."
    )
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument(
        "--fail-on-regression",
        action="store_true",
        help="Exit with status 1 when a shared case regresses.",
    )
    args = parser.parse_args()
    result = compare_reports(args.baseline, args.candidate)
    delta = result["candidate_passed"] - result["baseline_passed"]
    print(
        f"baseline={result['baseline_passed']}/{result['baseline_cases']} "
        f"candidate={result['candidate_passed']}/{result['candidate_cases']} "
        f"shared={result['shared_cases']} pass_delta={delta:+d}"
    )
    print(f"regressions: {', '.join(result['regressions']) or 'none'}")
    print(f"improvements: {', '.join(result['improvements']) or 'none'}")
    print(f"added: {', '.join(result['added_cases']) or 'none'}")
    print(f"removed: {', '.join(result['removed_cases']) or 'none'}")
    if args.fail_on_regression and result["regressions"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
