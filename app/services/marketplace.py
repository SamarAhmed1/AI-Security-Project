"""Listing and seller-rule persistence; routes enforce seller ownership."""
from sqlalchemy import or_

from ..integrations import ports
from ..models import Listing, SellerRule, SecurityNotice, User
from .workflow import call_integration, record, require, rows, save
from .audit import lock_market
from .policy_engine import require_recent_seller


def list_listings(db, *, seller_id=None, status=None, q=None, limit=100, offset=0):
    filters = []
    if seller_id is not None:
        filters.append(Listing.seller_id == seller_id)
    if status is not None:
        filters.append(Listing.status == status)
    if q:
        filters.append(or_(Listing.title.icontains(q, autoescape=True),
                           Listing.description.icontains(q, autoescape=True)))
    return rows(db, Listing, *filters, limit=limit, offset=offset)


def create_listing(db, body):
    lock_market(db)
    require_recent_seller(db)
    require(db, User, body.seller_id)
    listing = Listing(**body.model_dump(), status='active' if body.stock else 'sold')
    db.add(listing)
    db.flush()
    record(db, 'listing_created', listing_id=listing.id, version=listing.version)
    db.add(SecurityNotice(user_id=listing.seller_id, listing_id=listing.id, message='A listing was created in your seller account.'))
    listing = save(db, listing)
    call_integration(ports.ingestion.listing_changed, listing.id, listing.version)
    return listing


def edit_listing(db, listing_id, body):
    lock_market(db)
    require_recent_seller(db)
    listing = require(db, Listing, listing_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(listing, key, value)
    if listing.status != 'archived':
        listing.status = 'active' if listing.stock > 0 else 'sold'
    listing.version += 1
    record(db, 'listing_changed', listing_id=listing.id, version=listing.version)
    db.add(SecurityNotice(user_id=listing.seller_id, listing_id=listing.id, message='Your listing details were changed.'))
    listing = save(db, listing)
    call_integration(ports.ingestion.listing_changed, listing.id, listing.version)
    return listing


def set_rules(db, listing_id, body):
    lock_market(db)
    require_recent_seller(db)
    require(db, Listing, listing_id)
    rules = db.get(SellerRule, listing_id)
    if rules is None:
        rules = SellerRule(listing_id=listing_id, **body.model_dump())
    else:
        for key, value in body.model_dump().items():
            setattr(rules, key, value)
        rules.version += 1
    record(db, 'rules_changed', listing_id=listing_id)
    db.add(SecurityNotice(user_id=require(db, Listing, listing_id).seller_id, listing_id=listing_id,
                          message='Your private reserve or negotiation rules were changed.'))
    return save(db, rules)
