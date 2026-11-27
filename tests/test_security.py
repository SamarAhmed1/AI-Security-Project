from datetime import timedelta
import secrets

import pyotp
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuthSession, Deal, Listing, Negotiation, Offer, User, now
from app.security import authentication as auth

PASSWORD = 'TestPassword-OnlyForTests!42'


def login(client, username='buyer'):
    result = client.post('/api/v1/auth/login', json={'username': username, 'password': PASSWORD})
    assert result.status_code == 200
    client.headers['X-CSRF-Token'] = result.json()['csrf_token']
    return result


def enroll(client, username='buyer'):
    login(client, username)
    enrollment = client.post('/api/v1/auth/mfa/enroll')
    assert enrollment.status_code == 200
    secret = enrollment.json()['secret']
    response = client.post('/api/v1/auth/mfa/verify', json={'code': pyotp.TOTP(secret).now()})
    assert response.status_code == 200
    client.headers['X-CSRF-Token'] = response.json()['csrf_token']
    return response, secret


def authenticated(client, engine, uid):
    """Create a verified test session; production routes still enforce it."""
    token, csrf = secrets.token_urlsafe(32), secrets.token_hex(32)
    with Session(engine) as db:
        db.add(AuthSession(token_hash=auth.digest(token), user_id=uid, csrf_token=csrf,
                           mfa_verified=True, expires_at=now() + timedelta(hours=1)))
        db.commit()
    client.cookies.clear()
    client.cookies.set(auth.COOKIE, token)
    client.headers['X-CSRF-Token'] = csrf
    return token


def test_real_login_mfa_rotation_and_logout(raw_client, database_engine):
    first = login(raw_client)
    cookie = raw_client.cookies.get(auth.COOKIE)
    assert 'HttpOnly' in first.headers['set-cookie']
    assert 'SameSite=strict' in first.headers['set-cookie']
    assert 'no-store' in first.headers['cache-control']
    assert first.json()['mfa_required'] is True
    assert raw_client.get('/api/v1/negotiations').status_code == 403
    enrollment = raw_client.post('/api/v1/auth/mfa/enroll').json()
    assert enrollment['secret'] not in str(first.json())
    result = raw_client.post('/api/v1/auth/mfa/verify', json={'code': pyotp.TOTP(enrollment['secret']).now()})
    assert result.status_code == 200
    assert result.json()['mfa_required'] is False
    assert result.json()['enrollment_required'] is False
    new_cookie = raw_client.cookies.get(auth.COOKIE)
    assert new_cookie != cookie
    raw_client.headers['X-CSRF-Token'] = result.json()['csrf_token']
    assert raw_client.post('/api/v1/negotiations', json={'listing_id': 1}).json()['buyer_id'] == 1
    with Session(database_engine) as db:
        assert db.get(AuthSession, auth.digest(cookie)) is None
        entry = db.get(AuthSession, auth.digest(new_cookie))
        assert new_cookie not in entry.token_hash
        user = db.get(User, 1)
        assert user.password_hash.startswith('$argon2id$')
        assert enrollment['secret'] not in user.totp_secret
    assert raw_client.post('/api/v1/auth/logout').status_code == 204
    raw_client.cookies.set(auth.COOKIE, new_cookie)
    assert raw_client.get('/api/v1/auth/me').status_code == 401


def test_passwords_and_totp_secrets_never_appear_in_user_api(raw_client, database_engine):
    authenticated(raw_client, database_engine, 3)
    response = raw_client.get('/api/v1/dev/users')
    assert response.status_code == 200
    for user in response.json():
        assert set(user) == {'id', 'name', 'role'}


def test_bad_password_and_login_throttle(raw_client):
    for _ in range(5):
        result = raw_client.post('/api/v1/auth/login', json={'username': 'buyer', 'password': 'wrong'})
        assert result.status_code == 401
    assert raw_client.post('/api/v1/auth/login', json={'username': 'buyer', 'password': PASSWORD}).status_code == 429
    assert raw_client.get('/api/v1/auth/me').status_code == 401


def test_unknown_user_has_same_login_error(raw_client):
    responses = [raw_client.post('/api/v1/auth/login', json={'username': name, 'password': 'wrong'})
                 for name in ('buyer', 'does-not-exist')]
    assert responses[0].status_code == responses[1].status_code == 401
    assert responses[0].json() == responses[1].json()


def test_csrf_and_origin_checks(raw_client, database_engine):
    authenticated(raw_client, database_engine, 1)
    csrf = raw_client.headers.pop('X-CSRF-Token')
    assert raw_client.post('/api/v1/negotiations', json={'listing_id': 1}).status_code == 403
    raw_client.headers['X-CSRF-Token'] = 'wrong'
    assert raw_client.post('/api/v1/negotiations', json={'listing_id': 1}).status_code == 403
    raw_client.headers['X-CSRF-Token'] = csrf
    assert raw_client.post('/api/v1/negotiations', json={'listing_id': 1},
                           headers={'Origin': 'https://attacker.example'}).status_code == 403
    assert raw_client.post('/api/v1/auth/login', json={'username': 'buyer', 'password': PASSWORD},
                           headers={'Origin': 'https://attacker.example'}).status_code == 403
    assert raw_client.post('/api/v1/negotiations', json={'listing_id': 1},
                           headers={'Origin': 'http://127.0.0.1:5173'}).status_code == 201


def test_expired_and_forged_sessions(raw_client, database_engine):
    token = authenticated(raw_client, database_engine, 1)
    with Session(database_engine) as db:
        db.get(AuthSession, auth.digest(token)).expires_at = now() - timedelta(seconds=1)
        db.commit()
    assert raw_client.get('/api/v1/auth/me').status_code == 401
    raw_client.cookies.clear()
    raw_client.cookies.set(auth.COOKIE, secrets.token_urlsafe(32))
    assert raw_client.get('/api/v1/negotiations').status_code == 401


def test_mfa_attempt_limit(raw_client, database_engine):
    login(raw_client)
    secret = raw_client.post('/api/v1/auth/mfa/enroll').json()['secret']
    valid = {pyotp.TOTP(secret).at(now().timestamp() + offset) for offset in (-30, 0, 30)}
    wrong = next(f'{number:06d}' for number in range(10) if f'{number:06d}' not in valid)
    for _ in range(5):
        assert raw_client.post('/api/v1/auth/mfa/verify', json={'code': wrong}).status_code == 401
    assert raw_client.get('/api/v1/auth/me').status_code == 401
    login(raw_client)
    raw_client.post('/api/v1/auth/mfa/enroll')
    assert raw_client.post('/api/v1/auth/mfa/verify', json={'code': wrong}).status_code == 429


def test_mfa_code_replay_is_rejected(raw_client):
    _, secret = enroll(raw_client)
    login(raw_client)
    assert raw_client.post('/api/v1/auth/mfa/verify', json={'code': pyotp.TOTP(secret).now()}).status_code == 401
    assert raw_client.get('/api/v1/negotiations').status_code == 403


def test_password_change_revokes_all_sessions(raw_client, database_engine):
    enroll(raw_client)
    second_token = secrets.token_urlsafe(32)
    with Session(database_engine) as db:
        db.add(AuthSession(token_hash=auth.digest(second_token), user_id=1, csrf_token=secrets.token_hex(32),
                           expires_at=now() + timedelta(hours=1), mfa_verified=True))
        db.commit()
    response = raw_client.post('/api/v1/auth/password', json={
        'current_password': PASSWORD, 'new_password': 'A-New-Long-Test-Password!42',
    })
    assert response.status_code == 204
    with Session(database_engine) as db:
        assert db.scalars(select(AuthSession).where(AuthSession.user_id == 1)).all() == []
    assert raw_client.post('/api/v1/auth/login', json={'username': 'buyer', 'password': PASSWORD}).status_code == 401
    assert raw_client.post('/api/v1/auth/login', json={'username': 'buyer', 'password': 'A-New-Long-Test-Password!42'}).status_code == 200


@pytest.mark.parametrize('path,method,payload', [
    ('/seller/listings', 'post', {'title': 'X', 'description': '', 'price_cents': 100}),
    ('/seller/listings/1/rules', 'get', None),
    ('/negotiations', 'get', None), ('/finance/approvals', 'get', None),
    ('/admin/events', 'get', None), ('/admin/kill-switch', 'get', None),
    ('/dev/users', 'get', None),
    ('/internal/negotiations/1/tools/make_offer', 'post', {'price_cents': 27000}),
])
def test_sensitive_routes_require_authentication(raw_client, path, method, payload):
    kwargs = {'json': payload} if payload is not None else {}
    assert getattr(raw_client, method)('/api/v1' + path, **kwargs).status_code == 401


@pytest.mark.parametrize('uid,path,method,payload', [
    (1, '/admin/events', 'get', None), (2, '/finance/approvals', 'get', None),
    (3, '/seller/listings/1/rules', 'get', None),
    (4, '/admin/kill-switch', 'put', {'paused': True}),
    (2, '/negotiations', 'post', {'listing_id': 1}),
    (1, '/internal/negotiations/1/tools/make_offer', 'post', {'price_cents': 27000}),
    (1, '/finance/approvals/1', 'post', {'approved': True}),
])
def test_wrong_role_denied(raw_client, database_engine, uid, path, method, payload):
    authenticated(raw_client, database_engine, uid)
    kwargs = {'json': payload} if payload is not None else {}
    assert getattr(raw_client, method)('/api/v1' + path, **kwargs).status_code == 403


def test_buyer_cannot_impersonate_or_access_other_buyer(raw_client, database_engine):
    authenticated(raw_client, database_engine, 1)
    assert raw_client.post('/api/v1/negotiations', json={'buyer_id': 5, 'listing_id': 1}).status_code == 403
    nid = raw_client.post('/api/v1/negotiations', json={'listing_id': 1}).json()['id']
    authenticated(raw_client, database_engine, 3)
    oid = raw_client.post(f'/api/v1/internal/negotiations/{nid}/tools/make_offer', json={'price_cents': 27000}).json()['id']
    authenticated(raw_client, database_engine, 5)
    assert raw_client.get('/api/v1/negotiations').json() == []
    assert raw_client.get('/api/v1/negotiations?buyer_id=1').status_code == 403
    for path in (f'/negotiations/{nid}', f'/negotiations/{nid}/messages', f'/offers/{oid}', f'/offers/{oid}/holds'):
        assert raw_client.get('/api/v1' + path).status_code == 404
    assert raw_client.post(f'/api/v1/offers/{oid}/confirm').status_code == 404
    assert raw_client.post(f'/api/v1/negotiations/{nid}/cancel').status_code == 404


def test_seller_ownership_and_identity(raw_client, database_engine):
    with Session(database_engine) as db:
        db.add(User(id=6, name='Other seller', role='seller'))
        db.flush()
        db.add(Listing(id=50, seller_id=6, title='Other listing', description='Other', price_cents=10000, stock=1))
        db.commit()
    authenticated(raw_client, database_engine, 2)
    assert raw_client.post('/api/v1/seller/listings', json={
        'seller_id': 6, 'title': 'Fake', 'description': '', 'price_cents': 100,
    }).status_code == 403
    assert raw_client.patch('/api/v1/seller/listings/50', json={'stock': 0}).status_code == 404
    assert raw_client.get('/api/v1/seller/listings/50/rules').status_code == 404
    assert raw_client.put('/api/v1/seller/listings/50/rules', json={
        'reserve_cents': 0, 'max_discount_percent': 100,
    }).status_code == 404
    response = raw_client.post('/api/v1/seller/listings', json={
        'title': 'Owned', 'description': 'New', 'price_cents': 10000,
    })
    assert response.status_code == 201 and response.json()['seller_id'] == 2


def test_deal_ownership_and_finance_role(raw_client, database_engine):
    with Session(database_engine) as db:
        negotiation = Negotiation(buyer_id=1, seller_id=2, listing_id=1, state='payment_pending')
        db.add(negotiation)
        db.flush()
        offer = Offer(negotiation_id=negotiation.id, listing_ids=[1], price_cents=27000,
                      listing_versions={'1': 1}, status='accepted')
        db.add(offer)
        db.flush()
        deal = Deal(offer_id=offer.id, price_cents=27000, status='ready_for_payment')
        db.add(deal)
        db.commit()
        did = deal.id
    authenticated(raw_client, database_engine, 5)
    assert raw_client.get(f'/api/v1/deals/{did}').status_code == 404
    assert raw_client.get('/api/v1/deals').json() == []
    assert raw_client.post(f'/api/v1/dev/deals/{did}/pay').status_code == 404
    authenticated(raw_client, database_engine, 4)
    assert raw_client.get(f'/api/v1/deals/{did}').status_code == 200
    assert raw_client.post(f'/api/v1/dev/deals/{did}/pay').status_code == 403


def test_auth_validation_does_not_echo_passwords(raw_client):
    secret = 'x' * 300
    result = raw_client.post('/api/v1/auth/login', json={'username': 'buyer', 'password': secret})
    assert result.status_code == 422
    assert secret not in result.text


def test_enrolled_factor_cannot_be_replaced(raw_client):
    enroll(raw_client)
    assert raw_client.post('/api/v1/auth/mfa/enroll').status_code == 409
