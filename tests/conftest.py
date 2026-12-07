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
    from app.security import agent_identity as identity
    keys={name: name + "-" + "x"*64 for name in ("harness_key","mcp_key","signing_key","confirmation_key")}
    monkeypatch.setattr(identity,"service_secrets",lambda: keys)
    monkeypatch.setattr(main,"service_secrets",lambda: keys)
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
        class CommandClient(TestClient):
            def request(self,method,url,**kwargs):
                headers=dict(kwargs.pop('headers',{}) or {})
                headers.setdefault('Idempotency-Key',str(uuid4()))
                return super().request(method,url,headers=headers,**kwargs)
        with CommandClient(main.app) as test_client:
            yield test_client
    finally:
        main.app.dependency_overrides.pop(db_session, None)


@pytest.fixture
def bundle_enabled(raw_client, database_engine):
    """Explicit bundle opt-in for scenarios that exercise permitted bundles."""
    from sqlalchemy.orm import Session
    from app.models import SellerRule
    from app.services.audit import actor_context
    with Session(database_engine) as db:
        db.info['actor'] = {'kind': 'seed'}
        actor_context(db)
        for lid in (1, 2):
            db.get(SellerRule, lid).allow_bundles = True
        db.commit()


@pytest.fixture
def client(raw_client, database_engine):
    """Business workflows use separate pre-authenticated role sessions.

    These fixtures exercise route authorization without repeatedly enrolling MFA.
    Tool requests use real scoped test service credentials; there is no auth bypass.
    Authentication/security tests use raw_client and real login/MFA endpoints.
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
            if '/internal/' in path and '/tools/' in path:
                from app.services import agent_tools
                from app.models import BuyerBudget
                from app.security import agent_identity as identity
                from datetime import timedelta
                with sessions() as db:
                    from app.services.audit import lock_market
                    lock_market(db)
                    parts=path.split('/')
                    if 'negotiations' in parts:
                        nid=int(parts[parts.index('negotiations')+1])
                    else:
                        offer=db.get(Offer,int(parts[parts.index('offers')+1]))
                        nid=offer.negotiation_id if offer else 999
                    negotiation=db.get(Negotiation,nid)
                    if negotiation:
                        if negotiation.state=='qa': negotiation.state='negotiating'
                        budget=db.get(BuyerBudget,(negotiation.buyer_id,negotiation.listing_id))
                        if budget: budget.last_offer_at=now()-timedelta(seconds=10)
                        agent_tools.queue_run(db,negotiation,'test_workflow')
                        db.commit()
                raw_client.cookies.clear()
                claim=raw_client.post('/api/v1/internal/agent-runs/claim',headers={'X-Harness-Key':identity.service_secrets()['harness_key']})
                assert claim.status_code==200,claim.text
                return raw_client.request(method,url,headers={
                    'X-MCP-Key':identity.service_secrets()['mcp_key'],
                    'Authorization':'Bearer '+claim.json()['credential']},**kwargs)
            token, csrf = cookies[uid]
            raw_client.cookies.clear()
            raw_client.cookies.set(COOKIE, token)
            return raw_client.request(method, url, headers={'X-CSRF-Token': csrf}, **kwargs)

        def get(self, url, **kwargs): return self.request('GET', url, **kwargs)
        def post(self, url, **kwargs): return self.request('POST', url, **kwargs)
        def put(self, url, **kwargs): return self.request('PUT', url, **kwargs)
        def patch(self, url, **kwargs): return self.request('PATCH', url, **kwargs)

    return WorkflowClient()
