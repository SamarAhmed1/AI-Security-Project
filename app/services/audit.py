"""Serialized marketplace writes and a verifiable, database-guarded audit chain."""
import hashlib
import json
import re

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError

from ..models import Event, Settings, now


def tool_call_id(request):
    value = request.headers.get('Idempotency-Key', '')
    return value if re.fullmatch(r'[A-Za-z0-9_-]{8,128}', value) else None


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def lock_market(db):
    if db.info.get('market_transaction') is db.get_transaction() and db.get_transaction() is not None:
        return db.get(Settings, 1)
    try:
        connection = db.connection()
        if connection.dialect.name == 'postgresql':
            db.execute(text("SET LOCAL lock_timeout = '2s'"))
        elif not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql('BEGIN IMMEDIATE')
        with db.no_autoflush:
            settings = db.scalar(select(Settings).where(Settings.id == 1).with_for_update())
        if settings is None:
            raise HTTPException(503, 'Marketplace settings unavailable')
        db.expire_all()  # Refresh records loaded by ownership dependencies before waiting.
        db.info['market_transaction'] = db.get_transaction()
        actor_context(db)
        return settings
    except OperationalError:
        db.rollback()
        raise HTTPException(409, 'Marketplace busy. Retry with the same idempotency key.') from None


def actor_context(db, operation=None):
    actor = dict(db.info.get('actor', {'kind': 'backend'}))
    if operation:
        actor['operation'] = operation
    payload = canonical(actor)
    if db.bind.dialect.name == 'postgresql':
        db.execute(text("SELECT set_config('bazaar.actor', :actor, true)"), {'actor': payload})
    else:
        db.connection().info['audit_actor'] = payload


def record(db, kind, **details):
    settings = lock_market(db)
    db.flush()  # Include trigger-generated D1 entries before the application event.
    db.refresh(settings, attribute_names=['audit_head'])
    timestamp = now()
    details = dict(details)
    details.setdefault('actor', db.info.get('actor', {'kind': 'backend'}))
    payload = canonical({'kind': kind, 'details': details, 'time': timestamp.isoformat()})
    previous = settings.audit_head
    entry_hash = hashlib.sha256((previous + payload).encode()).hexdigest()
    db.add(Event(kind=kind, details=details, created_at=timestamp,
                 payload=payload, previous_hash=previous, entry_hash=entry_hash))
    settings.audit_head = entry_hash
    db.flush()


def verify(db):
    lock_market(db)
    previous, count = '0' * 64, 0
    for entry in db.scalars(select(Event).order_by(Event.id)):
        try:
            payload = json.loads(entry.payload)
        except (TypeError, ValueError):
            return {'valid': False, 'entries': count, 'head': previous}
        if (not isinstance(payload,dict) or entry.previous_hash != previous or
                entry.entry_hash != hashlib.sha256((previous + entry.payload).encode()).hexdigest()
                or payload.get('kind') != entry.kind or payload.get('details') != entry.details):
            return {'valid': False, 'entries': count, 'head': previous}
        previous, count = entry.entry_hash, count + 1
    return {'valid': previous == db.get(Settings, 1).audit_head, 'entries': count, 'head': previous}
