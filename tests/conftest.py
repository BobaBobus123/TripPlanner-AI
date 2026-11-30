import os
import tempfile
from pathlib import Path

import pytest


_TEST_DEFAULTS = Path(tempfile.gettempdir()) / f"tripplanner-pytest-{os.getpid()}"
_TEST_DEFAULTS.mkdir(parents=True, exist_ok=True)
os.environ["SQLITE_PATH"] = str(_TEST_DEFAULTS / "tripplanner.sqlite3")
os.environ["APP_LOG_PATH"] = str(_TEST_DEFAULTS / "logs" / "app.jsonl")


@pytest.fixture(autouse=True)
def isolate_default_sqlite_store(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("PROVIDER", "mock")
    monkeypatch.setenv("STORAGE_BACKEND", "sqlite")
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("SQLITE_PATH", str(tmp_path / "tripplanner.sqlite3"))
    monkeypatch.setenv("APP_LOG_PATH", str(tmp_path / "logs" / "app.jsonl"))
