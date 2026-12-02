from __future__ import annotations

import argparse
import os
import sys
import time
from datetime import date, timedelta
from uuid import uuid4

import httpx


def fail(message: str) -> None:
    raise RuntimeError(message)


def run(base_url: str, demo_token: str, timeout: float) -> None:
    with httpx.Client(
        base_url=base_url.rstrip("/"),
        timeout=timeout,
        follow_redirects=True,
    ) as client:
        health = client.get("/health")
        if health.status_code != 200:
            fail(f"/health returned HTTP {health.status_code}")
        health_data = health.json()
        if not health_data.get("checks", {}).get("ready"):
            fail("/health does not report readiness")
        ready = client.get("/health/ready")
        if ready.status_code != 200 or ready.json().get("status") != "ready":
            fail(f"/health/ready returned HTTP {ready.status_code}")
        print(
            "health:",
            health_data.get("status"),
            "commit:",
            health_data.get("commit"),
            "provider:",
            health_data.get("checks", {}).get("provider"),
        )

        denied = client.get("/api/v1/jobs")
        if denied.status_code not in {401, 403}:
            fail(f"Protected route without access returned HTTP {denied.status_code}")
        print("unauthenticated access: denied")

        client.headers["X-Demo-Token"] = demo_token
        email = f"smoke-{uuid4().hex}@example.com"
        password = f"smoke-{uuid4().hex}"
        registration = client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": password},
        )
        if registration.status_code != 201:
            fail(f"Smoke account registration returned HTTP {registration.status_code}")

        login = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        if login.status_code != 200:
            fail(f"Smoke account login returned HTTP {login.status_code}")
        csrf_token = login.json()["csrf_token"]

        mock_mode = client.put(
            "/api/v1/settings/account-provider",
            json={"mode": "mock"},
            headers={"X-CSRF-Token": csrf_token},
        )
        if mock_mode.status_code != 200:
            fail(f"Could not select the no-cost mock provider: HTTP {mock_mode.status_code}")

        start = date.today() + timedelta(days=14)
        payload = {
            "destination": "Lviv",
            "start_date": start.isoformat(),
            "end_date": start.isoformat(),
            "currency": "UAH",
            "budget": 1000,
            "traveler_count": 1,
            "interests": ["architecture"],
        }
        created = client.post(
            "/api/v1/jobs",
            json=payload,
            headers={
                "X-CSRF-Token": csrf_token,
                "Idempotency-Key": uuid4().hex,
            },
        )
        if created.status_code != 202:
            fail(f"Mock job creation returned HTTP {created.status_code}")
        job_id = created.json()["job"]["id"]
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            current = client.get(f"/api/v1/jobs/{job_id}")
            if current.status_code != 200:
                fail(f"Job polling returned HTTP {current.status_code}")
            job = current.json()["job"]
            if job["status"] in {"completed", "failed", "cancelled", "interrupted"}:
                break
            time.sleep(1)
        else:
            fail("Mock job did not finish within 90 seconds; check the web worker")
        if job["status"] != "completed" or not job.get("plan"):
            fail(f"Mock job ended in status {job['status']}")
        print("mock scenario: completed")

        exported_md = client.get(f"/api/v1/jobs/{job_id}/export?format=markdown")
        if exported_md.status_code != 200 or "Lviv" not in exported_md.text:
            fail(f"Plan markdown export failed: HTTP {exported_md.status_code}")
        exported_json = client.get(f"/api/v1/jobs/{job_id}/export?format=json")
        if exported_json.status_code != 200 or exported_json.json().get("destination") != "Lviv":
            fail(f"Plan JSON export failed: HTTP {exported_json.status_code}")
        print("plan export: ok")

        invalid = client.post(
            "/api/v1/jobs",
            json={},
            headers={"X-CSRF-Token": csrf_token},
        )
        if (
            invalid.status_code != 422
            or invalid.json().get("error", {}).get("code") != "invalid_request"
        ):
            fail("Invalid request did not return the controlled 422 invalid_request error")
        print("controlled validation error: HTTP 422 invalid_request")

        cleanup = client.request(
            "DELETE",
            "/api/v1/auth/account",
            json={"password": password},
            headers={"X-CSRF-Token": csrf_token},
        )
        if cleanup.status_code != 204:
            fail(f"Could not remove the temporary smoke account: HTTP {cleanup.status_code}")
        print("temporary smoke account and trip: removed")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check health, demo access, the mock trip flow, and controlled validation."
    )
    parser.add_argument("url", help="Base URL, for example https://tripplanner.onrender.com")
    parser.add_argument(
        "--timeout",
        type=float,
        default=15,
        help="Per-request timeout in seconds (default: 15)",
    )
    args = parser.parse_args()
    token = os.environ.get("DEMO_TOKEN", "")
    if not token:
        parser.error("set DEMO_TOKEN in the environment before running this smoke test")
    try:
        run(args.url, token, args.timeout)
    except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as exc:
        print(f"Smoke test failed: {exc}", file=sys.stderr)
        return 1
    print("Smoke test passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
