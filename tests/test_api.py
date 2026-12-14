import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import SecretStr
from fastapi.testclient import TestClient

from tripplanner.config import Settings
from tripplanner.errors import TripPlannerError
from tripplanner.main import create_app
from tripplanner.models import LiveTravelInfo, PlanRequest
from tripplanner.services.google_maps import GoogleMapsService
from tripplanner.services.live_travel import LiveTravelService


def valid_request() -> dict:
    return {
        "destination": "  Lviv ",
        "start_date": "2027-05-10",
        "end_date": "2027-05-12",
        "currency": "uah",
        "budget": 12000,
        "traveler_count": 2,
        "interests": ["architecture"],
    }


def register(client: TestClient, email: str = "traveler@example.com") -> str:
    registration = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "correct horse battery staple"},
    )
    assert registration.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "correct horse battery staple"},
    )
    assert login.status_code == 200
    return login.json()["csrf_token"]


def test_health_does_not_call_provider() -> None:
    with TestClient(create_app(Settings(mock_failure_mode="timeout"))) as client:
        response = client.get("/health")
        live_get = client.get("/health/live")
        live_head = client.head("/health/live")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["checks"]["ai_mode"] == "demo"
    assert live_get.status_code == 200
    assert live_get.json() == {"status": "alive"}
    assert live_head.status_code == 200
    assert not live_head.content


def test_health_exposes_version_and_prompt_without_secrets(monkeypatch) -> None:
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abcdef1234567890")
    settings = Settings(
        storage_backend="memory",
        openai_compat_api_key="provider-secret-not-returned",
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")

    body = response.json()
    assert response.status_code == 200
    assert body["commit"] == "abcdef123456"
    assert body["checks"]["ready"] is True
    assert body["checks"]["prompt_version"] == "plan-v8"
    assert body["checks"]["provider"] == "mock"
    assert "provider-secret-not-returned" not in response.text


def test_unauthenticated_api_routes_require_login_without_demo_token() -> None:
    with TestClient(
        create_app(Settings(storage_backend="memory"))
    ) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/").status_code == 200
        denied = client.get("/api/v1/jobs")
        assert denied.status_code == 401
        assert denied.json()["error"]["code"] == "unauthorized"

        register(client)
        assert client.get("/api/v1/jobs").status_code == 200


def test_cors_configuration_rejects_wildcard_origins() -> None:
    with pytest.raises(ValueError, match="explicit HTTP\\(S\\) origins"):
        Settings(cors_allowed_origins="*")

    settings = Settings(
        cors_allowed_origins="https://demo.example,https://demo.example"
    )
    assert settings.cors_origins == ["https://demo.example"]


def _load_frontend_scripts(client: TestClient) -> str:
    paths = [
        "/assets/js/app.js",
        "/assets/js/modules/assistant.js",
        "/assets/js/modules/auth.js",
        "/assets/js/modules/constants.js",
        "/assets/js/modules/guidance.js",
        "/assets/js/modules/icons.js",
        "/assets/js/modules/plan_editor.js",
        "/assets/js/modules/plan_extras.js",
        "/assets/js/modules/plan_view.js",
        "/assets/js/modules/trips.js",
        "/assets/js/modules/wizard.js",
    ]
    chunks: list[str] = []
    for path in paths:
        resp = client.get(path)
        assert resp.status_code == 200, f"Failed to load {path}: {resp.status_code}"
        chunks.append(resp.text)
    return "\n".join(chunks)


def test_page_serves_dashboard_without_provider_controls() -> None:
    with TestClient(create_app(Settings(storage_backend="memory"))) as client:
        page = client.get("/")
        auth_page = client.get("/assets/pages/login.html")
        dashboard_page = client.get("/assets/pages/dashboard.html")
        trips_page = client.get("/assets/pages/trips.html")
        new_trip_page = client.get("/assets/pages/new-trip.html")
        detail_page = client.get("/assets/pages/trip-detail.html")
        app_script_text = _load_frontend_scripts(client)
        response = client.get("/assets/css/styles.css")

    assert page.status_code == 200
    assert 'href="/assets/css/styles.css?v=' in page.text
    assert 'id="theme-toggle"' in page.text
    assert 'id="workspace-pages"' in page.text
    assert 'await import("/assets/js/app.js?v=' in page.text
    assert page.headers["cache-control"] == "no-store"
    assert "no-cache" in response.headers["cache-control"]
    assert auth_page.status_code == 200
    assert 'id="login-form"' in auth_page.text
    assert dashboard_page.status_code == 200
    assert 'id="provider-settings"' not in dashboard_page.text
    assert 'id="account-provider-mode"' not in dashboard_page.text
    assert 'id="active-count-card"' in dashboard_page.text
    assert 'id="last-trip-card"' in dashboard_page.text
    assert trips_page.status_code == 200
    assert 'id="history-list"' in trips_page.text
    assert new_trip_page.status_code == 200
    assert 'id="currency"' in new_trip_page.text
    assert "ISO-код" not in new_trip_page.text
    assert "Власний код" not in new_trip_page.text
    assert 'id="fill-example"' in new_trip_page.text
    assert 'data-trip-length-days="7"' in new_trip_page.text
    assert 'id="remember-settings"' in new_trip_page.text
    assert detail_page.status_code == 200
    assert 'id="job-result"' in detail_page.text
    assert "Прогноз на цей день поки недоступний" in app_script_text
    assert "Побудувати піший маршрут" in app_script_text
    assert "Скопіювати план" in app_script_text
    assert "Ліміт на день" in app_script_text
    assert "google.com/maps/dir/" in app_script_text
    assert "Деталі, джерела та перевірки" in app_script_text
    assert "state.statusPollTimer = setInterval(() => { pollJob(jobId); }, 5000);" in app_script_text
    assert "Житло поблизу" not in app_script_text
    assert "Джерела:" not in app_script_text
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert ".tw-antialiased" in response.text
    assert ":root[data-theme=dark]" in response.text


def test_health_reports_live_provider_without_exposing_credentials() -> None:
    secret = "test-key-never-return-this"
    settings = Settings(
        provider="openai_compat",
        openai_compat_api_key=secret,
        google_maps_api_key=SecretStr(secret),
        input_cost_per_million_tokens="0.15",
        output_cost_per_million_tokens="0.60",
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["checks"]["ai_mode"] == "live"
    assert response.json()["checks"]["model"] == settings.openai_compat_model
    assert secret not in response.text


def test_auto_mode_selects_configured_cloud_provider_without_calling_it() -> None:
    settings = Settings(
        _env_file=None,
        provider="auto",
        storage_backend="memory",
        openai_compat_api_key="test-key-never-return-this",
        openai_compat_free_tier=True,
    )
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["checks"]["provider"] == "openai_compat"
    assert "test-key-never-return-this" not in response.text


def test_global_provider_mode_can_only_be_changed_by_configured_admin() -> None:
    settings = Settings(
        app_admin_email="owner@example.com",
        openai_compat_api_key="test-key-never-return-this",
        input_cost_per_million_tokens="0.15",
        output_cost_per_million_tokens="0.60",
    )
    with TestClient(create_app(settings)) as client:
        admin_csrf = register(client, "owner@example.com")

        initial = client.get("/api/v1/settings/provider")
        switched = client.put(
            "/api/v1/settings/provider",
            json={"mode": "openai_compat"},
            headers={"X-CSRF-Token": admin_csrf},
        )
        health = client.get("/health")
        client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": admin_csrf},
        )
        register(client, "traveler@example.com")
        regular_user_settings = client.get("/api/v1/settings/provider")
        forbidden_switch = client.put(
            "/api/v1/settings/provider",
            json={"mode": "mock"},
            headers={
                "X-CSRF-Token": client.get("/api/v1/auth/me").json()["csrf_token"]
            },
        )

    assert initial.json()["mode"] == "mock"
    assert initial.json()["is_admin"] is True
    assert "openai_compat" in initial.json()["available_modes"]
    assert switched.status_code == 200
    assert switched.json()["mode"] == "openai_compat"
    assert health.json()["checks"]["ai_mode"] == "live"
    assert regular_user_settings.json()["mode"] == "openai_compat"
    assert regular_user_settings.json()["is_admin"] is False
    assert forbidden_switch.status_code == 404


def test_regular_account_can_override_global_provider_mode_for_new_jobs() -> None:
    settings = Settings(
        storage_backend="memory",
        provider="mock",
        app_admin_email="owner@example.com",
        openai_compat_api_key="test-key-never-return-this",
        input_cost_per_million_tokens="0.15",
        output_cost_per_million_tokens="0.60",
    )
    with TestClient(create_app(settings)) as client:
        admin_csrf = register(client, "owner@example.com")
        global_mode = client.put(
            "/api/v1/settings/provider",
            json={"mode": "openai_compat"},
            headers={"X-CSRF-Token": admin_csrf},
        )
        client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": admin_csrf},
        )
        account_csrf = register(client, "traveler@example.com")
        inherited = client.get("/api/v1/settings/account-provider")
        account_mode = client.put(
            "/api/v1/settings/account-provider",
            json={"mode": "mock"},
            headers={"X-CSRF-Token": account_csrf},
        )
        global_after_override = client.get("/api/v1/settings/provider")
        accepted = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": account_csrf},
        )

    assert global_mode.status_code == 200
    assert inherited.json()["mode"] == "openai_compat"
    assert inherited.json()["uses_global_default"] is True
    assert account_mode.status_code == 200
    assert account_mode.json()["mode"] == "mock"
    assert account_mode.json()["uses_global_default"] is False
    assert global_after_override.json()["mode"] == "openai_compat"
    assert accepted.status_code == 202
    assert accepted.json()["job"]["provider_mode"] == "mock"
    assert "test-key-never-return-this" not in account_mode.text


def test_admin_can_select_local_ollama_without_api_key_or_token_prices() -> None:
    settings = Settings(app_admin_email="owner@example.com")
    with TestClient(create_app(settings)) as client:
        csrf = register(client, "owner@example.com")
        initial = client.get("/api/v1/settings/provider")
        switched = client.put(
            "/api/v1/settings/provider",
            json={"mode": "ollama"},
            headers={"X-CSRF-Token": csrf},
        )
        health = client.get("/health")

    assert "ollama" in initial.json()["available_modes"]
    assert switched.status_code == 200
    assert switched.json()["mode"] == "ollama"
    assert switched.json()["model"] == "qwen2.5:3b"
    assert health.json()["checks"]["ai_mode"] == "local"
    assert health.json()["checks"]["model"] == "qwen2.5:3b"


def test_health_exposes_ai_switch_and_circuit_state_without_model_calls() -> None:
    with TestClient(create_app(Settings(storage_backend="memory"))) as client:
        response = client.get("/health")

    checks = response.json()["checks"]
    assert response.status_code == 200
    assert checks["ai_enabled"] is True
    assert checks["circuit_breaker_scope"] == "process"
    assert checks["circuit_breakers"]["ollama"]["state"] == "closed"


def test_health_reads_shared_sqlite_circuit_breaker_state(tmp_path) -> None:
    app = create_app(
        Settings(
            storage_backend="sqlite",
            sqlite_path=tmp_path / "health-breaker.sqlite3",
        )
    )
    with TestClient(app) as client:
        asyncio.run(
            app.state.store.record_provider_circuit_failure(
                "ollama", failure_threshold=1
            )
        )
        response = client.get("/health")

    checks = response.json()["checks"]
    assert checks["circuit_breaker_scope"] == "shared_store"
    assert checks["circuit_breakers"]["ollama"]["state"] == "open"


def test_ai_switch_rejects_new_jobs_when_disabled() -> None:
    settings = Settings(storage_backend="memory", ai_enabled=False)
    with TestClient(create_app(settings)) as client:
        csrf = register(client)
        response = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf},
        )
        health = client.get("/health")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"
    assert health.json()["status"] == "degraded"
    assert health.json()["checks"]["ai_enabled"] is False


def test_ai_job_limit_returns_retry_after_and_preserves_idempotent_replays(
    monkeypatch,
) -> None:
    async def no_live_data(
        service: LiveTravelService, request: PlanRequest
    ) -> LiveTravelInfo:
        del service, request
        return LiveTravelInfo()

    monkeypatch.setattr(LiveTravelService, "collect", no_live_data)
    settings = Settings(
        storage_backend="memory",
        ai_jobs_per_user_per_day=1,
        mock_delay_seconds=0,
    )
    with TestClient(create_app(settings)) as client:
        csrf = register(client)
        first = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": "same-job"},
        )
        replay = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": "same-job"},
        )
        limited = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": "second-job"},
        )

    assert first.status_code == 202
    assert replay.status_code == 202
    assert replay.json()["created"] is False
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) > 0
    assert limited.json()["error"]["code"] == "rate_limited"


def test_registration_allows_immediate_login_without_email_delivery() -> None:
    with TestClient(create_app()) as client:
        registration = client.post(
            "/api/v1/auth/register",
            json={"email": "Traveler@Example.com", "password": "correct horse battery staple"},
        )
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "traveler@example.com", "password": "correct horse battery staple"},
        )

    assert registration.status_code == 201
    assert registration.json()["message"] == "Обліковий запис створено. Тепер можна увійти."
    assert "verification_url" not in registration.json()
    assert registration.headers["referrer-policy"] == "no-referrer"
    assert "set-cookie" not in registration.headers
    assert login.status_code == 200
    assert "password" not in login.json()
    cookie = login.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie


def test_map_page_allows_origin_referrer_for_osm_tiles_while_auth_blocks_it() -> None:
    with TestClient(create_app(Settings(storage_backend="memory"))) as client:
        trip_page = client.get("/trips/00000000-0000-0000-0000-000000000001")
        reset_page = client.get("/reset-password?token=secret-token")
    assert trip_page.status_code == 200
    assert trip_page.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert reset_page.status_code == 200
    assert reset_page.headers["referrer-policy"] == "no-referrer"


def test_registration_accepts_six_character_password_and_rejects_five() -> None:
    with TestClient(create_app(Settings(storage_backend="memory"))) as client:
        too_short = client.post(
            "/api/v1/auth/register",
            json={"email": "short@example.com", "password": "12345"},
        )
        accepted = client.post(
            "/api/v1/auth/register",
            json={"email": "valid@example.com", "password": "123456"},
        )

    assert too_short.status_code == 422
    assert accepted.status_code == 201


def test_account_deletion_requires_password_and_revokes_account() -> None:
    app = create_app(Settings(storage_backend="memory"))
    with TestClient(app) as client:
        csrf = register(client, "delete-me@example.com")
        user_id = client.get("/api/v1/auth/me").json()["user"]["id"]
        cache_expiry = datetime.now(timezone.utc) + timedelta(hours=1)
        asyncio.run(
            app.state.store.set_plan_cache(
                user_id,
                "trip-cache",
                {"days": []},
                cache_expiry,
            )
        )
        wrong_password = client.request(
            "DELETE",
            "/api/v1/auth/account",
            json={"password": "not the password"},
            headers={"X-CSRF-Token": csrf},
        )
        still_signed_in = client.get("/api/v1/auth/me")
        deleted = client.request(
            "DELETE",
            "/api/v1/auth/account",
            json={"password": "correct horse battery staple"},
            headers={"X-CSRF-Token": csrf},
        )
        signed_out = client.get("/api/v1/auth/me")
        users_after_deletion = len(app.state.store._users)
        sessions_after_deletion = len(app.state.store._sessions)
        recreated = client.post(
            "/api/v1/auth/register",
            json={
                "email": "delete-me@example.com",
                "password": "correct horse battery staple",
            },
        )

    assert wrong_password.status_code == 401
    assert still_signed_in.status_code == 200
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert "tripplanner_session=" in deleted.headers["set-cookie"]
    assert signed_out.status_code == 401
    assert recreated.status_code == 201
    assert users_after_deletion == 0
    assert sessions_after_deletion == 0
    assert app.state.store._plan_cache == {}
    with pytest.raises(TripPlannerError):
        asyncio.run(
            app.state.store.set_plan_cache(
                user_id,
                "late-worker-cache",
                {"days": []},
                cache_expiry,
            )
        )


def test_registration_persists_across_app_restart(tmp_path) -> None:
    settings = Settings(sqlite_path=tmp_path / "persistent.sqlite3")
    credentials = {
        "email": "traveler@example.com",
        "password": "correct horse battery staple",
    }

    with TestClient(create_app(settings)) as first_run:
        registration = first_run.post("/api/v1/auth/register", json=credentials)
        assert registration.status_code == 201

    with TestClient(create_app(settings)) as restarted_app:
        login = restarted_app.post("/api/v1/auth/login", json=credentials)
        account = restarted_app.get("/api/v1/auth/me")

    assert login.status_code == 200
    assert account.status_code == 200
    assert account.json()["user"]["email"] == credentials["email"]


def test_registration_rate_limit_is_enforced() -> None:
    with TestClient(create_app()) as client:
        responses = [
            client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"traveler{number}@example.com",
                    "password": "correct horse battery staple",
                },
            )
            for number in range(11)
        ]

    assert all(response.status_code == 201 for response in responses[:10])
    assert responses[10].status_code == 429


def test_login_uses_same_error_for_unknown_email_and_wrong_password() -> None:
    with TestClient(create_app()) as client:
        register(client)
        logout = client.post(
            "/api/v1/auth/logout",
            headers={"X-CSRF-Token": client.get("/api/v1/auth/me").json()["csrf_token"]},
        )
        wrong_password = client.post(
            "/api/v1/auth/login",
            json={"email": "traveler@example.com", "password": "wrong password"},
        )
        unknown_email = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@example.com", "password": "wrong password"},
        )

    assert logout.status_code == 204
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json()["error"]["message"] == unknown_email.json()["error"]["message"]


def test_jobs_require_a_session_and_csrf_proof() -> None:
    with TestClient(create_app()) as client:
        payload = valid_request()
        assert client.get("/api/v1/jobs").status_code == 401
        csrf = register(client)
        no_csrf = client.post("/api/v1/jobs", json=payload)
        wrong_origin = client.post(
            "/api/v1/jobs",
            json=payload,
            headers={"X-CSRF-Token": csrf, "Origin": "https://attacker.example"},
        )
        accepted = client.post(
            "/api/v1/jobs", json=payload, headers={"X-CSRF-Token": csrf}
        )

    assert no_csrf.status_code == wrong_origin.status_code == 401
    assert accepted.status_code == 202
    assert accepted.json()["job"]["destination"] == "Lviv"
    assert accepted.json()["job"]["start_date"] == "2027-05-10"
    assert accepted.json()["job"]["end_date"] == "2027-05-12"
    assert accepted.json()["job"]["provider_mode"] == "mock"


def test_job_idempotency_is_persistent_in_the_store_and_payload_scoped() -> None:
    with TestClient(create_app()) as client:
        csrf = register(client)
        headers = {"X-CSRF-Token": csrf, "Idempotency-Key": "same-request"}
        first = client.post("/api/v1/jobs", json=valid_request(), headers=headers)
        duplicate = client.post("/api/v1/jobs", json=valid_request(), headers=headers)
        changed = valid_request()
        changed["destination"] = "Kyiv"
        conflict = client.post("/api/v1/jobs", json=changed, headers=headers)

    assert first.status_code == duplicate.status_code == 202
    assert first.json()["job"]["id"] == duplicate.json()["job"]["id"]
    assert duplicate.json()["created"] is False
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"


def test_job_ownership_and_logout_revoke_session() -> None:
    with TestClient(create_app()) as client:
        csrf_a = register(client, "first@example.com")
        created = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf_a},
        )
        job_id = created.json()["job"]["id"]
        client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_a})
        csrf_b = register(client, "second@example.com")
        hidden = client.get(f"/api/v1/jobs/{job_id}")
        logged_out = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_b})
        revoked = client.get("/api/v1/jobs")

    assert hidden.status_code == 404
    assert logged_out.status_code == 204
    assert revoked.status_code == 401


def test_worker_persists_result_and_emits_replayable_events(monkeypatch) -> None:
    async def no_live_data(
        service: LiveTravelService, request: PlanRequest
    ) -> LiveTravelInfo:
        return LiveTravelInfo()

    monkeypatch.setattr(LiveTravelService, "collect", no_live_data)
    with TestClient(create_app(Settings(mock_delay_seconds=0.01))) as client:
        csrf = register(client)
        created = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": "worker-job"},
        )
        job_id = created.json()["job"]["id"]
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            response = client.get(f"/api/v1/jobs/{job_id}")
            job = response.json()["job"]
            if job["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        events = client.get(f"/api/v1/jobs/{job_id}/events?after_id=0")
        replay_after_latest = client.get(
            f"/api/v1/jobs/{job_id}/events?after_id={job['latest_event_id']}"
        )

    assert job["status"] == "completed"
    assert len(job["plan"]["days"]) == 3
    assert "event: progress" in events.text
    assert '"status": "generating"' in events.text
    assert '"status": "completed"' in events.text
    assert events.headers["cache-control"] == "no-cache"
    assert events.headers["x-accel-buffering"] == "no"
    assert replay_after_latest.text == ""


def test_plan_edits_are_versioned_validated_exportable_and_owner_scoped(monkeypatch) -> None:
    async def no_live_data(
        service: LiveTravelService, request: PlanRequest
    ) -> LiveTravelInfo:
        return LiveTravelInfo()

    monkeypatch.setattr(LiveTravelService, "collect", no_live_data)
    with TestClient(create_app(Settings(mock_delay_seconds=0.01))) as client:
        csrf = register(client, "planner@example.com")
        created = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": "editable-job"},
        )
        job_id = created.json()["job"]["id"]
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            job = client.get(f"/api/v1/jobs/{job_id}").json()["job"]
            if job["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.02)
        assert job["status"] == "completed"
        plan = job["plan"]
        days = plan["days"]

        invalid_days = json.loads(json.dumps(days))
        invalid_days[0]["activities"] = [
            invalid_days[0]["activities"][0],
            invalid_days[0]["activities"][0],
        ]
        invalid = client.put(
            f"/api/v1/jobs/{job_id}/plan",
            json={"expected_version": 1, "days": invalid_days},
            headers={"X-CSRF-Token": csrf},
        )
        assert invalid.status_code == 422

        edited_days = json.loads(json.dumps(days))
        activity = edited_days[0]["activities"][0]
        activity["action"] += " Збережена користувачем примітка."
        updated = client.put(
            f"/api/v1/jobs/{job_id}/plan",
            json={"expected_version": 1, "days": edited_days},
            headers={"X-CSRF-Token": csrf},
        )
        stale = client.put(
            f"/api/v1/jobs/{job_id}/plan",
            json={"expected_version": 1, "days": days},
            headers={"X-CSRF-Token": csrf},
        )
        revisions = client.get(f"/api/v1/jobs/{job_id}/revisions")
        markdown = client.get(f"/api/v1/jobs/{job_id}/export?format=markdown")
        json_export = client.get(f"/api/v1/jobs/{job_id}/export?format=json")
        ics_export = client.get(f"/api/v1/jobs/{job_id}/export?format=ics")
        variant = client.post(
            f"/api/v1/jobs/{job_id}/variants",
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": "variant-1"},
        )
        variant_retry = client.post(
            f"/api/v1/jobs/{job_id}/variants",
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": "variant-1"},
        )
        original_after_variant = client.get(f"/api/v1/jobs/{job_id}").json()["job"]

        assert updated.status_code == 200
        assert updated.json()["plan"]["version"] == 2
        assert stale.status_code == 409
        assert stale.json()["error"]["code"] == "plan_version_conflict"
        assert [item["version"] for item in revisions.json()["revisions"]] == [1, 2]
        assert "Збережена користувачем примітка" in markdown.text
        assert json.loads(json_export.text)["version"] == 2
        assert "attachment;" in markdown.headers["content-disposition"]
        assert ics_export.status_code == 200
        assert "text/calendar" in ics_export.headers["content-type"]
        assert ".ics" in ics_export.headers["content-disposition"]
        assert "BEGIN:VCALENDAR" in ics_export.text
        assert "BEGIN:VEVENT" in ics_export.text
        assert "SUMMARY:" in ics_export.text
        assert "Збережена користувачем примітка" in ics_export.text
        assert variant.status_code == 202
        assert variant.json()["job"]["id"] != job_id
        assert variant_retry.status_code == 202
        assert variant_retry.json()["created"] is False
        assert variant_retry.json()["job"]["id"] == variant.json()["job"]["id"]
        assert original_after_variant["plan"]["version"] == 2
        assert "Збережена користувачем примітка" in (
            original_after_variant["plan"]["days"][0]["activities"][0]["action"]
        )

        client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
        csrf_other = register(client, "other@example.com")
        hidden_edit = client.put(
            f"/api/v1/jobs/{job_id}/plan",
            json={"expected_version": 2, "days": edited_days},
            headers={"X-CSRF-Token": csrf_other},
        )
        hidden_export = client.get(f"/api/v1/jobs/{job_id}/export")
        hidden_revisions = client.get(f"/api/v1/jobs/{job_id}/revisions")

    assert hidden_edit.status_code == hidden_export.status_code == 404
    assert hidden_revisions.status_code == 404


def test_jobs_can_be_deleted_after_completion_only_by_the_owner(monkeypatch) -> None:
    async def no_live_data(
        service: LiveTravelService, request: PlanRequest
    ) -> LiveTravelInfo:
        return LiveTravelInfo()

    monkeypatch.setattr(LiveTravelService, "collect", no_live_data)
    with TestClient(create_app(Settings(mock_delay_seconds=1))) as client:
        csrf = register(client, "delete-owner@example.com")
        created = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf, "Idempotency-Key": "delete-job"},
        )
        job_id = created.json()["job"]["id"]
        active_delete = client.delete(
            f"/api/v1/jobs/{job_id}", headers={"X-CSRF-Token": csrf}
        )
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            job = client.get(f"/api/v1/jobs/{job_id}").json()["job"]
            if job["status"] in {"completed", "failed", "cancelled", "interrupted"}:
                break
            time.sleep(0.02)
        assert job["status"] == "completed"

        client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
        csrf_other = register(client, "delete-other@example.com")
        hidden_delete = client.delete(
            f"/api/v1/jobs/{job_id}", headers={"X-CSRF-Token": csrf_other}
        )
        client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf_other})
        owner_login = client.post(
            "/api/v1/auth/login",
            json={
                "email": "delete-owner@example.com",
                "password": "correct horse battery staple",
            },
        )
        assert owner_login.status_code == 200
        csrf = owner_login.json()["csrf_token"]
        deleted = client.delete(
            f"/api/v1/jobs/{job_id}", headers={"X-CSRF-Token": csrf}
        )
        hidden_after_delete = client.get(f"/api/v1/jobs/{job_id}")
        remaining_jobs = client.get("/api/v1/jobs").json()["jobs"]

    assert active_delete.status_code == 409
    assert active_delete.json()["error"]["code"] == "job_not_ready"
    assert hidden_delete.status_code == 404
    assert deleted.status_code == 204
    assert hidden_after_delete.status_code == 404
    assert all(job["id"] != job_id for job in remaining_jobs)


def test_cancellation_during_generation_does_not_save_a_plan() -> None:
    with TestClient(create_app(Settings(mock_delay_seconds=2))) as client:
        csrf = register(client)
        created = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf},
        )
        job_id = created.json()["job"]["id"]
        cancel = client.post(
            f"/api/v1/jobs/{job_id}/cancel",
            headers={"X-CSRF-Token": csrf},
        )
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            response = client.get(f"/api/v1/jobs/{job_id}")
            job = response.json()["job"]
            if job["status"] in {"cancelled", "completed"}:
                break
            time.sleep(0.02)

    assert cancel.status_code == 200
    assert job["status"] == "cancelled"
    assert job["plan"] is None


def test_invalid_dates_are_rejected_without_leaking_input() -> None:
    payload = valid_request()
    payload["end_date"] = "2027-05-01"
    with TestClient(create_app(Settings(mock_failure_mode="unavailable"))) as client:
        csrf = register(client)
        response = client.post(
            "/api/v1/jobs", json=payload, headers={"X-CSRF-Token": csrf}
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert response.json()["error"]["fields"] == ["end_date"]


def test_unknown_request_fields_are_not_echoed() -> None:
    payload = valid_request()
    payload["unexpected"] = "private-user-content"
    with TestClient(create_app()) as client:
        csrf = register(client)
        response = client.post(
            "/api/v1/jobs", json=payload, headers={"X-CSRF-Token": csrf}
        )

    assert response.status_code == 422
    assert response.json()["error"]["fields"] == ["request"]
    assert "private-user-content" not in response.text


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("travel_style", "unvalidated-style"),
        ("accommodation_type", "penthouse"),
    ],
)
def test_plan_validation_returns_safe_names_for_all_preferences(field: str, value: str) -> None:
    payload = valid_request()
    payload[field] = value
    with TestClient(create_app()) as client:
        csrf = register(client)
        response = client.post(
            "/api/v1/jobs", json=payload, headers={"X-CSRF-Token": csrf}
        )

    assert response.status_code == 422
    assert response.json()["error"]["fields"] == [field]


def test_ui_and_openapi_describe_the_authenticated_job_flow_in_ukrainian() -> None:
    client = TestClient(create_app())
    page = client.get("/")
    login_page = client.get("/login")
    register_page = client.get("/register")
    verify_page = client.get("/verify-email")
    forgot_password_page = client.get("/forgot-password")
    reset_password_page = client.get("/reset-password")
    dashboard = client.get("/dashboard")
    trips = client.get("/trips")
    account = client.get("/account")
    new_trip = client.get("/new")
    detail = client.get("/trips/00000000-0000-4000-8000-000000000001")
    login_markup = client.get("/assets/pages/login.html").text
    register_markup = client.get("/assets/pages/register.html").text
    verify_markup = client.get("/assets/pages/verify-email.html").text
    forgot_password_markup = client.get("/assets/pages/forgot-password.html").text
    reset_password_markup = client.get("/assets/pages/reset-password.html").text
    dashboard_markup = client.get("/assets/pages/dashboard.html").text
    trips_markup = client.get("/assets/pages/trips.html").text
    account_markup = client.get("/assets/pages/account.html").text
    new_trip_markup = client.get("/assets/pages/new-trip.html").text
    detail_markup = client.get("/assets/pages/trip-detail.html").text
    app_script = _load_frontend_scripts(client)
    unknown_ui_page = client.get("/trips/not-a-job-id")
    specification = client.get("/openapi.json").json()

    assert page.status_code == login_page.status_code == 200
    assert register_page.status_code == verify_page.status_code == 200
    assert forgot_password_page.status_code == reset_password_page.status_code == 200
    assert 'id="password-reset-request-form"' in forgot_password_markup
    assert 'id="password-reset-confirm-form"' in reset_password_markup
    assert dashboard.status_code == trips.status_code == account.status_code == new_trip.status_code == detail.status_code == 200
    assert unknown_ui_page.status_code == 404
    assert 'lang="uk"' in page.text
    assert 'id="register-password-confirm"' in register_markup
    assert (
        'id="register-password" name="password" type="password" autocomplete="new-password" required minlength="6"'
        in register_markup
    )
    assert "Щонайменше 6 символів" in register_markup
    assert "Підтвердьте електронну пошту" in verify_markup
    assert 'href="/register"' in login_markup
    assert 'href="/forgot-password"' in login_markup
    assert 'href="/login"' in register_markup
    assert "Мої подорожі" in page.text
    assert 'data-view="dashboard"' in dashboard_markup
    assert 'data-view="trips"' in trips_markup
    assert 'data-view="account"' in account_markup
    assert 'data-view="new"' in new_trip_markup
    assert 'data-view="detail"' in detail_markup
    assert "EventSource" in app_script
    assert "sourceLabels" in app_script
    assert "trip-origin-pill" in app_script
    assert "innerHTML" not in page.text
    assert 'id="toast-region"' in page.text
    assert 'data-quick-idea="lviv"' in dashboard_markup
    assert "Маршрут — це рекомендації." in new_trip_markup
    assert "планувальник пропонує маршрут" not in new_trip_markup
    assert 'id="provider-mode"' not in dashboard_markup
    assert 'id="account-provider-settings"' not in dashboard_markup
    assert 'id="check-service"' not in page.text
    assert 'id="ai-mode-note"' not in page.text
    assert "sidebar-create" not in page.text
    assert 'id="delete-account-open"' not in dashboard_markup
    assert 'id="delete-account-open"' in account_markup
    assert 'id="planning-mode-card"' in account_markup
    assert 'data-planning-mode="mock"' in account_markup
    assert 'data-planning-mode="openai_compat"' in account_markup
    assert 'data-planning-mode="ollama"' in account_markup
    assert 'id="clear-saved-form-settings"' in account_markup
    assert 'id="account-logout-button"' in account_markup
    assert 'href="/account"' in page.text
    assert 'id="trip-search"' in trips_markup
    assert 'id="trip-status-filter"' in trips_markup
    assert 'id="delete-trip-dialog"' in client.get("/assets/pages/dialogs.html").text
    assert "Створити новий варіант" in app_script
    assert "/variants" in app_script
    assert "plan-version-badge" in app_script
    assert '[data-field="time_block"]' in app_script
    assert "/api/v1/settings/account-provider" in app_script
    assert "innerHTML" not in app_script
    assert "GOOGLE_MAPS_API_KEY" not in app_script
    assert ".env" not in app_script
    assert ".env" not in account_markup
    assert ".env" not in new_trip_markup
    assert "планувальник пропонує маршрут" not in dashboard_markup
    assert 'list="destination-options"' in new_trip_markup
    assert 'data-planning-mode-group' in new_trip_markup
    assert 'data-select-cards="travel-style"' in new_trip_markup
    assert 'data-select-cards="accommodation-type"' in new_trip_markup
    assert 'id="budget-summary"' in new_trip_markup
    assert 'id="preview-destination"' not in new_trip_markup
    assert 'id="travel-style" name="travel_style"' in new_trip_markup
    assert 'id="accommodation-type" name="accommodation_type"' in new_trip_markup
    assert "day-tabs" in app_script
    assert "activity-visited-toggle" in app_script
    assert "showToast" in app_script
    assert "city-guide-banner" in app_script
    assert "holiday-notice" in app_script
    assert "plan-map-canvas" in app_script
    assert "packing-card" in app_script
    assert "Календар (.ics)" in app_script
    assert "Для месенджера" in app_script
    assert "leaflet" in page.text.lower()
    assert "activity-place-translation" in app_script
    assert "resolvePlaceNames" in app_script
    assert 'data-preference-field="interests"' in new_trip_markup
    assert 'id="google-maps-info"' in detail_markup
    assert "X-Owner-ID" not in page.text
    assert specification["info"]["title"] == "TripPlanner AI — планування подорожей"
    assert specification["paths"]["/api/v1/jobs"]["post"]["summary"] == "Поставити створення плану в чергу"
    assert specification["paths"]["/api/v1/jobs/{job_id}/variants"]["post"]["summary"] == "Створити новий варіант маршруту"
    assert specification["paths"]["/api/v1/jobs/{job_id}"]["delete"]["summary"] == "Видалити завершений маршрут і його версії"
    assert specification["paths"]["/api/v1/destinations/search"]["get"]["summary"] == "Знайти міста й регіони"
    assert specification["paths"]["/api/v1/jobs/{job_id}/google-maps"]["get"]["summary"] == "Знайти місця й піший маршрут"


def test_destination_search_requires_login_and_returns_disambiguated_matches() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["name"] == "Par"
        assert request.url.params["count"] == "8"
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "name": "Paris",
                        "admin1": "Île-de-France",
                        "country": "France",
                    },
                    {
                        "name": "Paris",
                        "admin1": "Texas",
                        "country": "United States",
                    },
                    {"name": "X" * 101},
                ]
            },
        )

    app = create_app(Settings(storage_backend="memory"))
    app.state.live_travel_service = LiveTravelService(httpx.MockTransport(handler))
    with TestClient(app) as client:
        unauthorized = client.get("/api/v1/destinations/search?q=Par")
        register(client)
        response = client.get("/api/v1/destinations/search?q=Par")

    assert unauthorized.status_code == 401
    assert response.status_code == 200
    assert response.json()["suggestions"] == [
        "Paris, Île-de-France, France",
        "Paris, Texas, United States",
    ]


def test_destination_search_reports_upstream_failure() -> None:
    app = create_app(Settings(storage_backend="memory"))
    app.state.live_travel_service = LiveTravelService(
        httpx.MockTransport(lambda request: httpx.Response(503))
    )
    with TestClient(app) as client:
        register(client)
        response = client.get("/api/v1/destinations/search?q=Ky")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "location_search_unavailable"


def test_google_maps_endpoint_returns_places_and_ephemeral_walking_route() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Goog-Api-Key"] == "test-key"
        if request.url.host == "places.googleapis.com":
            assert request.headers["X-Goog-FieldMask"] == (
                "places.id,places.displayName,places.formattedAddress,"
                "places.location,places.googleMapsUri"
            )
            return httpx.Response(
                200,
                json={
                    "places": [
                        {
                            "id": "place-one",
                            "displayName": {"text": "Place One"},
                            "formattedAddress": "First street",
                            "location": {"latitude": 48.85, "longitude": 2.35},
                            "googleMapsUri": "https://maps.google.com/?cid=1",
                        },
                        {
                            "id": "place-two",
                            "displayName": {"text": "Place Two"},
                            "formattedAddress": "Second street",
                            "location": {"latitude": 48.86, "longitude": 2.34},
                            "googleMapsUri": "https://maps.google.com/?cid=2",
                        },
                        {
                            "id": "place-three",
                            "displayName": {"text": "Place Three"},
                            "formattedAddress": "Third street",
                            "location": {"latitude": 48.87, "longitude": 2.33},
                            "googleMapsUri": "https://maps.google.com/?cid=3",
                        },
                        {
                            "id": "place-four",
                            "displayName": {"text": "Place Four"},
                            "formattedAddress": "Fourth street",
                            "location": {"latitude": 48.88, "longitude": 2.32},
                            "googleMapsUri": "https://maps.google.com/?cid=4",
                        },
                    ]
                },
            )
        assert request.url.host == "routes.googleapis.com"
        assert request.headers["X-Goog-FieldMask"] == (
            "routes.distanceMeters,routes.duration,"
            "routes.optimizedIntermediateWaypointIndex"
        )
        route_request = json.loads(request.content)
        assert route_request["travelMode"] == "WALK"
        assert route_request["optimizeWaypointOrder"] is True
        assert route_request["intermediates"][0]["location"]["latLng"]["latitude"] == 48.86
        return httpx.Response(
            200,
            json={
                "routes": [{
                    "distanceMeters": 3200,
                    "duration": "1800s",
                    "optimizedIntermediateWaypointIndex": [1, 0],
                }]
            },
        )

    app = create_app(
        Settings(
            storage_backend="memory",
            google_maps_api_key=SecretStr("test-key"),
        )
    )
    app.state.google_maps_service = GoogleMapsService(
        SecretStr("test-key"),
        httpx.MockTransport(handler),
    )
    with TestClient(app) as client:
        unauthorized = client.get(
            "/api/v1/jobs/00000000-0000-4000-8000-000000000001/google-maps"
        )
        csrf = register(client)
        created = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf},
        )
        job_id = created.json()["job"]["id"]
        response = client.get(f"/api/v1/jobs/{job_id}/google-maps")
        persisted = client.get(f"/api/v1/jobs/{job_id}")

    assert unauthorized.status_code == 401
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["places"][0]["place_id"] == "place-one"
    assert response.json()["walking_route"]["distance_meters"] == 3200
    assert response.json()["walking_route"]["duration_seconds"] == 1800
    assert response.json()["walking_route"]["stops"] == [
        "Place One",
        "Place Three",
        "Place Two",
        "Place Four",
    ]
    assert "travelmode=walking" in response.json()["walking_route"]["maps_uri"]
    assert (
        "waypoints=48.870000%2C2.330000%7C48.860000%2C2.340000"
        in response.json()["walking_route"]["maps_uri"]
    )
    assert response.json()["attribution"] == "Google Maps"
    assert "Place One" not in persisted.text


def test_google_maps_endpoint_explains_missing_server_key() -> None:
    app = create_app(Settings(storage_backend="memory"))
    with TestClient(app) as client:
        csrf = register(client)
        created = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf},
        )
        job_id = created.json()["job"]["id"]
        response = client.get(f"/api/v1/jobs/{job_id}/google-maps")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "maps_not_configured"


def test_mock_provider_does_not_exhaust_paid_daily_budget(monkeypatch) -> None:
    async def no_live_data(
        service: LiveTravelService, request: PlanRequest
    ) -> LiveTravelInfo:
        del service, request
        return LiveTravelInfo()

    monkeypatch.setattr(LiveTravelService, "collect", no_live_data)
    settings = Settings(
        storage_backend="memory",
        provider="mock",
        daily_budget_usd="0.0001",
        input_cost_per_million_tokens="1000",
        output_cost_per_million_tokens="1000",
    )
    with TestClient(create_app(settings)) as client:
        csrf = register(client)
        created = client.post(
            "/api/v1/jobs",
            json=valid_request(),
            headers={"X-CSRF-Token": csrf},
        )
        assert created.status_code == 202
        job_id = created.json()["job"]["id"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            job = client.get(f"/api/v1/jobs/{job_id}").json()["job"]
            if job["status"] in {"completed", "failed"}:
                break
            time.sleep(0.05)

    assert job["status"] == "completed"
    assert job["plan"]["source"] == "mock"


def test_render_plan_markdown_includes_legacy_string_activities() -> None:
    from tripplanner.main import render_plan_markdown
    from tripplanner.models import ItineraryDay, PlanResponse

    plan = PlanResponse(
        id="plan-1",
        destination="Lviv",
        start_date="2027-05-10",
        end_date="2027-05-10",
        currency="UAH",
        budget="1000",
        traveler_count=1,
        days=[
            ItineraryDay(
                date="2027-05-10",
                activities=["Прогулянка площею Ринок у центрі міста", "Відвідування кав'ярні"],
            )
        ],
        missing_data=["current_prices", "opening_hours", "budget_estimates"],
        source="mock",
        created_at=datetime.now(timezone.utc),
    )

    markdown = render_plan_markdown(plan)
    assert "Прогулянка площею Ринок у центрі міста" in markdown
    assert "Відвідування кав'ярні" in markdown
