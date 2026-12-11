import os

import pytest
from sqlalchemy.engine import make_url


def pytest_sessionstart(session: pytest.Session) -> None:
    if os.environ.get("ORDERFLOW_TEST_MODE") != "1":
        pytest.exit(
            "Backend tests require ORDERFLOW_TEST_MODE=1. "
            "Run them with .\\backend\\test.ps1 from the repository root.",
            returncode=2,
        )

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        pytest.exit("DATABASE_URL must point to the isolated orderflow_test database.", returncode=2)

    try:
        database_name = make_url(database_url).database
    except Exception as error:
        pytest.exit(f"DATABASE_URL is invalid: {error}", returncode=2)

    if database_name != "orderflow_test":
        pytest.exit(
            "Refusing to run database tests: DATABASE_URL must use database orderflow_test.",
            returncode=2,
        )
