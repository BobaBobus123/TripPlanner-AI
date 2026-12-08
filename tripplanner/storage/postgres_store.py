from tripplanner.storage.postgres import PostgresDatabase
from tripplanner.storage.postgres_ai import PostgresAIStoreMixin
from tripplanner.storage.postgres_auth import PostgresAuthStoreMixin
from tripplanner.storage.postgres_jobs import PostgresJobStoreMixin


class PostgresTripPlannerStore(
    PostgresAuthStoreMixin,
    PostgresAIStoreMixin,
    PostgresJobStoreMixin,
):
    def __init__(self, database: PostgresDatabase) -> None:
        self._database = database
