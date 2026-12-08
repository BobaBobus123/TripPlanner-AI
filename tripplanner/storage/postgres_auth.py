from datetime import datetime, timedelta, timezone
from typing import Any

from tripplanner.storage.postgres import PostgresDatabase


class PostgresAuthStoreMixin:
    _database: PostgresDatabase

    async def initialize_provider_mode(self, default: str) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value)
                VALUES ('provider_mode', %s)
                ON CONFLICT (setting_key) DO NOTHING
                """,
                (default,),
            )

    async def get_provider_mode(self, default: str) -> str:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    "SELECT setting_value FROM app_settings WHERE setting_key = 'provider_mode'"
                )
            ).fetchone()
        return row["setting_value"] if row else default

    async def set_provider_mode(self, mode: str) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES ('provider_mode', %s, now())
                ON CONFLICT (setting_key) DO UPDATE
                SET setting_value = EXCLUDED.setting_value, updated_at = now()
                """,
                (mode,),
            )

    async def get_account_provider_mode(self, user_id: str) -> str | None:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    """
                    SELECT setting_value FROM app_settings
                    WHERE setting_key = %s
                    """,
                    (f"account_provider_mode:{user_id}",),
                )
            ).fetchone()
        return row["setting_value"] if row else None

    async def set_account_provider_mode(self, user_id: str, mode: str) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES (%s, %s, now())
                ON CONFLICT (setting_key) DO UPDATE
                SET setting_value = EXCLUDED.setting_value, updated_at = now()
                """,
                (f"account_provider_mode:{user_id}", mode),
            )

    async def register_user(self, email: str, password_hash: str) -> dict[str, Any] | None:
        from uuid import uuid4

        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    """
                    INSERT INTO users (id, email, password_hash, email_verified)
                    VALUES (%s, %s, %s, FALSE)
                    ON CONFLICT (email) DO NOTHING
                    RETURNING id, email, password_hash, email_verified
                    """,
                    (uuid4(), email, password_hash),
                )
            ).fetchone()
        return self._user_row(row) if row else None

    async def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    "SELECT id, email, password_hash, email_verified FROM users WHERE email = %s",
                    (email,),
                )
            ).fetchone()
        return self._user_row(row) if row else None

    async def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    "SELECT id, email, email_verified FROM users WHERE id = %s::uuid",
                    (user_id,),
                )
            ).fetchone()
        return {**row, "id": str(row["id"])} if row else None

    async def delete_user(self, user_id: str) -> bool:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                "DELETE FROM app_settings WHERE setting_key = %s",
                (f"account_provider_mode:{user_id}",),
            )
            row = await (
                await connection.execute(
                    "DELETE FROM users WHERE id = %s::uuid RETURNING id",
                    (user_id,),
                )
            ).fetchone()
        return row is not None

    async def create_email_verification(
        self, user_id: str, token_hash: str, expires_at: datetime
    ) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                "DELETE FROM email_verification_tokens WHERE expires_at <= now()"
            )
            await connection.execute(
                """
                INSERT INTO email_verification_tokens (token_hash, user_id, expires_at)
                VALUES (%s, %s::uuid, %s)
                ON CONFLICT (user_id) DO UPDATE
                SET token_hash = EXCLUDED.token_hash,
                    expires_at = EXCLUDED.expires_at,
                    created_at = now()
                """,
                (token_hash, user_id, expires_at),
            )

    async def verify_email_token(self, token_hash: str) -> dict[str, Any] | None:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                row = await (
                    await connection.execute(
                        """
                        DELETE FROM email_verification_tokens
                        WHERE token_hash = %s AND expires_at > now()
                        RETURNING user_id
                        """,
                        (token_hash,),
                    )
                ).fetchone()
                if row is None:
                    return None
                user = await (
                    await connection.execute(
                        """
                        UPDATE users SET email_verified = TRUE
                        WHERE id = %s::uuid
                        RETURNING id, email, email_verified
                        """,
                        (row["user_id"],),
                    )
                ).fetchone()
                await connection.execute(
                    "DELETE FROM email_verification_tokens WHERE user_id = %s::uuid",
                    (row["user_id"],),
                )
        return {**user, "id": str(user["id"])} if user else None

    async def create_password_reset_token(
        self, user_id: str, token_hash: str, expires_at: datetime
    ) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                "DELETE FROM password_reset_tokens WHERE expires_at <= now()"
            )
            await connection.execute(
                """
                INSERT INTO password_reset_tokens (token_hash, user_id, expires_at)
                VALUES (%s, %s::uuid, %s)
                ON CONFLICT (user_id) DO UPDATE
                SET token_hash = EXCLUDED.token_hash,
                    expires_at = EXCLUDED.expires_at,
                    created_at = now()
                """,
                (token_hash, user_id, expires_at),
            )

    async def consume_password_reset_token(
        self, token_hash: str, new_password_hash: str
    ) -> bool:
        async with self._database.pool.connection() as connection:
            async with connection.transaction():
                await connection.execute(
                    "DELETE FROM password_reset_tokens WHERE expires_at <= now()"
                )
                row = await (
                    await connection.execute(
                        """
                        DELETE FROM password_reset_tokens
                        WHERE token_hash = %s AND expires_at > now()
                        RETURNING user_id
                        """,
                        (token_hash,),
                    )
                ).fetchone()
                if row is None:
                    return False
                updated = await (
                    await connection.execute(
                        """
                        UPDATE users SET password_hash = %s
                        WHERE id = %s::uuid RETURNING id
                        """,
                        (new_password_hash, row["user_id"]),
                    )
                ).fetchone()
                if updated is None:
                    return False
                await connection.execute(
                    "DELETE FROM password_reset_tokens WHERE user_id = %s::uuid",
                    (row["user_id"],),
                )
                await connection.execute(
                    "DELETE FROM sessions WHERE user_id = %s::uuid",
                    (row["user_id"],),
                )
        return True

    async def record_login_attempt(
        self, attempt_key: str, window_seconds: int, maximum: int
    ) -> bool:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                "DELETE FROM login_attempts WHERE window_started_at < now() - interval '1 day'"
            )
            row = await (
                await connection.execute(
                    """
                    INSERT INTO login_attempts (attempt_key, window_started_at, attempts)
                    VALUES (%s, now(), 1)
                    ON CONFLICT (attempt_key) DO UPDATE SET
                        window_started_at = CASE
                            WHEN login_attempts.window_started_at
                                <= now() - (%s * interval '1 second')
                            THEN now() ELSE login_attempts.window_started_at END,
                        attempts = CASE
                            WHEN login_attempts.window_started_at
                                <= now() - (%s * interval '1 second')
                            THEN 1 ELSE login_attempts.attempts + 1 END
                    RETURNING attempts
                    """,
                    (attempt_key, window_seconds, window_seconds),
                )
            ).fetchone()
        return row["attempts"] <= maximum

    async def clear_login_attempts(self, attempt_key: str) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                "DELETE FROM login_attempts WHERE attempt_key = %s", (attempt_key,)
            )

    async def create_session(
        self, token_hash: str, user_id: str, csrf_token: str, expires_at: datetime
    ) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute(
                """
                INSERT INTO sessions (token_hash, user_id, csrf_token, expires_at)
                VALUES (%s, %s, %s, %s)
                """,
                (token_hash, user_id, csrf_token, expires_at),
            )

    async def get_session(self, token_hash: str) -> dict[str, Any] | None:
        async with self._database.pool.connection() as connection:
            row = await (
                await connection.execute(
                    """
                    SELECT user_id, csrf_token, expires_at
                    FROM sessions WHERE token_hash = %s AND expires_at > now()
                    """,
                    (token_hash,),
                )
            ).fetchone()
        return dict(row) if row else None

    async def delete_session(self, token_hash: str) -> None:
        async with self._database.pool.connection() as connection:
            await connection.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash,))

    @staticmethod
    def _user_row(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "id": str(row["id"])}
