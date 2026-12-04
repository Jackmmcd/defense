"""Shared fixtures.

All HTML fixtures in tests/fixtures/synthetic are SYNTHETIC (hand-written) because
the source site denied automated access from the development environment. They
exercise parser behaviour only and are never presented as real awards.
"""
from __future__ import annotations

from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "synthetic"


def load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture(scope="session")
def sep26_html() -> str:
    return load("contracts_sep_26_2014.html")


@pytest.fixture(scope="session")
def sep29_html() -> str:
    return load("contracts_sep_29_2014.html")


@pytest.fixture(scope="session")
def archive_html() -> str:
    return load("archive_page_300.html")


# ---------------------------------------------------------------------------
# PostgreSQL integration fixtures (TEST_DATABASE_URL; the database is wiped)
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def pg_engine():
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    from backend.config import get_settings
    from backend.db import get_engine, set_engine
    from backend.models import Base

    url = get_settings().test_database_url
    eng = get_engine(url)
    try:
        with eng.connect() as c:
            c.execute(text("select 1"))
    except OperationalError as e:  # pragma: no cover
        pytest.skip(f"PostgreSQL test database unavailable: {e}")
    from backend.models.views import VIEWS
    with eng.begin() as c:
        for name in VIEWS:
            c.execute(text(f"DROP VIEW IF EXISTS {name}"))
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        for sql in VIEWS.values():
            c.execute(text(sql))
    set_engine(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def db(pg_engine, tmp_path, monkeypatch):
    """Clean database + isolated storage dir for each test."""
    from sqlalchemy import text

    from backend.config import get_settings
    from backend.db import SessionLocal
    from backend.models import Base

    with pg_engine.begin() as c:
        names = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
        c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    from backend.api.companies import clear_list_cache
    clear_list_cache()
    s = get_settings()
    monkeypatch.setattr(s, "storage_dir", tmp_path / "storage")
    session = SessionLocal()
    yield session
    session.close()
