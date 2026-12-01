import json
from pathlib import Path

from tripplanner.config import Settings
from tripplanner.main import create_app

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "docs" / "openapi.json"
TEST_SNAPSHOT = ROOT / "tests" / "snapshots" / "openapi.json"


def test_openapi_contract_matches_committed_snapshot() -> None:
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    test_snapshot = json.loads(TEST_SNAPSHOT.read_text(encoding="utf-8"))
    actual = create_app(Settings(storage_backend="memory")).openapi()

    assert actual == expected
    assert test_snapshot == expected
