import pytest
from uuid import uuid4
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateSchema, DropSchema

from app import main
from app.database import db_session
from app.database import url


def pytest_addoption(parser):
    parser.addoption('--postgres', action='store_true', help='Run in temporary PostgreSQL schemas.')


@pytest.fixture
def client(monkeypatch, request):
    """Use isolated SQLite memory or a temporary PostgreSQL schema."""
    admin_engine = None
    schema = None
    if request.config.getoption('--postgres'):
        if not url.startswith('postgresql'):
            pytest.fail('--postgres requires a PostgreSQL DATABASE_URL in .env or the environment.')
        schema = 'test_' + uuid4().hex
        admin_engine = create_engine(url)
        with admin_engine.begin() as conn:
            conn.execute(CreateSchema(schema))
        engine = create_engine(url, connect_args={'options': f'-csearch_path={schema}'})
    else:
        engine = create_engine(
            'sqlite://',
            connect_args={'check_same_thread': False},
            poolclass=StaticPool,
        )
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(main, 'engine', engine)
    monkeypatch.setattr(main, 'Session', sessions)

    def test_session():
        with sessions() as db:
            yield db

    main.app.dependency_overrides[db_session] = test_session
    try:
        with TestClient(main.app) as test_client:
            yield test_client
    finally:
        main.app.dependency_overrides.pop(db_session, None)
        engine.dispose()
        if admin_engine is not None:
            with admin_engine.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))
            admin_engine.dispose()
