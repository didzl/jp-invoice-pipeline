import uuid

import psycopg
import pytest
from psycopg.conninfo import make_conninfo


@pytest.fixture(scope="session")
def _pg_up() -> bool:
    # Probe once per session: each failed connect costs the full connect_timeout.
    from invoice_pipeline import store

    try:
        store.connect().close()
        return True
    except psycopg.OperationalError:
        return False


@pytest.fixture
def db_url(_pg_up):
    """A throwaway schema per test, migrated; the yielded conninfo pins search_path to it."""
    from invoice_pipeline import store

    if not _pg_up:
        pytest.skip("Postgres not reachable")
    admin = store.connect()
    schema = f"t_{uuid.uuid4().hex}"
    admin.autocommit = True
    admin.execute(f"CREATE SCHEMA {schema}")
    url = make_conninfo(store.default_url(), options=f"-csearch_path={schema}")
    with store.connect(url) as conn:
        store.migrate(conn)
    yield url
    admin.execute(f"DROP SCHEMA {schema} CASCADE")
    admin.close()
