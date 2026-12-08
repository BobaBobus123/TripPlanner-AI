import sqlite3
from datetime import datetime, timedelta
from threading import RLock
from typing import Any
from uuid import uuid4

from tripplanner.storage.sqlite_schema import _from_iso, _to_iso, _utc_now


class SQLiteAuthStoreMixin:
    _lock: RLock
    _connection: sqlite3.Connection

    async def initialize_provider_mode(self, default: str) -> None:
        with self._lock, self._transaction():
            self._connection.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES ('provider_mode', ?, ?)
                ON CONFLICT (setting_key) DO NOTHING
                """,
                (default, _to_iso(_utc_now())),
            )

    async def get_provider_mode(self, default: str) -> str:
        with self._lock:
            row = self._connection.execute(
                "SELECT setting_value FROM app_settings WHERE setting_key = 'provider_mode'"
            ).fetchone()
            return row["setting_value"] if row else default

    async def set_provider_mode(self, mode: str) -> None:
        with self._lock, self._transaction():
            self._connection.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES ('provider_mode', ?, ?)
                ON CONFLICT (setting_key) DO UPDATE SET
                    setting_value = excluded.setting_value,
                    updated_at = excluded.updated_at
                """,
                (mode, _to_iso(_utc_now())),
            )

    async def get_account_provider_mode(self, user_id: str) -> str | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT setting_value FROM app_settings
                WHERE setting_key = ?
                """,
                (f"account_provider_mode:{user_id}",),
            ).fetchone()
            return row["setting_value"] if row else None

    async def set_account_provider_mode(self, user_id: str, mode: str) -> None:
        with self._lock, self._transaction():
            self._connection.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT (setting_key) DO UPDATE SET
                    setting_value = excluded.setting_value,
                    updated_at = excluded.updated_at
                """,
                (
                    f"account_provider_mode:{user_id}",
                    mode,
                    _to_iso(_utc_now()),
                ),
            )

    async def register_user(self, email: str, password_hash: str) -> dict[str, Any] | None:
        with self._lock, self._transaction():
            user_id = str(uuid4())
            cursor = self._connection.execute(
                """
                INSERT INTO users (id, email, password_hash, email_verified, created_at)
                VALUES (?, ?, ?, 0, ?)
                ON CONFLICT (email) DO NOTHING
                """,
                (user_id, email, password_hash, _to_iso(_utc_now())),
            )
            if cursor.rowcount == 0:
                return None
            return {
                "id": user_id,
                "email": email,
                "password_hash": password_hash,
                "email_verified": False,
            }

    async def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT id, email, password_hash, email_verified
                FROM users WHERE email = ?
                """,
                (email,),
            ).fetchone()
            return self._user_row(row) if row else None

    async def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT id, email, email_verified FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                return None
            return {**dict(row), "email_verified": bool(row["email_verified"])}

    async def delete_user(self, user_id: str) -> bool:
        with self._lock, self._transaction():
            self._connection.execute(
                "DELETE FROM app_settings WHERE setting_key = ?",
                (f"account_provider_mode:{user_id}",),
            )
            cursor = self._connection.execute(
                "DELETE FROM users WHERE id = ?",
                (user_id,),
            )
            return cursor.rowcount > 0

    async def create_email_verification(
        self, user_id: str, token_hash: str, expires_at: datetime
    ) -> None:
        with self._lock, self._transaction():
            self._connection.execute(
                "DELETE FROM password_reset_tokens WHERE expires_at <= ?",
                (_to_iso(_utc_now()),),
            )
            self._connection.execute(
                "DELETE FROM email_verification_tokens WHERE user_id = ?", (user_id,)
            )
            self._connection.execute(
                """
                INSERT INTO email_verification_tokens
                    (token_hash, user_id, expires_at, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (token_hash, user_id, _to_iso(expires_at), _to_iso(_utc_now())),
            )

    async def verify_email_token(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock, self._transaction():
            row = self._connection.execute(
                """
                SELECT user_id FROM email_verification_tokens
                WHERE token_hash = ? AND expires_at > ?
                """,
                (token_hash, _to_iso(_utc_now())),
            ).fetchone()
            if row is None:
                return None
            user_id = row["user_id"]
            user = self._connection.execute(
                """
                UPDATE users SET email_verified = 1
                WHERE id = ? RETURNING id, email, email_verified
                """,
                (user_id,),
            ).fetchone()
            self._connection.execute(
                "DELETE FROM email_verification_tokens WHERE user_id = ?", (user_id,)
            )
            if user is None:
                return None
            return {
                "id": user["id"],
                "email": user["email"],
                "email_verified": bool(user["email_verified"]),
            }

    async def create_password_reset_token(
        self, user_id: str, token_hash: str, expires_at: datetime
    ) -> None:
        with self._lock, self._transaction():
            self._connection.execute(
                "DELETE FROM password_reset_tokens WHERE user_id = ?", (user_id,)
            )
            self._connection.execute(
                """
                INSERT INTO password_reset_tokens
                    (token_hash, user_id, expires_at, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (token_hash, user_id, _to_iso(expires_at), _to_iso(_utc_now())),
            )

    async def consume_password_reset_token(
        self, token_hash: str, new_password_hash: str
    ) -> bool:
        with self._lock, self._transaction():
            self._connection.execute(
                "DELETE FROM password_reset_tokens WHERE expires_at <= ?",
                (_to_iso(_utc_now()),),
            )
            row = self._connection.execute(
                """
                DELETE FROM password_reset_tokens
                WHERE token_hash = ? AND expires_at > ?
                RETURNING user_id
                """,
                (token_hash, _to_iso(_utc_now())),
            ).fetchone()
            if row is None:
                return False
            user_id = row["user_id"]
            user = self._connection.execute(
                "UPDATE users SET password_hash = ? WHERE id = ? RETURNING id",
                (new_password_hash, user_id),
            ).fetchone()
            if user is None:
                return False
            self._connection.execute(
                "DELETE FROM password_reset_tokens WHERE user_id = ?", (user_id,)
            )
            self._connection.execute(
                "DELETE FROM sessions WHERE user_id = ?", (user_id,)
            )
            return True

    async def record_login_attempt(
        self, attempt_key: str, window_seconds: int, maximum: int
    ) -> bool:
        with self._lock, self._transaction():
            now = _utc_now()
            now_iso = _to_iso(now)
            self._connection.execute(
                "DELETE FROM login_attempts WHERE window_started_at < ?",
                (_to_iso(now - timedelta(days=1)),),
            )
            row = self._connection.execute(
                "SELECT window_started_at, attempts FROM login_attempts WHERE attempt_key = ?",
                (attempt_key,),
            ).fetchone()
            if row is None:
                attempts = 1
                started = now_iso
                self._connection.execute(
                    """
                    INSERT INTO login_attempts (attempt_key, window_started_at, attempts)
                    VALUES (?, ?, ?)
                    """,
                    (attempt_key, started, attempts),
                )
            else:
                previous_started = _from_iso(row["window_started_at"])
                if previous_started is None or previous_started + timedelta(
                    seconds=window_seconds
                ) <= now:
                    attempts = 1
                    started = now_iso
                else:
                    attempts = row["attempts"] + 1
                    started = row["window_started_at"]
                self._connection.execute(
                    """
                    UPDATE login_attempts SET window_started_at = ?, attempts = ?
                    WHERE attempt_key = ?
                    """,
                    (started, attempts, attempt_key),
                )
            return attempts <= maximum

    async def clear_login_attempts(self, attempt_key: str) -> None:
        with self._lock, self._transaction():
            self._connection.execute(
                "DELETE FROM login_attempts WHERE attempt_key = ?", (attempt_key,)
            )

    async def create_session(
        self, token_hash: str, user_id: str, csrf_token: str, expires_at: datetime
    ) -> None:
        with self._lock, self._transaction():
            self._connection.execute(
                """
                INSERT INTO sessions (token_hash, user_id, csrf_token, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    token_hash,
                    user_id,
                    csrf_token,
                    _to_iso(expires_at),
                    _to_iso(_utc_now()),
                ),
            )

    async def get_session(self, token_hash: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT user_id, csrf_token, expires_at FROM sessions
                WHERE token_hash = ? AND expires_at > ?
                """,
                (token_hash, _to_iso(_utc_now())),
            ).fetchone()
            if row is None:
                return None
            return {
                "user_id": row["user_id"],
                "csrf_token": row["csrf_token"],
                "expires_at": _from_iso(row["expires_at"]),
            }

    async def delete_session(self, token_hash: str) -> None:
        with self._lock, self._transaction():
            self._connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    @staticmethod
    def _user_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "email": row["email"],
            "password_hash": row["password_hash"],
            "email_verified": bool(row["email_verified"]),
        }
