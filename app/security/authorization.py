"""Role and ownership checks for human-facing resources."""
from datetime import timedelta

from fastapi import Depends, HTTPException

from ..models import Deal, Listing, Negotiation, Offer, now
from ..services.workflow import require
from .authentication import roles, session, utc
from .agent_identity import agent_only

buyer = roles('buyer')
seller = roles('seller')
admin = roles('admin')
finance = roles('finance')
participant = roles('buyer', 'seller')
deal_reader = roles('buyer', 'seller', 'finance')


def seller_writer(user=Depends(seller), entry=Depends(session)):
    if entry.step_up_at is None or now() >= utc(entry.step_up_at) + timedelta(minutes=5):
        raise HTTPException(403, 'Fresh seller MFA required. Verify via /auth/mfa/step-up.')
    return user


def same_id(supplied, actual):
    if supplied is not None and supplied != actual:
        raise HTTPException(403, 'Identity must match the signed-in account')


def listing(db, lid, user):
    obj = require(db, Listing, lid)
    if obj.seller_id != user.id:
        raise HTTPException(404, 'Listing not found')
    return obj


def negotiation(db, nid, user):
    obj = require(db, Negotiation, nid)
    owner = obj.buyer_id if user.role == 'buyer' else obj.seller_id
    if user.role not in ('buyer', 'seller') or owner != user.id:
        raise HTTPException(404, 'Negotiation not found')
    return obj


def offer(db, oid, user):
    obj = require(db, Offer, oid)
    negotiation(db, obj.negotiation_id, user)
    return obj


def deal(db, did, user):
    obj = require(db, Deal, did)
    if user.role != 'finance':
        offer(db, obj.offer_id, user)
    return obj


def scope(params, user):
    values = params.model_dump()
    field = 'buyer_id' if user.role == 'buyer' else 'seller_id'
    same_id(values.get(field), user.id)
    values[field] = user.id
    return values
