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
def database_engine(request):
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
    try:
        yield engine
    finally:
        engine.dispose()
        if admin_engine is not None:
            with admin_engine.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))
            admin_engine.dispose()


@pytest.fixture
def raw_client(monkeypatch, database_engine):
    from cryptography.fernet import Fernet
    from app.security import authentication as auth
    test_cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr(auth, 'cipher', lambda: test_cipher)
    monkeypatch.setattr(auth, 'demo_passwords', lambda: {
        name: 'TestPassword-OnlyForTests!42' for name in auth.DEMO_USERS.values()
    })
    sessions = sessionmaker(bind=database_engine, expire_on_commit=False)
    monkeypatch.setattr(main, 'engine', database_engine)
    monkeypatch.setattr(main, 'Session', sessions)

    def test_session():
        with sessions() as db:
            try:
                yield db
            except Exception:
                db.rollback()
                raise

    main.app.dependency_overrides[db_session] = test_session
    try:
        with TestClient(main.app) as test_client:
            yield test_client
    finally:
        main.app.dependency_overrides.pop(db_session, None)


@pytest.fixture
def client(raw_client, database_engine):
    """Phase 2 workflows use separate pre-authenticated role sessions.

    These fixtures exercise route authorization without repeatedly enrolling MFA.
    Authentication/security tests use raw_client and the real login/MFA endpoints.
    """
    from datetime import timedelta
    import secrets
    from urllib.parse import urlparse, parse_qs
    from app.models import AuthSession, Deal, Negotiation, Offer, now
    from app.security.authentication import COOKIE, digest
    sessions = sessionmaker(bind=database_engine, expire_on_commit=False)
    cookies = {}
    with sessions() as db:
        for uid in (1, 2, 3, 4, 5):
            token, csrf = secrets.token_urlsafe(32), secrets.token_hex(32)
            db.add(AuthSession(token_hash=digest(token), user_id=uid, csrf_token=csrf,
                               mfa_verified=True, step_up_at=now(), expires_at=now() + timedelta(hours=1)))
            cookies[uid] = (token, csrf)
        db.commit()

    class WorkflowClient:
        def request(self, method, url, **kwargs):
            path = urlparse(url).path
            query = parse_qs(urlparse(url).query)
            payload = kwargs.get('json') or {}
            uid = 1
            if '/internal/' in path or '/admin/' in path or path.endswith('/dev/users'):
                uid = 3
            elif '/seller/' in path:
                uid = 2
            elif '/finance/' in path:
                uid = 4
            else:
                uid = int(payload.get('buyer_id') or query.get('buyer_id', ['1'])[0])
                parts = path.split('/')
                with sessions() as db:
                    negotiation = None
                    if 'negotiations' in parts:
                        at = parts.index('negotiations') + 1
                        if len(parts) > at and parts[at].isdigit():
                            negotiation = db.get(Negotiation, int(parts[at]))
                    elif 'offers' in parts:
                        at = parts.index('offers') + 1
                        offer = db.get(Offer, int(parts[at])) if len(parts) > at and parts[at].isdigit() else None
                        negotiation = db.get(Negotiation, offer.negotiation_id) if offer else None
                    elif 'deals' in parts:
                        at = parts.index('deals') + 1
                        deal = db.get(Deal, int(parts[at])) if len(parts) > at and parts[at].isdigit() else None
                        offer = db.get(Offer, deal.offer_id) if deal else None
                        negotiation = db.get(Negotiation, offer.negotiation_id) if offer else None
                    if negotiation:
                        uid = negotiation.buyer_id
            token, csrf = cookies[uid]
            raw_client.cookies.clear()
            raw_client.cookies.set(COOKIE, token)
            return raw_client.request(method, url, headers={'X-CSRF-Token': csrf}, **kwargs)

        def get(self, url, **kwargs): return self.request('GET', url, **kwargs)
        def post(self, url, **kwargs): return self.request('POST', url, **kwargs)
        def put(self, url, **kwargs): return self.request('PUT', url, **kwargs)
        def patch(self, url, **kwargs): return self.request('PATCH', url, **kwargs)

    from app.security.authorization import agent_only
    main.app.dependency_overrides[agent_only] = lambda: object()
    try:
        yield WorkflowClient()
    finally:
        main.app.dependency_overrides.pop(agent_only, None)
