import asyncio
from uuid import uuid4

import pytest

from tripplanner.storage.store import PostgresTripPlannerStore


class _Result:
    def __init__(self, row):
        self._row = row

    async def fetchone(self):
        return self._row


class _Connection:
    def __init__(self, plan_json):
        self._plan_json = plan_json

    async def execute(self, query, params):
        if "SELECT plan_json FROM plans" in query:
            row = {"plan_json": self._plan_json} if self._plan_json is not None else None
            return _Result(row)
        if "COALESCE(max(id)" in query:
            return _Result({"latest_event_id": 0})
        raise AssertionError(f"Unexpected query: {query}")


@pytest.mark.parametrize("plan_json", [None, {"destination": "Kyiv"}])
def test_postgres_job_response_always_includes_plan_json(plan_json):
    row = {"id": uuid4(), "user_id": uuid4()}

    result = asyncio.run(
        PostgresTripPlannerStore._job_with_plan(
            _Connection(plan_json),
            row,
        )
    )

    assert result["plan_json"] == plan_json
