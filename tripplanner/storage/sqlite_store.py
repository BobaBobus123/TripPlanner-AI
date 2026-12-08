import sqlite3
from pathlib import Path
from threading import RLock

from tripplanner.storage.sqlite_ai import SQLiteAIStoreMixin
from tripplanner.storage.sqlite_auth import SQLiteAuthStoreMixin
from tripplanner.storage.sqlite_jobs import SQLiteJobStoreMixin
from tripplanner.storage.sqlite_schema import (
    TERMINAL_JOB_STATUSES,
    _SCHEMA,
)


class SQLiteTripPlannerStore(
    SQLiteAuthStoreMixin,
    SQLiteAIStoreMixin,
    SQLiteJobStoreMixin,
):
    """SQLite-backed local store; call ``initialize`` before using store methods."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._connection = sqlite3.connect(
            str(self.path),
            timeout=30,
            isolation_level=None,
            check_same_thread=False,
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.execute("PRAGMA busy_timeout = 30000")

    async def initialize(self) -> None:
        with self._lock:
            try:
                self._connection.executescript(f"BEGIN IMMEDIATE;\n{_SCHEMA}\nCOMMIT;")
            except Exception:
                if self._connection.in_transaction:
                    self._connection.rollback()
                raise

    async def close(self) -> None:
        with self._lock:
            self._connection.close()

    def _transaction(self):
        return _SQLiteTransaction(self._connection)


class _SQLiteTransaction:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def __enter__(self) -> None:
        self.connection.execute("BEGIN IMMEDIATE")
        return None

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        del exc_value, traceback
        if exc_type is None:
            self.connection.commit()
        else:
            self.connection.rollback()
        return False
