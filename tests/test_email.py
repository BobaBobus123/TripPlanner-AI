import asyncio
import smtplib
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tripplanner.auth import hash_token
from tripplanner.config import Settings
from tripplanner.email import SMTPVerificationMailer
from tripplanner.errors import ErrorCode, TripPlannerError
from tripplanner.main import create_app


class CapturingMailer:
    def __init__(self) -> None:
        self.recipient = ""
        self.url = ""
        self.reset_recipient = ""
        self.reset_url = ""

    async def send_verification(self, email: str, verification_url: str) -> None:
        self.recipient = email
        self.url = verification_url

    async def send_password_reset(self, email: str, reset_url: str) -> None:
        self.reset_recipient = email
        self.reset_url = reset_url


def test_smtp_mailer_sends_expiring_link_over_starttls(monkeypatch) -> None:
    sent = {}

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: int) -> None:
            sent["connection"] = (host, port, timeout)

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def ehlo(self) -> None:
            sent["ehlo"] = True

        def starttls(self, context) -> None:
            sent["starttls"] = context

        def login(self, username: str, password: str) -> None:
            sent["login"] = (username, password)

        def send_message(self, message) -> None:
            sent["message"] = message

    monkeypatch.setattr("tripplanner.email.smtplib.SMTP", FakeSMTP)
    settings = Settings(
        email_backend="smtp",
        email_from="TripPlanner <no-reply@example.com>",
        smtp_host="smtp.example.com",
        smtp_username="smtp-user",
        smtp_password="smtp-secret",
        email_verification_ttl_minutes=45,
    )

    asyncio.run(
        SMTPVerificationMailer(settings).send_verification(
            "traveler@example.com",
            "https://trips.example.com/verify-email#token=one-time-token",
        )
    )

    assert sent["connection"] == ("smtp.example.com", 587, 15)
    assert sent["login"] == ("smtp-user", "smtp-secret")
    assert sent["starttls"]
    assert sent["message"]["To"] == "traveler@example.com"
    assert "45 хвилин" in sent["message"].get_content()
    assert "one-time-token" in sent["message"].get_content()


def test_smtp_failure_is_mapped_without_exposing_provider_details(monkeypatch) -> None:
    class FailingSMTP:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def ehlo(self) -> None:
            pass

        def starttls(self, **_kwargs) -> None:
            pass

        def send_message(self, _message) -> None:
            raise smtplib.SMTPException("private smtp diagnostic")

    monkeypatch.setattr("tripplanner.email.smtplib.SMTP", FailingSMTP)
    settings = Settings(
        email_backend="smtp",
        email_from="no-reply@example.com",
        smtp_host="smtp.example.com",
    )

    with pytest.raises(TripPlannerError) as error:
        asyncio.run(
            SMTPVerificationMailer(settings).send_verification(
                "traveler@example.com",
                "https://trips.example.com/verify-email#token=secret",
            )
        )

    assert error.value.code == ErrorCode.EMAIL_DELIVERY_FAILED
    assert "private smtp diagnostic" not in str(error.value)
    assert "secret" not in str(error.value)


def test_smtp_password_reset_mail_contains_expiring_one_time_link(monkeypatch) -> None:
    sent = {}

    class FakeSMTP:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def ehlo(self) -> None:
            pass

        def starttls(self, **_kwargs) -> None:
            pass

        def send_message(self, message) -> None:
            sent["message"] = message

    monkeypatch.setattr("tripplanner.email.smtplib.SMTP", FakeSMTP)
    settings = Settings(
        email_backend="smtp",
        email_from="no-reply@example.com",
        smtp_host="smtp.example.com",
        password_reset_ttl_minutes=10,
    )

    asyncio.run(
        SMTPVerificationMailer(settings).send_password_reset(
            "traveler@example.com",
            "https://trips.example.com/reset-password#token=one-time-token",
        )
    )

    assert sent["message"]["To"] == "traveler@example.com"
    assert "10 хвилин" in sent["message"].get_content()
    assert "one-time-token" in sent["message"].get_content()


def test_expired_email_verification_token_is_rejected() -> None:
    app = create_app()
    with TestClient(app) as client:
        registration = client.post(
            "/api/v1/auth/register",
            json={"email": "traveler@example.com", "password": "correct horse battery staple"},
        )
        assert registration.status_code == 201
        user = asyncio.run(app.state.store.get_user_by_email("traveler@example.com"))
        expired_token = "expired-verification-token-value-123456"
        asyncio.run(
            app.state.store.create_email_verification(
                user["id"],
                hash_token(expired_token),
                datetime.now(timezone.utc) - timedelta(seconds=1),
            )
        )
        expired = client.post(
            "/api/v1/auth/verify-email",
            json={"token": expired_token},
        )
        valid_token = "valid-verification-token-value-123456"
        asyncio.run(
            app.state.store.create_email_verification(
                user["id"],
                hash_token(valid_token),
                datetime.now(timezone.utc) + timedelta(minutes=5),
            )
        )
        verified = client.post(
            "/api/v1/auth/verify-email",
            json={"token": valid_token},
        )
        replay = client.post("/api/v1/auth/verify-email", json={"token": valid_token})

    assert expired.status_code == replay.status_code == 400
    assert verified.status_code == 200
    assert expired.json()["error"]["code"] == "invalid_verification_token"
    assert replay.json()["error"]["code"] == "invalid_verification_token"


def test_production_requires_postgres_and_smtp_uses_https() -> None:
    with pytest.raises(ValidationError, match="STORAGE_BACKEND=postgres is required"):
        Settings(app_env="production")

    with pytest.raises(ValidationError, match="PUBLIC_BASE_URL must use HTTPS"):
        Settings(
            app_env="production",
            storage_backend="postgres",
            database_url="postgresql://user:password@localhost/tripplanner",
            email_backend="smtp",
            email_from="no-reply@example.com",
            smtp_host="smtp.example.com",
        )


def test_production_requires_https_public_url_and_postgres() -> None:
    production = {
        "_env_file": None,
        "app_env": "production",
        "storage_backend": "postgres",
        "database_url": "postgresql://user:password@localhost/tripplanner",
        "public_base_url": "http://tripplanner.example.com",
        "provider": "mock",
    }
    with pytest.raises(ValidationError, match="HTTPS"):
        Settings(**production)

    ready = Settings(
        **{**production, "public_base_url": "https://tripplanner.example.com"}
    )
    assert ready.app_env == "production"


def test_standard_registration_does_not_send_email() -> None:
    mailer = CapturingMailer()
    settings = Settings(
        email_backend="smtp",
        email_from="no-reply@example.com",
        smtp_host="smtp.example.com",
    )
    with TestClient(create_app(settings, email_sender=mailer)) as client:
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "traveler@example.com", "password": "correct horse battery staple"},
        )
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "traveler@example.com", "password": "correct horse battery staple"},
        )

    assert response.status_code == 201
    assert "verification_url" not in response.json()
    assert login.status_code == 200
    assert mailer.recipient == ""


def test_password_reset_is_generic_one_time_and_revokes_old_sessions() -> None:
    mailer = CapturingMailer()
    app = create_app(email_sender=mailer)
    with TestClient(app) as client:
        client.post(
            "/api/v1/auth/register",
            json={
                "email": "traveler@example.com",
                "password": "old-password",
            },
        )
        old_login = client.post(
            "/api/v1/auth/login",
            json={"email": "traveler@example.com", "password": "old-password"},
        )
        request = client.post(
            "/api/v1/auth/password-reset",
            json={"email": " TRAVELER@example.com "},
        )
        unknown = client.post(
            "/api/v1/auth/password-reset",
            json={"email": "unknown@example.com"},
        )

        token = parse_qs(urlsplit(request.json()["reset_url"]).fragment)["token"][0]
        unknown_token = parse_qs(
            urlsplit(unknown.json()["reset_url"]).fragment
        )["token"][0]
        changed = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": token, "password": "new-password"},
        )
        unknown_reset = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": unknown_token, "password": "new-password"},
        )
        old_session = client.get("/api/v1/auth/me")
        replay = client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": token, "password": "another-password"},
        )
        old_password_login = client.post(
            "/api/v1/auth/login",
            json={"email": "traveler@example.com", "password": "old-password"},
        )
        new_password_login = client.post(
            "/api/v1/auth/login",
            json={"email": "traveler@example.com", "password": "new-password"},
        )

    assert old_login.status_code == 200
    assert mailer.reset_recipient == "traveler@example.com"
    assert request.status_code == unknown.status_code == 200
    assert request.json()["message"] == unknown.json()["message"]
    assert request.json()["reset_url"] is not None
    assert unknown.json()["reset_url"] is not None
    assert request.json()["development_only"] is True
    assert changed.status_code == 200
    assert unknown_reset.status_code == 400
    assert old_session.status_code == 401
    assert replay.status_code == 400
    assert replay.json()["error"]["code"] == "invalid_password_reset_token"
    assert old_password_login.status_code == 401
    assert new_password_login.status_code == 200


def test_production_never_exposes_dev_reset_or_verification_links() -> None:
    from tripplanner.storage.store import MemoryTripPlannerStore

    mailer = CapturingMailer()
    settings = Settings(
        _env_file=None,
        app_env="production",
        storage_backend="postgres",
        database_url="postgresql://user:password@localhost/tripplanner",
        public_base_url="https://tripplanner.example.com",
        email_backend="development",
        provider="mock",
    )
    app = create_app(settings, store=MemoryTripPlannerStore(), email_sender=mailer)
    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/auth/register",
            json={"email": "victim@example.com", "password": "strong-password-123"},
        )
        reset_existing = client.post(
            "/api/v1/auth/password-reset",
            json={"email": "victim@example.com"},
        )
        reset_unknown = client.post(
            "/api/v1/auth/password-reset",
            json={"email": "nobody@example.com"},
        )
        resend_existing = client.post(
            "/api/v1/auth/resend-verification",
            json={"email": "victim@example.com"},
        )
        resend_unknown = client.post(
            "/api/v1/auth/resend-verification",
            json={"email": "nobody@example.com"},
        )

    assert reg.status_code == 201
    assert reg.headers["x-content-type-options"] == "nosniff"
    assert reg.headers["x-frame-options"] == "DENY"
    assert reset_existing.status_code == reset_unknown.status_code == 200
    assert reset_existing.json()["reset_url"] is None
    assert reset_unknown.json()["reset_url"] is None
    assert reset_existing.json()["development_only"] is False
    assert resend_existing.status_code == resend_unknown.status_code == 200
    assert resend_existing.json()["verification_url"] is None
    assert resend_unknown.json()["verification_url"] is None
    assert resend_existing.json()["development_only"] is False


def test_resend_verification_does_not_enumerate_emails_in_dev() -> None:
    mailer = CapturingMailer()
    app = create_app(email_sender=mailer)
    with TestClient(app) as client:
        client.post(
            "/api/v1/auth/register",
            json={"email": "known@example.com", "password": "strong-password-123"},
        )
        known = client.post(
            "/api/v1/auth/resend-verification",
            json={"email": "known@example.com"},
        )
        unknown = client.post(
            "/api/v1/auth/resend-verification",
            json={"email": "unknown@example.com"},
        )

    assert known.status_code == unknown.status_code == 200
    assert known.json()["message"] == unknown.json()["message"]
    assert known.json()["verification_url"] is not None
    assert unknown.json()["verification_url"] is not None
    assert known.json()["development_only"] is True
