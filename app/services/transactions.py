"""Idempotent human commands; mutations and their audit records share a commit."""
from functools import wraps
import hashlib
import json

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy.exc import IntegrityError, OperationalError

from ..database import db_session
from ..models import IdempotencyRecord
from .audit import fingerprint, lock_market, record


async def write_context(request: Request, idempotency_key: str = Header(min_length=8, max_length=128), db=Depends(db_session)):
    body = await request.body()
    try:
        body = json.loads(body) if body else None
    except ValueError:
        body = {'invalid_json_hash': hashlib.sha256(body).hexdigest()}
    db.info['write_context'] = {'key': idempotency_key, 'path': request.url.path,
                                'method': request.method, 'hash': fingerprint(body)}


def command_key(db, user):
    context = db.info['write_context']
    return fingerprint([user.id, user.role, context['path'], context['method'], context['key']])


def atomic(model):
    def decorate(function):
        @wraps(function)
        def command(*args, **kwargs):
            db, user = kwargs['db'], kwargs['user']
            context = db.info['write_context']
            lock_market(db)
            key = command_key(db, user)
            existing = db.get(IdempotencyRecord, key)
            if existing:
                if existing.request_hash != context['hash']:
                    record(db,'human_action_denied',path=context['path'],user_id=user.id,status=409)
                    db.commit()
                    raise HTTPException(409, 'Idempotency key was used with different input')
                record(db,'human_action_replayed',path=context['path'],user_id=user.id,argument_hash=context['hash'])
                db.commit()
                return existing.response
            db.info['atomic'] = True
            try:
                result = function(*args, **kwargs)
                output = model.model_validate(result).model_dump(mode='json')
                record(db, 'human_action', path=context['path'], user_id=user.id, argument_hash=context['hash'])
                db.add(IdempotencyRecord(id=key, request_hash=context['hash'], response=output))
                db.commit()
                return output
            except HTTPException as error:
                db.rollback()
                record(db, 'human_action_denied', path=context['path'], user_id=user.id, status=error.status_code)
                db.commit()
                raise
            except (IntegrityError, OperationalError):
                db.rollback()
                record(db,'human_action_denied',path=context['path'],user_id=user.id,status=409)
                db.commit()
                raise HTTPException(409,'Transaction conflict; retry with the same idempotency key.') from None
            finally:
                db.info.pop('atomic', None)
        return command
    return decorate
