"""Ingestion uses narrow definer functions when its DB login is restricted."""
from os import getenv

from sqlalchemy import text

from ..models import SecurityNotice
from ..services.audit import canonical, lock_market, record


def restricted():
    return getenv('RAG_RESTRICTED_DB') == '1'


def lock(db):
    if restricted():
        db.execute(text("SET LOCAL lock_timeout = '2s'"))
        db.execute(text('SELECT public.bazaar_ingestion_lock()'))
    else:
        lock_market(db)


def audit(db, kind, **details):
    if restricted():
        db.execute(text('SELECT public.bazaar_ingestion_event(:kind, CAST(:details AS jsonb))'),
                   {'kind': kind, 'details': canonical(details)})
    else:
        record(db, kind, **details)


def notice(db, seller_id, listing_id):
    if restricted():
        db.execute(text('SELECT public.bazaar_ingestion_notice(:listing)'), {'listing': listing_id})
    else:
        db.add(SecurityNotice(user_id=seller_id, listing_id=listing_id,
                              message='Part of your listing was held for review and is not shown to the negotiation agent.'))
