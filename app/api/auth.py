"""Cookie authentication endpoints. No roles or identities are accepted from clients."""
from fastapi import APIRouter, Depends, Request, Response

from ..database import db_session
from ..models import User
from ..schemas import LoginIn, MFAIn, PasswordIn, SessionOut, EnrollmentOut, SecurityNoticeOut
from ..models import SecurityNotice
from sqlalchemy import select
from ..security import authentication as auth

router = APIRouter(prefix='/auth', tags=['Authentication'])


@router.post('/login', response_model=SessionOut)
def login(body: LoginIn, request: Request, response: Response, db=Depends(db_session)):
    """Buyers sign in directly; privileged roles must complete MFA within five minutes."""
    return auth.login(db, request, response, body)


@router.get('/me', response_model=SessionOut)
def me(response: Response, entry=Depends(auth.session), db=Depends(db_session)):
    response.headers['Cache-Control'] = 'no-store'
    return auth.session_view(entry, db.get(User, entry.user_id))


@router.post('/mfa/enroll', response_model=EnrollmentOut)
def enroll(response: Response, entry=Depends(auth.session), db=Depends(db_session)):
    """Add the secret to your authenticator; finish enrollment using /mfa/verify."""
    response.headers['Cache-Control'] = 'no-store'
    return auth.enroll(db, entry)


@router.post('/mfa/verify', response_model=SessionOut)
def verify(body: MFAIn, request: Request, response: Response, entry=Depends(auth.session), db=Depends(db_session)):
    return auth.verify_mfa(db, entry, response, body.code, request)


@router.post('/mfa/step-up', response_model=SessionOut)
def step_up(body: MFAIn, request: Request, response: Response, entry=Depends(auth.session), db=Depends(db_session)):
    """Fresh seller MFA, valid five minutes for listing/reserve/rule writes."""
    return auth.verify_mfa(db, entry, response, body.code, request, step_up=True)


@router.get('/notices', response_model=list[SecurityNoticeOut])
def notices(response: Response, user=Depends(auth.verified_user), db=Depends(db_session)):
    response.headers['Cache-Control'] = 'no-store'
    return list(db.scalars(select(SecurityNotice).where(SecurityNotice.user_id == user.id)
                           .order_by(SecurityNotice.id.desc()).limit(50)))


@router.post('/logout', status_code=204)
def logout(response: Response, entry=Depends(auth.session), db=Depends(db_session)):
    db.delete(entry)
    db.commit()
    response.delete_cookie(auth.COOKIE, path='/')
    response.headers['Cache-Control'] = 'no-store'


@router.post('/password', status_code=204)
def password(body: PasswordIn, response: Response, user=Depends(auth.verified_user), db=Depends(db_session)):
    """Change password and revoke every session for this user; sign in again afterward."""
    auth.change_password(db, user, body)
    response.delete_cookie(auth.COOKIE, path='/')
