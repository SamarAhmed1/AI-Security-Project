"""Human passwords, revocable cookie sessions and TOTP enrollment."""
from datetime import timedelta, timezone
import hashlib
import json
import os
import secrets
from pathlib import Path
import re

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, Request, Response, Security
from fastapi.security import APIKeyHeader
import pyotp
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError

from ..database import PROJECT_ROOT, db_session
from ..models import AuthSession, LoginThrottle, SecurityNotice, User, now

COOKIE = 'bazaar_session'
hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
DUMMY_HASH = hasher.hash(secrets.token_urlsafe(32))
csrf_header = APIKeyHeader(name='X-CSRF-Token', auto_error=False)
DEMO_USERS = {1: 'buyer', 2: 'seller', 3: 'admin', 4: 'finance', 5: 'buyer2'}
MFA_ROLES = ('seller', 'admin', 'finance')


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def cipher():
    path = PROJECT_ROOT / '.local/mfa.key'
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open('xb') as handle:
            handle.write(Fernet.generate_key())
    except FileExistsError:
        pass
    return Fernet(path.read_bytes())


def decrypt(value):
    try:
        return cipher().decrypt(value.encode()).decode()
    except InvalidToken:
        raise HTTPException(503, 'MFA encryption key unavailable. Restore the local MFA key.') from None


def demo_passwords():
    path = PROJECT_ROOT / '.local/demo-accounts.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open('x', encoding='utf-8') as handle:
            json.dump({name: secrets.token_urlsafe(24) for name in DEMO_USERS.values()}, handle, indent=2)
    except FileExistsError:
        pass
    return json.loads(path.read_text(encoding='utf-8'))


def provision_demo_accounts(db):
    passwords = None
    for uid, username in DEMO_USERS.items():
        user = db.get(User, uid)
        if user is not None and user.password_hash is None and user.username is None:
            passwords = passwords if passwords is not None else demo_passwords()
            user.username = username
            user.password_hash = hasher.hash(passwords[username])
    db.commit()


def check_origin(request):
    origin = request.headers.get('origin')
    allowed = os.getenv('ALLOWED_ORIGINS', 'http://127.0.0.1:5173,http://127.0.0.1:8002,http://localhost:5173,http://localhost:8002').split(',')
    if origin and origin not in [item.strip() for item in allowed]:
        raise HTTPException(403, 'Untrusted request origin')


def session(request: Request, response: Response, csrf: str | None = Security(csrf_header), db=Depends(db_session)):
    token = request.cookies.get(COOKIE)
    # Reads also update activity and can rotate tokens; serialize those updates.
    query = select(AuthSession).where(AuthSession.token_hash == digest(token)).with_for_update() if token else None
    entry = db.scalar(query) if query is not None else None
    timestamp = now()
    if (entry is None or utc(entry.expires_at) <= timestamp
            or utc(entry.created_at) + timedelta(hours=12) <= timestamp
            or utc(entry.last_seen_at) + timedelta(minutes=30) <= timestamp):
        raise HTTPException(401, 'Sign in required')
    user = db.get(User, entry.user_id)
    if user is None:
        raise HTTPException(401, 'Sign in required')
    if user.role in MFA_ROLES and not entry.mfa_verified and utc(entry.created_at) + timedelta(minutes=5) <= timestamp:
        raise HTTPException(401, 'MFA login expired. Sign in again.')
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        check_origin(request)
        if not csrf or not secrets.compare_digest(entry.csrf_token, csrf):
            raise HTTPException(403, 'Missing or invalid CSRF token')
    entry.last_seen_at = timestamp
    if ((user.role not in MFA_ROLES or entry.mfa_verified)
            and utc(entry.rotated_at) + timedelta(minutes=15) <= timestamp):
        token = secrets.token_urlsafe(32)
        entry.token_hash = digest(token)
        entry.rotated_at = timestamp
        set_cookie(response, token, max(1, int((utc(entry.expires_at) - timestamp).total_seconds())))
    # Persist read activity too; expiry must not depend on a business write.
    db.commit()
    return entry


def verified_user(request: Request, entry=Depends(session), db=Depends(db_session)):
    user = db.get(User, entry.user_id)
    if user is None:
        raise HTTPException(401, 'Sign in required')
    if user.role in MFA_ROLES and not entry.mfa_verified:
        raise HTTPException(403, 'Complete MFA verification first')
    actor = {'kind':'human','id':user.id,'role':user.role,'session_ref':entry.token_hash,
             'step_up_at':utc(entry.step_up_at).isoformat() if entry.step_up_at else None}
    db.info['actor'] = actor
    db.info['client_ip'] = request.client.host if request.client else 'unknown'
    request.state.audit_actor = actor
    return user


def roles(*allowed):
    def dependency(user=Depends(verified_user)):
        if user.role not in allowed:
            raise HTTPException(403, 'Role not permitted')
        return user
    return dependency


def set_cookie(response, token, seconds):
    response.set_cookie(COOKIE, token, max_age=seconds, httponly=True,
                        secure=os.getenv('COOKIE_SECURE', 'false').lower() == 'true',
                        samesite='strict', path='/')
    response.headers['Cache-Control'] = 'no-store'


def session_view(entry, user):
    return {'user': {'id': user.id, 'name': user.name, 'username': user.username, 'role': user.role},
            'mfa_required': user.role in MFA_ROLES and not entry.mfa_verified,
            'enrollment_required': user.role in MFA_ROLES and user.totp_secret is None,
            'csrf_token': entry.csrf_token, 'expires_at': utc(entry.expires_at),
            'idle_expires_at': min(utc(entry.expires_at), utc(entry.last_seen_at) + timedelta(minutes=30)),
            'step_up_expires_at': (utc(entry.step_up_at) + timedelta(minutes=5)) if entry.step_up_at else None}


def throttle_for(db, name):
    key = digest(name)
    throttle = db.scalar(select(LoginThrottle).where(LoginThrottle.key == key).with_for_update())
    if throttle is None:
        try:
            with db.begin_nested():
                db.add(LoginThrottle(key=key, failures=0))
                db.flush()
        except IntegrityError:
            pass  # A simultaneous request created this throttle first.
        throttle = db.scalar(select(LoginThrottle).where(LoginThrottle.key == key).with_for_update())
    if throttle.locked_until:
        if utc(throttle.locked_until) > now():
            raise HTTPException(429, 'Too many authentication attempts. Try again in 15 minutes.')
        throttle.failures = 0
        throttle.locked_until = None
        throttle.window_started_at = now()
    elif utc(throttle.window_started_at) + timedelta(minutes=15) <= now():
        throttle.failures = 0
        throttle.window_started_at = now()
    return throttle


def failed_attempt(throttle, limit=5):
    throttle.failures += 1
    if throttle.failures >= limit:
        throttle.locked_until = now() + timedelta(minutes=15)


def login(db, request, response, body):
    check_origin(request)
    # Never trust X-Forwarded-For from the caller; local startup disables proxy headers.
    ip_throttle = throttle_for(db, 'password:ip:' + (request.client.host if request.client else 'unknown'))
    throttle = throttle_for(db, 'password:' + body.username.lower())
    user = db.scalar(select(User).where(User.username == body.username.lower()))
    try:
        hasher.verify(user.password_hash if user and user.password_hash else DUMMY_HASH, body.password)
        valid = user is not None and user.password_hash is not None
    except (VerificationError, InvalidHashError):
        valid = False
    if not valid:
        failed_attempt(throttle)
        failed_attempt(ip_throttle, limit=20)
        db.commit()
        raise HTTPException(401, 'Invalid username or password')
    if throttle:
        db.delete(throttle)
    if hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hasher.hash(body.password)
    old_token = request.cookies.get(COOKIE)
    if old_token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == digest(old_token)))
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= now()))
    token = secrets.token_urlsafe(32)
    entry = AuthSession(token_hash=digest(token), user_id=user.id,
                        csrf_token=secrets.token_hex(32),
                        expires_at=now() + (timedelta(minutes=5) if user.role in MFA_ROLES else timedelta(hours=12)))
    db.add(entry)
    db.commit()
    set_cookie(response, token, 300 if user.role in MFA_ROLES else 12 * 3600)
    return session_view(entry, user)


def enroll(db, entry):
    user = db.get(User, entry.user_id)
    if user.role not in MFA_ROLES:
        raise HTTPException(403, 'Buyer accounts do not require MFA enrollment')
    if user.totp_secret is not None:
        raise HTTPException(409, 'MFA is already enrolled')
    if not entry.pending_totp_secret:
        entry.pending_totp_secret = cipher().encrypt(pyotp.random_base32().encode()).decode()
        db.commit()
    secret = decrypt(entry.pending_totp_secret)
    return {'secret': secret, 'provisioning_uri': pyotp.TOTP(secret).provisioning_uri(
        name=user.username, issuer_name='Digital Bazaar')}


def verify_mfa(db, entry, response, code, request, *, step_up=False):
    db.refresh(entry, with_for_update=True)
    user = db.get(User, entry.user_id)
    if user.role not in MFA_ROLES:
        raise HTTPException(403, 'Buyer accounts do not require MFA verification')
    if step_up and (user.role != 'seller' or not entry.mfa_verified):
        raise HTTPException(403, 'An MFA-verified seller session is required')
    if entry.mfa_verified and not step_up:
        raise HTTPException(409, 'Session already verified')
    encrypted = user.totp_secret or entry.pending_totp_secret
    if encrypted is None:
        raise HTTPException(409, 'Enroll an authenticator first')
    ip_throttle = throttle_for(db, 'mfa:ip:' + (request.client.host if request.client else 'unknown'))
    throttle = throttle_for(db, 'mfa:' + str(user.id))
    totp = pyotp.TOTP(decrypt(encrypted))
    counter = int(now().timestamp()) // 30
    matched = next((value for value in (counter, counter - 1, counter + 1)
                    if secrets.compare_digest(totp.at(value * 30), code)), None)
    updated = None
    if matched is not None:
        updated = db.execute(update(User).where(
            User.id == user.id, or_(User.totp_last_counter.is_(None), User.totp_last_counter < matched),
            # Concurrent enrollment from a second session cannot replace a factor.
            User.totp_secret == user.totp_secret if user.totp_secret else User.totp_secret.is_(None),
        ).values(totp_last_counter=matched, totp_secret=encrypted)).rowcount
    if not updated:
        failed_attempt(throttle)
        failed_attempt(ip_throttle, limit=20)
        entry.mfa_failures += 1
        if entry.mfa_failures >= 5:
            db.delete(entry)
        db.commit()
        raise HTTPException(401, 'Invalid or already used MFA code')
    db.delete(throttle)
    if user.role == 'seller':
        entry.step_up_at = now()
    if step_up:
        db.commit()
        response.headers['Cache-Control'] = 'no-store'
        return session_view(entry, user)
    token = secrets.token_urlsafe(32)
    entry.token_hash = digest(token)
    entry.csrf_token = secrets.token_hex(32)
    entry.mfa_verified = True
    entry.pending_totp_secret = None
    entry.expires_at = utc(entry.created_at) + timedelta(hours=12)
    entry.rotated_at = now()
    entry.mfa_failures = 0
    db.commit()
    set_cookie(response, token, max(1, int((utc(entry.expires_at) - now()).total_seconds())))
    return session_view(entry, user)


def change_password(db, user, body):
    try:
        hasher.verify(user.password_hash, body.current_password)
    except (VerificationError, InvalidHashError):
        raise HTTPException(401, 'Current password is incorrect') from None
    check_breached_password(body.new_password)
    user.password_hash = hasher.hash(body.new_password)
    db.add(SecurityNotice(user_id=user.id, message='Your password was changed and all sessions were revoked.'))
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    db.commit()


def check_breached_password(password):
    """Offline known-breach blocklist; SHA-1 is an identifier, never password storage."""
    default = PROJECT_ROOT / 'app/security/breached_passwords.sha1'
    path = Path(os.getenv('BREACHED_PASSWORDS_FILE', str(default)))
    try:
        hashes = [line.split(':', 1)[0].strip().upper() for line in path.read_text(encoding='utf-8').splitlines()
                  if line.strip() and not line.lstrip().startswith('#')]
        if not hashes or any(not re.fullmatch(r'[A-F0-9]{40}', value) for value in hashes):
            raise ValueError('Invalid breach corpus')
    except (OSError, ValueError):
        raise HTTPException(503, 'Offline password blocklist unavailable; password change refused.') from None
    if hashlib.sha1(password.encode()).hexdigest().upper() in set(hashes):
        raise HTTPException(422, 'Choose a password that is not in the known-breached password blocklist.')


if __name__ == '__main__':
    # Explicit local operator command; no HTTP endpoint exposes these passwords.
    print(json.dumps(demo_passwords(), indent=2))
